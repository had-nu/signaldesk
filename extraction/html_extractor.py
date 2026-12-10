"""Progressive extraction of publicly accessible HTML publications.

The parser turns untrusted HTML into structured plain text without executing
scripts or loading embedded resources.  It distinguishes publisher-provided
summaries from derived excerpts, records access restrictions, and only assigns
L3 when the available evidence indicates a complete article.

Network access is delegated to :mod:`extraction.fetcher`, which pins validated
DNS answers, enforces the access policy and bounds every request.
"""
from __future__ import annotations

import datetime as dt
import html
import ipaddress
import json
import re
import threading
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlsplit

from .access_policy import (
    AccessDenied,
    DomainRateLimiter,
    RobotsPolicy,
    is_public_ip,
    normalize_url,
)
from .fetcher import PAGE_LIMIT, PDF_LIMIT, SafeFetcher
from .jobs import ExtractionOptions, preserve_feed_content
from .models import ContentRecord, ExtractionOutcome, count_words, now
from .pdf_extractor import (
    MAX_PDF_DOCUMENTS,
    is_pdf,
    looks_like_pdf_url,
    pdf_outcome,
    process_pdf_links,
    store_pdf_document,
)

CACHE_TTL = 7 * 24 * 60 * 60
ROBOTS_LIMIT = 512 * 1024
MAX_TEXT = 250_000
MAX_NODES = 120_000
MAX_DEPTH = 180
MAX_CANDIDATES = 50
MAX_SUMMARIES = 50

VOID_TAGS = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}
DROP_TAGS = {'script', 'style', 'noscript', 'template', 'svg', 'canvas', 'iframe', 'object', 'embed', 'form', 'nav', 'footer', 'header', 'button', 'select', 'option'}
HEADINGS = {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}
BLOCK_TAGS = HEADINGS | {'p', 'div', 'section', 'article', 'main', 'ul', 'ol', 'li', 'table', 'thead', 'tbody', 'tr', 'td', 'th', 'blockquote', 'pre', 'figure', 'figcaption', 'aside', 'dl', 'dt', 'dd'}
INLINE_STOP = BLOCK_TAGS

NOISE_CLASS = re.compile(
    r'(?:^|[-_\s])(ad|ads|advert|advertisement|banner|cookie|consent|gdpr|newsletter|subscribe|signup|promo|social|share|related|recommend|comments?|sidebar|menu|nav|navigation|breadcrumb|popup|modal|paywall|login|logout|signin|sign-in|log-in|account-menu|user-menu|footer|header|masthead|toolbar)(?:[-_\s]|$)',
    re.IGNORECASE,
)
RESTRICTION_CONTAINER = re.compile(
    r'(?:paywall|subscribe|subscription|login|log-in|signin|sign-in|captcha|register|registration|membership|access-gate|content-gate)',
    re.IGNORECASE,
)
ARTICLE_HINT = re.compile(
    r'(?:article|entry|post|story|content)[-_]?(?:body|content|text|main)|main[-_]?content|article[-_]?body',
    re.IGNORECASE,
)
SUMMARY_CLASS = re.compile(r'(?:executive[-_]?summary|article[-_]?summary|key[-_]?findings|takeaways?|abstract|tldr|tl;dr)', re.IGNORECASE)
SUMMARY_HEADING = re.compile(r'^(?:executive\s+summary|summary|abstract|key\s+findings|key\s+takeaways|at\s+a\s+glance|in\s+brief|tl;?dr)\s*:?\s*$', re.IGNORECASE)

RESTRICTION_MARKERS = (
    ('captcha', (
        'captcha', 'verify you are a human', 'verify you are human', 'are you a robot',
        'unusual traffic from your network',
    )),
    ('authentication_required', (
        'sign in to continue', 'log in to continue', 'sign in to read', 'log in to read',
        'create an account to continue', 'create a free account to continue',
        'please sign in', 'authentication required',
    )),
    ('payment_required', (
        'payment required', 'purchase this article', 'buy this article',
    )),
    ('subscription_paywall', (
        'subscribe to continue', 'subscribe to read', 'subscribe to keep reading',
        'to continue reading', 'already a subscriber', 'this article is for subscribers',
        'available to subscribers', 'subscriber-only', 'subscribers only',
        'membership required', 'become a member to read', 'register to continue',
        'this content is reserved for subscribers',
    )),
)


class _Node:
    __slots__ = ('tag', 'attrs', 'children', 'parent', 'data')

    def __init__(self, tag, attrs=None, parent=None, data=''):
        self.tag = tag
        self.attrs = attrs or {}
        self.children = []
        self.parent = parent
        self.data = data


def _is_hidden(attrs):
    if 'hidden' in attrs:
        return True
    if str(attrs.get('aria-hidden', '')).lower() == 'true':
        return True
    style = str(attrs.get('style', '')).lower().replace(' ', '')
    return 'display:none' in style or 'visibility:hidden' in style


def _is_noise(attrs):
    identity = f"{attrs.get('class', '')} {attrs.get('id', '')}".strip()
    return bool(identity and NOISE_CLASS.search(identity))


class _DocumentParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node('#document')
        self.stack = [self.root]
        self.meta = {}
        self.base = ''
        self.pdf_meta = []
        self.jsonld = []
        self.restriction_text = []
        self._skip = []
        self._jsonld_buffer = None
        self._restriction_capture = None
        self._nodes = 0

    def handle_starttag(self, tag, attrs):
        attrs = {key.lower(): value for key, value in attrs}
        if tag == 'meta':
            name = (attrs.get('name') or attrs.get('property') or '').lower()
            content = (attrs.get('content') or '').strip()
            if name in ('description', 'og:description', 'twitter:description') and content:
                self.meta.setdefault(name, content)
            if attrs.get('charset'):
                self.meta['charset'] = attrs['charset']
            return
        if tag == 'base' and attrs.get('href'):
            self.base = attrs['href']
            return
        if tag == 'link':
            rel = (attrs.get('rel') or '').lower().split()
            if 'alternate' in rel and 'application/pdf' in (attrs.get('type') or '').lower() and attrs.get('href'):
                self.pdf_meta.append(attrs['href'])
            return
        if self._skip:
            if tag not in VOID_TAGS:
                self._skip.append(tag)
            return
        if tag == 'script' and 'ld+json' in (attrs.get('type') or '').lower():
            self._jsonld_buffer = []
            return
        hidden = _is_hidden(attrs)
        noise = tag not in ('article', 'main', 'body', 'html') and _is_noise(attrs)
        if tag in DROP_TAGS or hidden or noise:
            if tag not in VOID_TAGS:
                self._skip.append(tag)
                identity = f"{attrs.get('class', '')} {attrs.get('id', '')}".strip()
                if noise and not hidden and self._restriction_capture is None and RESTRICTION_CONTAINER.search(identity):
                    self._restriction_capture = []
            return
        if self._nodes >= MAX_NODES:
            return
        parent = self.stack[-1]
        node = _Node(tag, attrs, parent)
        parent.children.append(node)
        self._nodes += 1
        if tag not in VOID_TAGS and len(self.stack) < MAX_DEPTH:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self._jsonld_buffer is not None and tag == 'script':
            self.jsonld.append(''.join(self._jsonld_buffer))
            self._jsonld_buffer = None
            return
        if self._skip:
            if tag in self._skip:
                while self._skip:
                    if self._skip.pop() == tag:
                        break
            if not self._skip and self._restriction_capture is not None:
                self.restriction_text.append(' '.join(self._restriction_capture))
                self._restriction_capture = None
            return
        if tag in VOID_TAGS:
            return
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        if self._jsonld_buffer is not None:
            self._jsonld_buffer.append(data)
            return
        if self._skip:
            if self._restriction_capture is not None and data.strip():
                self._restriction_capture.append(data.strip())
            return
        if not data or self._nodes >= MAX_NODES:
            return
        parent = self.stack[-1]
        node = _Node('#text', parent=parent, data=data)
        parent.children.append(node)
        self._nodes += 1


def _walk(node):
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.children))


def _find(node, tag):
    for current in _walk(node):
        if current.tag == tag:
            return current
    return None


def _normalise_text(value):
    return re.sub(r'\s+', ' ', value or '').strip()


def _text(node):
    parts = []
    for current in _walk(node):
        if current.tag == '#text':
            parts.append(current.data)
        elif current.tag == 'br':
            parts.append(' ')
        elif current.tag in BLOCK_TAGS:
            parts.append(' ')
    return _normalise_text(''.join(parts))


def _inline_text(node):
    parts = []
    stack = list(reversed(node.children))
    while stack:
        current = stack.pop()
        if current.tag == '#text':
            parts.append(current.data)
        elif current.tag == 'br':
            parts.append(' ')
        elif current.tag in INLINE_STOP:
            continue
        else:
            stack.extend(reversed(current.children))
    return _normalise_text(''.join(parts))


def _table_rows(node):
    rows = []
    for current in _walk(node):
        if current.tag != 'tr':
            continue
        cells = [_text(cell) for cell in current.children if cell.tag in ('td', 'th')]
        line = ' | '.join(cell for cell in cells if cell)
        if line:
            rows.append(line)
    return rows


def _blocks(node):
    blocks = []
    stack = [node]
    while stack:
        current = stack.pop()
        if current.tag == '#text':
            continue
        if current.tag in HEADINGS:
            text = _inline_text(current)
            if text:
                blocks.append('#' * int(current.tag[1]) + ' ' + text)
            continue
        if current.tag == 'p':
            text = _inline_text(current)
            if text:
                blocks.append(text)
            continue
        if current.tag == 'li':
            text = _inline_text(current)
            if text:
                blocks.append('- ' + text)
            stack.extend(reversed([child for child in current.children if child.tag in ('ul', 'ol')]))
            continue
        if current.tag == 'blockquote':
            text = _text(current)
            if text:
                blocks.append('> ' + text)
            continue
        if current.tag == 'pre':
            raw = ''.join(child.data if child.tag == '#text' else '' for child in _walk(current))
            if raw.strip():
                blocks.append(raw.strip())
            continue
        if current.tag == 'table':
            blocks.extend(_table_rows(current))
            continue
        if current.tag in ('div', 'section') and not any(child.tag in BLOCK_TAGS for child in current.children):
            text = _inline_text(current)
            if len(text) >= 40:
                blocks.append(text)
                continue
        stack.extend(reversed(current.children))
    return _clean_blocks(blocks)


def _clean_blocks(blocks):
    cleaned = []
    for block in blocks:
        block = block.strip()
        if not block or len(block) < 2:
            continue
        if cleaned and cleaned[-1] == block:
            continue
        cleaned.append(block)
    return cleaned


def _json_nodes(data):
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, dict):
            yield item
            graph = item.get('@graph')
            if graph:
                stack.extend(graph if isinstance(graph, list) else [graph])


def _json_article(blobs):
    best = {}
    for blob in blobs:
        try:
            data = json.loads(blob)
        except (TypeError, ValueError):
            continue
        for item in _json_nodes(data):
            body = item.get('articleBody')
            if isinstance(body, str) and body.strip() and len(body) > len(best.get('articleBody', '')):
                best = item
    return best


def _json_body(value):
    if not isinstance(value, str):
        return ''
    if re.search(r'</?(?:p|br|div|li|h[1-6]|table|section)\b', value, re.IGNORECASE):
        value = re.sub(r'<\s*/?\s*(?:p|div|li|h[1-6]|table|section)\b[^>]*>', '\n\n', value, flags=re.IGNORECASE)
        value = re.sub(r'<\s*br\b[^>]*>', '\n', value, flags=re.IGNORECASE)
        value = html.unescape(re.sub(r'<[^>]+>', ' ', value))
    paragraphs = re.split(r'\n\s*\n', value.replace('\r\n', '\n').replace('\r', '\n'))
    return '\n\n'.join(text for text in (_normalise_text(part) for part in paragraphs) if text)


def _identity(node):
    return f"{node.attrs.get('class', '')} {node.attrs.get('id', '')}".strip()


def _main_candidate(body):
    best = None
    best_score = float('-inf')
    best_kind = 'body'
    seen = 0
    for node in _walk(body):
        kind = ''
        if node.tag == 'article':
            kind = 'article'
        elif node.tag == 'main':
            kind = 'main'
        elif node.tag in ('div', 'section') and ARTICLE_HINT.search(_identity(node)):
            kind = 'article-body'
        if not kind:
            continue
        seen += 1
        if seen > MAX_CANDIDATES:
            break
        words = count_words(_text(node))
        if words < 25:
            continue
        link_words = sum(count_words(_text(link)) for link in _walk(node) if link.tag == 'a')
        paragraphs = sum(1 for child in _walk(node) if child.tag == 'p')
        bonus = {'article': 40, 'article-body': 25, 'main': 0}[kind]
        score = words - 2 * link_words + 8 * paragraphs + bonus
        if score > best_score:
            best, best_score, best_kind = node, score, kind
    return (best, best_kind) if best is not None else (body, 'body')


def _summary_from_heading(node):
    if node.parent is None:
        return ''
    siblings = node.parent.children
    try:
        index = siblings.index(node)
    except ValueError:
        return ''
    level = int(node.tag[1])
    parts = []
    for sibling in siblings[index + 1:]:
        if sibling.tag in HEADINGS and int(sibling.tag[1]) <= level:
            break
        if sibling.tag in ('p', 'ul', 'ol', 'blockquote', 'div', 'section'):
            text = _text(sibling)
            if text:
                parts.append(text)
        if count_words(' '.join(parts)) >= 300:
            break
    return _normalise_text(' '.join(parts))


def _summary_text(body):
    checked = 0
    for node in _walk(body):
        if node.tag in ('div', 'section', 'aside') and SUMMARY_CLASS.search(_identity(node)):
            checked += 1
            if checked > MAX_SUMMARIES:
                break
            text = _normalise_text(_text(node))
            words = count_words(text)
            if 15 <= words <= 600 and len(text) >= 60:
                return text[:4000]
    checked = 0
    for node in _walk(body):
        if node.tag in HEADINGS and SUMMARY_HEADING.fullmatch(_text(node)):
            checked += 1
            if checked > MAX_SUMMARIES:
                break
            text = _summary_from_heading(node)
            if len(text) >= 60:
                return text[:4000]
    return ''


def _markers(text):
    lower = text.lower()
    for reason, markers in RESTRICTION_MARKERS:
        for marker in markers:
            if marker in lower:
                return reason, marker
    return '', ''


def _gate_text(text, max_words=80, max_position=80):
    """Return a restriction only when the text looks like an access gate.

    Threat reports often quote phishing lures such as "sign in to continue".
    A marker inside arbitrary prose is therefore not enough: the gate must be
    short and the marker must appear near the start of the block.
    """
    if count_words(text) > max_words:
        return '', ''
    lower = text.lower()
    for reason, markers in RESTRICTION_MARKERS:
        for marker in markers:
            position = lower.find(marker)
            if 0 <= position <= max_position:
                return reason, marker
    return '', ''


def _detect_restriction(parser, body):
    """Detect an access gate without mistaking quoted article text for one."""
    for text in parser.restriction_text:
        reason, marker = _gate_text(text)
        if reason:
            return reason, marker

    blocks = [block for block in _blocks(body) if block and not block.startswith(('#', '> '))]
    total = count_words(' '.join(blocks))
    if not total:
        return '', ''
    window = blocks[-6:] if total > 250 else blocks
    for block in reversed(window):
        reason, marker = _gate_text(block, max_words=45, max_position=20)
        if reason in ('authentication_required', 'captcha') and total > 150:
            continue
        if reason in ('subscription_paywall', 'payment_required') and total > 600:
            continue
        if reason:
            return reason, marker
    if total <= 180:
        visible = ' '.join(blocks)
        reason, marker = _markers(visible)
        if reason and count_words(marker) / total >= 0.15:
            return reason, marker
    return '', ''


def _cut_at_marker(blocks, marker):
    for index in range(len(blocks) - 1, -1, -1):
        block = blocks[index]
        position = block.lower().find(marker)
        if position < 0:
            continue
        prefix = block[:position].strip(' \t\n.-–—:;,')
        kept = blocks[:index]
        if count_words(prefix) >= 8:
            kept.append(prefix)
        return kept, True
    return blocks, False


def _meta_snippet(meta):
    for key in ('og:description', 'description', 'twitter:description'):
        value = _normalise_text(meta.get(key, ''))
        if len(value) >= 20:
            return value[:400]
    return ''


def _web_url(value):
    """Return True for syntactically valid HTTP(S) URLs."""
    try:
        return urlsplit(value).scheme.lower() in ('http', 'https')
    except ValueError:
        return False


def _pdf_links(node, base, parser, page_url=''):
    links = []
    seen = set()
    for current in _walk(node):
        if current.tag != 'a':
            continue
        href = str(current.attrs.get('href') or '').strip()
        if not href:
            continue
        try:
            resolved = urldefrag(urljoin(base, href))[0]
        except ValueError:
            continue
        if resolved == page_url or len(resolved) > 2048:
            continue
        if not _web_url(resolved):
            continue
        if not looks_like_pdf_url(resolved) and 'application/pdf' not in str(current.attrs.get('type') or '').lower():
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        links.append((resolved, _normalise_text(_text(current))[:500]))
        if len(links) >= MAX_PDF_DOCUMENTS:
            return tuple(links)
    for href in parser.pdf_meta:
        try:
            resolved = urldefrag(urljoin(base, str(href).strip()))[0]
        except ValueError:
            continue
        if resolved == page_url or len(resolved) > 2048:
            continue
        if not _web_url(resolved) or resolved in seen:
            continue
        seen.add(resolved)
        links.append((resolved, ''))
        if len(links) >= MAX_PDF_DOCUMENTS:
            break
    return tuple(links)


def _derived_snippet(blocks):
    candidates = [block for block in blocks if not block.startswith(('#', '- ', '> '))]
    if not candidates:
        candidates = [block for block in blocks if block.strip()]
    text = _normalise_text(' '.join(candidates[:2]))
    if len(text) > 400:
        text = text[:400].rsplit(' ', 1)[0].rstrip('.,;:')
    return text if len(text) >= 20 else ''


def _complete_evidence(article, kind, text, paragraphs):
    words = count_words(text)
    if article.get('articleBody') and words >= 80:
        return True
    if kind == 'article' and words >= 150 and paragraphs >= 3:
        return True
    if kind == 'article-body' and words >= 180 and paragraphs >= 3:
        return True
    if kind == 'main' and words >= 250 and paragraphs >= 4:
        return True
    return False


@dataclass(frozen=True)
class HtmlContent:
    url: str
    title: str = ''
    text: str = ''
    summary: str = ''
    snippet: str = ''
    level: str = 'L0'
    complete: bool = False
    restricted_reason: str = ''
    truncated: bool = False
    word_count: int = 0
    pdf_links: tuple = ()


def parse_html(markup, url):
    """Parse untrusted HTML into cumulative content representations."""
    parser = _DocumentParser()
    parser.feed(markup)
    parser.close()
    body = _find(parser.root, 'body') or parser.root
    article = _json_article(parser.jsonld)
    restricted_reason, marker = _detect_restriction(parser, body)
    summary = '' if restricted_reason in ('authentication_required', 'captcha') else _summary_text(body)
    candidate, kind = _main_candidate(body)
    blocks = _blocks(candidate)
    text = '\n\n'.join(blocks).strip()
    truncated = False

    if restricted_reason in ('authentication_required', 'captcha'):
        text = ''
    elif restricted_reason:
        blocks, cut = _cut_at_marker(blocks, marker)
        text = '\n\n'.join(blocks).strip()
        truncated = cut

    # A detected access restriction takes precedence over JSON-LD metadata.
    # Some publishers embed the subscriber-only body in articleBody even though
    # the visible page is gated; using it would bypass the paywall.
    json_body = '' if restricted_reason else _json_body(article.get('articleBody', ''))
    if json_body and count_words(json_body) >= max(80, int(count_words(text) * 0.6)):
        text = json_body
        truncated = False

    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT]
        if '\n\n' in text:
            text = text.rsplit('\n\n', 1)[0]
        text = text.strip()
        truncated = True

    if restricted_reason in ('authentication_required', 'captcha'):
        text = ''

    snippet = _meta_snippet(parser.meta)
    if not snippet and restricted_reason not in ('authentication_required', 'captcha'):
        snippet = _derived_snippet(blocks)
    paragraphs = sum(1 for block in text.split('\n\n') if block and not block.startswith(('#', '- ', '> ')))
    complete = not restricted_reason and not truncated and _complete_evidence(article, kind, text, paragraphs)

    if restricted_reason in ('authentication_required', 'captcha'):
        level = 'L2' if summary else ('L1' if snippet else 'L0')
    elif text:
        level = 'L3' if complete else 'L2'
    elif summary:
        level = 'L2'
    elif snippet:
        level = 'L1'
    else:
        level = 'L0'

    title = _normalise_text(article.get('headline', '')) or _normalise_text(_text(_find(parser.root, 'title') or _Node('#empty')))
    try:
        base = urljoin(url, parser.base) if parser.base else url
    except ValueError:
        base = url
    return HtmlContent(
        url=url,
        title=title[:500],
        text=text,
        summary=summary,
        snippet=snippet,
        level=level,
        complete=complete,
        restricted_reason=restricted_reason,
        truncated=truncated,
        word_count=count_words(text),
        pdf_links=_pdf_links(body, base, parser, url),
    )


_DEFAULT_LOCK = threading.Lock()
_DEFAULT_FETCHER = None


def default_fetcher():
    """Return the process-wide bounded fetcher with robots.txt enforcement."""
    global _DEFAULT_FETCHER
    with _DEFAULT_LOCK:
        if _DEFAULT_FETCHER is None:
            limiter = DomainRateLimiter(2.0)
            fetcher = SafeFetcher(timeout=15, max_redirects=5, retries=2, limiter=limiter)
            robots = RobotsPolicy(lambda url: fetcher.fetch(url, max_bytes=ROBOTS_LIMIT, accept='text/plain,*/*;q=0.1', check_robots=False))
            fetcher.robots = robots
            _DEFAULT_FETCHER = fetcher
    return _DEFAULT_FETCHER


def _timestamp(value):
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _decode(body, content_type):
    match = re.search(r'charset=["\']?([\w.-]+)', content_type or '', re.IGNORECASE)
    if not match:
        match = re.search(br'<meta[^>]+charset=["\']?([\w.-]+)', body[:4096], re.IGNORECASE)
        charset = match.group(1).decode('ascii', 'ignore') if match else 'utf-8'
    else:
        charset = match.group(1)
    try:
        return body.decode(charset, 'replace')
    except LookupError:
        return body.decode('utf-8', 'replace')


def _is_html(content_type, body):
    mime = (content_type or '').split(';', 1)[0].strip().lower()
    if mime in ('text/html', 'application/xhtml+xml'):
        return True
    if not mime:
        head = body[:512].lstrip().lower()
        return head.startswith(b'<!doctype html') or b'<html' in head
    return False


def _store_document(store, article_id, document, stamp):
    contents = store.contents(article_id)
    feed_snippet = any(
        record['content_type'] == 'snippet'
        and record['content_format'] == 'feed'
        and (record['text_content'] or '').strip()
        for record in contents
    )
    if document.summary:
        store.add_content(article_id, ContentRecord('summary', 'html', 'L2', document.summary, document.url, extractor_version='html-summary-v1', retrieved_at=stamp))
    if document.text:
        status = 'restricted' if document.restricted_reason else 'completed'
        store.add_content(article_id, ContentRecord('full_text', 'html', document.level, document.text, document.url, status=status, error_reason=document.restricted_reason, is_truncated=document.truncated, extractor_version='html-v2', retrieved_at=stamp))
    if not feed_snippet and document.snippet:
        store.add_content(article_id, ContentRecord('snippet', 'html', 'L1', document.snippet, document.url, extractor_version='html-excerpt-v1', retrieved_at=stamp))


def _preserve_feed_full_text(store, article_id, article, stamp):
    contents = store.contents(article_id)
    legacy = any(
        record['content_type'] == 'snippet' and record['extractor_version'] == 'legacy-feed-v0'
        for record in contents
    )
    explicit_full = any(
        record['content_type'] == 'snippet'
        and record['content_format'] == 'feed'
        and record['extractor_version'] == 'feed-full-v1'
        for record in contents
    )
    body = (article['body'] or '').strip()
    if explicit_full and not legacy and body:
        store.add_content(article_id, ContentRecord('full_text', 'feed', 'L3', body, article['url'], extractor_version='feed-fulltext-v2', retrieved_at=article['collected'] or stamp))


def _outcome(document):
    if document.restricted_reason:
        return ExtractionOutcome('restricted', document.restricted_reason)
    if document.level == 'L3':
        return ExtractionOutcome('completed', 'html_full_text')
    if document.text:
        return ExtractionOutcome('completed', 'html_partial_text')
    if document.summary:
        return ExtractionOutcome('completed', 'html_summary')
    if document.snippet:
        return ExtractionOutcome('completed', 'html_excerpt_preserved')
    return ExtractionOutcome('completed', 'metadata_only')


def enrich_publication(store, article_id, options=None, fetcher=None, clock=now, reader_factory=None):
    """Preserve available feed content, then retrieve and extract public HTML and PDFs."""
    options = options or ExtractionOptions()
    rows = store.rows('SELECT id,title,url,body,collected FROM articles WHERE id=?', (article_id,))
    if not rows:
        raise ValueError('Article not found')
    article = rows[0]
    try:
        url = normalize_url(article['url']).geturl()
    except AccessDenied as exc:
        return ExtractionOutcome('restricted', exc.reason)

    host = urlsplit(url).hostname or ''
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not is_public_ip(host):
            return ExtractionOutcome('restricted', 'private_address')

    preserve_feed_content(store, article_id, options)
    stamp = clock()
    _preserve_feed_full_text(store, article_id, article, stamp)
    reference = _timestamp(stamp)
    cache = store.fetch_cache(article_id, url)
    if cache is not None:
        fetched = _timestamp(cache['fetched_at'])
        if cache['status'] == 'restricted' and cache['reason'] == 'rate_limited' and fetched is not None:
            retry_at = fetched + dt.timedelta(seconds=float(cache['retry_after'] or 0))
            if reference is not None and reference < retry_at:
                return ExtractionOutcome('restricted', 'rate_limited')
        documents_checked = bool(cache.get('documents_checked'))
        cache_complete = not options.include_pdf or documents_checked
        if cache_complete and cache['status'] == 'completed' and fetched is not None and not options.force_refresh:
            if reference is not None and (reference - fetched).total_seconds() < CACHE_TTL:
                return ExtractionOutcome('completed', 'cached')

    conditional = None
    if cache is not None and cache['status'] == 'completed' and (not options.include_pdf or bool(cache.get('documents_checked'))):
        conditional = {'etag': cache['etag'], 'modified': cache['last_modified']}

    client = fetcher or default_fetcher()
    limit = PDF_LIMIT if looks_like_pdf_url(url) else PAGE_LIMIT
    try:
        result = client.fetch(url, max_bytes=limit, conditional=conditional)
    except Exception as exc:
        store.record_fetch(article_id, url, 'failed', str(exc)[:500])
        return ExtractionOutcome('failed', 'network_error')

    if result.not_modified:
        if cache is not None and cache['status'] == 'completed':
            store.record_fetch(article_id, url, 'completed', 'cached_revalidated', etag=result.headers.get('etag', cache['etag']), last_modified=result.headers.get('last-modified', cache['last_modified']), content_type=cache.get('content_type', ''), documents_checked=bool(cache.get('documents_checked')))
            return ExtractionOutcome('completed', 'cached_revalidated')
        store.record_fetch(article_id, url, 'failed', 'not_modified_without_cache')
        return ExtractionOutcome('failed', 'not_modified_without_cache')

    if not result.ok:
        status = 'restricted' if result.restricted else 'failed'
        reason = result.reason or 'fetch_failed'
        store.record_fetch(article_id, url, status, reason, retry_after=result.retry_after or 0, content_type=result.headers.get('content-type', ''))
        return ExtractionOutcome(status, reason)

    content_type = result.headers.get('content-type', '')
    pdf_response = is_pdf(content_type, result.body)
    if not pdf_response and len(result.body) > PAGE_LIMIT:
        store.record_fetch(article_id, url, 'failed', 'too_large', etag=result.headers.get('etag', ''), last_modified=result.headers.get('last-modified', ''), content_type=content_type)
        return ExtractionOutcome('failed', 'too_large')
    if pdf_response and not options.include_pdf:
        store.record_fetch(article_id, url, 'unsupported', 'pdf_disabled', etag=result.headers.get('etag', ''), last_modified=result.headers.get('last-modified', ''), content_type=content_type)
        return ExtractionOutcome('unsupported', 'pdf_disabled')
    if pdf_response:
        try:
            pdf = store_pdf_document(
                store,
                article_id,
                result.final_url or url,
                article['title'] or '',
                result.body,
                content_type,
                reader_factory=reader_factory,
                retrieved_at=stamp,
            )
        except Exception:
            store.record_fetch(article_id, url, 'failed', 'pdf_parse_error', content_type=content_type)
            return ExtractionOutcome('failed', 'pdf_parse_error')
        cache_status = pdf.status if pdf.status in ('completed', 'restricted', 'unsupported') else 'failed'
        store.record_fetch(
            article_id,
            url,
            cache_status,
            pdf.reason or pdf.status,
            etag=result.headers.get('etag', ''),
            last_modified=result.headers.get('last-modified', ''),
            content_type=content_type,
            documents_checked=True,
        )
        return pdf_outcome(pdf)

    if not _is_html(content_type, result.body):
        store.record_fetch(article_id, url, 'unsupported', 'unsupported_content_type', etag=result.headers.get('etag', ''), last_modified=result.headers.get('last-modified', ''), content_type=content_type)
        return ExtractionOutcome('unsupported', 'unsupported_content_type')

    try:
        document = parse_html(_decode(result.body, content_type), result.final_url or url)
    except Exception:
        store.record_fetch(article_id, url, 'failed', 'parse_error', etag=result.headers.get('etag', ''), last_modified=result.headers.get('last-modified', ''), content_type=content_type)
        return ExtractionOutcome('failed', 'parse_error')

    _store_document(store, article_id, document, stamp)
    pdf_results = ()
    documents_checked = bool(options.include_pdf and not document.pdf_links)
    if options.include_pdf and document.pdf_links:
        try:
            pdf_results = process_pdf_links(
                store,
                article_id,
                document.pdf_links,
                client,
                options,
                reader_factory=reader_factory,
                retrieved_at=stamp,
            )
            documents_checked = True
        except Exception:
            pdf_results = ()

    outcome = _outcome(document)
    if document.level != 'L3' and any(pdf.status == 'completed' for _, pdf in pdf_results):
        outcome = ExtractionOutcome('completed', 'pdf_text_extracted')
    cache_status = 'restricted' if document.restricted_reason else 'completed'
    store.record_fetch(article_id, url, cache_status, document.restricted_reason or outcome.reason, etag=result.headers.get('etag', ''), last_modified=result.headers.get('last-modified', ''), content_type=content_type, documents_checked=documents_checked)
    return outcome
