import json
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from core import Store
from signaldesk import handler
from extraction.jobs import ExtractionRunner, preserve_feed_content

class TestAPI(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'db.sqlite');self.store.demo()
        self.server=ThreadingHTTPServer(('127.0.0.1',0),None);self.port=self.server.server_address[1];self.server.RequestHandlerClass=handler(self.store,self.port,ExtractionRunner(self.store,extractor=preserve_feed_content));self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.base=f'http://127.0.0.1:{self.port}'
    def tearDown(self):self.server.shutdown();self.server.server_close();self.thread.join();self.tmp.cleanup()
    def request(self,path,data=None,headers=None):
        req=urllib.request.Request(self.base+path,data=json.dumps(data).encode() if data is not None else None,headers=({'Content-Type':'application/json'} if data is not None else {}) | (headers or {}))
        with urllib.request.urlopen(req,timeout=5) as resp:return resp.read(),resp.headers
    def get(self,path):return json.loads(self.request(path)[0])
    def post(self,path,data):return json.loads(self.request(path,data)[0])
    def test_complete_workflow(self):
        self.assertIn(b'SignalDesk CTI',self.request('/')[0]); self.assertIn(b'openDetail',self.request('/app.js')[0]);self.assertEqual(self.get('/api/status')['metrics']['events'],3)
        icon,headers=self.request('/icon.png');self.assertEqual(headers['Content-Type'],'image/png');self.assertTrue(icon.startswith(b'\x89PNG'))
        results=self.get('/api/stories?q=CVE-2099-1234');self.assertEqual(len(results),1);sid=results[0]['id'];detail=self.get(f'/api/story/{sid}');self.assertEqual(len(detail['articles']),2)
        self.post(f'/api/story/{sid}',{'notes':'Analyst note','pinned':True,'status':'reading'});self.post(f'/api/story/{sid}/evidence',{'claim':'Example claim','article_id':detail['articles'][0]['id'],'assessment':'Unverified'});self.assertEqual(len(self.get('/api/stories?pinned=1')),1);self.assertEqual(self.get(f'/api/story/{sid}')['notes'],'Analyst note');self.assertIn(b'Example claim',self.request(f'/api/story/{sid}/export')[0])
        self.post('/api/watches',{'name':'Energy','query':'energy ransomware','priority':'High'});self.assertEqual(self.get('/api/watches')[0]['matches'],1)
        self.post('/api/sources',{'name':'Example Research','url':'https://example.com/feed','kind':'Other','reliability':'F'});s=next(x for x in self.get('/api/sources') if x['name']=='Example Research');self.post(f'/api/source/{s["id"]}',{'reliability':'B','notes':'Reviewed','enabled':False});self.assertIn(b'Example Research',self.request('/api/export/sources')[0]); self.assertEqual(next(x for x in self.get('/api/sources') if x['id']==s['id'])['reliability'],'B')
        with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/demo',{},headers={'Origin':'https://example.org'});self.assertEqual(e.exception.code,403)

    def test_pagination_total_and_errors(self):
        body,headers=self.request('/api/stories?limit=2');self.assertEqual(len(json.loads(body)),2);self.assertEqual(headers['X-Total-Count'],'3')
        body,headers=self.request('/api/stories?limit=2&offset=2');self.assertEqual(len(json.loads(body)),1)
        with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/stories?limit=abc');self.assertEqual(e.exception.code,400)

    def test_selection_resolves_filtered_events_across_pagination(self):
        selection=self.get('/api/stories/selection?limit=2')
        self.assertEqual(selection['total'],3)
        self.assertEqual(selection['events'],2)
        self.assertEqual(selection['limit'],2)
        self.assertTrue(selection['truncated'])
        self.assertEqual(selection['publications'],sum(item['article_count'] for item in selection['items']))
        self.assertEqual(len({item['id'] for item in selection['items']}),2)
        self.assertTrue(all(item['title'] for item in selection['items']))
        full=self.get('/api/stories/selection?limit=999')
        self.assertEqual(full['limit'],200)
        self.assertEqual(full['events'],3)
        self.assertEqual(full['publications'],4)
        self.assertFalse(full['truncated'])
        filtered=self.get('/api/stories/selection?q=CVE-2099-1234')
        self.assertEqual(filtered['events'],1)
        self.assertEqual(filtered['publications'],2)
        with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/stories/selection?category=Bogus')
        self.assertEqual(e.exception.code,400)
        with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/stories/selection?limit=abc')
        self.assertEqual(e.exception.code,400)

    def test_bulk_extraction_uses_the_selection_snapshot(self):
        import time
        selection=self.get('/api/stories/selection')
        story_ids=[item['id'] for item in selection['items']]
        job=self.post('/api/extraction/jobs',{'story_ids':story_ids})
        self.assertEqual(job['progress']['total'],selection['publications'])
        for _ in range(100):
            job=self.get('/api/extraction/jobs/'+job['job_id'])
            if job['state'] in ('completed','failed','cancelled'):break
            time.sleep(.02)
        self.assertEqual(job['state'],'completed')
        self.assertEqual(job['progress']['completed'],selection['publications'])
        self.assertEqual(len(job['items']),selection['publications'])
        self.assertTrue(all(item['publisher'] for item in job['items']))

    def test_refresh_mocked_feed(self):
        import time
        self.post('/api/sources',{'name':'Fixture','url':'https://example.com/feed','kind':'Test','reliability':'F'})
        fixture=b'<rss><channel><item><title>Test refresh: supply chain update</title><link>https://example.com/fresh</link><description>Fixture only</description></item></channel></rss>'
        with patch('core.fetch',return_value=(fixture,'test','')):
            self.assertTrue(self.post('/api/refresh',{})['started'])
            for _ in range(40):
                if not self.get('/api/status')['refresh']['running']:break
                time.sleep(.05)
            self.assertEqual(len(self.get('/api/stories?q=supply+chain')),1);s=next(x for x in self.get('/api/sources') if x['name']=='Fixture');self.assertTrue(s['last_success']);self.assertIsNone(s['error'])

    def test_extraction_job_and_content(self):
        import time
        story_id=self.get('/api/stories')[0]['id']
        job=self.post('/api/extraction/jobs',{'story_ids':[story_id]})
        self.assertTrue(job['job_id'].startswith('JOB-'))
        for _ in range(100):
            job=self.get('/api/extraction/jobs/'+job['job_id'])
            if job['state'] in ('completed','failed','cancelled'):break
            time.sleep(.02)
        self.assertEqual(job['state'],'completed')
        progress=job['progress']
        self.assertEqual(progress['total'],sum(progress[key] for key in ('completed','restricted','failed','unsupported','cancelled','pending','extracting')))
        detail=self.get(f'/api/story/{story_id}')
        article=detail['articles'][0]
        self.assertEqual(article['content_level'],'L1')
        content=self.get(f'/api/article/{article["id"]}/content')
        self.assertEqual(content['content_level'],'L1')
        self.assertTrue(content['contents'][0]['text_content'])
        self.assertEqual(content['contents'][0]['word_count'],len(content['contents'][0]['text_content'].split()))
        single=self.post(f'/api/article/{article["id"]}/extract',{})
        self.assertTrue(single['job_id'].startswith('JOB-'))
        for _ in range(100):
            single=self.get('/api/extraction/jobs/'+single['job_id'])
            if single['state'] in ('completed','failed','cancelled'):break
            time.sleep(.02)
        cancelled=self.post(f'/api/extraction/jobs/{single["job_id"]}/cancel',{})
        self.assertIn(cancelled['state'],('cancelled','completed'))

    def test_search_reports_enriched_content_match(self):
        from extraction.models import ContentRecord
        story_id=self.get('/api/stories')[0]['id']
        detail=self.get(f'/api/story/{story_id}')
        article_id=detail['articles'][0]['id']
        self.store.add_content(article_id,ContentRecord('full_text','html','L2','The krakenmarker passage was extracted from the public page.','https://example.com/api-enriched'))
        results=self.get('/api/stories?q=krakenmarker')
        self.assertEqual(len(results),1)
        self.assertEqual(results[0]['id'],story_id)
        self.assertEqual(results[0]['match']['content_type'],'full_text')
        self.assertEqual(results[0]['match']['label'],'Full text')
        self.assertEqual(results[0]['match']['content_level'],'L2')

    def test_collection_export_endpoint(self):
        story_id=self.get('/api/stories')[0]['id']
        detail=self.get(f'/api/story/{story_id}')
        body,headers=self.request('/api/export/collection',{'title':'API collection','story_ids':[story_id],'content_mode':'best_available','include_source_register':True})
        text=body.decode()
        self.assertEqual(headers['Content-Type'],'text/markdown; charset=utf-8')
        self.assertIn('attachment; filename="signaldesk-collection-api-collection-',headers['Content-Disposition'])
        self.assertTrue(headers['X-Collection-ID'].startswith('COL-'))
        self.assertIn('# Intelligence Collection',text)
        self.assertIn(f'EVT-{story_id:06d}',text)
        self.assertIn(f'PUB-{detail["articles"][0]["id"]:06d}',text)
        self.assertIn('## 4. Source register',text)
        with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/export/collection',{'story_ids':[]})
        self.assertEqual(e.exception.code,400)
        self.assertIn('No events selected',e.exception.read().decode())

if __name__=='__main__':unittest.main()
