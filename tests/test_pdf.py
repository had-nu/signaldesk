import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import Store
from extraction.access_policy import AccessDenied
from extraction.fetcher import PDF_LIMIT, FetchResult, ResponseTooLarge
from extraction.html_extractor import enrich_publication, parse_html
from extraction.jobs import ExtractionOptions
from extraction.pdf_extractor import (
    extract_pdf_bytes,
    is_pdf,
    looks_like_pdf_url,
    process_pdf_links,
    store_pdf_document,
)

URL = 'https://news.example/story'
PDF_URL = 'https://news.example/files/report.pdf'
PDF_BODY = b'%PDF-1.7\nfixture document bytes'


PARAGRAPHS = [
    'The fictional energy operator confirmed that a ransomware group accessed a billing server during a tabletop exercise affecting no real customers.',
    'Analysts reviewing the exercise observed the fictional attackers move from an exposed VPN appliance into the internal finance network.',
    'The exercise team recommended short-lived credentials, network segmentation and a tested recovery plan for every critical service.',
    'Participants noted that legal and communications staff should join future simulations so that public messaging is exercised too.',
    'No real vulnerability or victim is asserted by this fixture, which exists only to exercise the extraction pipeline deterministically.',
    'A final observation concerned third-party suppliers, whose access should be reviewed before the next fictional exercise begins.',
    'The planning team documented every fictional assumption so that observers could distinguish exercise artefacts from production telemetry.',
    'Facilitators also recorded timing data, decision points and unresolved questions for the next iteration of the scenario.',
]


def html_with_pdf_link(href='/files/report.pdf'):
    paragraphs = ''.join(f'<p>{text}</p>' for text in PARAGRAPHS)
    return f'''<!doctype html>
<html><head><title>Fixture: energy ransomware exercise</title></head>
<body><main><article>
<h1>Energy ransomware exercise</h1>
{paragraphs}
<p><a href="{href}">Download the full report (PDF)</a></p>
</article></main></body></html>'''


class FakePage:
    def __init__(self, text):
        self.text = text

    def extract_text(self):
        return self.text


class FakeReader:
    def __init__(self, pages, title='', encrypted=False):
        self.pages = [FakePage(text) for text in pages]
        self.metadata = SimpleNamespace(title=title)
        self.is_encrypted = encrypted


def reader_factory(pages=('Fixture PDF sentence about a fictional incident. ' * 30,), title='Fixture report', encrypted=False):
    def factory(stream):
        return FakeReader(pages, title=title, encrypted=encrypted)

    return factory


class FakeFetcher:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def fetch(self, url, **kwargs):
        self.calls.append((url, kwargs))
        item = self.results.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def response(body, headers=None, url=URL):
    values = {'content-type': 'text/html; charset=utf-8'}
    values.update(headers or {})
    return FetchResult(True, 200, url, values, body if isinstance(body, bytes) else body.encode('utf-8'), reason='ok')


class PdfExtractionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'pdf.db')
        self.source = self.store.add_source({'name': 'Fixture', 'url': 'https://news.example/feed', 'reliability': 'B'})

    def tearDown(self):
        self.temp.cleanup()

    def article(self, text='', url=URL, title='Fixture article'):
        self.store.ingest(self.source, [{'title': title, 'url': url, 'text': text, 'published': None}])
        return self.store.rows('SELECT id FROM articles WHERE url=?', (url,))[0]['id']

    def records(self, article_id, content_type=None):
        return [
            record for record in self.store.contents(article_id)
            if content_type is None or record['content_type'] == content_type
        ]

    def test_detection_helpers(self):
        self.assertTrue(is_pdf('application/pdf; charset=binary', b'not checked'))
        self.assertTrue(is_pdf('application/octet-stream', b'%PDF-1.7'))
        self.assertFalse(is_pdf('application/octet-stream', b'<html>'))
        self.assertFalse(is_pdf('text/html', b'%PDF-1.7'))
        self.assertTrue(looks_like_pdf_url('https://example.com/report.pdf'))
        self.assertTrue(looks_like_pdf_url('https://example.com/download?format=PDF'))
        self.assertFalse(looks_like_pdf_url('https://example.com/story?format=html'))

    def test_machine_readable_pdf_returns_bounded_text(self):
        result = extract_pdf_bytes(PDF_BODY, reader_factory=reader_factory())
        self.assertEqual(result.status, 'completed')
        self.assertEqual(result.page_count, 1)
        self.assertEqual(result.title, 'Fixture report')
        self.assertIn('fictional incident', result.text)
        self.assertFalse(result.truncated)

    def test_page_limits_mark_documents_truncated(self):
        pages = ('Page text for the fictional report. ' * 30 for _ in range(3))
        result = extract_pdf_bytes(PDF_BODY, reader_factory=reader_factory(pages), max_pages=2)
        self.assertEqual(result.status, 'completed')
        self.assertEqual(result.page_count, 3)
        self.assertTrue(result.truncated)
        self.assertIn('[Page 1]', result.text)
        self.assertIn('[Page 2]', result.text)
        self.assertNotIn('[Page 3]', result.text)

    def test_scanned_pdf_is_unsupported_and_requires_ocr(self):
        result = extract_pdf_bytes(PDF_BODY, reader_factory=reader_factory(pages=('',)))
        self.assertEqual(result.status, 'unsupported')
        self.assertEqual(result.reason, 'scanned_pdf_requires_ocr')
        self.assertEqual(result.page_count, 1)

    def test_encrypted_pdf_is_restricted(self):
        result = extract_pdf_bytes(PDF_BODY, reader_factory=reader_factory(encrypted=True))
        self.assertEqual(result.status, 'restricted')
        self.assertEqual(result.reason, 'encrypted_pdf')

    def test_unavailable_parser_is_reported_without_failing(self):
        with patch('extraction.pdf_extractor._load_reader', return_value=None):
            result = extract_pdf_bytes(PDF_BODY)
        self.assertEqual(result.status, 'unsupported')
        self.assertEqual(result.reason, 'pdf_parser_unavailable')

    def test_store_records_hash_size_pages_and_content(self):
        article_id = self.article('Feed preview')
        outcome = store_pdf_document(
            self.store,
            article_id,
            PDF_URL,
            'Linked report',
            PDF_BODY,
            'application/pdf',
            reader_factory=reader_factory(),
        )
        self.assertEqual(outcome.status, 'completed')
        document = self.store.documents(article_id)[0]
        self.assertEqual(len(document['file_hash']), 64)
        self.assertEqual(document['file_size'], len(PDF_BODY))
        self.assertEqual(document['page_count'], 1)
        self.assertEqual(document['extraction_status'], 'completed')
        self.assertEqual(document['mime_type'], 'application/pdf')
        content = self.records(article_id, 'pdf')[0]
        self.assertEqual(content['content_level'], 'L3')
        self.assertEqual(content['extractor_version'], 'pdf-v1')
        self.assertIn('fictional incident', content['text_content'])
        self.assertEqual(self.store.article_content(article_id)['content_level'], 'L3')

    def test_parse_html_discovers_only_explicit_pdf_links(self):
        markup = '''<html><head>
        <base href="https://cdn.example/docs/">
        <link rel="alternate" type="application/pdf" href="brief.pdf">
        </head><body><article>
        <a href="report.pdf">Report</a>
        <a href="https://other.example/paper.PDF?download=1">Paper</a>
        <a href="/story">HTML story</a>
        <a href="mailto:desk@example.com">Contact</a>
        <a href="data:application/pdf;base64,AAAA">Inline</a>
        </article></body></html>'''
        document = parse_html(markup, 'https://news.example/story')
        links = [link[0] for link in document.pdf_links]
        self.assertIn('https://cdn.example/docs/report.pdf', links)
        self.assertIn('https://other.example/paper.PDF?download=1', links)
        self.assertIn('https://cdn.example/docs/brief.pdf', links)
        self.assertEqual(len(links), 3)

    def test_pdf_discovery_is_bounded(self):
        links = ''.join(f'<a href="/files/{index}.pdf">Report {index}</a>' for index in range(8))
        document = parse_html(f'<html><body><article>{links}</article></body></html>', URL)
        self.assertEqual(len(document.pdf_links), 5)

    def test_malformed_base_and_urls_do_not_break_discovery(self):
        markup = '''<html><head><base href="http://["></head><body><article>
        <a href="http://[bad">Broken</a>
        <a href="/files/ok.pdf">Report</a>
        </article></body></html>'''
        document = parse_html(markup, URL)
        self.assertEqual([link[0] for link in document.pdf_links], ['https://news.example/files/ok.pdf'])

    def test_pdf_extraction_is_searchable_after_enrichment(self):
        article_id = self.article('')
        fake = FakeFetcher([
            response(html_with_pdf_link()),
            response(PDF_BODY, headers={'content-type': 'application/pdf'}, url=PDF_URL),
        ])
        outcome = enrich_publication(self.store, article_id, fetcher=fake, reader_factory=reader_factory(pages=('The zephyrquake marker exists only in the attached PDF report. ' * 5,)))
        self.assertEqual(outcome.status, 'completed')
        results = self.store.stories('zephyrquake')
        self.assertEqual(len(results), 1)
        self.assertEqual(self.store.story_total('zephyrquake'), 1)
        match = results[0]['match']
        self.assertEqual(match['content_type'], 'pdf')
        self.assertEqual(match['label'], 'PDF document')
        self.assertEqual(match['content_level'], 'L3')
        self.assertEqual(match['article_id'], article_id)

    def test_enrichment_retrieves_linked_public_pdf(self):
        article_id = self.article('')
        fake = FakeFetcher([
            response(html_with_pdf_link()),
            response(PDF_BODY, headers={'content-type': 'application/pdf'}, url=PDF_URL),
        ])
        outcome = enrich_publication(self.store, article_id, fetcher=fake, reader_factory=reader_factory())
        self.assertEqual(outcome.status, 'completed')
        self.assertEqual([call[0] for call in fake.calls], [URL, PDF_URL])
        self.assertEqual(fake.calls[1][1]['max_bytes'], PDF_LIMIT)
        self.assertEqual(self.store.fetch_cache(article_id, PDF_URL), None)
        documents = self.store.documents(article_id)
        self.assertEqual(len(documents), 1)
        self.assertEqual(documents[0]['url'], PDF_URL)
        self.assertEqual(documents[0]['extraction_status'], 'completed')
        pdf_content = self.records(article_id, 'pdf')[0]
        self.assertIn('fictional incident', pdf_content['text_content'])
        self.assertEqual(pdf_content['origin_url'], PDF_URL)
        self.assertEqual(self.store.article_content(article_id)['content_level'], 'L3')

    def test_restricted_html_with_public_pdf_is_completed(self):
        article_id = self.article('Feed preview')
        markup = '''<html><body><article><h1>Metered report</h1>
        <p>This public preview describes a fictional intrusion at an energy supplier and the first containment steps.</p>
        <p>The second public paragraph explains how analysts isolated the affected billing server from the rest of the network.</p>
        <p>Subscribe to continue reading this article.</p>
        <p><a href="/files/report.pdf">Download the public report (PDF)</a></p>
        <p>Hidden subscriber analysis that must not be retained.</p>
        </article></body></html>'''
        fake = FakeFetcher([
            response(markup),
            response(PDF_BODY, headers={'content-type': 'application/pdf'}, url=PDF_URL),
        ])
        outcome = enrich_publication(self.store, article_id, fetcher=fake, reader_factory=reader_factory())
        self.assertEqual(outcome.status, 'completed')
        self.assertEqual(outcome.reason, 'pdf_text_extracted')
        self.assertEqual(self.store.article_content(article_id)['content_level'], 'L3')
        self.assertEqual(self.store.documents(article_id)[0]['extraction_status'], 'completed')

    def test_include_pdf_false_skips_linked_documents(self):
        article_id = self.article('')
        fake = FakeFetcher([response(html_with_pdf_link())])
        enrich_publication(self.store, article_id, options=ExtractionOptions(include_pdf=False), fetcher=fake)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(self.store.documents(article_id), [])

    def test_enabling_pdf_after_html_only_run_performs_document_pass(self):
        article_id = self.article('')
        first = FakeFetcher([response(html_with_pdf_link())])
        enrich_publication(self.store, article_id, options=ExtractionOptions(include_pdf=False), fetcher=first)
        self.assertEqual(len(first.calls), 1)
        self.assertEqual(self.store.documents(article_id), [])
        self.assertFalse(self.store.fetch_cache(article_id, URL)['documents_checked'])

        second = FakeFetcher([
            response(html_with_pdf_link()),
            response(PDF_BODY, headers={'content-type': 'application/pdf'}, url=PDF_URL),
        ])
        outcome = enrich_publication(self.store, article_id, options=ExtractionOptions(include_pdf=True), fetcher=second, reader_factory=reader_factory())
        self.assertEqual(outcome.status, 'completed')
        self.assertEqual([call[0] for call in second.calls], [URL, PDF_URL])
        self.assertIsNone(second.calls[0][1].get('conditional'))
        self.assertEqual(self.store.documents(article_id)[0]['extraction_status'], 'completed')
        self.assertTrue(self.store.fetch_cache(article_id, URL)['documents_checked'])

        third = FakeFetcher([])
        outcome = enrich_publication(self.store, article_id, options=ExtractionOptions(include_pdf=True), fetcher=third)
        self.assertEqual(outcome.reason, 'cached')
        self.assertEqual(third.calls, [])

    def test_direct_pdf_is_not_downloaded_when_pdf_is_disabled(self):
        article_id = self.article('', url=PDF_URL, title='Direct report')
        fake = FakeFetcher([response(PDF_BODY, headers={'content-type': 'application/pdf'}, url=PDF_URL)])
        outcome = enrich_publication(self.store, article_id, options=ExtractionOptions(include_pdf=False), fetcher=fake)
        self.assertEqual(outcome.status, 'unsupported')
        self.assertEqual(outcome.reason, 'pdf_disabled')
        self.assertEqual(self.store.documents(article_id), [])

    def test_oversized_pdf_is_recorded_without_retaining_bytes(self):
        article_id = self.article('')
        fake = FakeFetcher([ResponseTooLarge('Document exceeds the size limit')])
        results = process_pdf_links(
            self.store,
            article_id,
            ((PDF_URL, 'Report'),),
            fake,
            ExtractionOptions(),
        )
        self.assertEqual(results[0][1].reason, 'document_too_large')
        document = self.store.documents(article_id)[0]
        self.assertEqual(document['extraction_status'], 'failed')
        self.assertEqual(document['error_reason'], 'document_too_large')
        self.assertEqual(document['file_size'], None)

    def test_blocked_pdf_destination_is_recorded_as_restricted(self):
        article_id = self.article('')
        fake = FakeFetcher([AccessDenied('private_address')])
        results = process_pdf_links(
            self.store,
            article_id,
            (('http://127.0.0.1/report.pdf', 'Internal report'),),
            fake,
            ExtractionOptions(),
        )
        self.assertEqual(results[0][1].status, 'restricted')
        self.assertEqual(results[0][1].reason, 'private_address')
        document = self.store.documents(article_id)[0]
        self.assertEqual(document['extraction_status'], 'restricted')
        self.assertEqual(document['error_reason'], 'private_address')

    def test_restricted_pdf_response_keeps_its_reason(self):
        article_id = self.article('')
        fake = FakeFetcher([FetchResult(False, 403, PDF_URL, {'content-type': 'application/pdf'}, reason='access_forbidden', restricted=True)])
        results = process_pdf_links(
            self.store,
            article_id,
            ((PDF_URL, 'Report'),),
            fake,
            ExtractionOptions(),
        )
        self.assertEqual(results[0][1].status, 'restricted')
        self.assertEqual(results[0][1].reason, 'access_forbidden')
        document = self.store.documents(article_id)[0]
        self.assertEqual(document['extraction_status'], 'restricted')
        self.assertEqual(document['error_reason'], 'access_forbidden')

    def test_pdf_failure_retains_article_content(self):
        article_id = self.article('')
        fake = FakeFetcher([
            response(html_with_pdf_link()),
            RuntimeError('fixture PDF failure'),
        ])
        outcome = enrich_publication(self.store, article_id, fetcher=fake, reader_factory=reader_factory())
        self.assertEqual(outcome.status, 'completed')
        self.assertEqual(outcome.reason, 'html_full_text')
        self.assertTrue(self.records(article_id, 'full_text'))
        document = self.store.documents(article_id)[0]
        self.assertEqual(document['extraction_status'], 'failed')
        self.assertEqual(document['error_reason'], 'network_error')
        self.assertEqual(self.records(article_id, 'pdf'), [])

    def test_direct_pdf_publication_is_extracted(self):
        article_id = self.article('', url=PDF_URL, title='Direct report')
        fake = FakeFetcher([response(PDF_BODY, headers={'content-type': 'application/pdf'}, url=PDF_URL)])
        outcome = enrich_publication(self.store, article_id, fetcher=fake, reader_factory=reader_factory())
        self.assertEqual(outcome.status, 'completed')
        self.assertEqual(outcome.reason, 'pdf_text_extracted')
        self.assertEqual(fake.calls[0][1]['max_bytes'], PDF_LIMIT)
        document = self.store.documents(article_id)[0]
        self.assertEqual(document['title'], 'Direct report')
        self.assertEqual(document['extraction_status'], 'completed')
        self.assertEqual(self.store.fetch_cache(article_id, PDF_URL)['status'], 'completed')
        self.assertEqual(self.store.article_content(article_id)['content_level'], 'L3')

    def test_direct_pdf_without_parser_keeps_reference(self):
        article_id = self.article('', url=PDF_URL, title='Direct report')
        fake = FakeFetcher([response(PDF_BODY, headers={'content-type': 'application/pdf'}, url=PDF_URL)])
        with patch('extraction.pdf_extractor._load_reader', return_value=None):
            outcome = enrich_publication(self.store, article_id, fetcher=fake)
        self.assertEqual(outcome.status, 'unsupported')
        self.assertEqual(outcome.reason, 'pdf_parser_unavailable')
        document = self.store.documents(article_id)[0]
        self.assertEqual(document['extraction_status'], 'unsupported')
        self.assertEqual(document['error_reason'], 'pdf_parser_unavailable')
        self.assertEqual(self.records(article_id, 'pdf'), [])

    def test_terminal_documents_are_not_refetched(self):
        article_id = self.article('')
        first = FakeFetcher([response(PDF_BODY, headers={'content-type': 'application/pdf'}, url=PDF_URL)])
        process_pdf_links(
            self.store,
            article_id,
            ((PDF_URL, 'Report'),),
            first,
            ExtractionOptions(),
            reader_factory=reader_factory(),
        )
        self.assertEqual(len(first.calls), 1)

        second = FakeFetcher([])
        cached = process_pdf_links(self.store, article_id, ((PDF_URL, 'Report'),), second, ExtractionOptions())
        self.assertEqual(second.calls, [])
        self.assertEqual(cached[0][1].status, 'completed')
        self.assertEqual(cached[0][1].reason, 'pdf_text_extracted')


if __name__ == '__main__':
    unittest.main()
