"""Bounded public-resource retrieval with pinned DNS answers.

The transport connects only to the addresses validated by the access policy.
For HTTPS it still verifies the certificate and sends SNI for the original
host, so a DNS answer cannot change between validation and connection.
"""
from __future__ import annotations

import contextlib
import http.client
import socket
import ssl
import time
import urllib.parse
from dataclasses import dataclass, field

from .access_policy import (
    AccessDenied,
    DomainRateLimiter,
    RESTRICTED_STATUSES,
    USER_AGENT,
    destination_for,
    parse_retry_after,
    status_reason,
)

PAGE_LIMIT = 5 * 1024 * 1024
PDF_LIMIT = 25 * 1024 * 1024
REDIRECT_STATUSES = (301, 302, 303, 307, 308)
TRANSIENT_STATUSES = (500, 502, 503, 504)
HTML_ACCEPT = 'text/html,application/xhtml+xml,application/xml;q=0.8,application/pdf;q=0.7,text/plain;q=0.5'


class ResponseTooLarge(ValueError):
    pass


@dataclass
class RawResponse:
    status: int
    headers: dict = field(default_factory=dict)
    body: bytes = b''


@dataclass
class FetchResult:
    ok: bool
    status: int | None
    final_url: str
    headers: dict = field(default_factory=dict)
    body: bytes = b''
    reason: str = ''
    restricted: bool = False
    retry_after: float | None = None
    not_modified: bool = False


def _too_large(raw, max_bytes):
    length = raw.headers.get('content-length')
    if length:
        try:
            if int(length) > max_bytes:
                return True
        except ValueError:
            pass
    return len(raw.body) > max_bytes


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, address, port, server_hostname, context, timeout):
        super().__init__(address, port, timeout=timeout, context=context)
        self._server_hostname = server_hostname

    def connect(self):
        sock = socket.create_connection((self.host, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self._server_hostname)


class PinnedTransport:
    """Connects to a validated IP while preserving the original TLS hostname."""

    def __init__(self, timeout=15):
        self.timeout = timeout

    def fetch(self, destination, headers, max_bytes):
        last_error = None
        for address in destination.addresses:
            try:
                return self._fetch_one(destination, address, headers, max_bytes)
            except (OSError, http.client.HTTPException) as exc:
                last_error = exc
        raise last_error or OSError('No validated destination address')

    def _fetch_one(self, destination, address, headers, max_bytes):
        context = ssl.create_default_context()
        if destination.scheme == 'https':
            connection = _PinnedHTTPSConnection(address, destination.port, destination.host, context, self.timeout)
        else:
            connection = http.client.HTTPConnection(address, destination.port, timeout=self.timeout)
        try:
            connection.putrequest('GET', destination.request_path, skip_host=True, skip_accept_encoding=True)
            connection.putheader('Host', destination.host_header)
            for name, value in headers.items():
                if name.lower() != 'host':
                    connection.putheader(name, value)
            connection.endheaders()
            response = connection.getresponse()
            response_headers = {key.lower(): value for key, value in response.getheaders()}
            length = response_headers.get('content-length')
            if length:
                try:
                    if int(length) > max_bytes:
                        raise ResponseTooLarge('Document exceeds the size limit')
                except ValueError:
                    pass
            body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise ResponseTooLarge('Document exceeds the size limit')
            return RawResponse(response.status, response_headers, body)
        finally:
            connection.close()


class SafeFetcher:
    """Fetches public documents subject to access, redirect and size policy."""

    def __init__(self, timeout=15, max_redirects=5, retries=2, transport=None, robots=None, limiter=None, sleep=None, user_agent=USER_AGENT):
        self.timeout = timeout
        self.max_redirects = max(0, int(max_redirects))
        self.retries = max(0, int(retries))
        self.transport = transport or PinnedTransport(timeout=timeout)
        self.robots = robots
        self.limiter = limiter
        self._sleep = sleep or time.sleep
        self.user_agent = user_agent

    def fetch(self, url, max_bytes=PAGE_LIMIT, accept=HTML_ACCEPT, conditional=None, check_robots=True, extra_headers=None):
        headers = {'User-Agent': self.user_agent, 'Accept': accept, 'Accept-Encoding': 'identity', 'Connection': 'close'}
        if conditional:
            if conditional.get('etag'):
                headers['If-None-Match'] = conditional['etag']
            if conditional.get('modified'):
                headers['If-Modified-Since'] = conditional['modified']
        if extra_headers:
            headers.update({str(key): str(value) for key, value in extra_headers.items()})
        current = url
        for redirects in range(self.max_redirects + 1):
            try:
                destination = destination_for(current)
            except AccessDenied as exc:
                return self._fail(exc.reason, current, restricted=True)
            current = destination.url
            if check_robots and self.robots is not None:
                try:
                    allowed = self.robots.allows(destination.url)
                except AccessDenied as exc:
                    return self._fail(exc.reason, destination.url, restricted=True)
                if not allowed:
                    return self._fail('robots_disallowed', destination.url, restricted=True)
            raw = self._request(destination, headers, max_bytes)
            if isinstance(raw, FetchResult):
                return raw
            if _too_large(raw, max_bytes):
                return self._fail('too_large', destination.url, status=raw.status)
            status = raw.status
            if status in REDIRECT_STATUSES:
                location = raw.headers.get('location')
                if not location:
                    return self._fail('invalid_redirect', destination.url, status=status)
                if redirects >= self.max_redirects:
                    return self._fail('too_many_redirects', destination.url, status=status)
                next_url = urllib.parse.urljoin(destination.url, location)
                try:
                    next_destination = destination_for(next_url)
                except AccessDenied:
                    return self._fail('unsafe_redirect', next_url, status=status, restricted=True)
                current = next_destination.url
                continue
            if status == 304:
                return FetchResult(True, status, destination.url, raw.headers, reason='not_modified', not_modified=True)
            if status in RESTRICTED_STATUSES or status == 429:
                return FetchResult(False, status, destination.url, raw.headers, reason=status_reason(status), restricted=True, retry_after=parse_retry_after(raw.headers.get('retry-after')))
            if 200 <= status < 300:
                return FetchResult(True, status, destination.url, raw.headers, raw.body, reason='ok')
            return self._fail(status_reason(status), destination.url, status=status)
        return self._fail('too_many_redirects', current)

    def _request(self, destination, headers, max_bytes):
        for attempt in range(self.retries + 1):
            try:
                context = self.limiter.slot(destination.host) if self.limiter else contextlib.nullcontext()
                with context:
                    raw = self.transport.fetch(destination, dict(headers), max_bytes)
            except ResponseTooLarge:
                return self._fail('too_large', destination.url)
            except ssl.SSLCertVerificationError:
                return self._fail('invalid_tls', destination.url)
            except (TimeoutError, socket.timeout):
                error = 'timeout'
            except AccessDenied as exc:
                return self._fail(exc.reason, destination.url, restricted=True)
            except (OSError, http.client.HTTPException):
                error = 'network_error'
            else:
                if raw.status not in TRANSIENT_STATUSES or attempt >= self.retries:
                    return raw
                error = 'server_error'
            if attempt < self.retries:
                self._sleep(0.5 * (2 ** attempt))
        return self._fail(error, destination.url)

    @staticmethod
    def _fail(reason, url, status=None, restricted=False):
        return FetchResult(False, status, url, reason=reason, restricted=restricted)
