import datetime as dt
import socket
import unittest
from unittest.mock import patch

from extraction.access_policy import (
    AccessDenied,
    DomainRateLimiter,
    RobotsPolicy,
    destination_for,
    is_public_ip,
    normalize_url,
    parse_retry_after,
    status_reason,
)

PUBLIC = [('93.184.216.34', 443)]
PRIVATE = [('127.0.0.1', 443)]


def answers(addresses):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (address, 443)) for address in addresses]


class FakeResult:
    def __init__(self, status=200, body=b'', ok=True):
        self.status = status
        self.body = body
        self.ok = ok


class TestAccessPolicy(unittest.TestCase):
    def test_public_address_classification(self):
        self.assertTrue(is_public_ip('93.184.216.34'))
        for value in ('127.0.0.1', '10.0.0.1', '169.254.1.1', '0.0.0.0', '224.0.0.1', '::1', 'fe80::1'):
            self.assertFalse(is_public_ip(value), value)

    def test_url_normalisation_and_rejections(self):
        parts = normalize_url('https://example.com/a?b=1#fragment')
        self.assertEqual(parts.netloc, 'example.com')
        self.assertEqual(parts.path, '/a')
        self.assertEqual(parts.query, 'b=1')
        self.assertEqual(normalize_url('http://example.com:80/').netloc, 'example.com')
        for value in ('javascript:alert(1)', 'ftp://example.com/a', 'https://user:pass@example.com/', 'https://example.com:8443/', 'http://example.com\\@evil'):
            with self.assertRaises(AccessDenied):
                normalize_url(value)

    def test_destination_pins_only_public_answers(self):
        with patch('extraction.access_policy.socket.getaddrinfo', return_value=answers(['93.184.216.34'])):
            destination = destination_for('https://example.com/a')
            self.assertEqual(destination.addresses, ('93.184.216.34',))
            self.assertEqual(destination.host_header, 'example.com')
        with patch('extraction.access_policy.socket.getaddrinfo', return_value=answers(['127.0.0.1'])):
            with self.assertRaises(AccessDenied) as raised:
                destination_for('https://private.example/a')
            self.assertEqual(raised.exception.reason, 'private_address')
        with patch('extraction.access_policy.socket.getaddrinfo', return_value=answers(['93.184.216.34', '10.0.0.1'])):
            with self.assertRaises(AccessDenied):
                destination_for('https://mixed.example/a')
        with patch('extraction.access_policy.socket.getaddrinfo', side_effect=socket.gaierror('no dns')):
            with self.assertRaises(AccessDenied) as raised:
                destination_for('https://missing.example/a')
            self.assertEqual(raised.exception.reason, 'dns_failure')

    def test_robots_policy_allows_and_denies(self):
        body = b'User-agent: *\nDisallow: /private\n'
        with patch('extraction.access_policy.socket.getaddrinfo', return_value=answers(['93.184.216.34'])):
            policy = RobotsPolicy(lambda url: FakeResult(200, body))
            self.assertTrue(policy.allows('https://example.com/public'))
            self.assertFalse(policy.allows('https://example.com/private'))
            self.assertEqual(policy.allows('https://example.com/public'), True)  # cached

            self.assertFalse(RobotsPolicy(lambda url: FakeResult(403, b'')).allows('https://example.com/a'))
            self.assertTrue(RobotsPolicy(lambda url: FakeResult(404, b'')).allows('https://example.com/a'))
            self.assertFalse(RobotsPolicy(lambda url: FakeResult(503, b'')).allows('https://example.com/a'))
            self.assertTrue(RobotsPolicy(lambda url: (_ for _ in ()).throw(OSError('offline'))).allows('https://example.com/a'))

    def test_retry_after_and_status_classification(self):
        self.assertEqual(parse_retry_after('120'), 120.0)
        self.assertIsNone(parse_retry_after('not-a-date'))
        future = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=60)
        self.assertGreater(parse_retry_after(future.strftime('%a, %d %b %Y %H:%M:%S GMT')), 0)
        self.assertEqual(status_reason(200), 'ok')
        self.assertEqual(status_reason(401), 'authentication_required')
        self.assertEqual(status_reason(429), 'rate_limited')
        self.assertEqual(status_reason(404), 'not_found')
        self.assertEqual(status_reason(500), 'server_error')

    def test_domain_limiter_serialises_requests(self):
        limiter = DomainRateLimiter(min_interval=0)
        with limiter.slot('example.com'):
            pass
        with limiter.slot('example.com'):
            pass


if __name__ == '__main__':
    unittest.main()
