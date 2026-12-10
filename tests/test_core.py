import tempfile
import unittest
from pathlib import Path
from core import Store, parse_feed, canonical_url, validate_public, extract, now, export_story

RSS=b'''<rss version="2.0"><channel><title>Test</title><item><title>Fictional gateway vulnerability CVE-2099-1234</title><link>https://example.com/post?utm_source=rss</link><description><![CDATA[<p>Test excerpt</p><script>not executable</script>]]></description><pubDate>Tue, 08 Dec 2026 10:30:00 GMT</pubDate></item></channel></rss>'''
ATOM=b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Fictional test</title><link href="https://example.com/atom"/><updated>2026-12-08T09:00:00Z</updated><summary>Excerpt</summary></entry></feed>'''
FULLRSS=b'''<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><title>Test</title><item><title>Fictional full article</title><link>https://example.com/full</link><description>Short teaser</description><content:encoded><![CDATA[<p>Full publisher body for the controlled fixture.</p>]]></content:encoded><pubDate>Tue, 08 Dec 2026 10:30:00 GMT</pubDate></item></channel></rss>'''

class TestCore(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=Store(Path(self.temp.name)/'test.db')
        self.s1=self.store.add_source({'name':'A','url':'https://example.com/feed','reliability':'F'});self.s2=self.store.add_source({'name':'B','url':'https://example.org/feed','reliability':'F'})
    def tearDown(self):self.temp.cleanup()
    def test_parse(self):
        a=list(parse_feed(RSS,'https://example.com'))[0];self.assertEqual(a['url'],'https://example.com/post'); self.assertEqual(a['text'],'Test excerpt');self.assertIn('2026-12-08',a['published']);self.assertFalse(a['full_content']);self.assertEqual(list(parse_feed(ATOM,'https://example.com'))[0]['url'],'https://example.com/atom');self.assertFalse(list(parse_feed(ATOM,'https://example.com'))[0]['full_content']);self.assertEqual(extract(a['title']),['CVE-2099-1234'])
    def test_parse_marks_explicit_full_content_only(self):
        a=list(parse_feed(FULLRSS,'https://example.com'))[0];self.assertTrue(a['full_content']);self.assertEqual(a['text'],'Full publisher body for the controlled fixture.');self.assertNotIn('Short teaser',a['text'])
    def test_dedup_clusters_preserve_provenance(self):
        a=list(parse_feed(RSS,'https://example.com'))[0];self.assertEqual(self.store.ingest(self.s1,[a]),1);self.assertEqual(self.store.ingest(self.s1,[a]),0);b=dict(a,url='https://example.org/second'); self.store.ingest(self.s2,[b]);result=self.store.stories('CVE-2099-1234');self.assertEqual(len(result),1);self.assertEqual(result[0]['article_count'],2);self.assertEqual(result[0]['publisher_count'],2);self.assertEqual(len(self.store.detail(result[0]['id'])['articles']),2)
    def test_distinct_cves_are_not_merged_by_boilerplate_body(self):
        body='This CVE was assigned by the same vendor. Boilerplate body.'
        self.store.ingest(self.s1,[{'title':'Chromium CVE-2099-1111: Use after free in DOM.','url':'https://example.com/a','text':body,'published':now()}])
        self.store.ingest(self.s1,[{'title':'Chromium CVE-2099-2222: Use after free in SVG.','url':'https://example.com/b','text':body,'published':now()}])
        self.assertEqual(len(self.store.stories()),2)

    def test_search_research_evidence_export(self):
        self.store.ingest(self.s1,list(parse_feed(RSS,'https://example.com')));s=self.store.stories('gateway')[0];sid=s['id'];a=self.store.detail(sid)['articles'][0];self.store.update_story(sid,{'status':'reviewed','notes':'Analyst note','pinned':True});self.store.add_evidence(sid,{'claim':'Fictional claim','article_id':a['id'],'assessment':'Unverified'});self.assertEqual(len(self.store.stories(pinned=True)),1);self.assertEqual(len(self.store.stories(category='Vulnerability')),1);self.assertIn('Fictional claim',export_story(self.store.detail(sid)));self.assertIn('Analyst note',export_story(self.store.detail(sid)))
    def test_split(self):
        a=list(parse_feed(RSS,'https://example.com'))[0];self.store.ingest(self.s1,[a]);self.store.ingest(self.s2,[dict(a,url='https://example.org/other')]);s=self.store.stories()[0];self.store.split(s['id'],self.store.detail(s['id'])['articles'][1]['id']);self.assertEqual(len(self.store.stories()),2)
    def test_security(self):
        with self.assertRaises(ValueError):canonical_url('javascript:alert(1)')
        with self.assertRaises(ValueError):validate_public('http://127.0.0.1/feed')
        with self.assertRaises(ValueError):list(parse_feed(b'<!DOCTYPE rss [<!ENTITY z "x">]><rss/>','https://example.com'))
    def test_demo(self):
        self.store.demo();self.store.demo();s=self.store.stories();self.assertEqual(len(s),3);self.assertTrue(all(x['demo'] for x in s));self.assertEqual(sum(x['article_count'] for x in s),4)

if __name__=='__main__':unittest.main()
