import tempfile
import threading
import unittest
from pathlib import Path

from unittest.mock import patch

from core import Store
from extraction.jobs import ExtractionRunner, default_extractor, parse_job_id, preserve_feed_content
from extraction.models import ExtractionOutcome


class TestExtractionJobs(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'jobs.db'
        self.store = Store(self.path)
        self.store.demo()
        self.stories = self.store.stories()
        self.article_ids = [article['id'] for story in self.stories for article in self.store.detail(story['id'])['articles']]

    def tearDown(self):
        self.temp.cleanup()

    def test_job_preserves_feed_content_and_is_idempotent(self):
        job = self.store.create_extraction_job(story_ids=[story['id'] for story in self.stories])
        self.assertEqual(job['state'], 'pending')
        self.assertEqual(job['progress']['total'], 4)
        self.assertEqual(job['job_id'], f'JOB-{job["id"]:06d}')
        ExtractionRunner(self.store, extractor=preserve_feed_content).run(job['id'])
        finished = self.store.extraction_job(job['id'])
        self.assertEqual(finished['state'], 'completed')
        self.assertEqual(finished['progress']['completed'], 4)
        self.assertEqual(finished['progress']['pending'], 0)
        for article_id in self.article_ids:
            content = self.store.article_content(article_id)
            self.assertEqual(content['content_level'], 'L1')
            self.assertTrue(content['contents'][0]['text_content'])

        second = self.store.create_extraction_job(article_ids=self.article_ids)
        ExtractionRunner(self.store, extractor=preserve_feed_content).run(second['id'])
        with self.store.db() as connection:
            self.assertEqual(connection.execute('SELECT count(*) FROM publication_content').fetchone()[0], 4)
        self.assertEqual(self.store.extraction_job(second['id'])['state'], 'completed')

    def test_partial_failure_retains_successful_items(self):
        def extractor(store, article_id, options=None):
            if article_id % 2:
                raise RuntimeError('fixture failure')
            return ExtractionOutcome('completed', 'fixture success')

        job = self.store.create_extraction_job(article_ids=self.article_ids)
        ExtractionRunner(self.store, extractor=extractor).run(job['id'])
        finished = self.store.extraction_job(job['id'])
        self.assertEqual(finished['state'], 'completed')
        self.assertEqual(finished['progress']['completed'] + finished['progress']['failed'], 4)
        self.assertGreaterEqual(finished['progress']['failed'], 1)
        self.assertTrue(any(item['reason'] == 'fixture failure' for item in finished['items']))

    def test_default_extractor_uses_the_progressive_pipeline(self):
        with patch('extraction.html_extractor.enrich_publication', return_value=ExtractionOutcome('completed', 'stub')) as mocked:
            outcome = default_extractor(self.store, self.article_ids[0], None)
        self.assertEqual(outcome.reason, 'stub')
        mocked.assert_called_once()

    def test_runner_passes_job_options_to_the_extractor(self):
        seen = []

        def extractor(store, article_id, options=None):
            seen.append(options)
            return ExtractionOutcome('completed', 'fixture')

        job = self.store.create_extraction_job(article_ids=self.article_ids[:1], force_refresh=True, include_pdf=False)
        ExtractionRunner(self.store, extractor=extractor).run(job['id'])
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0].force_refresh)
        self.assertFalse(seen[0].include_pdf)

    def test_cancellation_marks_pending_items(self):
        started = threading.Event()
        release = threading.Event()

        def extractor(store, article_id, options=None):
            started.set()
            release.wait(2)
            return ExtractionOutcome('completed', 'fixture')

        job = self.store.create_extraction_job(article_ids=self.article_ids[:2])
        runner = ExtractionRunner(self.store, extractor=extractor)
        thread = threading.Thread(target=runner.run, args=(job['id'],))
        thread.start()
        self.assertTrue(started.wait(2))
        cancelled = self.store.cancel_job(job['id'])
        release.set()
        thread.join(3)
        finished = self.store.extraction_job(job['id'])
        self.assertEqual(cancelled['state'], 'cancelled')
        self.assertEqual(finished['state'], 'cancelled')
        self.assertEqual(finished['progress']['total'], 2)
        self.assertEqual(finished['progress']['cancelled'], 1)
        self.assertEqual(finished['progress']['completed'], 1)

    def test_selection_snapshot_and_limits(self):
        story_id = self.stories[0]['id']
        job = self.store.create_extraction_job(story_ids=[story_id])
        before = job['progress']['total']
        self.store.ingest(self.store.rows('SELECT id FROM sources WHERE enabled=0 LIMIT 1')[0]['id'], [{'title': 'New snapshot article', 'url': 'https://example.invalid/snapshot', 'text': 'snapshot body', 'published': None}], True)
        self.assertEqual(self.store.extraction_job(job['id'])['progress']['total'], before)
        with self.assertRaises(ValueError):
            self.store.create_extraction_job(story_ids=[])
        with self.assertRaises(ValueError):
            self.store.create_extraction_job(story_ids=[999999])
        with self.assertRaises(ValueError):
            self.store.create_extraction_job(article_ids=[999999])
        with self.assertRaises(ValueError):
            self.store.create_extraction_job(story_ids=list(range(1, 202)))
        with self.assertRaises(ValueError):
            self.store.create_extraction_job(article_ids=list(range(1, 502)))

    def test_job_identifiers_and_interrupted_recovery(self):
        self.assertEqual(parse_job_id('JOB-000018'), 18)
        self.assertEqual(parse_job_id('18'), 18)
        with self.assertRaises(ValueError):
            parse_job_id('not-a-job')
        job = self.store.create_extraction_job(story_ids=[self.stories[0]['id']])
        recovered = Store(self.path)
        self.assertEqual(recovered.extraction_job(job['id'])['state'], 'failed')
        self.assertIn('restart', recovered.extraction_job(job['id'])['error'])

    def test_foundation_extractor_handles_empty_feed_content(self):
        source = self.store.rows('SELECT id FROM sources WHERE enabled=0 LIMIT 1')[0]['id']
        self.store.ingest(source, [{'title': 'Metadata only article', 'url': 'https://example.invalid/meta', 'text': '', 'published': None}], True)
        article_id = self.store.rows("SELECT id FROM articles WHERE url='https://example.invalid/meta'")[0]['id']
        outcome = preserve_feed_content(self.store, article_id)
        self.assertEqual(outcome.status, 'completed')
        self.assertEqual(outcome.reason, 'metadata_only')
        self.assertEqual(self.store.article_content(article_id)['content_level'], 'L0')


if __name__ == '__main__':
    unittest.main()
