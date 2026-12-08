import socket
import unittest
from unittest.mock import patch

from extraction.access_policy import destination_for
from extraction.fetcher import PinnedTransport, RawResponse, SafeFetcher, _PinnedHTTPSConnection


def fake_getaddrinfo(host, port, *args, **kwargs):
    address = '127.0.0.1' if host in ('127.0.0.1', 'private.example') else '93.184.216.34'
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (address, port))]


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def fetch(self, destination, headers, max_bytes):
        self.calls.append((destination, dict(headers), max_bytes))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class FakeConnection:
    def __init__(self, host, port, timeout=None, **kwargs):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.headers = {}
        self.request = None
        self.closed = False

    def putrequest(self, method, path, **kwargs):
        self.request = (method, path)

    def putheader(self, name, value):
        self.headers[name] = value

    def endheaders(self):
        pass

    def getresponse(self):
        class Response:
            status = 200

            def getheaders(self):
                return [('Content-Length', '2')]

            def read(self, size):
                return b'ok'

        return Response()

    def close(self):
        self.closed = True


class TestFetcher(unittest.TestCase):
    def test_redirect_and_pinned_address(self):
        transport = FakeTransport([RawResponse(302, {'location': '/next'}), RawResponse(200, {'content-type': 'text/html'}, b'ok')])
        with patch('extraction.access_policy.socket.getaddrinfo', side_effect=fake_getaddrinfo):
            result = SafeFetcher(transport=transport, sleep=lambda _: None).fetch('https://example.com/start')
        self.assertTrue(result.ok)
        self.assertEqual(result.final_url, 'https://example.com/next')
        self.assertEqual(result.body, b'ok')
        self.assertEqual(transport.calls[0][0].addresses, ('93.184.216.34',))

    def test_redirect_to_private_address_is_blocked(self):
        transport = FakeTransport([RawResponse(302, {'location': 'http://127.0.0.1/secret'})])
        with patch('extraction.access_policy.socket.getaddrinfo', side_effect=fake_getaddrinfo):
            result = SafeFetcher(transport=transport).fetch('https://example.com/start')
        self.assertFalse(result.ok)
        self.assertTrue(result.restricted)
        self.assertEqual(result.reason, 'unsafe_redirect')
        self.assertEqual(len(transport.calls), 1)

    def test_redirect_limit(self):
        transport = FakeTransport([RawResponse(302, {'location': '/one'}), RawResponse(302, {'location': '/two'})])
        with patch('extraction.access_policy.socket.getaddrinfo', side_effect=fake_getaddrinfo):
            result = SafeFetcher(transport=transport, max_redirects=1).fetch('https://example.com/start')
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, 'too_many_redirects')

    def test_http_restrictions_and_retry_after(self):
        with patch('extraction.access_policy.socket.getaddrinfo', side_effect=fake_getaddrinfo):
            limited = SafeFetcher(transport=FakeTransport([RawResponse(429, {'retry-after': '120'})])).fetch('https://example.com/a')
            forbidden = SafeFetcher(transport=FakeTransport([RawResponse(403)])).fetch('https://example.com/a')
            missing = SafeFetcher(transport=FakeTransport([RawResponse(404)])).fetch('https://example.com/a')
        self.assertTrue(limited.restricted)
        self.assertEqual(limited.reason, 'rate_limited')
        self.assertEqual(limited.retry_after, 120.0)
        self.assertTrue(forbidden.restricted)
        self.assertEqual(forbidden.reason, 'access_forbidden')
        self.assertFalse(missing.restricted)
        self.assertEqual(missing.reason, 'not_found')

    def test_transient_server_error_is_retried(self):
        transport = FakeTransport([RawResponse(500), RawResponse(502), RawResponse(200, {}, b'ok')])
        with patch('extraction.access_policy.socket.getaddrinfo', side_effect=fake_getaddrinfo):
            result = SafeFetcher(transport=transport, retries=2, sleep=lambda _: None).fetch('https://example.com/a')
        self.assertTrue(result.ok)
        self.assertEqual(len(transport.calls), 3)

    def test_size_limit_and_conditional_headers(self):
        with patch('extraction.access_policy.socket.getaddrinfo', side_effect=fake_getaddrinfo):
            oversized = SafeFetcher(transport=FakeTransport([RawResponse(200, {'content-length': '999'}, b'x')])).fetch('https://example.com/a', max_bytes=10)
            transport = FakeTransport([RawResponse(200, {}, b'ok')])
            SafeFetcher(transport=transport).fetch('https://example.com/a', conditional={'etag': 'abc', 'modified': 'date'})
            not_modified = SafeFetcher(transport=FakeTransport([RawResponse(304)])).fetch('https://example.com/a')
        self.assertFalse(oversized.ok)
        self.assertEqual(oversized.reason, 'too_large')
        self.assertEqual(transport.calls[0][1]['If-None-Match'], 'abc')
        self.assertEqual(transport.calls[0][1]['If-Modified-Since'], 'date')
        self.assertTrue(not_modified.not_modified)

    def test_robots_disallow_prevents_request(self):
        class Robots:
            def allows(self, url):
                return False

        transport = FakeTransport([RawResponse(200, {}, b'ok')])
        with patch('extraction.access_policy.socket.getaddrinfo', side_effect=fake_getaddrinfo):
            result = SafeFetcher(transport=transport, robots=Robots()).fetch('https://example.com/a')
        self.assertTrue(result.restricted)
        self.assertEqual(result.reason, 'robots_disallowed')
        self.assertEqual(transport.calls, [])

    def test_dns_is_resolved_once_per_destination(self):
        answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443)), (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 443))]
        transport = FakeTransport([RawResponse(200, {}, b'ok')])
        with patch('extraction.access_policy.socket.getaddrinfo', side_effect=[answers[:1], answers[1:]]) as resolver:
            result = SafeFetcher(transport=transport).fetch('https://example.com/a')
        self.assertTrue(result.ok)
        self.assertEqual(resolver.call_count, 1)
        self.assertEqual(transport.calls[0][0].addresses, ('93.184.216.34',))

    def test_pinned_transport_connects_to_ip_and_preserves_host_header(self):
        with patch('extraction.access_policy.socket.getaddrinfo', side_effect=fake_getaddrinfo):
            destination = destination_for('http://example.com/a')
        instances = []

        class RecordingConnection(FakeConnection):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                instances.append(self)

        with patch('extraction.fetcher.http.client.HTTPConnection', RecordingConnection):
            result = PinnedTransport().fetch(destination, {'User-Agent': 'test'}, 100)
        self.assertEqual(result.status, 200)
        self.assertEqual(instances[0].host, '93.184.216.34')
        self.assertEqual(instances[0].headers['Host'], 'example.com')

    def test_https_connection_uses_original_hostname_for_tls(self):
        class Context:
            def wrap_socket(self, sock, server_hostname):
                self.server_hostname = server_hostname
                return 'wrapped'

        context = Context()
        connection = _PinnedHTTPSConnection('93.184.216.34', 443, 'example.com', context, 5)
        with patch('extraction.fetcher.socket.create_connection', return_value='raw'):
            connection.connect()
        self.assertEqual(connection.sock, 'wrapped')
        self.assertEqual(context.server_hostname, 'example.com')


if __name__ == '__main__':
    unittest.main()
