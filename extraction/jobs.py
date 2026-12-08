"""Extraction job execution and the foundation content-preservation step."""
from __future__ import annotations

import re
import threading

from .models import ContentRecord, ExtractionOutcome, now

_JOB_ID = re.compile(r'^(?:JOB-)?(\d+)$', re.IGNORECASE)


def parse_job_id(value):
    match = _JOB_ID.fullmatch(str(value).strip())
    if not match:
        raise ValueError('Invalid extraction job identifier')
    return int(match.group(1))


def preserve_feed_content(store, article_id):
    """Foundation extractor: retain the feed-provided snippet without network access.

    Public HTML and PDF retrieval are introduced in the next specification
    phases.  This step makes the job pipeline usable and keeps L0/L1 evidence
    available for the search and export phases.
    """
    rows = store.rows('SELECT id,url,body,collected FROM articles WHERE id=?', (article_id,))
    if not rows:
        raise ValueError('Article not found')
    article = rows[0]
    text = (article['body'] or '').strip()
    if text:
        record = ContentRecord('snippet', 'feed', 'L1', text, article['url'], extractor_version='feed-v1', retrieved_at=article['collected'] or now())
        store.add_content(article_id, record)
        return ExtractionOutcome('completed', 'feed_snippet_preserved')
    record = ContentRecord('snippet', 'feed', 'L0', '', article['url'], status='completed', error_reason='no_feed_content', extractor_version='feed-v1', retrieved_at=article['collected'] or now())
    store.add_content(article_id, record)
    return ExtractionOutcome('completed', 'metadata_only')


class ExtractionRunner:
    """Runs extraction jobs in a daemon thread, one publication at a time.

    Sequential execution keeps SQLite writes predictable in the foundation
    phase.  The access-policy and fetcher modules already expose the bounded
    domain limiter needed by the later HTML/PDF workers.
    """

    def __init__(self, store, extractor=None):
        self.store = store
        self.extractor = extractor or preserve_feed_content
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
            for item in self.store.pending_items(job_id):
                if self.store.job_state(job_id) == 'cancelled':
                    break
                article_id = item['article_id']
                if not self.store.job_item_started(job_id, article_id):
                    continue
                try:
                    outcome = self.extractor(self.store, article_id)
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
