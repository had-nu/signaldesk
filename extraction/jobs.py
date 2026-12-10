"""Extraction job execution and the progressive extraction entry point."""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass

from .models import ContentRecord, ExtractionOutcome, now

_JOB_ID = re.compile(r'^(?:JOB-)?(\d+)$', re.IGNORECASE)


@dataclass(frozen=True)
class ExtractionOptions:
    """Per-job options passed to an extractor."""

    force_refresh: bool = False
    include_pdf: bool = True


def parse_job_id(value):
    match = _JOB_ID.fullmatch(str(value).strip())
    if not match:
        raise ValueError('Invalid extraction job identifier')
    return int(match.group(1))


def preserve_feed_content(store, article_id, options=None):
    """Retain the feed-provided content without network access.

    This step always runs before public retrieval.  It keeps the L0/L1 evidence
    available when a later extraction is restricted or fails.
    """
    rows = store.rows('SELECT id,url,body,collected FROM articles WHERE id=?', (article_id,))
    if not rows:
        raise ValueError('Article not found')
    article = rows[0]
    existing = [
        record for record in store.contents(article_id)
        if record['content_type'] == 'snippet'
        and record['content_format'] == 'feed'
        and (record['text_content'] or '').strip()
    ]
    if existing:
        return ExtractionOutcome('completed', 'feed_snippet_preserved')
    text = (article['body'] or '').strip()
    if text:
        record = ContentRecord('snippet', 'feed', 'L1', text, article['url'], extractor_version='feed-v1', retrieved_at=article['collected'] or now())
        store.add_content(article_id, record)
        return ExtractionOutcome('completed', 'feed_snippet_preserved')
    record = ContentRecord('snippet', 'feed', 'L0', '', article['url'], status='completed', error_reason='no_feed_content', extractor_version='feed-v1', retrieved_at=article['collected'] or now())
    store.add_content(article_id, record)
    return ExtractionOutcome('completed', 'metadata_only')


def default_extractor(store, article_id, options=None):
    """Load the progressive extractor lazily to avoid an import cycle."""
    from .html_extractor import enrich_publication

    return enrich_publication(store, article_id, options)


class ExtractionRunner:
    """Runs extraction jobs in a daemon thread, one publication at a time.

    Sequential execution keeps SQLite writes predictable and guarantees a
    single request per domain.  The fetcher and domain limiter enforce the
    public-access policy for every retrieved resource.
    """

    def __init__(self, store, extractor=None):
        self.store = store
        self.extractor = extractor or default_extractor
        self._active = set()
        self._lock = threading.Lock()

    def start(self, job_id):
        with self._lock:
            if job_id in self._active:
                return False
            self._active.add(job_id)
        threading.Thread(target=self._run, args=(job_id,), daemon=True).start()
        return True

    def run(self, job_id):
        """Run a job synchronously; used by tests and command-line tooling."""
        self._run(job_id)

    def _run(self, job_id):
        try:
            if not self.store.start_job(job_id):
                return
            settings = self.store.job_options(job_id)
            options = ExtractionOptions(force_refresh=settings['force_refresh'], include_pdf=settings['include_pdf'])
            for item in self.store.pending_items(job_id):
                if self.store.job_state(job_id) == 'cancelled':
                    break
                article_id = item['article_id']
                if not self.store.job_item_started(job_id, article_id):
                    continue
                try:
                    outcome = self.extractor(self.store, article_id, options)
                    if not isinstance(outcome, ExtractionOutcome):
                        raise TypeError('Extractor returned an invalid outcome')
                except Exception as exc:
                    self.store.job_item_finished(job_id, article_id, 'failed', str(exc)[:500])
                else:
                    self.store.job_item_finished(job_id, article_id, outcome.status, outcome.reason)
            self.store.finish_job(job_id)
        except Exception as exc:
            try:
                self.store.fail_job(job_id, str(exc)[:500])
            except Exception:
                pass
        finally:
            with self._lock:
                self._active.discard(job_id)
