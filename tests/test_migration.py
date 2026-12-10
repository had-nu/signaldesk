import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from core import CACHE_SCHEMA, EXTRACTION_SCHEMA, SCHEMA, SEARCH_SCHEMA, Store


class TestMigration(unittest.TestCase):
    def test_legacy_database_is_migrated_without_data_loss(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'legacy.db'
            body = 'Legacy feed body about zebra.'
            with sqlite3.connect(path) as connection:
                connection.executescript(SCHEMA)
                connection.execute("INSERT INTO sources(id,name,url,kind) VALUES(1,'Legacy','https://example.com/feed','Media')")
                connection.execute("INSERT INTO stories(id,title,created,updated) VALUES(7,'Legacy event','2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00')")
                connection.execute("INSERT INTO articles(id,source_id,story_id,title,url,body,published,collected,hash,entities,categories,reason) VALUES(9,1,7,'Legacy article','https://example.com/a',?,?,?,?,?,?,?)", (body, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00', 'legacy-hash', '[]', '["General"]', 'New candidate'))

            store = Store(path)
            with store.db() as connection:
                self.assertEqual(connection.execute('PRAGMA user_version').fetchone()[0], 4)
                self.assertEqual(connection.execute('SELECT count(*) FROM articles').fetchone()[0], 1)
                row = connection.execute('SELECT * FROM publication_content WHERE article_id=9').fetchone()
                self.assertEqual(row['content_type'], 'snippet')
                self.assertEqual(row['content_level'], 'L1')
                self.assertEqual(row['status'], 'completed')
                self.assertEqual(row['text_content'], body)
                self.assertEqual(row['content_hash'], hashlib.sha256(body.encode()).hexdigest())
                self.assertEqual(row['word_count'], 5)
                self.assertEqual(row['extractor_version'], 'legacy-feed-v0')
            self.assertEqual(store.stories('zebra')[0]['id'], 7)

            # The migration must be safe to execute repeatedly.
            second = Store(path)
            with second.db() as connection:
                self.assertEqual(connection.execute('PRAGMA user_version').fetchone()[0], 4)
                self.assertEqual(connection.execute('SELECT count(*) FROM publication_content').fetchone()[0], 1)

    def test_version_one_database_gains_the_fetch_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'v1.db'
            with sqlite3.connect(path) as connection:
                connection.executescript(SCHEMA)
                for statement in EXTRACTION_SCHEMA:
                    connection.execute(statement)
                connection.execute('PRAGMA user_version=1')
                connection.execute("INSERT INTO sources(id,name,url,kind) VALUES(1,'Legacy','https://example.com/feed','Media')")
                connection.execute("INSERT INTO stories(id,title,created,updated) VALUES(1,'Legacy event','2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00')")
                connection.execute("INSERT INTO articles(id,source_id,story_id,title,url,body,published,collected,hash,entities,categories,reason) VALUES(1,1,1,'Legacy article','https://example.com/a','Body',NULL,'2026-01-01T00:00:00+00:00','h','[]','[\"General\"]','r')")
                connection.execute("INSERT INTO publication_content(article_id,content_type,content_format,content_level,text_content,origin_url,retrieved_at,content_hash,word_count,extractor_version,status,error_reason,is_truncated,created_at) VALUES(1,'snippet','feed','L1','Body','https://example.com/a','2026-01-01T00:00:00+00:00','hash',1,'legacy-feed-v0','completed','',0,'2026-01-01T00:00:00+00:00')")

            store = Store(path)
            with store.db() as connection:
                self.assertEqual(connection.execute('PRAGMA user_version').fetchone()[0], 4)
                self.assertEqual(connection.execute('SELECT count(*) FROM publication_content').fetchone()[0], 1)
                self.assertEqual(connection.execute('SELECT count(*) FROM publication_fetch_cache').fetchone()[0], 0)
                columns = {row[1] for row in connection.execute('PRAGMA table_info(publication_fetch_cache)')}
                self.assertIn('documents_checked', columns)
            self.assertIsNone(store.fetch_cache(1, 'https://example.com/a'))
            store.record_fetch(1, 'https://example.com/a', 'completed', 'ok', etag='"v1"', content_type='text/html', documents_checked=True)
            cache = store.fetch_cache(1, 'https://example.com/a')
            self.assertEqual(cache['status'], 'completed')
            self.assertEqual(cache['etag'], '"v1"')
            self.assertEqual(cache['documents_checked'], 1)
            store.record_fetch(1, 'https://example.com/a', 'restricted', 'subscription_paywall')
            self.assertEqual(store.fetch_cache(1, 'https://example.com/a')['reason'], 'subscription_paywall')
            with self.assertRaises(ValueError):
                store.record_fetch(1, 'https://example.com/a', 'bogus')

    def test_version_two_database_backfills_the_content_search_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'v2.db'
            with sqlite3.connect(path) as connection:
                connection.executescript(SCHEMA)
                for statement in EXTRACTION_SCHEMA:
                    connection.execute(statement)
                for statement in CACHE_SCHEMA:
                    connection.execute(statement)
                connection.execute('PRAGMA user_version=2')
                connection.execute("INSERT INTO sources(id,name,url,kind) VALUES(1,'Legacy','https://example.com/feed','Media')")
                connection.execute("INSERT INTO stories(id,title,created,updated) VALUES(1,'Legacy event','2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00')")
                connection.execute("INSERT INTO articles(id,source_id,story_id,title,url,body,published,collected,hash,entities,categories,reason) VALUES(1,1,1,'Legacy article','https://example.com/a','Feed body',NULL,'2026-01-01T00:00:00+00:00','h','[]','[\"General\"]','r')")
                connection.execute("INSERT INTO publication_content(article_id,content_type,content_format,content_level,text_content,origin_url,retrieved_at,content_hash,word_count,extractor_version,status,error_reason,is_truncated,created_at) VALUES(1,'full_text','html','L3','A cached quokka analysis from before the migration.','https://example.com/a','2026-01-01T00:00:00+00:00','hash',8,'html-v1','completed','',0,'2026-01-01T00:00:00+00:00')")

            store = Store(path)
            with store.db() as connection:
                self.assertEqual(connection.execute('PRAGMA user_version').fetchone()[0], 4)
                self.assertEqual(connection.execute('SELECT count(*) FROM publication_content_fts').fetchone()[0], 1)
            result = store.stories('quokka')
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]['match']['content_type'], 'full_text')
            self.assertEqual(result[0]['match']['label'], 'Full text')

    def test_version_three_demotes_length_based_feed_full_text_and_tracks_document_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'v3.db'
            with sqlite3.connect(path) as connection:
                connection.executescript(SCHEMA)
                for statement in EXTRACTION_SCHEMA:
                    connection.execute(statement)
                for statement in CACHE_SCHEMA:
                    connection.execute(statement)
                for statement in SEARCH_SCHEMA:
                    connection.execute(statement)
                connection.execute('PRAGMA user_version=3')
                connection.execute("INSERT INTO sources(id,name,url,kind) VALUES(1,'Legacy','https://example.com/feed','Media')")
                connection.execute("INSERT INTO stories(id,title,created,updated) VALUES(1,'Legacy event','2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00')")
                connection.execute("INSERT INTO articles(id,source_id,story_id,title,url,body,published,collected,hash,entities,categories,reason) VALUES(1,1,1,'Legacy article','https://example.com/a','Long feed body',NULL,'2026-01-01T00:00:00+00:00','h','[]','[\"General\"]','r')")
                connection.execute("INSERT INTO publication_content(article_id,content_type,content_format,content_level,text_content,origin_url,retrieved_at,content_hash,word_count,extractor_version,status,error_reason,is_truncated,created_at) VALUES(1,'full_text','feed','L3','Long feed body','https://example.com/a','2026-01-01T00:00:00+00:00','hash',3,'feed-fulltext-v1','completed','',0,'2026-01-01T00:00:00+00:00')")
                connection.execute("INSERT INTO publication_content(article_id,content_type,content_format,content_level,text_content,origin_url,retrieved_at,content_hash,word_count,extractor_version,status,error_reason,is_truncated,created_at) VALUES(1,'full_text','html','L2','Potentially embedded subscriber text','https://example.com/a','2026-01-01T00:00:00+00:00','restricted-hash',4,'html-v1','restricted','subscription_paywall',0,'2026-01-01T00:00:00+00:00')")
                connection.execute("INSERT INTO publication_content(article_id,content_type,content_format,content_level,text_content,origin_url,retrieved_at,content_hash,word_count,extractor_version,status,error_reason,is_truncated,created_at) VALUES(1,'full_text','html','L3','Public article text','https://example.com/a','2026-01-01T00:00:00+00:00','public-hash',4,'html-v1','completed','',0,'2026-01-01T00:00:00+00:00')")
                connection.execute("INSERT INTO publication_fetch_cache(article_id,url,etag,last_modified,fetched_at,status,reason,retry_after,content_type) VALUES(1,'https://example.com/a','','','2026-01-01T00:00:00+00:00','completed','ok',0,'text/html')")

            store = Store(path)
            with store.db() as connection:
                self.assertEqual(connection.execute('PRAGMA user_version').fetchone()[0], 4)
                record = connection.execute("SELECT content_level,text_content FROM publication_content WHERE content_type='full_text' AND content_format='feed'").fetchone()
                self.assertEqual(record['content_level'], 'L2')
                self.assertEqual(record['text_content'], 'Long feed body')
                restricted = connection.execute("SELECT count(*) FROM publication_content WHERE content_type='full_text' AND content_format='html' AND status='restricted'").fetchone()[0]
                self.assertEqual(restricted, 0)
                public = connection.execute("SELECT count(*) FROM publication_content WHERE content_type='full_text' AND content_format='html' AND status='completed'").fetchone()[0]
                self.assertEqual(public, 1)
                cache = connection.execute('SELECT documents_checked FROM publication_fetch_cache WHERE article_id=1').fetchone()
                self.assertEqual(cache['documents_checked'], 0)

    def test_new_ingestion_creates_feed_snippet_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / 'new.db')
            source = store.add_source({'name': 'A', 'url': 'https://example.com/feed', 'reliability': 'B'})
            store.ingest(source, [{'title': 'New article', 'url': 'https://example.com/new', 'text': 'Feed body', 'published': None}])
            article = store.detail(store.stories()[0]['id'])['articles'][0]
            self.assertEqual(article['content_level'], 'L1')
            self.assertEqual(article['contents'][0]['content_type'], 'snippet')
            self.assertEqual(article['contents'][0]['content_format'], 'feed')
            self.assertEqual(article['contents'][0]['extractor_version'], 'feed-v1')

    def test_content_and_documents_are_validated_and_deduplicated(self):
        from extraction.models import ContentRecord, DocumentRecord
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / 'content.db')
            source = store.add_source({'name': 'A', 'url': 'https://example.com/feed', 'reliability': 'B'})
            store.ingest(source, [{'title': 'New article', 'url': 'https://example.com/new', 'text': 'Feed body', 'published': None}])
            article_id = store.detail(store.stories()[0]['id'])['articles'][0]['id']
            record = ContentRecord('summary', 'html', 'L2', 'Publisher summary', 'https://example.com/new')
            first = store.add_content(article_id, record)
            second = store.add_content(article_id, record)
            self.assertEqual(first, second)
            self.assertEqual(store.article_content(article_id)['content_level'], 'L2')
            with self.assertRaises(ValueError):
                store.add_content(article_id, ContentRecord('bogus', 'feed', 'L1', 'x', 'https://example.com/new'))

            document = DocumentRecord('https://example.com/report.pdf', title='Report', mime_type='application/pdf', file_hash='a' * 64, file_size=10, page_count=2, extraction_status='completed')
            doc_id = store.add_document(article_id, document)
            self.assertEqual(store.add_document(article_id, document), doc_id)
            self.assertEqual(store.article_content(article_id)['documents'][0]['title'], 'Report')
            with self.assertRaises(ValueError):
                store.add_document(article_id, DocumentRecord('https://example.com/report.pdf', file_hash='not-a-hash'))


if __name__ == '__main__':
    unittest.main()
