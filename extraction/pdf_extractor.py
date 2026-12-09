"""Optional extraction of publicly accessible PDF documents.

The parser is deliberately optional.  When ``pypdf`` is not installed the
application still records the document reference, its size and hash, and marks
the text as unavailable.  Every PDF is treated as untrusted input and is
bounded by the same access policy and resource limits as HTML retrieval.
"""
from __future__ import annotations

import hashlib
import io
import re
import urllib.parse
from dataclasses import dataclass

from .access_policy import AccessDenied, normalize_url
from .fetcher import PDF_LIMIT, ResponseTooLarge
from .models import ContentRecord, DocumentRecord, ExtractionOutcome, count_words, now

MAX_PDF_DOCUMENTS = 5
MAX_PDF_PAGES = 200
MAX_PDF_TEXT = 1_000_000
MIN_PDF_WORDS = 20
PDF_MIME = 'application/pdf'
TERMINAL_DOCUMENT_STATUSES = ('completed', 'restricted', 'unsupported')
PERMANENT_DOCUMENT_FAILURES = ('document_too_large',)


@dataclass(frozen=True)
class PdfExtraction:
    status: str = 'unsupported'
    text: str = ''
    page_count: int = 0
    title: str = ''
    reason: str = ''
    truncated: bool = False


def looks_like_pdf_url(url):
    """Return True when the URL unambiguously advertises a PDF document."""
    try:
        parts = urllib.parse.urlsplit(url)
    except (TypeError, ValueError):
        return False
    if parts.path.lower().endswith('.pdf'):
        return True
    query = urllib.parse.parse_qs(parts.query)
    return any(
        value.lower() in ('pdf', 'application/pdf')
        for values in query.values()
        for value in values
    )


def is_pdf(content_type, body):
    """Validate a response as PDF before handing it to the parser."""
    mime = (content_type or '').split(';', 1)[0].strip().lower()
    if mime == PDF_MIME:
        return True
    if mime and mime not in ('application/octet-stream', 'binary/octet-stream'):
        return False
    return body[:5] == b'%PDF-'


def _load_reader():
    try:
        from pypdf import PdfReader
    except Exception:
        return None
    return PdfReader


def _metadata_title(reader):
    try:
        metadata = reader.metadata
        title = getattr(metadata, 'title', '') if metadata is not None else ''
    except Exception:
        return ''
    return re.sub(r'\s+', ' ', str(title or '')).strip()[:500]


def _normalise_text(value):
    text = str(value or '').replace('\x00', '').replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def extract_pdf_bytes(body, reader_factory=None, max_pages=MAX_PDF_PAGES):
    """Parse PDF bytes with the optional reader and return bounded text."""
    factory = reader_factory if reader_factory is not None else _load_reader()
    if factory is None:
        return PdfExtraction('unsupported', reason='pdf_parser_unavailable')
    try:
        reader = factory(io.BytesIO(body))
    except Exception:
        return PdfExtraction('failed', reason='pdf_parse_error')
    try:
        encrypted = bool(getattr(reader, 'is_encrypted', False))
    except Exception:
        return PdfExtraction('failed', reason='pdf_parse_error')
    if encrypted:
        return PdfExtraction('restricted', reason='encrypted_pdf')
    try:
        pages = reader.pages
        total = len(pages)
    except Exception:
        return PdfExtraction('failed', reason='pdf_parse_error')

    parts = []
    for index in range(min(total, max_pages)):
        try:
            text = _normalise_text(str(pages[index].extract_text() or '')[:MAX_PDF_TEXT + 1])
        except Exception:
            text = ''
        if text:
            parts.append(f'[Page {index + 1}]\n{text}' if total > 1 else text)
    text = '\n\n'.join(parts).strip()
    truncated = total > max_pages
    if len(text) > MAX_PDF_TEXT:
        text = text[:MAX_PDF_TEXT]
        if '\n\n' in text:
            text = text.rsplit('\n\n', 1)[0]
        text = text.strip()
        truncated = True

    title = _metadata_title(reader)
    if count_words(text) < MIN_PDF_WORDS:
        return PdfExtraction('unsupported', page_count=total, title=title, reason='scanned_pdf_requires_ocr', truncated=truncated)
    return PdfExtraction('completed', text=text, page_count=total, title=title, reason='pdf_text_extracted', truncated=truncated)


def _title_from_url(url):
    name = urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit('/', 1)[-1])
    return name[:500] if name else 'PDF document'


def _document_status(result):
    if result.status == 'completed':
        return 'completed'
    return result.status


def document_url(url):
    """Validate a document URL before any storage attempt."""
    try:
        return normalize_url(url).geturl()
    except AccessDenied:
        return ''


def store_pdf_document(store, article_id, url, title, body, content_type='', reader_factory=None, retrieved_at=''):
    """Validate, hash, parse and persist one retrieved PDF."""
    outcome = extract_pdf_bytes(body, reader_factory=reader_factory)
    title = re.sub(r'\s+', ' ', str(title or '')).strip()[:500] or outcome.title or _title_from_url(url)
    record = DocumentRecord(
        url,
        title=title,
        mime_type=(content_type or '').split(';', 1)[0].strip().lower()[:200] or PDF_MIME,
        file_hash=hashlib.sha256(body).hexdigest(),
        file_size=len(body),
        page_count=outcome.page_count or None,
        extraction_status=_document_status(outcome),
        error_reason=outcome.reason,
        retrieved_at=retrieved_at,
    )
    store.add_document(article_id, record)
    if outcome.status == 'completed' and outcome.text:
        store.add_content(article_id, ContentRecord(
            'pdf', 'pdf', 'L2' if outcome.truncated else 'L3', outcome.text, url,
            status='completed',
            error_reason='',
            is_truncated=outcome.truncated,
            extractor_version='pdf-v1',
            retrieved_at=retrieved_at or now(),
        ))
    return outcome


def pdf_outcome(result):
    """Map a PDF extraction result to the job-item outcome vocabulary."""
    if result.status == 'completed':
        return ExtractionOutcome('completed', 'pdf_text_extracted')
    return ExtractionOutcome(result.status, result.reason or 'pdf_unsupported')


def process_pdf_links(store, article_id, links, fetcher, options, reader_factory=None, retrieved_at=''):
    """Retrieve and extract at most five PDFs explicitly linked by an article."""
    results = []
    for url, link_title in list(links)[:MAX_PDF_DOCUMENTS]:
        validated = document_url(url)
        if not validated:
            continue
        existing = store.document_for(article_id, validated)
        if existing is not None and not options.force_refresh and (
            existing['extraction_status'] in TERMINAL_DOCUMENT_STATUSES
            or existing['error_reason'] in PERMANENT_DOCUMENT_FAILURES
        ):
            results.append((validated, PdfExtraction(existing['extraction_status'], reason=existing['error_reason'] or 'cached_document')))
            continue
        try:
            response = fetcher.fetch(validated, max_bytes=PDF_LIMIT, accept='application/pdf,*/*;q=0.1')
        except AccessDenied as exc:
            store.add_document(article_id, DocumentRecord(validated, title=link_title or _title_from_url(validated), extraction_status='restricted', error_reason=exc.reason, retrieved_at=retrieved_at))
            results.append((validated, PdfExtraction('restricted', reason=exc.reason)))
            continue
        except ResponseTooLarge:
            store.add_document(article_id, DocumentRecord(validated, title=link_title or _title_from_url(validated), extraction_status='failed', error_reason='document_too_large', retrieved_at=retrieved_at))
            results.append((validated, PdfExtraction('failed', reason='document_too_large')))
            continue
        except Exception:
            store.add_document(article_id, DocumentRecord(validated, title=link_title or _title_from_url(validated), extraction_status='failed', error_reason='network_error', retrieved_at=retrieved_at))
            results.append((validated, PdfExtraction('failed', reason='network_error')))
            continue
        content_type = response.headers.get('content-type', '') if response.ok else ''
        if not response.ok:
            status = 'restricted' if response.restricted else 'failed'
            reason = response.reason or 'fetch_failed'
            store.add_document(article_id, DocumentRecord(validated, title=link_title or _title_from_url(validated), extraction_status=status, error_reason=reason, retrieved_at=retrieved_at))
            results.append((validated, PdfExtraction(status, reason=reason)))
            continue
        if not is_pdf(content_type, response.body):
            store.add_document(article_id, DocumentRecord(validated, title=link_title or _title_from_url(validated), mime_type=content_type.split(';', 1)[0].strip().lower()[:200], file_size=len(response.body), extraction_status='unsupported', error_reason='unsupported_content_type', retrieved_at=retrieved_at))
            results.append((validated, PdfExtraction('unsupported', reason='unsupported_content_type')))
            continue
        final_url = document_url(response.final_url or validated) or validated
        outcome = store_pdf_document(store, article_id, final_url, link_title, response.body, content_type, reader_factory=reader_factory, retrieved_at=retrieved_at)
        results.append((final_url, outcome))
    return results
