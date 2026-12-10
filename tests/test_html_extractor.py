import tempfile
import unittest
from pathlib import Path

from core import Store
from extraction.fetcher import FetchResult
from extraction.html_extractor import enrich_publication, parse_html
from extraction.jobs import ExtractionOptions

URL = 'https://news.example/story'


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


def response(markup, headers=None, url=URL):
    values = {'content-type': 'text/html; charset=utf-8'}
    values.update(headers or {})
    return FetchResult(True, 200, url, values, markup.encode('utf-8'), reason='ok')


def not_modified(url=URL, headers=None):
    return FetchResult(True, 304, url, headers or {}, b'', reason='not_modified', not_modified=True)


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


def full_article_html():
    paragraphs = ''.join(f'<p>{text}</p>' for text in PARAGRAPHS)
    return f'''<!doctype html>
<html><head>
<title>Fixture: energy ransomware exercise</title>
<meta name="description" content="Publisher preview of the fictional energy sector ransomware exercise for controlled extraction tests.">
</head><body>
<nav><a href="/">Home</a><a href="/world">World</a></nav>
<div class="cookie-banner">We use cookies. Accept all.</div>
<header><h1>Site header</h1></header>
<main><article>
<h1>Energy ransomware exercise</h1>
<section class="executive-summary"><h2>Executive summary</h2>
<p>The exercise tested containment, credential rotation and recovery. No production system was involved.</p></section>
{paragraphs}
<script>alert('xss')</script>
</article></main>
<footer>Footer links and newsletter signup</footer>
</body></html>'''


def paywall_html():
    return '''<html><body><article><h1>Metered article</h1>
<p>This public preview describes a fictional intrusion at a energy supplier and the first containment steps.</p>
<p>The second public paragraph explains how analysts isolated the affected billing server from the rest of the network.</p>
<p>Subscribe to continue reading this article.</p>
<p>Hidden subscriber analysis that must not be retained.</p>
</article></body></html>'''


def auth_html():
    return '''<html><body><main><h1>Sign in</h1>
<p>Please sign in to continue.</p>
<p>Access to this page requires an account.</p>
</main></body></html>'''


class TestHtmlExtraction(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'html.db')
        self.source = self.store.add_source({'name': 'Fixture', 'url': 'https://news.example/feed', 'reliability': 'B'})

    def tearDown(self):
        self.temp.cleanup()

    def article(self, text='', url=URL, title='Fixture article', full_content=False):
        self.store.ingest(self.source, [{'title': title, 'url': url, 'text': text, 'published': None, 'full_content': full_content}])
        return self.store.rows('SELECT id FROM articles WHERE url=?', (url,))[0]['id']

    def records(self, article_id, content_type=None, content_format=None):
        return [
            record for record in self.store.contents(article_id)
            if (content_type is None or record['content_type'] == content_type)
            and (content_format is None or record['content_format'] == content_format)
        ]

    def test_public_article_assigns_l3_and_removes_boilerplate(self):
        article_id = self.article('')
        fake = FakeFetcher([response(full_article_html())])
        outcome = enrich_publication(self.store, article_id, fetcher=fake)
        self.assertEqual(outcome.status, 'completed')
        self.assertEqual(outcome.reason, 'html_full_text')

        data = self.store.article_content(article_id)
        self.assertEqual(data['content_level'], 'L3')
        full = self.records(article_id, 'full_text', 'html')[0]
        self.assertEqual(full['content_level'], 'L3')
        self.assertEqual(full['status'], 'completed')
        self.assertIn('# Energy ransomware exercise', full['text_content'])
        self.assertIn('fictional energy operator', full['text_content'])
        self.assertNotIn('Cookie banner', full['text_content'])
        self.assertNotIn('Site header', full['text_content'])
        self.assertNotIn('Footer links', full['text_content'])
        self.assertNotIn("alert('xss')", full['text_content'])
        self.assertEqual(full['word_count'], len(full['text_content'].split()))

        summary = self.records(article_id, 'summary', 'html')[0]
        self.assertEqual(summary['content_level'], 'L2')
        self.assertIn('exercise tested containment', summary['text_content'])

        snippet = self.records(article_id, 'snippet', 'html')[0]
        self.assertEqual(snippet['content_level'], 'L1')
        self.assertEqual(snippet['extractor_version'], 'html-excerpt-v1')
        self.assertIn('Publisher preview', snippet['text_content'])
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(self.store.fetch_cache(article_id, URL)['status'], 'completed')

    def test_paywall_retains_public_preview_and_restriction(self):
        article_id = self.article('Feed preview for a metered article')
        outcome = enrich_publication(self.store, article_id, fetcher=FakeFetcher([response(paywall_html())]))
        self.assertEqual(outcome.status, 'restricted')
        self.assertEqual(outcome.reason, 'subscription_paywall')

        data = self.store.article_content(article_id)
        self.assertEqual(data['content_level'], 'L2')
        full = self.records(article_id, 'full_text', 'html')[0]
        self.assertEqual(full['content_level'], 'L2')
        self.assertEqual(full['status'], 'restricted')
        self.assertEqual(full['error_reason'], 'subscription_paywall')
        self.assertTrue(full['is_truncated'])
        self.assertNotIn('Hidden subscriber', full['text_content'])
        self.assertTrue(self.records(article_id, 'snippet', 'feed'))

    def test_quoted_lure_text_is_not_mistaken_for_a_gate(self):
        article_id = self.article('')
        body = ' '.join(PARAGRAPHS * 3)
        markup = f'''<html><body><article><h1>Phishing lure analysis</h1>
        <p>The phishing email told recipients to sign in to continue to their account.</p>
        {''.join(f'<p>{text}</p>' for text in PARAGRAPHS)}
        <p>{body}</p>
        </article></body></html>'''
        outcome = enrich_publication(self.store, article_id, fetcher=FakeFetcher([response(markup)]))
        self.assertEqual(outcome.status, 'completed')
        self.assertEqual(outcome.reason, 'html_full_text')
        full = self.records(article_id, 'full_text', 'html')[0]
        self.assertEqual(full['status'], 'completed')
        self.assertIn('phishing email told recipients', full['text_content'])

    def test_labelled_paywall_container_is_recorded_without_quoting_it(self):
        article_id = self.article('Feed preview')
        markup = '''<html><body><article>
        <h1>Metered article</h1>
        <p>The public preview explains how a fictional billing server was isolated.</p>
        <p>Analysts recommended rotating credentials after the fictional exercise.</p>
        <div class="paywall-gate"><p>Subscribe to continue reading this article.</p>
        <p>Subscriber-only analysis that must not be retained.</p></div>
        </article></body></html>'''
        outcome = enrich_publication(self.store, article_id, fetcher=FakeFetcher([response(markup)]))
        self.assertEqual(outcome.status, 'restricted')
        self.assertEqual(outcome.reason, 'subscription_paywall')
        full = self.records(article_id, 'full_text', 'html')[0]
        self.assertIn('public preview explains', full['text_content'])
        self.assertNotIn('Subscriber-only analysis', full['text_content'])
        self.assertNotIn('Subscribe to continue', full['text_content'])
        self.assertEqual(full['status'], 'restricted')

    def test_authentication_required_does_not_store_page_text(self):
        article_id = self.article('Feed preview')
        outcome = enrich_publication(self.store, article_id, fetcher=FakeFetcher([response(auth_html())]))
        self.assertEqual(outcome.status, 'restricted')
        self.assertEqual(outcome.reason, 'authentication_required')
        self.assertEqual(self.records(article_id, 'full_text'), [])
        self.assertEqual(self.records(article_id, 'snippet', 'feed')[0]['content_level'], 'L1')

    def test_restriction_prevents_json_ld_body_from_bypassing_paywall(self):
        article_id = self.article('Feed preview for a gated article')
        hidden = ' '.join(['Subscriber-only JSON-LD sentence that must never be stored.'] * 30)
        markup = f'''<html><head><script type="application/ld+json">{{
          "@type": "NewsArticle",
          "headline": "Metered JSON-LD fixture",
          "articleBody": "{hidden}"
        }}</script></head><body><article><h1>Metered JSON-LD fixture</h1>
        <p>This public preview describes a fictional incident and the first containment steps.</p>
        <p>The second public paragraph explains how analysts isolated the affected server.</p>
        <p>Subscribe to continue reading this article.</p>
        </article></body></html>'''
        outcome = enrich_publication(self.store, article_id, fetcher=FakeFetcher([response(markup)]))
        self.assertEqual(outcome.status, 'restricted')
        self.assertEqual(outcome.reason, 'subscription_paywall')

        full = self.records(article_id, 'full_text', 'html')[0]
        self.assertEqual(full['status'], 'restricted')
        self.assertIn('public preview describes', full['text_content'])
        self.assertNotIn('Subscriber-only JSON-LD', full['text_content'])
        self.assertNotIn('Subscriber-only JSON-LD', str(self.store.contents(article_id)))

    def test_json_ld_article_body_is_preferred(self):
        article_id = self.article('')
        body = ' '.join(['Fictional JSON-LD article body sentence for controlled fixture testing.'] * 20)
        markup = f'''<html><head><script type="application/ld+json">{{
          "@type": "NewsArticle",
          "headline": "JSON fixture",
          "articleBody": "{body}"
        }}</script></head><body><article><p>Short teaser.</p></article></body></html>'''
        outcome = enrich_publication(self.store, article_id, fetcher=FakeFetcher([response(markup)]))
        self.assertEqual(outcome.reason, 'html_full_text')
        full = self.records(article_id, 'full_text', 'html')[0]
        self.assertEqual(full['content_level'], 'L3')
        self.assertTrue(full['text_content'].startswith('Fictional JSON-LD article body'))

    def test_labelled_summary_only_is_l2(self):
        article_id = self.article('')
        markup = '''<html><body><article>
        <section><h2>Key findings</h2>
        <ul><li>The fictional actor used a valid account.</li><li>The affected service was isolated quickly.</li></ul></section>
        <p>Short introduction to the controlled fixture.</p></article></body></html>'''
        outcome = enrich_publication(self.store, article_id, fetcher=FakeFetcher([response(markup)]))
        self.assertEqual(outcome.status, 'completed')
        self.assertEqual(outcome.reason, 'html_partial_text')
        data = self.store.article_content(article_id)
        self.assertEqual(data['content_level'], 'L2')
        summary = self.records(article_id, 'summary', 'html')[0]
        self.assertEqual(summary['content_level'], 'L2')
        self.assertIn('The fictional actor used a valid account.', summary['text_content'])
        full = self.records(article_id, 'full_text', 'html')[0]
        self.assertIn('- The fictional actor used a valid account.', full['text_content'])

    def test_missing_feed_snippet_uses_introductory_excerpt(self):
        article_id = self.article('')
        markup = '''<html><body><article><h1>Fixture title</h1>
        <p>First introductory paragraph for the controlled extraction fixture.</p>
        <p>Second paragraph that provides additional context for the excerpt.</p>
        </article></body></html>'''
        outcome = enrich_publication(self.store, article_id, fetcher=FakeFetcher([response(markup)]))
        self.assertEqual(outcome.status, 'completed')
        snippet = self.records(article_id, 'snippet', 'html')[0]
        self.assertEqual(snippet['content_level'], 'L1')
        self.assertEqual(snippet['extractor_version'], 'html-excerpt-v1')
        self.assertTrue(snippet['text_content'].startswith('First introductory paragraph'))

    def test_cache_ttl_and_conditional_revalidation(self):
        article_id = self.article('')
        first = FakeFetcher([response(full_article_html(), headers={'etag': '"v1"', 'last-modified': 'Wed, 01 Jan 2026 00:00:00 GMT'})])
        enrich_publication(self.store, article_id, fetcher=first)
        self.assertEqual(len(first.calls), 1)

        second = FakeFetcher([])
        outcome = enrich_publication(self.store, article_id, fetcher=second)
        self.assertEqual(outcome.reason, 'cached')
        self.assertEqual(second.calls, [])

        third = FakeFetcher([not_modified(headers={'etag': '"v1"'})])
        outcome = enrich_publication(self.store, article_id, options=ExtractionOptions(force_refresh=True), fetcher=third)
        self.assertEqual(outcome.reason, 'cached_revalidated')
        self.assertEqual(third.calls[0][1]['conditional']['etag'], '"v1"')
        self.assertEqual(len(self.records(article_id, 'full_text', 'html')), 1)
        self.assertEqual(len(self.records(article_id, 'snippet', 'feed')), 1)

    def test_expired_cache_is_revalidated_conditionally(self):
        article_id = self.article('')
        headers = {'etag': '"v1"', 'last-modified': 'Wed, 01 Jan 2026 00:00:00 GMT'}
        enrich_publication(self.store, article_id, fetcher=FakeFetcher([response(full_article_html(), headers=headers)]))
        with self.store.db() as connection:
            connection.execute("UPDATE publication_fetch_cache SET fetched_at='2025-01-01T00:00:00+00:00' WHERE article_id=?", (article_id,))

        refreshed = FakeFetcher([not_modified(headers={'etag': '"v1"'})])
        outcome = enrich_publication(self.store, article_id, fetcher=refreshed)
        self.assertEqual(outcome.reason, 'cached_revalidated')
        self.assertEqual(refreshed.calls[0][1]['conditional']['etag'], '"v1"')
        self.assertEqual(refreshed.calls[0][1]['conditional']['modified'], 'Wed, 01 Jan 2026 00:00:00 GMT')
        self.assertEqual(len(self.records(article_id, 'full_text', 'html')), 1)

    def test_rate_limit_is_respected_across_jobs(self):
        article_id = self.article('Feed preview')
        limited = FetchResult(False, 429, URL, {'retry-after': '120', 'content-type': 'text/html'}, reason='rate_limited', restricted=True, retry_after=120)
        outcome = enrich_publication(self.store, article_id, fetcher=FakeFetcher([limited]))
        self.assertEqual(outcome.status, 'restricted')
        self.assertEqual(outcome.reason, 'rate_limited')

        second = FakeFetcher([])
        outcome = enrich_publication(self.store, article_id, fetcher=second)
        self.assertEqual(outcome.reason, 'rate_limited')
        self.assertEqual(second.calls, [])
        cache = self.store.fetch_cache(article_id, URL)
        self.assertEqual(cache['retry_after'], 120.0)
        self.assertEqual(self.records(article_id, 'snippet', 'feed')[0]['content_level'], 'L1')

    def test_unsupported_content_type_keeps_feed_content(self):
        article_id = self.article('Feed preview')
        result = FetchResult(True, 200, URL, {'content-type': 'application/zip'}, b'PK\x03\x04', reason='ok')
        outcome = enrich_publication(self.store, article_id, fetcher=FakeFetcher([result]))
        self.assertEqual(outcome.status, 'unsupported')
        self.assertEqual(outcome.reason, 'unsupported_content_type')
        self.assertEqual(self.records(article_id, 'full_text'), [])
        self.assertTrue(self.records(article_id, 'snippet', 'feed'))
        self.assertEqual(self.store.fetch_cache(article_id, URL)['status'], 'unsupported')

    def test_invalid_url_is_rejected_before_any_fetch(self):
        article_id = self.article('Feed preview', url='ftp://example.com/story')
        fake = FakeFetcher([])
        outcome = enrich_publication(self.store, article_id, fetcher=fake)
        self.assertEqual(outcome.status, 'restricted')
        self.assertEqual(outcome.reason, 'invalid_scheme')
        self.assertEqual(fake.calls, [])

    def test_malicious_html_is_never_rendered_or_included(self):
        document = parse_html('''<html><body><article><h1>Safe heading</h1>
        <p>Safe paragraph for the controlled fixture.</p>
        <script>alert('xss')</script><style>body{background:red}</style>
        <img src=x onerror="alert('xss')"><iframe src="https://evil.example"></iframe>
        </article></body></html>''', URL)
        self.assertIn('Safe paragraph', document.text)
        self.assertNotIn('alert', document.text)
        self.assertNotIn('background:red', document.text)

    def test_explicit_feed_full_text_is_retained_when_html_is_restricted(self):
        body = ' '.join(['Fictional feed sentence for extraction coverage.'] * 80)
        article_id = self.article(body, full_content=True)
        forbidden = FetchResult(False, 403, URL, {'content-type': 'text/html'}, reason='access_forbidden', restricted=True)
        outcome = enrich_publication(self.store, article_id, fetcher=FakeFetcher([forbidden]))
        self.assertEqual(outcome.status, 'restricted')
        data = self.store.article_content(article_id)
        self.assertEqual(data['content_level'], 'L3')
        feed = self.records(article_id, 'full_text', 'feed')[0]
        self.assertEqual(feed['extractor_version'], 'feed-fulltext-v2')
        self.assertEqual(self.records(article_id, 'snippet', 'feed')[0]['content_level'], 'L1')

    def test_long_feed_description_is_not_classified_as_full_text(self):
        body = ' '.join(['A long publisher description is still only a snippet.'] * 80)
        article_id = self.article(body)
        forbidden = FetchResult(False, 403, URL, {'content-type': 'text/html'}, reason='access_forbidden', restricted=True)
        outcome = enrich_publication(self.store, article_id, fetcher=FakeFetcher([forbidden]))
        self.assertEqual(outcome.status, 'restricted')
        self.assertEqual(self.records(article_id, 'full_text'), [])
        self.assertEqual(self.store.article_content(article_id)['content_level'], 'L1')

    def test_legacy_feed_content_is_not_reclassified_as_full_text(self):
        body = ' '.join(['Legacy feed sentence that must remain a snippet.'] * 80)
        article_id = self.article(body)
        with self.store.db() as connection:
            connection.execute('UPDATE articles SET body=? WHERE id=?', (body, article_id))
            connection.execute("UPDATE publication_content SET extractor_version='legacy-feed-v0' WHERE article_id=? AND content_type='snippet'", (article_id,))
        forbidden = FetchResult(False, 403, URL, {'content-type': 'text/html'}, reason='access_forbidden', restricted=True)
        enrich_publication(self.store, article_id, fetcher=FakeFetcher([forbidden]))
        self.assertEqual(self.records(article_id, 'full_text'), [])


if __name__ == '__main__':
    unittest.main()
