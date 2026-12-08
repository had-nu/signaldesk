"""Publisher access policy and network destination validation.

The rules are intentionally independent from the HTTP client so they can be
tested with controlled fixtures and reused by any retrieval implementation.
The policy only permits public HTTP(S) destinations and refuses to connect to
private, loopback, link-local, reserved or multicast addresses.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import ipaddress
import socket
import threading
import time
import urllib.parse
import urllib.robotparser
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

ALLOWED_SCHEMES = ('http', 'https')
DEFAULT_PORTS = {'http': 80, 'https': 443}
ALLOWED_PORTS = {'http': (80,), 'https': (443,)}
USER_AGENT = 'SignalDesk-CTI/0.2 (personal research desk)'
RESTRICTED_STATUSES = {401: 'authentication_required', 402: 'payment_required', 403: 'access_forbidden', 451: 'legal_restriction'}


class AccessDenied(ValueError):
    """Raised when a URL or destination violates the publisher access policy."""

    def __init__(self, reason, message=''):
        self.reason = reason
        super().__init__(message or reason)


@dataclass(frozen=True)
class Destination:
    scheme: str
    host: str
    port: int
    path: str
    query: str
    url: str
    addresses: tuple[str, ...]

    @property
    def origin(self):
        return f'{self.scheme}://{self.host}:{self.port}'

    @property
    def request_path(self):
        return self.path + (('?' + self.query) if self.query else '')

    @property
    def host_header(self):
        host = f'[{self.host}]' if ':' in self.host and not self.host.startswith('[') else self.host
        return host if self.port == DEFAULT_PORTS[self.scheme] else f'{host}:{self.port}'


def normalize_url(url):
    """Validate and normalise an HTTP(S) URL without resolving its host."""
    if not isinstance(url, str):
        raise AccessDenied('invalid_url', 'URL must be text')
    raw = url.strip()
    if not raw or any(ord(ch) < 32 for ch in raw) or '\\' in raw:
        raise AccessDenied('invalid_url', 'Invalid URL')
    try:
        parts = urllib.parse.urlsplit(raw)
        scheme = parts.scheme.lower()
        host = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise AccessDenied('invalid_url', str(exc)) from exc
    if scheme not in ALLOWED_SCHEMES:
        raise AccessDenied('invalid_scheme', 'Only HTTP and HTTPS destinations are allowed')
    if not host or parts.username or parts.password:
        raise AccessDenied('invalid_url', 'A public host without credentials is required')
    if port is None:
        port = DEFAULT_PORTS[scheme]
    if port not in ALLOWED_PORTS[scheme]:
        raise AccessDenied('invalid_port', 'Only ports 80 and 443 are allowed')
    try:
        ipaddress.ip_address(host)
        host_ascii = host
    except ValueError:
        try:
            host_ascii = host.encode('idna').decode('ascii')
        except UnicodeError as exc:
            raise AccessDenied('invalid_url', 'Invalid host name') from exc
    netloc = host_ascii
    if ':' in host_ascii and not host_ascii.startswith('['):
        netloc = f'[{host_ascii}]'
    if port != DEFAULT_PORTS[scheme]:
        netloc += f':{port}'
    return urllib.parse.SplitResult(scheme, netloc, parts.path or '/', parts.query, '')


def is_public_ip(value):
    """Return True only for globally routable unicast addresses."""
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return bool(address.is_global and not address.is_private and not address.is_multicast and not address.is_unspecified and not address.is_reserved)


def resolve_public(host, port):
    """Resolve a host once and require every answer to be publicly routable."""
    try:
        answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise AccessDenied('dns_failure', 'Unable to resolve destination') from exc
    addresses = []
    for answer in answers:
        address = answer[4][0]
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise AccessDenied('dns_failure', 'Destination has no addresses')
    for address in addresses:
        if not is_public_ip(address):
            raise AccessDenied('private_address', 'Private and non-public destinations are blocked')
    return tuple(addresses)


def destination_for(url):
    """Validate a URL, resolve it once, and pin the validated addresses."""
    parts = normalize_url(url)
    port = parts.port or DEFAULT_PORTS[parts.scheme]
    addresses = resolve_public(parts.hostname, port)
    return Destination(parts.scheme, parts.hostname, port, parts.path or '/', parts.query, parts.geturl(), addresses)


def status_reason(status):
    if 200 <= status < 300:
        return 'ok'
    if status in RESTRICTED_STATUSES:
        return RESTRICTED_STATUSES[status]
    if status == 429:
        return 'rate_limited'
    if status in (404, 410):
        return 'not_found'
    if 400 <= status < 500:
        return 'client_error'
    if 500 <= status < 600:
        return 'server_error'
    return 'unexpected_status'


def parse_retry_after(value):
    """Parse Retry-After seconds or an HTTP date into a delay in seconds."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt.timezone.utc)
        return max(0.0, (when - dt.datetime.now(dt.timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def _deny_all():
    parser = urllib.robotparser.RobotFileParser()
    parser.parse(['User-agent: *', 'Disallow: /'])
    return parser


class RobotsPolicy:
    """Caches robots.txt rules per origin and fails closed on explicit denials."""

    def __init__(self, fetch_robots, user_agent=USER_AGENT, ttl=3600):
        self.fetch_robots = fetch_robots
        self.user_agent = user_agent
        self.ttl = float(ttl)
        self._cache = {}
        self._lock = threading.Lock()

    def allows(self, url):
        destination = destination_for(url)
        parser = self._parser_for(destination.origin)
        return True if parser is None else parser.can_fetch(self.user_agent, destination.url)

    def _parser_for(self, origin):
        with self._lock:
            cached = self._cache.get(origin)
            if cached and cached[1] > time.monotonic():
                return cached[0]
        parser = self._load(origin)
        with self._lock:
            self._cache[origin] = (parser, time.monotonic() + self.ttl)
        return parser

    def _load(self, origin):
        try:
            result = self.fetch_robots(origin + '/robots.txt')
        except Exception:
            return None
        status = getattr(result, 'status', None)
        if status in (401, 403, 429):
            return _deny_all()
        if status is not None and status >= 500:
            return _deny_all()
        if status in (404, 410) or not getattr(result, 'ok', False):
            return None
        body = getattr(result, 'body', b'') or b''
        if isinstance(body, bytes):
            body = body.decode('utf-8', 'replace')
        try:
            parser = urllib.robotparser.RobotFileParser()
            parser.parse(body.splitlines())
            return parser
        except (ValueError, TypeError):
            return None


class DomainRateLimiter:
    """Serialises requests per domain and enforces a minimum interval."""

    def __init__(self, min_interval=2.0):
        self.min_interval = max(0.0, float(min_interval))
        self._locks = {}
        self._last = {}
        self._guard = threading.Lock()

    @contextlib.contextmanager
    def slot(self, host):
        with self._guard:
            lock = self._locks.setdefault(host, threading.Lock())
        with lock:
            wait = self._last.get(host, 0.0) + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                yield
            finally:
                self._last[host] = time.monotonic()
