import tempfile
import unittest
from pathlib import Path
from core import Store

class TestRankingPagination(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.temp.name)/'pages.db')
        self.src=self.store.add_source({'name':'A','url':'https://a.example/feed','reliability':'B'})
    def tearDown(self):self.temp.cleanup()
    def add(self,title,body,slug):
        self.store.ingest(self.src,[{'title':title,'url':'https://x.example/'+slug,'text':body,'published':None}])
    def titles(self,query,**kw):return [r['title'] for r in self.store.stories(query,**kw)]

    def test_relevance_orders_short_exact_match_first(self):
        self.add('Short record','quokka','a')
        self.add('Long record','quokka '+'filler '*300,'b')
        self.assertEqual(self.titles('quokka')[0],'Short record')

    def test_pinned_events_remain_first(self):
        self.add('Short record','quokka','c')
        self.add('Long record','quokka '+'filler '*300,'d')
        long_id=next(r['id'] for r in self.store.stories('quokka') if r['title']=='Long record')
        self.store.update_story(long_id,{'pinned':True})
        self.assertEqual(self.titles('quokka')[0],'Long record')

    def test_total_and_pages_do_not_overlap(self):
        for name in ('alpha','bravo','charlie','delta','echo'):
            self.add('Quokka '+name,'quokka','p-'+name)
        self.assertEqual(self.store.story_total('quokka'),5)
        pages=[self.store.stories('quokka',limit=2,offset=n) for n in (0,2,4)]
        self.assertEqual([len(p) for p in pages],[2,2,1])
        ids=[r['id'] for p in pages for r in p]
        self.assertEqual(len(set(ids)),5)
        self.assertEqual(set(ids),{r['id'] for r in self.store.stories('quokka')})

    def test_total_respects_filters(self):
        self.add('Grid incident','Energy utility hit by ransomware.','e1')
        self.add('Other incident','A different event.','e2')
        self.assertEqual(self.store.story_total('',category='Energy'),1)
        self.assertEqual(self.store.story_total('',status='new'),2)
        sid=self.store.stories('')[0]['id']
        self.store.update_story(sid,{'status':'reviewed'})
        self.assertEqual(self.store.story_total('',status='reviewed'),1)

    def test_listing_without_query_paginates(self):
        for n in range(4):self.add(f'Record {n}','Body '+str(n),f'n{n}')
        first=self.store.stories('',limit=2)
        second=self.store.stories('',limit=2,offset=2)
        self.assertEqual(len(first),2)
        self.assertEqual(len(second),2)
        self.assertFalse({r['id'] for r in first}&{r['id'] for r in second})
        self.assertEqual(self.store.story_total(),4)

if __name__=='__main__':unittest.main()
