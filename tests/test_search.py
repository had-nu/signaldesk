import json
import tempfile
import unittest
from pathlib import Path
from core import Store, categories
from extraction.models import ContentRecord

class TestSearch(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.temp.name)/'search.db')
        self.a=self.store.add_source({'name':'A','url':'https://a.example/feed','reliability':'B'})
        self.b=self.store.add_source({'name':'B','url':'https://b.example/feed','reliability':'C'})
    def tearDown(self):self.temp.cleanup()
    def add(self,title,body,slug,src=None,published=None):
        self.store.ingest(src or self.a,[{'title':title,'url':'https://x.example/'+slug,'text':body,'published':published}])
    def titles(self,query,**kw):return [r['title'] for r in self.store.stories(query,**kw)]

    def test_prefix_matches_inflection(self):
        self.add('Ransomware attacks hospitals','Ransomware attacks hit hospitals.','a1')
        self.add('Ransomware attack hits bank','A ransomware attack hit a bank.','a2')
        self.assertEqual(len(self.titles('ransomware attack')),2)

    def test_query_stop_words_are_ignored(self):
        self.add('Patch released for flaw','Vendor released a patch for the flaw.','b1')
        self.add('Vendor issues patch','Vendor issued a patch for a flaw.','b2')
        self.assertEqual(len(self.titles('the patch')),2)

    def test_query_without_searchable_terms_returns_nothing(self):
        self.add('Some event','Body text.','c1')
        self.assertEqual(self.titles('&&&'),[])
        self.assertEqual(self.titles('the and of'),[])

    def test_single_letter_tokens_do_not_match_unrelated_events(self):
        self.add('C++ library flaw','A flaw in a C++ library.','d1')
        self.add('Plan C fallback','Plan C is a fallback option.','d2')
        self.assertEqual(self.titles('C++'),[])

    def test_identifiers_are_matched_exactly(self):
        self.add('CVE-2024-1234 gateway','Advisory for CVE-2024-1234 in a gateway.','e1')
        self.add('CVE-2024-12345 router','Advisory for CVE-2024-12345 in a router.','e2')
        self.assertEqual(self.titles('CVE-2024-1234'),['CVE-2024-1234 gateway'])

    def test_attck_identifier(self):
        self.add('Actor technique','The group used ATT&CK technique T1566.001.','f1')
        self.assertEqual(len(self.titles('ATT&CK')),1)
        self.assertEqual(len(self.titles('T1566.001')),1)

    def test_all_terms_are_honoured_beyond_twenty(self):
        common='alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november oscar papa quebec romeo sierra tango uniform'
        self.add('First record',common+' zulu','g1')
        self.add('Second record',common+' victor','g2')
        self.assertEqual(self.titles(common+' zulu'),['First record'])

    def test_search_terms_must_share_one_publication(self):
        # Documented limitation: AND is evaluated per publication, not per event.
        self.store.ingest(self.a,[{'title':'Regional incident','url':'https://x.example/same','text':'Ransomware disrupted services.','published':None}])
        self.store.ingest(self.b,[{'title':'Regional incident','url':'https://x.example/same','text':'Hospitals reported outages.','published':None}])
        self.assertEqual(self.titles('ransomware'),['Regional incident'])
        self.assertEqual(self.titles('hospitals'),['Regional incident'])
        self.assertEqual(self.titles('ransomware hospitals'),[])

    def test_categories_use_word_boundaries(self):
        self.assertEqual(categories('We dispatch the advisory to partners.'),['General'])
        self.assertEqual(categories('A patchwork of controls remains.'),['General'])
        self.assertEqual(categories('Fedora users report an issue.'),['General'])
        self.assertEqual(categories('Scampi recipe for analysts.'),['General'])

    def test_categories_still_detect_expected_topics(self):
        self.assertIn('Ransomware',categories('Ransomware attack'))
        self.assertIn('Vulnerability',categories('CVE-2024-1234 flaw'))
        self.assertIn('Vulnerability',categories('zero-day exploit'))
        self.assertIn('Regulation',categories('NIS2 compliance'))
        self.assertIn('Supply Chain',categories('supply-chain compromise'))
        self.assertIn('Geopolitics',categories('nation-state espionage'))

    def test_category_filter_is_canonical_and_wildcard_safe(self):
        self.add('Grid incident','Energy utility hit by ransomware.','h1')
        self.assertEqual(self.titles('',category='energy'),['Grid incident'])
        with self.assertRaises(ValueError):self.store.stories('',category='%')
        with self.assertRaises(ValueError):self.store.stories('',category='Bogus')

    def test_status_filter_is_validated(self):
        with self.assertRaises(ValueError):self.store.stories('',status='bogus')

    def test_fts_tracks_article_updates(self):
        self.add('Mutable record','The zebra keyword appears here.','i1')
        with self.store.db() as c:
            c.execute("UPDATE articles SET body='The quokka keyword appears here.' WHERE url='https://x.example/i1'")
        self.assertEqual(self.titles('zebra'),[])
        self.assertEqual(self.titles('quokka'),['Mutable record'])

    def test_recategorize_repairs_legacy_rows(self):
        self.add('Legacy record','Fedora users report an issue.','j1')
        with self.store.db() as c:
            c.execute("UPDATE articles SET categories='[\"Regulation\"]' WHERE url='https://x.example/j1'")
        self.assertEqual(self.store.recategorize(),1)
        with self.store.db() as c:
            self.assertEqual(json.loads(c.execute("SELECT categories FROM articles WHERE url='https://x.example/j1'").fetchone()[0]),['General'])

    def article_id(self):
        return self.store.detail(self.store.stories()[0]['id'])['articles'][0]['id']

    def add_content(self,ctype,fmt,level,text,status='completed',suffix='doc'):
        return self.store.add_content(self.article_id(),ContentRecord(ctype,fmt,level,text,'https://x.example/'+suffix,status=status))

    def test_pdf_text_is_searchable_with_page_and_publication(self):
        self.add('Regional operations','A feed preview without the campaign name.','k1')
        self.add_content('pdf','pdf','L3','[Page 1]\nScope and summary.\n[Page 4]\nThe cryptojack campaign disrupted billing systems.',suffix='report.pdf')
        results=self.store.stories('cryptojack')
        self.assertEqual(len(results),1)
        self.assertEqual(self.store.story_total('cryptojack'),1)
        match=results[0]['match']
        self.assertEqual(match['content_type'],'pdf')
        self.assertEqual(match['label'],'PDF document')
        self.assertEqual(match['content_level'],'L3')
        self.assertEqual(match['page'],4)
        self.assertEqual(match['publication'],'A')
        self.assertEqual(match['title'],'Regional operations')

    def test_restricted_content_is_not_searchable(self):
        self.add('Metered report','Public preview only.','l1')
        self.add_content('full_text','html','L2','The hidden quokka passage must not surface.',status='restricted',suffix='metered')
        self.assertEqual(self.titles('quokka'),[])
        self.assertEqual(self.store.story_total('quokka'),0)

    def test_content_search_index_tracks_updates(self):
        self.add('Mutable extraction','Feed preview.','m1')
        self.add_content('full_text','html','L2','The quokka paragraph is current.',suffix='live')
        self.assertEqual(self.titles('quokka'),['Mutable extraction'])
        with self.store.db() as c:
            c.execute("UPDATE publication_content SET text_content='The wombat paragraph is current.' WHERE origin_url='https://x.example/live'")
        self.assertEqual(self.titles('quokka'),[])
        self.assertEqual(self.titles('wombat'),['Mutable extraction'])
        self.assertEqual(self.store.stories('wombat')[0]['match']['label'],'Full text')

    def test_feed_title_match_is_reported_as_feed_content(self):
        self.add('Zebra intrusion affects logistics','Body without the animal name.','n1')
        results=self.store.stories('zebra')
        self.assertEqual(len(results),1)
        self.assertEqual(results[0]['match']['content_type'],'feed')
        self.assertEqual(results[0]['match']['label'],'Feed content')

    def test_terms_can_span_content_documents_within_one_publication(self):
        self.add('Energy operations','The energy supplier published a feed preview.','o1')
        self.add_content('full_text','html','L3','The extracted page describes the ransomware encryption step.',suffix='energy-page')
        self.assertEqual(self.titles('energy ransomware'),['Energy operations'])
        self.assertEqual(self.store.stories('energy ransomware')[0]['match']['content_type'],'full_text')

    def test_content_match_retains_publication_association(self):
        self.store.ingest(self.a,[{'title':'Shared event','url':'https://x.example/shared','text':'First feed account.','published':None}])
        self.store.ingest(self.b,[{'title':'Shared event','url':'https://x.example/shared','text':'Second feed account.','published':None}])
        detail=self.store.detail(self.store.stories()[0]['id'])
        target=next(article for article in detail['articles'] if article['source_id']==self.b)
        self.store.add_content(target['id'],ContentRecord('pdf','pdf','L3','The narwhal indicator appears in the attached report.','https://x.example/shared.pdf'))
        results=self.store.stories('narwhal')
        self.assertEqual(len(results),1)
        self.assertEqual(results[0]['match']['article_id'],target['id'])
        self.assertEqual(results[0]['match']['publication'],'B')

if __name__=='__main__':unittest.main()
