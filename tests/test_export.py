import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import Store, export_collection, _md_url
from extraction.models import ContentRecord, DocumentRecord


class TestCollectionExport(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'export.db')
        self.store.demo()
        stories = self.store.stories()
        self.story = next(item for item in stories if 'energy' in item['title'].lower())
        self.other_story = next(item for item in stories if item['id'] != self.story['id'])
        self.detail = self.store.detail(self.story['id'])
        self.article = self.detail['articles'][0]

    def tearDown(self):
        self.temp.cleanup()

    def add_full_text(self, article_id, text, url='https://example.com/full'):
        self.store.add_content(article_id, ContentRecord('full_text', 'html', 'L3', text, url, extractor_version='html-test'))

    def test_best_available_export_contains_provenance_and_sections(self):
        self.store.add_content(self.article['id'], ContentRecord('summary', 'html', 'L2', 'PUBLISHER SUMMARY UNIQUE', 'https://example.com/summary'))
        self.add_full_text(self.article['id'], 'FULL TEXT UNIQUE\n[Page 2]\nSECOND PAGE UNIQUE')
        self.store.add_document(self.article['id'], DocumentRecord('https://example.com/report.pdf', title='Energy report', mime_type='application/pdf', file_hash='a' * 64, file_size=1234, page_count=2, extraction_status='completed', retrieved_at='2026-12-09T10:00:00+00:00'))
        self.store.update_story(self.story['id'], {'status': 'reading', 'notes': 'ANALYST NOTE UNIQUE', 'pinned': False})
        self.store.add_evidence(self.story['id'], {'claim': 'EVIDENCE CLAIM UNIQUE', 'assessment': 'Corroborated', 'notes': 'EVIDENCE NOTE UNIQUE', 'article_id': self.article['id']})

        result = export_collection(self.store, {'title': 'Ukraine Energy', 'story_ids': [self.story['id']], 'query': 'energy ransomware', 'categories': 'Energy', 'content_mode': 'best_available'})
        markdown = result['markdown']

        self.assertTrue(result['filename'].startswith('signaldesk-collection-ukraine-energy-'))
        self.assertTrue(result['filename'].endswith('.md'))
        self.assertEqual(result['events'], 1)
        self.assertEqual(result['publications'], 1)
        self.assertIn('# Intelligence Collection', markdown)
        self.assertIn('## 1. Collection metadata', markdown)
        self.assertIn(f'Collection ID: {result["collection_id"]}', markdown)
        self.assertIn('- Title: Ukraine Energy', markdown)
        self.assertIn('- Search query: energy ransomware', markdown)
        self.assertIn('- Categories: Energy', markdown)
        self.assertIn('- Export mode: Best available content', markdown)
        self.assertIn('- Events selected: 1', markdown)
        self.assertIn('- Publications included: 1', markdown)
        self.assertIn('| Full text | 1 |', markdown)
        self.assertIn(f'### EVT-{self.story["id"]:06d}', markdown)
        self.assertIn('- Status: Reading', markdown)
        self.assertIn(f'#### PUB-{self.article["id"]:06d}', markdown)
        self.assertIn(f'- Source ID: SRC-{self.article["source_id"]:06d}', markdown)
        self.assertIn('- Source reliability: F', markdown)
        self.assertIn('- Published at:', markdown)
        self.assertIn('- Retrieved at:', markdown)
        self.assertIn(f'- Original URL: <{self.article["url"]}>', markdown)
        self.assertIn('- Content level: L3 (Full text)', markdown)
        self.assertIn('- Extraction status: Completed', markdown)
        self.assertNotIn('##### Snippet', markdown)
        self.assertNotIn('##### Executive summary', markdown)
        self.assertIn('##### Full text', markdown)
        self.assertNotIn('PUBLISHER SUMMARY UNIQUE', markdown)
        self.assertIn('FULL TEXT UNIQUE', markdown)
        self.assertIn('**Page 2**', markdown)
        self.assertIn('##### Associated documents', markdown)
        self.assertIn('Energy report', markdown)
        self.assertIn('a' * 64, markdown)
        self.assertIn('#### Analyst notes', markdown)
        self.assertIn('ANALYST NOTE UNIQUE', markdown)
        self.assertIn('Analyst-authored material; it is not publisher content.', markdown)
        self.assertIn('#### Evidence register', markdown)
        self.assertIn('EVIDENCE CLAIM UNIQUE', markdown)
        self.assertIn('Analyst assessments; they are not publisher content.', markdown)
        self.assertIn('## 4. Source register', markdown)
        self.assertIn('Demo Advisory', markdown)
        self.assertIn('## 5. Collection limitations', markdown)
        self.assertIn('No restrictions or extraction failures were recorded', markdown)
        self.assertTrue(markdown.endswith('\n'))

    def test_export_modes_control_included_content(self):
        self.store.add_content(self.article['id'], ContentRecord('summary', 'html', 'L2', 'SUMMARY MODE UNIQUE', 'https://example.com/summary'))
        self.add_full_text(self.article['id'], 'FULL MODE UNIQUE')
        self.store.update_story(self.story['id'], {'status': 'new', 'notes': 'NOTES MODE UNIQUE', 'pinned': False})
        base = {'title': 'Modes', 'story_ids': [self.story['id']]}

        best = export_collection(self.store, {**base, 'content_mode': 'best_available'})['markdown']
        self.assertIn('FULL MODE UNIQUE', best)
        self.assertNotIn('SUMMARY MODE UNIQUE', best)
        self.assertNotIn('##### Snippet', best)
        self.assertNotIn('##### Executive summary', best)
        self.assertIn('##### Full text', best)

        summaries = export_collection(self.store, {**base, 'content_mode': 'executive_summaries'})['markdown']
        self.assertNotIn('FULL MODE UNIQUE', summaries)
        self.assertIn('SUMMARY MODE UNIQUE', summaries)
        self.assertNotIn('##### Snippet', summaries)
        self.assertIn('| Partial text | 1 |', summaries)

        snippets = export_collection(self.store, {**base, 'content_mode': 'snippets_only'})['markdown']
        self.assertNotIn('FULL MODE UNIQUE', snippets)
        self.assertNotIn('SUMMARY MODE UNIQUE', snippets)
        self.assertIn('##### Snippet', snippets)
        self.assertIn('| Snippet only | 1 |', snippets)

        metadata = export_collection(self.store, {**base, 'content_mode': 'metadata_only'})['markdown']
        self.assertNotIn('FULL MODE UNIQUE', metadata)
        self.assertNotIn('SUMMARY MODE UNIQUE', metadata)
        self.assertNotIn('##### Snippet', metadata)
        self.assertIn('| Metadata only | 1 |', metadata)
        self.assertIn(f'#### PUB-{self.article["id"]:06d}', metadata)

        flags = export_collection(self.store, {**base, 'content_mode': 'best_available', 'include_documents': False, 'include_notes': False, 'include_evidence': False, 'include_source_register': False})['markdown']
        self.assertNotIn('#### Analyst notes', flags)
        self.assertNotIn('#### Evidence register', flags)
        self.assertNotIn('## 4. Source register', flags)
        self.assertIn('## 4. Collection limitations', flags)

        without_snippet = export_collection(self.store, {**base, 'content_mode': 'best_available', 'include_snippets': False})['markdown']
        self.assertNotIn('##### Snippet', without_snippet)
        self.assertNotIn('##### Executive summary', without_snippet)
        self.assertIn('##### Full text', without_snippet)

        without_summary = export_collection(self.store, {**base, 'content_mode': 'best_available', 'include_summaries': False})['markdown']
        self.assertNotIn('##### Executive summary', without_summary)
        self.assertNotIn('##### Snippet', without_summary)
        self.assertIn('##### Full text', without_summary)

    def test_executive_summaries_fall_back_to_snippets(self):
        markdown = export_collection(self.store, {'title': 'Summary fallback', 'story_ids': [self.story['id']], 'content_mode': 'executive_summaries'})['markdown']

        self.assertIn('##### Snippet', markdown)
        self.assertNotIn('##### Executive summary', markdown)
        self.assertIn('| Snippet only | 1 |', markdown)

    def test_best_available_does_not_repeat_lower_level_content(self):
        self.store.add_content(self.article['id'], ContentRecord('summary', 'html', 'L2', 'SUMMARY REPEATED UNIQUE', 'https://example.com/summary'))
        self.add_full_text(self.article['id'], 'FULL TEXT REPEATED UNIQUE')

        markdown = export_collection(self.store, {'title': 'No repetition', 'story_ids': [self.story['id']], 'content_mode': 'best_available'})['markdown']

        self.assertEqual(markdown.count('FULL TEXT REPEATED UNIQUE'), 1)
        self.assertNotIn('SUMMARY REPEATED UNIQUE', markdown)
        self.assertNotIn('##### Snippet', markdown)
        self.assertNotIn('##### Executive summary', markdown)
        self.assertIn('| Full text | 1 |', markdown)

    def test_metadata_only_coverage_reflects_exported_content(self):
        self.add_full_text(self.article['id'], 'METADATA FULL TEXT UNIQUE')

        markdown = export_collection(self.store, {'title': 'Metadata coverage', 'story_ids': [self.story['id']], 'content_mode': 'metadata_only'})['markdown']

        self.assertIn('| Metadata only | 1 |', markdown)
        self.assertNotIn('| Full text | 1 |', markdown)
        self.assertNotIn('METADATA FULL TEXT UNIQUE', markdown)

    def test_export_preserves_event_order_and_deduplicates_full_text(self):
        other_detail = self.store.detail(self.other_story['id'])
        other_article = other_detail['articles'][0]
        text = 'DEDUPLICATED FULL TEXT UNIQUE'
        self.add_full_text(self.article['id'], text, 'https://example.com/first')
        self.add_full_text(other_article['id'], text, 'https://example.com/second')

        markdown = export_collection(self.store, {'title': 'Order', 'story_ids': [self.other_story['id'], self.story['id']], 'content_mode': 'best_available'})['markdown']

        self.assertLess(markdown.index(f'EVT-{self.other_story["id"]:06d}'), markdown.index(f'EVT-{self.story["id"]:06d}'))
        self.assertEqual(markdown.count(text), 1)
        self.assertIn(f'Content identical to PUB-{other_article["id"]:06d}', markdown)
        self.assertIn(f'#### PUB-{self.article["id"]:06d}', markdown)

    def test_export_reports_restrictions_failures_unsupported_and_truncation(self):
        self.store.add_content(self.article['id'], ContentRecord('full_text', 'html', 'L2', 'restricted body', 'https://example.com/restricted', status='restricted', error_reason='subscription_paywall'))
        self.store.add_content(self.article['id'], ContentRecord('full_text', 'html', 'L2', 'failed body', 'https://example.com/failed', status='failed', error_reason='connection_timeout'))
        self.store.add_document(self.article['id'], DocumentRecord('https://example.com/unsupported.pdf', title='Unsupported report', extraction_status='unsupported', error_reason='unsupported_mime'))
        self.store.add_content(self.article['id'], ContentRecord('summary', 'html', 'L2', 'truncated summary', 'https://example.com/truncated', is_truncated=True))

        markdown = export_collection(self.store, {'title': 'Limits', 'story_ids': [self.story['id']], 'content_mode': 'best_available'})['markdown']

        self.assertIn('- Restricted publications: 1', markdown)
        self.assertIn('- Failed extractions: 1', markdown)
        self.assertIn('- Unsupported documents: 1', markdown)
        self.assertIn('- Truncated content: 1', markdown)
        self.assertIn('subscription_paywall', markdown)
        self.assertIn('connection_timeout', markdown)
        self.assertIn('unsupported_mime', markdown)
        self.assertIn('##### Extraction issues', markdown)
        self.assertIn('### Restricted', markdown)
        self.assertIn('### Failed', markdown)
        self.assertIn('### Unsupported', markdown)
        self.assertIn('### Truncated content', markdown)
        self.assertIn('truncated summary', markdown)
        self.assertIn('- Truncated: Yes; the stored text may be incomplete.', markdown)
        self.assertNotIn('restricted body', markdown)
        self.assertNotIn('failed body', markdown)
        self.assertIn(f'PUB-{self.article["id"]:06d}', markdown)

    def test_export_deduplicates_identical_pdf_documents(self):
        other_detail = self.store.detail(self.other_story['id'])
        other_article = other_detail['articles'][0]
        shared_url = 'https://example.com/shared-report.pdf'
        self.store.add_content(self.article['id'], ContentRecord('pdf', 'pdf', 'L3', 'SHARED PDF TEXT ONE', shared_url))
        self.store.add_content(other_article['id'], ContentRecord('pdf', 'pdf', 'L3', 'SHARED PDF TEXT ONE', shared_url))
        self.store.add_document(self.article['id'], DocumentRecord(shared_url, title='Shared report', file_hash='b' * 64, page_count=4, extraction_status='completed', retrieved_at='2026-12-09T10:00:00+00:00'))
        self.store.add_document(other_article['id'], DocumentRecord(shared_url, title='Shared report', file_hash='b' * 64, page_count=4, extraction_status='completed', retrieved_at='2026-12-09T10:00:00+00:00'))

        markdown = export_collection(self.store, {'title': 'PDF hashes', 'story_ids': [self.story['id'], self.other_story['id']], 'content_mode': 'best_available'})['markdown']

        self.assertEqual(markdown.count('SHARED PDF TEXT ONE'), 1)
        self.assertIn(f'Content identical to PUB-{self.article["id"]:06d}', markdown)
        self.assertNotIn(f'Content identical to PUB-{other_article["id"]:06d}', markdown)
        self.assertIn('Duplicate document hash also referenced by', markdown)

    def test_export_escapes_untrusted_markdown_and_html(self):
        evil = '# EVIL HEADING\n<script>alert(1)</script>\n[link](javascript:alert(1))\n| cell |\n---'
        self.add_full_text(self.article['id'], evil)
        self.store.update_story(self.story['id'], {'status': 'new', 'notes': 'NOTE # HEADING\n<script>note</script>', 'pinned': False})

        markdown = export_collection(self.store, {'title': 'Bad # Title <script>', 'story_ids': [self.story['id']], 'content_mode': 'best_available'})['markdown']

        self.assertIn('\\# EVIL HEADING', markdown)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', markdown)
        self.assertIn('\\[link\\](javascript:alert(1))', markdown)
        self.assertNotIn('<script>alert(1)</script>', markdown)
        self.assertIn('\\| cell \\|', markdown)
        self.assertIn('\\---', markdown)
        self.assertIn('Bad \\# Title &lt;script&gt;', markdown)
        self.assertIn('NOTE \\# HEADING', markdown)
        self.assertNotIn('<script>note</script>', markdown)

    def test_markdown_urls_reject_active_schemes(self):
        self.assertEqual(_md_url('https://example.com/a b'), '<https://example.com/a%20b>')
        self.assertEqual(_md_url('javascript:alert(1)'), 'javascript:alert(1)')
        self.assertNotIn('<', _md_url('data:text/html,<script>alert(1)</script>'))

    def test_export_validation(self):
        with self.assertRaises(ValueError):
            export_collection(self.store, None)
        with self.assertRaises(ValueError):
            export_collection(self.store, {'story_ids': 'one'})
        with self.assertRaises(ValueError):
            export_collection(self.store, {'story_ids': []})
        with self.assertRaises(ValueError):
            export_collection(self.store, {'story_ids': [999999]})
        with self.assertRaises(ValueError):
            export_collection(self.store, {'story_ids': list(range(1, 202))})
        with self.assertRaises(ValueError):
            export_collection(self.store, {'story_ids': [self.story['id']], 'format': 'html'})
        with self.assertRaises(ValueError):
            export_collection(self.store, {'story_ids': [self.story['id']], 'content_mode': 'unknown'})

    def test_export_rejects_more_than_500_publications(self):
        fake = {'id': self.story['id'], 'articles': [{} for _ in range(501)]}
        with patch.object(self.store, 'detail', return_value=fake):
            with self.assertRaises(ValueError) as raised:
                export_collection(self.store, {'story_ids': [self.story['id']]})
        self.assertIn('Maximum 500 publications', str(raised.exception))

    def test_export_defaults_title_and_marks_feed_content_only(self):
        result = export_collection(self.store, {'story_ids': [self.story['id']], 'content_mode': 'best_available'})
        markdown = result['markdown']
        self.assertIn('- Title: Intelligence Collection', markdown)
        self.assertIn('| Snippet only | 1 |', markdown)
        self.assertIn('Extraction status: Feed content only', markdown)

    def test_export_uses_feed_body_when_snippet_record_is_missing(self):
        with self.store.db() as connection:
            connection.execute('DELETE FROM publication_content WHERE article_id=?', (self.article['id'],))
        markdown = export_collection(self.store, {'story_ids': [self.story['id']], 'content_mode': 'best_available'})['markdown']
        self.assertIn('Collected feed excerpt (legacy feed content).', markdown)
        self.assertIn('| Snippet only | 1 |', markdown)
        self.assertIn('Extraction status: Feed content only', markdown)


if __name__ == '__main__':
    unittest.main()
