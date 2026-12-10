"""Local storage, safe RSS ingestion and explainable candidate clustering."""
import contextlib
import datetime as dt
import hashlib
import html
import ipaddress
import json
import re
import socket
import sqlite3
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import replace
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from extraction.models import TERMINAL_STATUSES, ContentRecord, DocumentRecord, best_level

UTC = dt.timezone.utc
MAX_BYTES = 4 * 1024 * 1024
STOP = set('a an and are as at be been by for from has have how in into is it its new of on or that the their them this to was were what when which who will with your you said says security cyber cybersecurity report reports update updates vulnerability attack attacks'.split())
SOURCES = [
    ('CISA Advisories','https://www.cisa.gov/cybersecurity-advisories/all.xml','Government / CERT'),
    ('Microsoft MSRC','https://api.msrc.microsoft.com/update-guide/rss','Vendor'),
    ('KrebsOnSecurity','https://krebsonsecurity.com/feed/','Independent research'),
    ('BleepingComputer','https://www.bleepingcomputer.com/feed/','Media'),
]
CATEGORIES = {'Vulnerability':['cve-','vulnerability','patch','zero-day','exploited'], 'Ransomware':['ransomware','extortion'], 'FinCrime':['financial crime','fraud','money laundering','payment fraud','scam','business email compromise'], 'Geopolitics':['geopolitic','sanctions','state-sponsored','espionage','nation-state'], 'Identity':['phishing','credential','identity','mfa','account takeover'], 'Energy':['energy','electricity','power grid','oil and gas','renewable'], 'Regulation':['regulation','dora','nis2','compliance','cyber resilience'], 'Supply Chain':['supply chain','dependency','third-party','software package']}

def now(): return dt.datetime.now(UTC).isoformat(timespec='seconds')

class TextParser(HTMLParser):
    def __init__(self): super().__init__(convert_charrefs=True); self.parts=[]; self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'): self.hidden += 1
        if tag in ('p','br','div','li','h1','h2','h3'): self.parts.append(' ')
    def handle_endtag(self,tag):
        if tag in ('script','style') and self.hidden: self.hidden-=1
        if tag in ('p','div','li'): self.parts.append(' ')
    def handle_data(self,data):
        if not self.hidden: self.parts.append(data)

def clean(value):
    p=TextParser(); p.feed(value or ''); return re.sub(r'\s+', ' ', html.unescape(''.join(p.parts))).strip()

def canonical_url(url):
    p=urllib.parse.urlsplit(url.strip())
    if p.scheme.lower() not in ('http','https') or not p.hostname or p.username or p.password: raise ValueError('Expected a public HTTP(S) URL')
    q=urllib.parse.parse_qsl(p.query,keep_blank_values=True)
    q=[(k,v) for k,v in q if not k.lower().startswith('utm_') and k.lower() not in {'fbclid','gclid','mc_cid','mc_eid'}]
    return urllib.parse.urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path or '/',urllib.parse.urlencode(sorted(q)), ''))

def validate_public(url):
    p=urllib.parse.urlsplit(canonical_url(url))
    if p.port not in (None,80,443): raise ValueError('Feed ports must be 80 or 443')
    for addr in socket.getaddrinfo(p.hostname,p.port or (443 if p.scheme=='https' else 80),type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(addr[4][0]).is_global: raise ValueError('Private and non-public feed destinations are blocked')
    return url

class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        validate_public(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def fetch(url,etag='',modified=''):
    validate_public(url)
    headers={'User-Agent':'SignalDesk-CTI/0.1 (personal RSS reader)','Accept':'application/rss+xml, application/atom+xml, application/xml, text/xml, application/feed+json, application/json, */*;q=0.2'}
    if etag: headers['If-None-Match']=etag
    if modified: headers['If-Modified-Since']=modified
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),SafeRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    try:
        with opener.open(urllib.request.Request(url,headers=headers),timeout=15) as res:
            data=res.read(MAX_BYTES+1)
            if len(data)>MAX_BYTES: raise ValueError('Feed exceeds size limit')
            return data,res.headers.get('ETag',''),res.headers.get('Last-Modified','')
    except urllib.error.HTTPError as e:
        if e.code==304: return None,etag,modified
        raise

def parsed_date(raw):
    if not raw: return None
    try: d=dt.datetime.fromisoformat(raw.replace('Z','+00:00'))
    except ValueError:
        try: d=parsedate_to_datetime(raw)
        except (ValueError,TypeError,OverflowError): return None
    if d is None: return None
    return d.replace(tzinfo=d.tzinfo or UTC).astimezone(UTC).isoformat(timespec='seconds')

def parse_feed(data,base):
    result=[]
    if data.lstrip().startswith(b'{'):
        for x in json.loads(data).get('items',[])[:500]:
            content=x.get('content_text') or x.get('content_html') or ''
            body=content or x.get('summary') or ''
            result.append((x.get('title',''),x.get('url') or x.get('external_url') or '',body,x.get('date_published') or x.get('date_modified'),str(x.get('id','')),bool(str(content).strip())))
    else:
        if re.search(br'<!\s*(DOCTYPE|ENTITY)',data,re.I): raise ValueError('DTD/entity declarations are not accepted')
        root=ET.fromstring(data)
        def tag(e): return e.tag.split('}')[-1]
        def value(e,*keys):
            for key in keys:
                for child in e:
                    if tag(child)==key: return ''.join(child.itertext())
            return ''
        for e in [e for e in root.iter() if tag(e) in ('item','entry')][:500]:
            link=''
            for child in e:
                if tag(child)=='link' and child.attrib.get('rel','alternate')=='alternate': link=child.attrib.get('href') or child.text or ''; break
            body=value(e,'encoded')
            full_content=bool(body.strip())
            if not full_content:
                body=value(e,'content')
                full_content=bool(body.strip())
            if not full_content:
                body=value(e,'description','summary')
            result.append((value(e,'title'),link,body,value(e,'pubDate','published','updated','date'),value(e,'guid','id'),full_content))
    for title,url,body,date,guid,full_content in result:
        title=clean(title)[:500]; body=clean(body)[:30000]
        if not title or not url: continue
        try: url=canonical_url(urllib.parse.urljoin(base,url))
        except ValueError: continue
        yield {'title':title,'url':url,'text':body,'published':parsed_date(date),'guid':guid,'full_content':bool(full_content and body)}

def tokens(text): return set(re.findall(r'[a-z0-9][a-z0-9_.-]{2,}',text.lower()))-STOP
IDENT=re.compile(r'\b(?:CVE-\d{4}-\d{4,}|(?:T\d{4}(?:\.\d{3})?|G\d{4}|S\d{4}|TA\d{4}))\b',re.I)
def extract(text): return sorted(set(x.upper() for x in IDENT.findall(text)))
QUERY_STOP=set('a an and are as at be been but by for from has have if in into is it its not of on or that the their them then there these this to was were what when where which who will with'.split())
def search_terms(q):
    terms=[x.upper() for x in extract(q)]
    rest=IDENT.sub(' ',q)
    for t in re.findall(r'[\w-]+',rest):
        t=t.strip('-')
        if len(t)<2 or t.lower() in QUERY_STOP: continue
        terms.append(t)
    return list(dict.fromkeys(x.lower() for x in terms))
def term_query(term):
    return '"'+term+'"*' if re.fullmatch(r'[a-z]{5,}',term) else '"'+term+'"'
MATCH_LABELS={'pdf':'PDF document','full_text':'Full text','summary':'Summary','snippet':'Snippet'}
def match_page(text,terms):
    haystack=(text or '').lower()
    starts=[]
    for term in terms:
        escaped=re.escape(term)
        pattern=r'(?<![a-z0-9])'+escaped+r'[a-z0-9]*' if re.fullmatch(r'[a-z]{5,}',term) else r'(?<![a-z0-9])'+escaped+r'(?![a-z0-9])'
        found=re.search(pattern,haystack)
        if found: starts.append(found.start())
    if not starts: return None
    index=min(starts); page=None
    for marker in re.finditer(r'\[page (\d+)\]',haystack):
        if marker.start()>index: break
        page=int(marker.group(1))
    return page
def categories(text):
    t=re.sub(r'\s+',' ',text.lower().replace('-',' ')); found=[]
    for name,words in CATEGORIES.items():
        for w in words:
            if w=='cve-':
                if extract(text): found.append(name); break
            elif re.search(r'(?<![a-z0-9])'+re.escape(w.replace('-',' '))+r'(?![a-z0-9])',t): found.append(name); break
    return found or ['General']
def fingerprint(title,text): return hashlib.sha256((re.sub(r'\W+',' ',title.lower()).strip()+'\n'+re.sub(r'\W+',' ',text.lower())[:10000]).encode()).hexdigest()
def similarity(a,b):
    x,y=tokens(a),tokens(b); shared=x&y
    return len(shared)/max(1,len(x|y)), sorted(shared)

SCHEMA='''
CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, reliability TEXT NOT NULL DEFAULT 'F', notes TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1, last_attempt TEXT, last_success TEXT, error TEXT, etag TEXT DEFAULT '', modified TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS stories(id INTEGER PRIMARY KEY, title TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new', notes TEXT DEFAULT '', pinned INTEGER DEFAULT 0, demo INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS articles(id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES sources(id), story_id INTEGER NOT NULL REFERENCES stories(id), title TEXT NOT NULL, url TEXT NOT NULL, body TEXT NOT NULL, published TEXT, collected TEXT NOT NULL, hash TEXT NOT NULL, entities TEXT NOT NULL, categories TEXT NOT NULL, reason TEXT NOT NULL, demo INTEGER DEFAULT 0, UNIQUE(source_id,url));
CREATE INDEX IF NOT EXISTS articles_story ON articles(story_id);
CREATE INDEX IF NOT EXISTS stories_updated ON stories(updated DESC);
CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(title,body,entities,categories,content='articles',content_rowid='id');
CREATE TRIGGER IF NOT EXISTS article_insert AFTER INSERT ON articles BEGIN INSERT INTO articles_fts(rowid,title,body,entities,categories) VALUES(new.id,new.title,new.body,new.entities,new.categories); END;
CREATE TRIGGER IF NOT EXISTS article_delete AFTER DELETE ON articles BEGIN INSERT INTO articles_fts(articles_fts,rowid,title,body,entities,categories) VALUES('delete',old.id,old.title,old.body,old.entities,old.categories); END;
CREATE TRIGGER IF NOT EXISTS article_update AFTER UPDATE ON articles BEGIN INSERT INTO articles_fts(articles_fts,rowid,title,body,entities,categories) VALUES('delete',old.id,old.title,old.body,old.entities,old.categories); INSERT INTO articles_fts(rowid,title,body,entities,categories) VALUES(new.id,new.title,new.body,new.entities,new.categories); END;
CREATE TABLE IF NOT EXISTS watches(id INTEGER PRIMARY KEY, name TEXT NOT NULL, query TEXT NOT NULL, priority TEXT NOT NULL DEFAULT 'Medium', created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence(id INTEGER PRIMARY KEY, story_id INTEGER NOT NULL REFERENCES stories(id), article_id INTEGER REFERENCES articles(id), claim TEXT NOT NULL, assessment TEXT NOT NULL DEFAULT 'Unverified', notes TEXT DEFAULT '', created TEXT NOT NULL);
'''

SCHEMA_VERSION=4
EXTRACTION_SCHEMA=[
'''CREATE TABLE IF NOT EXISTS publication_content(id INTEGER PRIMARY KEY, article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE, content_type TEXT NOT NULL CHECK(content_type IN ('snippet','summary','full_text','pdf')), content_format TEXT NOT NULL CHECK(content_format IN ('feed','html','pdf','text')), content_level TEXT NOT NULL CHECK(content_level IN ('L0','L1','L2','L3')), text_content TEXT NOT NULL DEFAULT '', origin_url TEXT NOT NULL, retrieved_at TEXT NOT NULL, content_hash TEXT, word_count INTEGER NOT NULL DEFAULT 0, extractor_version TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','extracting','completed','restricted','failed','unsupported','cancelled')), error_reason TEXT NOT NULL DEFAULT '', is_truncated INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)''',
'''CREATE INDEX IF NOT EXISTS publication_content_article ON publication_content(article_id)''',
'''CREATE INDEX IF NOT EXISTS publication_content_level ON publication_content(article_id,content_level)''',
'''CREATE UNIQUE INDEX IF NOT EXISTS publication_content_unique ON publication_content(article_id,content_type,origin_url,content_hash)''',
'''CREATE TABLE IF NOT EXISTS publication_documents(id INTEGER PRIMARY KEY, article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE, url TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', mime_type TEXT NOT NULL DEFAULT '', file_hash TEXT NOT NULL DEFAULT '', file_size INTEGER, page_count INTEGER, retrieved_at TEXT, extraction_status TEXT NOT NULL CHECK(extraction_status IN ('pending','extracting','completed','restricted','failed','unsupported','cancelled')), error_reason TEXT NOT NULL DEFAULT '', local_path TEXT NOT NULL DEFAULT '', UNIQUE(article_id,url))''',
'''CREATE INDEX IF NOT EXISTS publication_documents_article ON publication_documents(article_id)''',
'''CREATE TABLE IF NOT EXISTS extraction_jobs(id INTEGER PRIMARY KEY, created TEXT NOT NULL, started TEXT, finished TEXT, state TEXT NOT NULL CHECK(state IN ('pending','extracting','completed','cancelled','failed')), force_refresh INTEGER NOT NULL DEFAULT 0, include_pdf INTEGER NOT NULL DEFAULT 1, total INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '')''',
'''CREATE TABLE IF NOT EXISTS extraction_job_items(id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES extraction_jobs(id) ON DELETE CASCADE, article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE, status TEXT NOT NULL CHECK(status IN ('pending','extracting','completed','restricted','failed','unsupported','cancelled')), reason TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL, UNIQUE(job_id,article_id))''',
'''CREATE INDEX IF NOT EXISTS extraction_job_items_job ON extraction_job_items(job_id,status)''',
]
CACHE_SCHEMA=[
'''CREATE TABLE IF NOT EXISTS publication_fetch_cache(article_id INTEGER PRIMARY KEY REFERENCES articles(id) ON DELETE CASCADE, url TEXT NOT NULL, etag TEXT NOT NULL DEFAULT '', last_modified TEXT NOT NULL DEFAULT '', fetched_at TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('completed','restricted','failed','unsupported')), reason TEXT NOT NULL DEFAULT '', retry_after REAL NOT NULL DEFAULT 0, content_type TEXT NOT NULL DEFAULT '', documents_checked INTEGER NOT NULL DEFAULT 0)''',
]
SEARCH_SCHEMA=[
'''CREATE VIRTUAL TABLE IF NOT EXISTS publication_content_fts USING fts5(text_content,content='publication_content',content_rowid='id')''',
'''CREATE TRIGGER IF NOT EXISTS publication_content_insert AFTER INSERT ON publication_content BEGIN INSERT INTO publication_content_fts(rowid,text_content) VALUES(new.id,new.text_content); END''',
'''CREATE TRIGGER IF NOT EXISTS publication_content_delete AFTER DELETE ON publication_content BEGIN INSERT INTO publication_content_fts(publication_content_fts,rowid,text_content) VALUES('delete',old.id,old.text_content); END''',
'''CREATE TRIGGER IF NOT EXISTS publication_content_update AFTER UPDATE ON publication_content BEGIN INSERT INTO publication_content_fts(publication_content_fts,rowid,text_content) VALUES('delete',old.id,old.text_content); INSERT INTO publication_content_fts(rowid,text_content) VALUES(new.id,new.text_content); END''',
]

class Store:
    def __init__(self,path):
        self.path=str(path); self.refresh_lock=threading.Lock(); self.refresh_state={'running':False,'message':'Idle'}
        with self.db() as c: c.executescript(SCHEMA)
        self.migrate()
        self.recover_jobs()
    def migrate(self):
        with self.db() as c:
            version=c.execute('PRAGMA user_version').fetchone()[0]
            if version>SCHEMA_VERSION: raise ValueError(f'Unsupported database schema version {version}')
            if version<1:
                for statement in EXTRACTION_SCHEMA: c.execute(statement)
                stamp=now()
                legacy=c.execute('SELECT a.id,a.url,a.body,a.collected FROM articles a WHERE NOT EXISTS (SELECT 1 FROM publication_content pc WHERE pc.article_id=a.id)').fetchall()
                for row in legacy:
                    text=(row['body'] or '').strip()
                    self._insert_content(c,row['id'],ContentRecord('snippet','feed','L1' if text else 'L0',text,row['url'],extractor_version='legacy-feed-v0',retrieved_at=row['collected'] or stamp))
            if version<2:
                for statement in CACHE_SCHEMA: c.execute(statement)
            if version<3:
                for statement in SEARCH_SCHEMA: c.execute(statement)
                c.execute("INSERT INTO publication_content_fts(publication_content_fts) VALUES('rebuild')")
            if version<4:
                columns={row[1] for row in c.execute('PRAGMA table_info(publication_fetch_cache)')}
                if 'documents_checked' not in columns:
                    c.execute('ALTER TABLE publication_fetch_cache ADD COLUMN documents_checked INTEGER NOT NULL DEFAULT 0')
                # Earlier releases treated feed length as evidence of a complete
                # article. Retain the text but describe it conservatively.
                c.execute("UPDATE publication_content SET content_level='L2' WHERE content_type='full_text' AND content_format='feed' AND extractor_version='feed-fulltext-v1'")
                # The earlier HTML extractor could replace a public preview with
                # subscriber-only JSON-LD text on restricted pages. That
                # provenance cannot be recovered, so remove those bodies.
                c.execute("DELETE FROM publication_content WHERE content_type='full_text' AND content_format='html' AND status='restricted' AND extractor_version='html-v1'")
            if version<SCHEMA_VERSION: c.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
    def recover_jobs(self):
        with self.db() as c:
            stamp=now()
            c.execute("UPDATE extraction_job_items SET status='failed',reason=?,updated=? WHERE status IN ('pending','extracting') AND job_id IN (SELECT id FROM extraction_jobs WHERE state IN ('pending','extracting'))",('Interrupted by application restart',stamp))
            c.execute("UPDATE extraction_jobs SET state='failed',finished=?,error=? WHERE state IN ('pending','extracting')",(stamp,'Interrupted by application restart'))
    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=20); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA journal_mode=WAL')
        try:
            yield c; c.commit()
        except Exception: c.rollback(); raise
        finally: c.close()
    def rows(self,sql,args=()):
        with self.db() as c: return [dict(r) for r in c.execute(sql,args)]
    def seed_sources(self):
        with self.db() as c:
            c.executemany('INSERT OR IGNORE INTO sources(name,url,kind) VALUES(?,?,?)',SOURCES)
    def add_source(self,obj):
        name=str(obj['name']).strip()[:160]; url=canonical_url(str(obj['url'])); kind=str(obj.get('kind','Other'))[:100]; rel=str(obj.get('reliability','F'))
        if not name or rel not in 'ABCDEF' or len(rel)!=1: raise ValueError('Invalid source name or reliability')
        with self.db() as c: return c.execute('INSERT INTO sources(name,url,kind,reliability,notes) VALUES(?,?,?,?,?)',(name,url,kind,rel,str(obj.get('notes',''))[:3000])).lastrowid
    def ingest(self,source_id,items,demo=False):
        added=0
        with self.db() as c:
            for a in items:
                if c.execute('SELECT 1 FROM articles WHERE source_id=? AND url=?',(source_id,a['url'])).fetchone(): continue
                ent=extract(a['title']+' '+a['text']); cat=categories(a['title']+' '+a['text']); h=fingerprint(a['title'],a['text'])
                exact=c.execute('SELECT story_id FROM articles WHERE demo=? AND (url=? OR hash=?) LIMIT 1',(int(demo),a['url'],h)).fetchone()
                reason='New candidate'; sid=None
                if exact: sid=exact[0]; reason='Exact URL or content match'
                else:
                    date=parsed_date(a.get('published')) or now(); d=dt.datetime.fromisoformat(date)
                    start=(d-dt.timedelta(days=10)).isoformat(); end=(d+dt.timedelta(days=10)).isoformat()
                    candidates=c.execute('SELECT a.story_id,a.title,a.body,a.entities FROM articles a WHERE a.demo=? AND coalesce(a.published,a.collected) BETWEEN ? AND ? ORDER BY a.collected DESC LIMIT 500',(int(demo),start,end)).fetchall()
                    best=0
                    current_cves={x for x in ent if x.startswith('CVE-')}
                    for old in candidates:
                        old_entities=set(json.loads(old['entities']))
                        old_cves={x for x in old_entities if x.startswith('CVE-')}
                        if current_cves and old_cves and not (current_cves & old_cves): continue
                        score,shared=similarity(a['title'],old['title']); common=set(ent)&old_entities; cves=[x for x in common if x.startswith('CVE-')]
                        if cves and score>=.16: score+=.32
                        if score>=.48 and len(shared)>=2 and score>best:
                            best=score; sid=old['story_id']; reason=f'Candidate title match {min(score,1):.2f}; shared: '+', '.join(shared[:8])
                stamp=now()
                if not sid: sid=c.execute('INSERT INTO stories(title,created,updated,demo) VALUES(?,?,?,?)',(a['title'],stamp,stamp,int(demo))).lastrowid
                article_id=c.execute('INSERT INTO articles(source_id,story_id,title,url,body,published,collected,hash,entities,categories,reason,demo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(source_id,sid,a['title'],a['url'],a['text'],a.get('published'),stamp,h,json.dumps(ent),json.dumps(cat),reason,int(demo))).lastrowid
                text=(a['text'] or '').strip()
                version='feed-full-v1' if a.get('full_content') and text else 'feed-v1'
                self._insert_content(c,article_id,ContentRecord('snippet','feed','L1' if text else 'L0',text,a['url'],extractor_version=version,retrieved_at=stamp))
                c.execute('UPDATE stories SET updated=? WHERE id=?',(stamp,sid)); added+=1
        return added
    def refresh(self):
        if not self.refresh_lock.acquire(False): return False
        self.refresh_state={'running':True,'message':'Starting collection'}
        threading.Thread(target=self._refresh,daemon=True).start(); return True
    def _refresh(self):
        total=0; failed=0
        try:
            for s in self.rows('SELECT * FROM sources WHERE enabled=1 ORDER BY id'):
                self.refresh_state={'running':True,'message':'Collecting '+s['name']}
                try:
                    data,etag,modified=fetch(s['url'],s['etag'],s['modified'])
                    if data is not None: total+=self.ingest(s['id'],parse_feed(data,s['url']))
                    with self.db() as c: c.execute('UPDATE sources SET last_attempt=?,last_success=?,error=NULL,etag=?,modified=? WHERE id=?',(now(),now(),etag,modified,s['id']))
                except Exception as e:
                    failed+=1
                    with self.db() as c: c.execute('UPDATE sources SET last_attempt=?,error=? WHERE id=?',(now(),str(e)[:350],s['id']))
        finally:
            self.refresh_state={'running':False,'message':f'Collection complete: {total} new publications, {failed} failed feeds'}; self.refresh_lock.release()
    def _filters(self,q,category,status,pinned):
        args=[]; clauses=[]; terms=[]
        if q.strip():
            terms=search_terms(q)
            if not terms: return None
            ids=self.search_article_ids(terms)
            if ids:
                marks=','.join('?'*len(ids))
                clauses.append(f's.id IN (SELECT story_id FROM articles WHERE id IN ({marks}))')
                args.extend(sorted(ids))
            else:
                clauses.append('0')
        if category:
            name=next((n for n in list(CATEGORIES)+['General'] if n.lower()==category.strip().lower()),None)
            if not name: raise ValueError('Invalid category')
            clauses.append('s.id IN (SELECT story_id FROM articles WHERE categories LIKE ?)');args.append('%"'+name+'"%')
        if status:
            if status not in ('new','reading','reviewed','archived'): raise ValueError('Invalid status')
            clauses.append('s.status=?');args.append(status)
        if pinned: clauses.append('s.pinned=1')
        return clauses,args,terms
    def search_article_ids(self,terms):
        found=None
        for term in terms:
            query=term_query(term)
            ids={row['id'] for row in self.rows('SELECT a.id FROM articles a JOIN articles_fts ON a.id=articles_fts.rowid WHERE articles_fts MATCH ? UNION SELECT pc.article_id FROM publication_content pc JOIN publication_content_fts ON pc.id=publication_content_fts.rowid WHERE publication_content_fts MATCH ? AND pc.status=\'completed\' AND pc.content_format!=\'feed\'',(query,query))}
            found=ids if found is None else found&ids
            if not found: break
        return found or set()
    def stories(self,q='',category='',status='',pinned=False,limit=250,offset=0):
        filters=self._filters(q,category,status,pinned)
        if filters is None: return []
        clauses,args,terms=filters
        limit=max(1,min(int(limit),250));offset=max(0,int(offset))
        where=' WHERE '+' AND '.join(clauses) if clauses else ''
        sql='SELECT s.*,count(a.id) AS article_count, count(DISTINCT a.source_id) AS publisher_count, max(a.published) AS latest_publication, group_concat(DISTINCT a.categories) AS tags, group_concat(DISTINCT a.entities) AS indicators,(SELECT max(pc.content_level) FROM publication_content pc JOIN articles ax ON ax.id=pc.article_id WHERE ax.story_id=s.id) AS content_level FROM stories s JOIN articles a ON s.id=a.story_id'+where+' GROUP BY s.id'
        if not terms:
            results=self.rows(sql+' ORDER BY s.pinned DESC,coalesce(max(a.published),s.updated) DESC,s.id DESC LIMIT ? OFFSET ?',args+[limit,offset])
        else:
            best={}
            for term in terms:
                query=term_query(term);term_best={}
                for r in self.rows('SELECT a.story_id,bm25(articles_fts) AS rank FROM articles_fts JOIN articles a ON a.id=articles_fts.rowid WHERE articles_fts MATCH ?',[query]):
                    if r['story_id'] not in term_best or r['rank']<term_best[r['story_id']]:term_best[r['story_id']]=r['rank']
                for r in self.rows('SELECT a.story_id,bm25(publication_content_fts) AS rank FROM publication_content_fts JOIN publication_content pc ON pc.id=publication_content_fts.rowid JOIN articles a ON a.id=pc.article_id WHERE publication_content_fts MATCH ? AND pc.status=\'completed\' AND pc.content_format!=\'feed\'',[query]):
                    if r['story_id'] not in term_best or r['rank']<term_best[r['story_id']]:term_best[r['story_id']]=r['rank']
                for story_id,rank in term_best.items(): best[story_id]=best.get(story_id,0.0)+rank
            results=self.rows(sql,args)
            results.sort(key=lambda r:r['id'])
            results.sort(key=lambda r:r['latest_publication'] or r['updated'] or '',reverse=True)
            results.sort(key=lambda r:(0 if r['pinned'] else 1,best.get(r['id'],float('inf'))))
            results=results[offset:offset+limit]
        for r in results:
            r['tags']=sorted(set(re.findall(r'"([^"]+)"',r['tags'] or '')));r['indicators']=sorted(set(re.findall(r'"([^"]+)"',r['indicators'] or '')))
            r['content_level']=r.get('content_level') or 'L0'
            if terms:
                r['match']=self.match_for(r['id'],terms)
        return results
    def story_total(self,q='',category='',status='',pinned=False):
        filters=self._filters(q,category,status,pinned)
        if filters is None: return 0
        clauses,args,_=filters
        where=' WHERE '+' AND '.join(clauses) if clauses else ''
        return self.rows('SELECT count(DISTINCT s.id) AS n FROM stories s JOIN articles a ON s.id=a.story_id'+where,args)[0]['n']
    def story_selection(self,q='',category='',status='',pinned=False,limit=200):
        limit=max(1,min(int(limit),200))
        items=self.stories(q,category,status,pinned,limit=limit,offset=0)
        total=self.story_total(q,category,status,pinned)
        return {'items':[{'id':row['id'],'title':row['title'],'article_count':row['article_count']} for row in items],'events':len(items),'publications':sum(int(row['article_count'] or 0) for row in items),'total':total,'limit':limit,'truncated':total>len(items)}
    def match_for(self,sid,terms):
        query=' OR '.join(term_query(term) for term in terms)
        rows=self.rows("SELECT pc.article_id,pc.content_type,pc.content_level,pc.text_content,a.title AS article_title,s.name AS publisher FROM publication_content pc JOIN publication_content_fts ON pc.id=publication_content_fts.rowid JOIN articles a ON a.id=pc.article_id JOIN sources s ON s.id=a.source_id WHERE a.story_id=? AND publication_content_fts MATCH ? AND pc.status='completed' AND pc.content_format!='feed' ORDER BY CASE pc.content_type WHEN 'pdf' THEN 1 WHEN 'full_text' THEN 2 WHEN 'summary' THEN 3 ELSE 4 END,pc.id LIMIT 1",(sid,query))
        if rows:
            row=rows[0]
            return {'content_type':row['content_type'],'label':MATCH_LABELS.get(row['content_type'],row['content_type']),'content_level':row['content_level'],'page':match_page(row['text_content'],terms),'article_id':row['article_id'],'publication':row['publisher'],'title':row['article_title']}
        rows=self.rows("SELECT a.id,a.title,s.name AS publisher FROM articles a JOIN articles_fts ON a.id=articles_fts.rowid JOIN sources s ON s.id=a.source_id WHERE a.story_id=? AND articles_fts MATCH ? ORDER BY a.id LIMIT 1",(sid,query))
        if rows:
            row=rows[0]
            return {'content_type':'feed','label':'Feed content','content_level':None,'page':None,'article_id':row['id'],'publication':row['publisher'],'title':row['title']}
        return None
    def detail(self,sid):
        story=self.rows('SELECT * FROM stories WHERE id=?',(sid,))
        if not story: raise ValueError('Story not found')
        r=story[0]; r['articles']=self.rows('SELECT a.*,s.name AS publisher,s.kind,s.reliability FROM articles a JOIN sources s ON s.id=a.source_id WHERE story_id=? ORDER BY coalesce(a.published,a.collected),a.id',(sid,));r['evidence']=self.rows('SELECT * FROM evidence WHERE story_id=? ORDER BY id',(sid,))
        for a in r['articles']:
            a['entities']=json.loads(a['entities']);a['categories']=json.loads(a['categories'])
            a['contents']=self.contents(a['id']);a['documents']=self.documents(a['id'])
            a['content_level']=best_level([c['content_level'] for c in a['contents']])
        return r
    def _insert_content(self,c,article_id,record):
        if record.content_hash is None:
            row=c.execute('SELECT id FROM publication_content WHERE article_id=? AND content_type=? AND origin_url=? AND content_hash IS NULL',(article_id,record.content_type,record.origin_url)).fetchone()
            if row: return row[0]
        cur=c.execute('INSERT OR IGNORE INTO publication_content(article_id,content_type,content_format,content_level,text_content,origin_url,retrieved_at,content_hash,word_count,extractor_version,status,error_reason,is_truncated,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(article_id,record.content_type,record.content_format,record.content_level,record.text_content,record.origin_url,record.retrieved_at,record.content_hash,record.word_count,record.extractor_version,record.status,record.error_reason,int(record.is_truncated),now()))
        if cur.rowcount: return cur.lastrowid
        row=c.execute('SELECT id FROM publication_content WHERE article_id=? AND content_type=? AND origin_url=? AND content_hash IS ?',(article_id,record.content_type,record.origin_url,record.content_hash)).fetchone()
        return row[0] if row else None
    def add_content(self,article_id,record):
        if not isinstance(record,ContentRecord): raise TypeError('Expected ContentRecord')
        record=replace(record,origin_url=canonical_url(record.origin_url))
        with self.db() as c:
            if not c.execute('SELECT 1 FROM articles WHERE id=?',(int(article_id),)).fetchone(): raise ValueError('Article not found')
            return self._insert_content(c,int(article_id),record)
    def add_document(self,article_id,record):
        if not isinstance(record,DocumentRecord): raise TypeError('Expected DocumentRecord')
        url=canonical_url(record.url)
        with self.db() as c:
            if not c.execute('SELECT 1 FROM articles WHERE id=?',(int(article_id),)).fetchone(): raise ValueError('Article not found')
            c.execute('INSERT INTO publication_documents(article_id,url,title,mime_type,file_hash,file_size,page_count,retrieved_at,extraction_status,error_reason,local_path) VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(article_id,url) DO UPDATE SET title=excluded.title,mime_type=excluded.mime_type,file_hash=excluded.file_hash,file_size=excluded.file_size,page_count=excluded.page_count,retrieved_at=excluded.retrieved_at,extraction_status=excluded.extraction_status,error_reason=excluded.error_reason,local_path=excluded.local_path',(int(article_id),url,record.title,record.mime_type,record.file_hash,record.file_size,record.page_count,record.retrieved_at,record.extraction_status,record.error_reason,record.local_path))
            return c.execute('SELECT id FROM publication_documents WHERE article_id=? AND url=?',(int(article_id),url)).fetchone()[0]
    def contents(self,article_id):
        rows=self.rows("SELECT * FROM publication_content WHERE article_id=? ORDER BY CASE content_type WHEN 'snippet' THEN 1 WHEN 'summary' THEN 2 WHEN 'full_text' THEN 3 WHEN 'pdf' THEN 4 ELSE 5 END,id",(int(article_id),))
        for row in rows: row['is_truncated']=bool(row['is_truncated'])
        return rows
    def documents(self,article_id):
        return self.rows('SELECT * FROM publication_documents WHERE article_id=? ORDER BY id',(int(article_id),))
    def document_for(self,article_id,url):
        try: url=canonical_url(url)
        except ValueError: return None
        rows=self.rows('SELECT * FROM publication_documents WHERE article_id=? AND url=?',(int(article_id),url))
        return rows[0] if rows else None
    def article_content(self,article_id):
        rows=self.rows('SELECT a.*,s.name AS publisher,s.kind,s.reliability FROM articles a JOIN sources s ON s.id=a.source_id WHERE a.id=?',(int(article_id),))
        if not rows: raise ValueError('Article not found')
        article=rows[0];article['entities']=json.loads(article['entities']);article['categories']=json.loads(article['categories'])
        contents=self.contents(article_id);documents=self.documents(article_id)
        return {'article':article,'content_level':best_level([x['content_level'] for x in contents]),'contents':contents,'documents':documents}
    def fetch_cache(self,article_id,url):
        try: url=canonical_url(url)
        except ValueError: return None
        rows=self.rows('SELECT * FROM publication_fetch_cache WHERE article_id=? AND url=?',(int(article_id),url))
        return rows[0] if rows else None
    def record_fetch(self,article_id,url,status,reason='',etag='',last_modified='',retry_after=0,content_type='',documents_checked=False):
        if status not in ('completed','restricted','failed','unsupported'): raise ValueError('Invalid fetch cache status')
        url=canonical_url(url)
        with self.db() as c:
            c.execute('INSERT INTO publication_fetch_cache(article_id,url,etag,last_modified,fetched_at,status,reason,retry_after,content_type,documents_checked) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(article_id) DO UPDATE SET url=excluded.url,etag=excluded.etag,last_modified=excluded.last_modified,fetched_at=excluded.fetched_at,status=excluded.status,reason=excluded.reason,retry_after=excluded.retry_after,content_type=excluded.content_type,documents_checked=excluded.documents_checked',(int(article_id),url,str(etag or '')[:1000],str(last_modified or '')[:200],now(),status,str(reason or '')[:500],max(0.0,float(retry_after or 0)),str(content_type or '')[:200],int(bool(documents_checked))))
    def job_options(self,job_id):
        rows=self.rows('SELECT force_refresh,include_pdf FROM extraction_jobs WHERE id=?',(int(job_id),))
        if not rows: raise ValueError('Extraction job not found')
        return {'force_refresh':bool(rows[0]['force_refresh']),'include_pdf':bool(rows[0]['include_pdf'])}
    def create_extraction_job(self,story_ids=None,article_ids=None,force_refresh=False,include_pdf=True):
        if (story_ids is None)==(article_ids is None): raise ValueError('Specify story_ids or article_ids')
        with self.db() as c:
            if story_ids is not None:
                ids=[]
                for value in story_ids:
                    try: ids.append(int(value))
                    except (TypeError,ValueError): raise ValueError('Invalid event identifier')
                ids=list(dict.fromkeys(ids))
                if not ids: raise ValueError('No events selected')
                if len(ids)>200: raise ValueError('Maximum 200 events per extraction job')
                marks=','.join('?'*len(ids))
                found={row[0] for row in c.execute(f'SELECT id FROM stories WHERE id IN ({marks})',ids)}
                if found!=set(ids): raise ValueError('Unknown event selected')
                selected=[row[0] for row in c.execute(f'SELECT id FROM articles WHERE story_id IN ({marks}) ORDER BY id',ids).fetchall()]
            else:
                ids=[]
                for value in article_ids:
                    try: ids.append(int(value))
                    except (TypeError,ValueError): raise ValueError('Invalid publication identifier')
                ids=list(dict.fromkeys(ids))
                if not ids: raise ValueError('No publications selected')
                if len(ids)>500: raise ValueError('Maximum 500 publications per extraction job')
                marks=','.join('?'*len(ids))
                found={row[0] for row in c.execute(f'SELECT id FROM articles WHERE id IN ({marks})',ids)}
                if found!=set(ids): raise ValueError('Unknown publication selected')
                selected=sorted(ids)
            if not selected: raise ValueError('No publications selected')
            if len(selected)>500: raise ValueError('Maximum 500 publications per extraction job')
            stamp=now()
            job_id=c.execute('INSERT INTO extraction_jobs(created,state,force_refresh,include_pdf,total) VALUES(?,?,?,?,?)',(stamp,'pending',int(bool(force_refresh)),int(bool(include_pdf)),len(selected))).lastrowid
            c.executemany('INSERT INTO extraction_job_items(job_id,article_id,status,updated) VALUES(?,?,?,?)',[(job_id,article_id,'pending',stamp) for article_id in selected])
        return self.extraction_job(job_id)
    def extraction_job(self,job_id):
        rows=self.rows('SELECT * FROM extraction_jobs WHERE id=?',(int(job_id),))
        if not rows: raise ValueError('Extraction job not found')
        job=rows[0];job['job_id']=f'JOB-{job["id"]:06d}';job['force_refresh']=bool(job['force_refresh']);job['include_pdf']=bool(job['include_pdf'])
        counts={row['status']:row['n'] for row in self.rows('SELECT status,count(*) AS n FROM extraction_job_items WHERE job_id=? GROUP BY status',(int(job_id),))}
        job['progress']={'total':job['total'],'completed':counts.get('completed',0),'restricted':counts.get('restricted',0),'failed':counts.get('failed',0),'unsupported':counts.get('unsupported',0),'cancelled':counts.get('cancelled',0),'pending':counts.get('pending',0),'extracting':counts.get('extracting',0)}
        job['items']=self.rows('SELECT i.article_id,i.status,i.reason,i.updated,a.title,s.name AS publisher FROM extraction_job_items i JOIN articles a ON a.id=i.article_id JOIN sources s ON s.id=a.source_id WHERE i.job_id=? ORDER BY i.id',(int(job_id),))
        return job
    def job_state(self,job_id):
        rows=self.rows('SELECT state FROM extraction_jobs WHERE id=?',(int(job_id),))
        if not rows: raise ValueError('Extraction job not found')
        return rows[0]['state']
    def start_job(self,job_id):
        with self.db() as c:
            cur=c.execute("UPDATE extraction_jobs SET state='extracting',started=coalesce(started,?) WHERE id=? AND state='pending'",(now(),int(job_id)))
            return bool(cur.rowcount)
    def pending_items(self,job_id):
        return self.rows("SELECT article_id FROM extraction_job_items WHERE job_id=? AND status='pending' ORDER BY id",(int(job_id),))
    def job_item_started(self,job_id,article_id):
        with self.db() as c:
            cur=c.execute("UPDATE extraction_job_items SET status='extracting',updated=? WHERE job_id=? AND article_id=? AND status='pending'",(now(),int(job_id),int(article_id)))
            return bool(cur.rowcount)
    def job_item_finished(self,job_id,article_id,status,reason=''):
        if status not in TERMINAL_STATUSES: raise ValueError('Invalid extraction outcome status')
        with self.db() as c:
            cur=c.execute("UPDATE extraction_job_items SET status=?,reason=?,updated=? WHERE job_id=? AND article_id=? AND status IN ('pending','extracting')",(status,str(reason or '')[:500],now(),int(job_id),int(article_id)))
            return bool(cur.rowcount)
    def finish_job(self,job_id):
        with self.db() as c:
            row=c.execute('SELECT state FROM extraction_jobs WHERE id=?',(int(job_id),)).fetchone()
            if not row: return
            stamp=now()
            if row['state']=='cancelled':
                c.execute("UPDATE extraction_job_items SET status='cancelled',reason='Job cancelled',updated=? WHERE job_id=? AND status='pending'",(stamp,int(job_id)))
                c.execute('UPDATE extraction_jobs SET finished=coalesce(finished,?) WHERE id=?',(stamp,int(job_id)))
            elif row['state']=='extracting':
                c.execute("UPDATE extraction_jobs SET state='completed',finished=? WHERE id=?",(stamp,int(job_id)))
    def cancel_job(self,job_id):
        jid=int(job_id)
        with self.db() as c:
            row=c.execute('SELECT state FROM extraction_jobs WHERE id=?',(jid,)).fetchone()
            if not row: raise ValueError('Extraction job not found')
            if row['state'] not in ('completed','cancelled','failed'):
                stamp=now()
                c.execute("UPDATE extraction_jobs SET state='cancelled',finished=? WHERE id=?",(stamp,jid))
                c.execute("UPDATE extraction_job_items SET status='cancelled',reason='Job cancelled',updated=? WHERE job_id=? AND status='pending'",(stamp,jid))
        return self.extraction_job(jid)
    def fail_job(self,job_id,error):
        with self.db() as c:
            stamp=now();message=str(error or 'Extraction job failed')[:500]
            c.execute("UPDATE extraction_job_items SET status='failed',reason=?,updated=? WHERE job_id=? AND status IN ('pending','extracting')",(message,stamp,int(job_id)))
            c.execute("UPDATE extraction_jobs SET state='failed',finished=?,error=? WHERE id=? AND state IN ('pending','extracting')",(stamp,message,int(job_id)))
    def update_story(self,sid,obj):
        status=obj.get('status','new')
        if status not in ('new','reading','reviewed','archived'): raise ValueError('Invalid status')
        with self.db() as c: c.execute('UPDATE stories SET status=?,notes=?,pinned=? WHERE id=?',(status,str(obj.get('notes',''))[:30000],int(bool(obj.get('pinned',False))),sid))
    def add_evidence(self,sid,obj):
        claim=str(obj['claim']).strip()[:5000]; assessment=obj.get('assessment','Unverified'); aid=obj.get('article_id') or None
        if not claim or assessment not in ('Unverified','Corroborated','Contradicted','Inconclusive'): raise ValueError('Invalid claim or assessment')
        with self.db() as c:
            if aid and not c.execute('SELECT 1 FROM articles WHERE id=? AND story_id=?',(aid,sid)).fetchone(): raise ValueError('Article not in event')
            c.execute('INSERT INTO evidence(story_id,article_id,claim,assessment,notes,created) VALUES(?,?,?,?,?,?)',(sid,aid,claim,assessment,str(obj.get('notes',''))[:5000],now()))
    def split(self,sid,aid):
        with self.db() as c:
            a=c.execute('SELECT * FROM articles WHERE id=? AND story_id=?',(aid,sid)).fetchone()
            if not a: raise ValueError('Article not found')
            if c.execute('SELECT count(*) FROM articles WHERE story_id=?',(sid,)).fetchone()[0]<2: raise ValueError('Cannot split a single publication')
            if c.execute('SELECT 1 FROM evidence WHERE article_id=?',(aid,)).fetchone(): raise ValueError('Article has evidence references; resolve these before splitting')
            new=c.execute('INSERT INTO stories(title,created,updated,demo) VALUES(?,?,?,?)',(a['title'],now(),now(),a['demo'])).lastrowid
            c.execute('UPDATE articles SET story_id=?,reason=? WHERE id=?',(new,'Manually separated by analyst',aid)); return new
    def demo(self):
        demo_sources=[('Demo Advisory','https://example.invalid/demo-advisory'),('Demo Research','https://example.invalid/demo-research'),('Demo Press','https://example.invalid/demo-press')]
        with self.db() as c:
            for name,url in demo_sources:c.execute('INSERT OR IGNORE INTO sources(name,url,kind,enabled) VALUES(?,?,?,0)',(name,url,'Illustrative demo'))
        scenarios=[(0,'Demo: fictional CVE-2099-1234 affects test gateway','Fictional demonstration of source comparison. Advisory notes patch available.','gateway'),(1,'Demo: fictional CVE-2099-1234 affects test gateway','Fictional research adds a distinct observation. No real vulnerability is asserted.','gateway-research'),(2,'Demo: phishing fraud targets fictional payment team','Fictional example of payment fraud and credential theft.','phishing'),(0,'Demo: energy sector ransomware tabletop exercise','Fictional training scenario for energy sector continuity risk.','energy')]
        for n,title,body,slug in scenarios:
            sid=self.rows('SELECT id FROM sources WHERE url=?',(demo_sources[n][1],))[0]['id'];self.ingest(sid,[{'title':title,'url':'https://example.invalid/'+slug,'text':body,'published':now()}],True)
    def recategorize(self):
        changed=0
        with self.db() as c:
            rows=c.execute('SELECT id,title,body,categories FROM articles').fetchall()
            for r in rows:
                cats=categories(r['title']+' '+r['body'])
                if cats!=json.loads(r['categories']):
                    c.execute('UPDATE articles SET categories=? WHERE id=?',(json.dumps(cats),r['id'])); changed+=1
        return changed

def export_story(story):
    out=[f'# {story["title"]}',f'Event ID: EVT-{story["id"]:06d}',f'Status: {story["status"]}',f'Demo: {bool(story["demo"])}','', '## Analyst notes',story['notes'] or '(None)','', '## Publications', 'Publication counts do not establish independent corroboration.']
    for a in story['articles']: out += ['',f'- SRC-{a["source_id"]:06d} / PUB-{a["id"]:06d}: {a["publisher"]} — {a["title"]}',f'  URL: {a["url"]}',f'  Published: {a["published"] or "Unknown"}; collected: {a["collected"]}; reliability: {a["reliability"]}',f'  Content level: {a.get("content_level","L0")}',f'  Associated documents: {len(a.get("documents",[]))}',f'  Candidate relationship: {a["reason"]}']
    out += ['', '## Evidence register']
    for e in story['evidence']: out += ['',f'- EVD-{e["id"]:06d}: {e["claim"]} ({e["assessment"]})',f'  Publication ID: {e["article_id"] or "Not specified"}',f'  Notes: {e["notes"]}']
    return '\n'.join(out)+'\n'


EXPORT_MODE_LABELS = {
    'best_available': 'Best available content',
    'executive_summaries': 'Executive summaries and snippets',
    'snippets_only': 'Snippets only',
    'metadata_only': 'Metadata only',
}
EXPORT_LEVEL_LABELS = {'L3': 'Full text', 'L2': 'Partial text', 'L1': 'Snippet only', 'L0': 'Metadata only'}
EXPORT_LEVEL_ORDER = {'L0': 0, 'L1': 1, 'L2': 2, 'L3': 3}
EXPORT_TYPE_ORDER = {'snippet': 1, 'summary': 2, 'full_text': 3, 'pdf': 4}
EXPORT_STATUS_LABELS = {'pending': 'Pending', 'extracting': 'Extracting', 'completed': 'Completed', 'restricted': 'Restricted', 'failed': 'Failed', 'unsupported': 'Unsupported', 'cancelled': 'Cancelled'}
EXPORT_CONTENT_LABELS = {'snippet': 'Snippet', 'summary': 'Summary', 'full_text': 'Full text', 'pdf': 'PDF'}


def _md_inline(value):
    text = ' '.join(str(value or '').split())
    text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    text = text.replace('\\', '\\\\')
    for char in '`*_[]|~#':
        text = text.replace(char, '\\' + char)
    return text


def _md_body(value):
    text = str(value or '').replace('\r\n', '\n').replace('\r', '\n')
    lines = []
    for raw in text.split('\n'):
        line = raw.strip()
        if not line:
            lines.append('')
            continue
        marker = re.fullmatch(r'\[Page (\d+)\]', line)
        if marker:
            if lines and lines[-1] != '':
                lines.append('')
            lines += [f'**Page {marker.group(1)}**', '']
            continue
        line = line.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        line = line.replace('\\', '\\\\')
        for char in '`*_[]|~#':
            line = line.replace(char, '\\' + char)
        if re.match(r'^\d+[.)]\s', line):
            line = re.sub(r'^(\d+)([.)])', r'\1\\\2', line, count=1)
        elif line[0] in '-+':
            line = '\\' + line
        elif re.fullmatch(r'=+', line):
            line = '\\' + line
        lines.append(line)
    text = '\n'.join(lines)
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def _md_url(value):
    url = str(value or '').strip()
    if not url:
        return 'Not recorded'
    if urllib.parse.urlsplit(url).scheme.lower() not in ('http', 'https'):
        return _md_inline(url)
    url = re.sub(r'[\s<>`"|]', lambda match: urllib.parse.quote(match.group(0), safe=''), url)
    return f'<{url}>'


def _md_code(value):
    text = ' '.join(str(value or '').split())
    if not text:
        return 'No reason recorded'
    longest = max((len(run) for run in re.findall(r'`+', text)), default=0)
    fence = '`' * (longest + 1)
    return f'{fence}{text}{fence}'


def _export_slug(value):
    slug = re.sub(r'[^a-z0-9]+', '-', str(value or '').lower()).strip('-')
    return slug[:60].rstrip('-') or 'collection'


def _export_level(value):
    return EXPORT_LEVEL_LABELS.get(value, 'Metadata only')


def _export_status(value):
    return EXPORT_STATUS_LABELS.get(value, str(value).title())


def _export_best(records):
    return max(records, key=lambda item: (EXPORT_LEVEL_ORDER.get(item['content_level'], 0), EXPORT_TYPE_ORDER.get(item['content_type'], 0)), default=None)


def _export_allowed_types(mode, include_snippets, include_summaries):
    if mode == 'metadata_only':
        return set()
    types = set()
    if include_snippets:
        types.add('snippet')
    if include_summaries:
        types.add('summary')
    if mode == 'best_available':
        types.update(('full_text', 'pdf'))
    elif mode == 'snippets_only':
        types.discard('summary')
    return types


def _synthetic_snippet(article):
    body = (article.get('body') or '').strip()
    if not body:
        return None
    return {
        'id': None,
        'content_type': 'snippet',
        'content_format': 'feed',
        'content_level': 'L1',
        'text_content': body,
        'origin_url': article['url'],
        'retrieved_at': article['collected'],
        'content_hash': hashlib.sha256(body.encode('utf-8')).hexdigest(),
        'word_count': len(body.split()),
        'extractor_version': 'collected-feed',
        'status': 'completed',
        'error_reason': '',
        'is_truncated': False,
        'synthetic': True,
    }


def _prepare_export_article(article, mode, include_snippets, include_summaries):
    contents = [dict(item) for item in article.get('contents', [])]
    completed = [item for item in contents if item['status'] == 'completed' and (item.get('text_content') or '').strip()]
    synthetic = None
    if include_snippets and mode != 'metadata_only' and not any(item['content_type'] == 'snippet' for item in completed):
        synthetic = _synthetic_snippet(article)
    candidates = completed + ([synthetic] if synthetic else [])
    allowed = _export_allowed_types(mode, include_snippets, include_summaries)
    candidates = [item for item in candidates if item['content_type'] in allowed]
    if mode == 'best_available':
        best = _export_best(candidates)
        sections = [best] if best else []
    elif mode == 'executive_summaries':
        summaries = [item for item in candidates if item['content_type'] == 'summary']
        fallback = [item for item in candidates if item['content_type'] == 'snippet']
        sections = sorted(summaries or fallback, key=lambda item: EXPORT_TYPE_ORDER.get(item['content_type'], 5))
    elif mode == 'snippets_only':
        sections = [item for item in candidates if item['content_type'] == 'snippet']
    else:
        sections = []
    statuses = [item['status'] for item in contents] + [document['extraction_status'] for document in article.get('documents', [])]
    issues = sorted({status for status in statuses if status != 'completed'})
    feed_only = bool(completed) and all(item['content_type'] == 'snippet' and item['content_format'] == 'feed' for item in completed) and not any(document['extraction_status'] == 'completed' for document in article.get('documents', []))
    if synthetic or feed_only:
        summary = 'Feed content only'
    elif 'completed' in statuses:
        summary = 'Completed'
    elif issues:
        summary = ', '.join(_export_status(status) for status in issues)
    else:
        summary = 'Not extracted'
    if summary != 'Feed content only' and issues and 'completed' in statuses:
        summary += '; issues: ' + ', '.join(_export_status(status) for status in issues)
    elif summary == 'Feed content only' and issues:
        summary += '; issues: ' + ', '.join(_export_status(status) for status in issues)
    problem_list = []
    for item in contents:
        if item['status'] != 'completed':
            problem_list.append(('content', item['content_type'], item['status'], item['error_reason']))
    for document in article.get('documents', []):
        if document['extraction_status'] != 'completed':
            problem_list.append(('document', document['title'] or document['url'], document['extraction_status'], document['error_reason']))
    return {
        'article': article,
        'level': best_level([item['content_level'] for item in sections], default='L0'),
        'best': _export_best(sections),
        'sections': sections,
        'status': summary,
        'issues': problem_list,
        'truncated': [item for item in contents if item['is_truncated']],
        'synthetic': synthetic,
    }


def export_collection(store, options):
    if not isinstance(options, dict):
        raise ValueError('Expected export options')
    export_format = str(options.get('format') or 'markdown').strip().lower()
    if export_format != 'markdown':
        raise ValueError('Only Markdown export is supported')
    mode = str(options.get('content_mode') or 'best_available').strip().lower()
    if mode not in EXPORT_MODE_LABELS:
        raise ValueError('Invalid export mode')
    story_ids = options.get('story_ids')
    if not isinstance(story_ids, list):
        raise ValueError('story_ids must be a list')
    ids = []
    for value in story_ids:
        try:
            ids.append(int(value))
        except (TypeError, ValueError):
            raise ValueError('Invalid event identifier')
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise ValueError('No events selected')
    if len(ids) > 200:
        raise ValueError('Maximum 200 events per collection export')

    title = (str(options.get('title') or 'Intelligence Collection').strip() or 'Intelligence Collection')[:200]
    query = str(options.get('query') or '').strip()[:300]
    category_filter = str(options.get('categories') or '').strip()[:300]
    include_snippets = bool(options.get('include_snippets', True))
    include_summaries = bool(options.get('include_summaries', True))
    include_documents = bool(options.get('include_documents', True))
    include_notes = bool(options.get('include_notes', True))
    include_evidence = bool(options.get('include_evidence', True))
    include_source_register = bool(options.get('include_source_register', True))

    with store.db() as connection:
        marks = ','.join('?' * len(ids))
        found = {row[0] for row in connection.execute(f'SELECT id FROM stories WHERE id IN ({marks})', ids)}
    if found != set(ids):
        raise ValueError('Unknown event selected')
    stories = {story_id: store.detail(story_id) for story_id in ids}
    publications = sum(len(story['articles']) for story in stories.values())
    if publications > 500:
        raise ValueError('Maximum 500 publications per collection export')

    prepared = []
    coverage = Counter()
    all_issues = []
    truncated = []
    source_ids = sorted({article['source_id'] for story in stories.values() for article in story['articles']})
    for story_id in ids:
        story = stories[story_id]
        articles = []
        for article in story['articles']:
            item = _prepare_export_article(article, mode, include_snippets, include_summaries)
            coverage[item['level']] += 1
            for kind, label, status, reason in item['issues']:
                all_issues.append((article['id'], article['title'], kind, label, status, reason))
            for record in item['truncated']:
                truncated.append((article['id'], article['title'], record['content_type']))
            articles.append(item)
        prepared.append((story, articles))
    sources = {}
    if source_ids:
        marks = ','.join('?' * len(source_ids))
        for row in store.rows(f'SELECT id,name,url,kind,reliability,notes FROM sources WHERE id IN ({marks})', source_ids):
            sources[row['id']] = row

    stamp = dt.datetime.now(UTC)
    collection_id = 'COL-' + stamp.strftime('%Y%m%d-%H%M%S')
    filename = f'signaldesk-collection-{_export_slug(title)}-{stamp.strftime("%Y%m%dT%H%M%SZ")}.md'
    generated = stamp.isoformat(timespec='seconds').replace('+00:00', 'Z')
    out = [
        '# Intelligence Collection',
        '',
        '## 1. Collection metadata',
        '',
        f'- Collection ID: {collection_id}',
        f'- Title: {_md_inline(title)}',
        f'- Generated at: {generated}',
        f'- Search query: {_md_inline(query) if query else "Not specified"}',
        f'- Categories: {_md_inline(category_filter) if category_filter else "All"}',
        f'- Export mode: {EXPORT_MODE_LABELS[mode]}',
        f'- Events selected: {len(ids)}',
        f'- Publications included: {publications}',
        '',
        '## 2. Collection coverage',
        '',
        '| Content level | Publications |',
        '| --- | ---: |',
    ]
    for level in ('L3', 'L2', 'L1', 'L0'):
        out.append(f'| {EXPORT_LEVEL_LABELS[level]} | {coverage.get(level, 0)} |')
    out += ['', 'Coverage counts each included publication once at its best level for this export. It does not imply that better content is unavailable.', '', '## 3. Intelligence events', '']

    seen_fulltext = {}
    seen_documents = {}
    for story, articles in prepared:
        categories = sorted({category for item in articles for category in item['article']['categories']})
        out += [f'### EVT-{story["id"]:06d} — {_md_inline(story["title"])}', '', f'- Status: {_md_inline(story["status"].title())}', f'- Categories: {_md_inline(", ".join(categories)) if categories else "None"}', f'- Publications: {len(articles)}', '']
        if not articles:
            out += ['No publications associated with this event.', '']
        for item in articles:
            article = item['article']
            level = item['level']
            best = item['best']
            out += [f'#### PUB-{article["id"]:06d} — {_md_inline(article["title"])}', '', f'- Publisher: {_md_inline(article["publisher"])}', f'- Source ID: SRC-{article["source_id"]:06d}', f'- Source reliability: {_md_inline(article["reliability"])}', f'- Published at: {_md_inline(article["published"] or "Unknown")}', f'- Retrieved at: {_md_inline(article["collected"])}', f'- Original URL: {_md_url(article["url"])}', f'- Content level: {level} ({_export_level(level)})', f'- Extraction status: {_md_inline(item["status"])}']
            if best and best.get('content_hash'):
                out.append(f'- Extracted text SHA-256: `{best["content_hash"]}`')
            else:
                out.append('- Extracted text SHA-256: Not recorded')
            out.append('')
            document_by_url = {document['url']: document for document in article.get('documents', [])}
            for record in item['sections']:
                heading = {'snippet': 'Snippet', 'summary': 'Executive summary', 'full_text': 'Full text', 'pdf': 'Full text (PDF)'}.get(record['content_type'], 'Content')
                out += [f'##### {heading}', '']
                body = _md_body(record['text_content'])
                document = document_by_url.get(record['origin_url'])
                dedupe_key = None
                if record['content_type'] == 'pdf' and document and document.get('file_hash'):
                    dedupe_key = ('document', document['file_hash'])
                elif record['content_type'] in ('full_text', 'pdf') and record.get('content_hash'):
                    dedupe_key = ('text', record['content_hash'])
                if dedupe_key and dedupe_key in seen_fulltext:
                    out += [f'Content identical to {seen_fulltext[dedupe_key]}; the body is omitted to avoid duplication. The source reference and metadata are retained.', '']
                else:
                    if dedupe_key:
                        seen_fulltext[dedupe_key] = f'PUB-{article["id"]:06d}'
                    out += [body or 'No text recorded.', '']
                if record.get('synthetic'):
                    origin = 'Collected feed excerpt (legacy feed content).'
                elif record['content_type'] == 'snippet' and record['content_format'] == 'feed':
                    origin = 'Original feed snippet.'
                elif record['content_type'] == 'snippet':
                    origin = 'Derived excerpt from the public page.'
                elif record['content_type'] == 'summary':
                    origin = 'Publisher-provided summary.'
                elif record['content_type'] == 'pdf':
                    origin = 'Extracted public PDF text.'
                else:
                    origin = 'Extracted public page text.'
                out += [f'- Source: {origin}', f'- Origin URL: {_md_url(record["origin_url"])}', f'- Retrieved at: {_md_inline(record["retrieved_at"] or "Unknown")}', f'- Extractor: {_md_inline(record["extractor_version"])}']
                if record['content_type'] == 'pdf' and document and document.get('page_count') is not None:
                    out.append(f'- Pages: {document["page_count"]}')
                if record.get('content_hash'):
                    out.append(f'- Text SHA-256: `{record["content_hash"]}`')
                if record.get('is_truncated'):
                    out.append('- Truncated: Yes; the stored text may be incomplete.')
                out.append('')
            if item['issues']:
                out += ['##### Extraction issues', '']
                for kind, label, status, reason in item['issues']:
                    if kind == 'content':
                        out.append(f'- Content {EXPORT_CONTENT_LABELS.get(label, label)} — {_export_status(status)}: {_md_code(reason)}')
                    else:
                        out.append(f'- Document {_md_inline(label)} — {_export_status(status)}: {_md_code(reason)}')
                out.append('')
            if include_documents and article.get('documents'):
                out += ['##### Associated documents', '']
                for document in article['documents']:
                    out.append(f'- **{_md_inline(document["title"] or document["url"])}**')
                    out.append(f'  - URL: {_md_url(document["url"])}')
                    out.append(f'  - SHA-256: `{document["file_hash"]}`' if document['file_hash'] else '  - SHA-256: Not recorded')
                    if document.get('mime_type'):
                        out.append(f'  - MIME type: {_md_inline(document["mime_type"])}')
                    if document.get('page_count') is not None:
                        out.append(f'  - Pages: {document["page_count"]}')
                    if document.get('file_size') is not None:
                        out.append(f'  - Size: {document["file_size"]} bytes')
                    if document.get('retrieved_at'):
                        out.append(f'  - Retrieved at: {_md_inline(document["retrieved_at"])}')
                    out.append(f'  - Extraction status: {_export_status(document["extraction_status"])}')
                    if document.get('error_reason'):
                        out.append(f'  - Reason: {_md_inline(document["error_reason"])}')
                    if document.get('file_hash'):
                        previous = seen_documents.get(document['file_hash'])
                        if previous and previous != article['id']:
                            out.append(f'  - Duplicate document hash also referenced by PUB-{previous:06d}; every source reference is retained.')
                        elif not previous:
                            seen_documents[document['file_hash']] = article['id']
                    out.append('')
        if include_notes:
            out += ['#### Analyst notes', '', 'Analyst-authored material; it is not publisher content.', '']
            notes = _md_body(story.get('notes') or '')
            out += [notes or 'No analyst notes recorded.', '']
        if include_evidence:
            out += ['#### Evidence register', '', 'Analyst assessments; they are not publisher content.', '']
            if story.get('evidence'):
                for evidence in story['evidence']:
                    linked = f'PUB-{evidence["article_id"]:06d}' if evidence.get('article_id') else 'Not linked'
                    out += [f'- **EVD-{evidence["id"]:06d}** — {_md_inline(evidence["claim"])}', f'  - Assessment: {_md_inline(evidence["assessment"])}', f'  - Linked publication: {linked}', f'  - Notes: {_md_inline(evidence["notes"]) or "None"}', f'  - Created at: {_md_inline(evidence["created"])}']
                out.append('')
            else:
                out += ['No evidence claims recorded.', '']

    section = 4
    if include_source_register:
        out += [f'## {section}. Source register', '', 'Only sources referenced by the selected publications are listed. Reliability reflects your source register, not an independent assessment.', '', '| Source ID | Name | Type | Reliability | Feed URL | Notes |', '| --- | --- | --- | --- | --- | --- |']
        if not source_ids:
            out += ['| — | No sources referenced | — | — | — | — |']
        for source_id in source_ids:
            source = sources.get(source_id)
            if not source:
                continue
            out.append(f'| SRC-{source_id:06d} | {_md_inline(source["name"])} | {_md_inline(source["kind"])} | {_md_inline(source["reliability"])} | {_md_url(source["url"])} | {_md_inline(source["notes"]) or "—"} |')
        out.append('')
        section += 1

    out += [f'## {section}. Collection limitations', '', 'This section records restrictions, failures and incomplete content. It does not imply that missing content was reviewed.', '']
    restricted = sorted({issue[0] for issue in all_issues if issue[4] == 'restricted'})
    failed = [issue for issue in all_issues if issue[4] == 'failed']
    cancelled = sorted({issue[0] for issue in all_issues if issue[4] == 'cancelled'})
    pending = sorted({issue[0] for issue in all_issues if issue[4] in ('pending', 'extracting')})
    unsupported_documents = [issue for issue in all_issues if issue[4] == 'unsupported' and issue[2] == 'document']
    unsupported_content = sorted({issue[0] for issue in all_issues if issue[4] == 'unsupported' and issue[2] == 'content'})
    out += [f'- Restricted publications: {len(restricted)}', f'- Failed extractions: {len(failed)}', f'- Unsupported documents: {len(unsupported_documents)}']
    if unsupported_content:
        out.append(f'- Unsupported content records: {len(unsupported_content)} publications')
    if cancelled:
        out.append(f'- Cancelled publications: {len(cancelled)}')
    if pending:
        out.append(f'- Pending or in-progress publications: {len(pending)}')
    out.append(f'- Truncated content: {len(truncated)}')
    out.append('')
    if not all_issues and not truncated:
        out += ['No restrictions or extraction failures were recorded for the selected publications.', '']
    else:
        for status in ('restricted', 'failed', 'unsupported', 'pending', 'extracting', 'cancelled'):
            items = [issue for issue in all_issues if issue[4] == status]
            if not items:
                continue
            out += [f'### {_export_status(status)}', '']
            for article_id, article_title, kind, label, _status, reason in items:
                label_text = EXPORT_CONTENT_LABELS.get(label, label) if kind == 'content' else _md_inline(label)
                kind_text = 'Content' if kind == 'content' else 'Document'
                out.append(f'- PUB-{article_id:06d} — {_md_inline(article_title)} — {kind_text} {label_text}: {_md_code(reason)}')
            out.append('')
        if truncated:
            out += ['### Truncated content', '']
            for article_id, article_title, content_type in truncated:
                out.append(f'- PUB-{article_id:06d} — {_md_inline(article_title)} — {content_type} text is incomplete.')
            out.append('')

    out += ['---', '', "Generated by SignalDesk. Publication content remains subject to the publisher's terms; this export does not grant redistribution rights.", '']
    markdown = re.sub(r'\n{3,}', '\n\n', '\n'.join(out)).strip() + '\n'
    return {'markdown': markdown, 'filename': filename, 'collection_id': collection_id, 'events': len(ids), 'publications': publications}
