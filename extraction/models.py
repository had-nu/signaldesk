"""Content levels, extraction outcomes and publication content models.

Content levels are cumulative in meaning but stored as separate records: an
article may keep its feed snippet (L1), a publisher summary (L2) and public
full text (L3) at the same time.  The best available level is derived from the
records rather than overwriting lower-level evidence.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from dataclasses import dataclass

UTC = dt.timezone.utc
CONTENT_TYPES = ('snippet', 'summary', 'full_text', 'pdf')
CONTENT_FORMATS = ('feed', 'html', 'pdf', 'text')
CONTENT_LEVELS = ('L0', 'L1', 'L2', 'L3')
LEVEL_ORDER = {level: order for order, level in enumerate(CONTENT_LEVELS)}
EXTRACTION_STATUSES = ('pending', 'extracting', 'completed', 'restricted', 'failed', 'unsupported', 'cancelled')
TERMINAL_STATUSES = ('completed', 'restricted', 'failed', 'unsupported', 'cancelled')
JOB_STATES = ('pending', 'extracting', 'completed', 'cancelled', 'failed')
EXTRACTOR_VERSION = '0.2.0'
MAX_REASON = 500


def now():
    return dt.datetime.now(UTC).isoformat(timespec='seconds')


def text_hash(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def count_words(text):
    return len(re.findall(r'\S+', text))


def best_level(levels, default='L0'):
    return max((level for level in levels if level in LEVEL_ORDER), key=LEVEL_ORDER.get, default=default)


@dataclass(frozen=True)
class ContentRecord:
    """One stored representation of an article's content."""

    content_type: str
    content_format: str
    content_level: str
    text_content: str
    origin_url: str
    status: str = 'completed'
    error_reason: str = ''
    is_truncated: bool = False
    extractor_version: str = EXTRACTOR_VERSION
    retrieved_at: str = ''

    def __post_init__(self):
        if self.content_type not in CONTENT_TYPES:
            raise ValueError('Invalid content type')
        if self.content_format not in CONTENT_FORMATS:
            raise ValueError('Invalid content format')
        if self.content_level not in CONTENT_LEVELS:
            raise ValueError('Invalid content level')
        if self.status not in EXTRACTION_STATUSES:
            raise ValueError('Invalid extraction status')
        text = '' if self.text_content is None else str(self.text_content)
        object.__setattr__(self, 'text_content', text)
        if not isinstance(self.origin_url, str) or not self.origin_url.strip():
            raise ValueError('Content origin URL is required')
        object.__setattr__(self, 'origin_url', self.origin_url.strip()[:2048])
        object.__setattr__(self, 'error_reason', str(self.error_reason or '')[:MAX_REASON])
        object.__setattr__(self, 'extractor_version', str(self.extractor_version or EXTRACTOR_VERSION)[:100])
        object.__setattr__(self, 'is_truncated', bool(self.is_truncated))
        if not self.retrieved_at:
            object.__setattr__(self, 'retrieved_at', now())

    @property
    def content_hash(self):
        return text_hash(self.text_content) if self.text_content else None

    @property
    def word_count(self):
        return count_words(self.text_content)


@dataclass(frozen=True)
class DocumentRecord:
    """A PDF or other document associated with an article."""

    url: str
    title: str = ''
    mime_type: str = ''
    file_hash: str = ''
    file_size: int | None = None
    page_count: int | None = None
    extraction_status: str = 'pending'
    error_reason: str = ''
    local_path: str = ''
    retrieved_at: str = ''

    def __post_init__(self):
        if not isinstance(self.url, str) or not self.url.strip():
            raise ValueError('Document URL is required')
        object.__setattr__(self, 'url', self.url.strip()[:2048])
        object.__setattr__(self, 'title', str(self.title or '')[:500])
        object.__setattr__(self, 'mime_type', str(self.mime_type or '')[:200])
        file_hash = str(self.file_hash or '').lower()
        if file_hash and not re.fullmatch(r'[0-9a-f]{64}', file_hash):
            raise ValueError('Invalid SHA-256 document hash')
        object.__setattr__(self, 'file_hash', file_hash)
        if self.file_size is not None and int(self.file_size) < 0:
            raise ValueError('Invalid document size')
        if self.page_count is not None and int(self.page_count) < 0:
            raise ValueError('Invalid page count')
        if self.extraction_status not in EXTRACTION_STATUSES:
            raise ValueError('Invalid document extraction status')
        object.__setattr__(self, 'error_reason', str(self.error_reason or '')[:MAX_REASON])
        object.__setattr__(self, 'local_path', str(self.local_path or '')[:1024])
        if not self.retrieved_at:
            object.__setattr__(self, 'retrieved_at', now())


@dataclass(frozen=True)
class ExtractionOutcome:
    """Result returned by an extractor for one publication."""

    status: str = 'completed'
    reason: str = ''

    def __post_init__(self):
        if self.status not in TERMINAL_STATUSES:
            raise ValueError('Invalid extraction outcome status')
        object.__setattr__(self, 'reason', str(self.reason or '')[:MAX_REASON])
