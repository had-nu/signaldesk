import json
import tempfile
import unittest
from pathlib import Path
from core import Store, categories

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

if __name__=='__main__':unittest.main()
