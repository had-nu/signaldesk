import argparse
import datetime as dt
import json
import mimetypes
import os
import sqlite3
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from core import Store, CATEGORIES, export_story, export_collection, now
from extraction.jobs import ExtractionRunner, parse_job_id

STATIC=Path(__file__).with_name('static')
def handler(store,port,extraction=None):
    extraction=extraction or ExtractionRunner(store)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,fmt,*args): pass
        def send_payload(self,obj,status=200,extra=None):
            self.send_bytes(json.dumps(obj,ensure_ascii=False).encode(),'application/json; charset=utf-8',status,extra)
        def send_bytes(self,data,ctype,status=200,extra=None):
            self.send_response(status); self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)))
            self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('Cache-Control','no-store')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            if extra:
                for k,v in extra.items():self.send_header(k,v)
            self.end_headers();self.wfile.write(data)
        def authorised(self,mutating=False):
            valid={f'127.0.0.1:{port}',f'localhost:{port}'}
            if self.headers.get('Host') not in valid: raise PermissionError('Local host only')
            origin=self.headers.get('Origin')
            if mutating and origin and origin not in {'http://'+x for x in valid}: raise PermissionError('Cross-origin request blocked')
            if mutating and self.headers.get('Content-Type','').split(';')[0]!='application/json': raise ValueError('Expected application/json')
        def body(self):
            length=int(self.headers.get('Content-Length',0))
            if length<0 or length>65536: raise ValueError('Request too large')
            data=json.loads(self.rfile.read(length) or b'{}')
            if not isinstance(data,dict): raise ValueError('Expected object')
            return data
        def do_GET(self):
            try:
                self.authorised(); u=urllib.parse.urlsplit(self.path); p=u.path; q={k:v[0] for k,v in urllib.parse.parse_qs(u.query).items()}
                if p in ('/','/app.js','/style.css','/icon.png'):
                    f=STATIC/({'/':'index.html'}.get(p,p[1:]));ctype=mimetypes.guess_type(f)[0] or 'text/plain';self.send_bytes(f.read_bytes(),ctype+('; charset=utf-8' if ctype.startswith('text/') else ''));return
                if p=='/api/stories':
                    args=(q.get('q',''),q.get('category',''),q.get('status',''),q.get('pinned')=='1')
                    self.send_payload(store.stories(*args,limit=int(q.get('limit',250)),offset=int(q.get('offset',0))),extra={'X-Total-Count':str(store.story_total(*args))})
                elif p=='/api/stories/selection':
                    args=(q.get('q',''),q.get('category',''),q.get('status',''),q.get('pinned')=='1')
                    self.send_payload(store.story_selection(*args,limit=int(q.get('limit',200))))
                elif p=='/api/sources': self.send_payload(store.rows('SELECT id,name,url,kind,reliability,notes,enabled,last_attempt,last_success,error,(SELECT count(*) FROM articles a WHERE a.source_id=s.id) AS articles FROM sources s ORDER BY name'))
                elif p=='/api/watches':
                    rows=store.rows('SELECT * FROM watches ORDER BY id DESC')
                    for r in rows:r['matches']=store.story_total(r['query'])
                    self.send_payload(rows)
                elif p=='/api/status':
                    with store.db() as c:
                        metrics={name:c.execute(sql).fetchone()[0] for name,sql in {'events':'SELECT count(*) FROM stories','publications':'SELECT count(*) FROM articles','sources':'SELECT count(*) FROM sources WHERE enabled=1','unreviewed':"SELECT count(*) FROM stories WHERE status='new'",'demo':'SELECT count(*) FROM stories WHERE demo=1','feed_errors':'SELECT count(*) FROM sources WHERE enabled=1 AND error IS NOT NULL'}.items()}
                    self.send_payload({'metrics':metrics,'refresh':store.refresh_state,'categories':list(CATEGORIES)+['General']})
                elif p.startswith('/api/article/') and p.endswith('/content'):
                    parts=p.split('/'); self.send_payload(store.article_content(int(parts[3])))
                elif p.startswith('/api/extraction/jobs/'):
                    parts=p.split('/'); self.send_payload(store.extraction_job(parse_job_id(parts[4])))
                elif p.startswith('/api/story/'):
                    parts=p.split('/');story=store.detail(int(parts[3]))
                    if len(parts)==5 and parts[4]=='export':self.send_bytes(export_story(story).encode(),'text/markdown; charset=utf-8',extra={'Content-Disposition':f'attachment; filename="EVT-{story["id"]:06d}.md"'})
                    else:self.send_payload(story)
                elif p=='/api/export/sources':
                    import csv,io
                    b=io.StringIO();w=csv.writer(b);w.writerow(['Source ID','Publisher','Feed URL','Type','Reliability','Notes','Last success','Enabled'])
                    def safe(v):return "'"+v if isinstance(v,str) and v[:1] in ('=','+','-','@','\t','\r') else v
                    for r in store.rows('SELECT * FROM sources ORDER BY id'):w.writerow([safe(v) for v in (f'SRC-{r["id"]:06d}',r['name'],r['url'],r['kind'],r['reliability'],r['notes'],r['last_success'],r['enabled'])])
                    self.send_bytes(b.getvalue().encode('utf-8-sig'),'text/csv; charset=utf-8',extra={'Content-Disposition':'attachment; filename="Source_Register.csv"'})
                else:self.send_payload({'error':'Not found'},404)
            except PermissionError as e:self.send_payload({'error':str(e)},403)
            except (ValueError,KeyError,IndexError,sqlite3.Error) as e:self.send_payload({'error':str(e)},400)
        def do_POST(self):
            try:
                self.authorised(True);p=urllib.parse.urlsplit(self.path).path;o=self.body()
                if p=='/api/refresh':self.send_payload({'started':store.refresh()});return
                if p=='/api/demo':store.demo()
                elif p=='/api/sources':store.add_source(o)
                elif p.startswith('/api/source/'):
                    sid=int(p.split('/')[3]);rel=o.get('reliability','F')
                    if rel not in ('A','B','C','D','E','F'):raise ValueError('Invalid reliability')
                    with store.db() as c:c.execute('UPDATE sources SET reliability=?,notes=?,enabled=? WHERE id=?',(rel,str(o.get('notes',''))[:3000],int(bool(o.get('enabled'))),sid))
                elif p=='/api/watches':
                    name=str(o['name']).strip()[:160];query=str(o['query']).strip()[:300];priority=o.get('priority','Medium')
                    if not name or not query or priority not in ('High','Medium','Low'):raise ValueError('Invalid watch')
                    with store.db() as c:c.execute('INSERT INTO watches(name,query,priority,created) VALUES(?,?,?,?)',(name,query,priority,now()))
                elif p.startswith('/api/watch/'):
                    with store.db() as c:c.execute('DELETE FROM watches WHERE id=?',(int(p.split('/')[3]),))
                elif p=='/api/export/collection':
                    result=export_collection(store,o)
                    self.send_bytes(result['markdown'].encode('utf-8'),'text/markdown; charset=utf-8',extra={'Content-Disposition':f'attachment; filename="{result["filename"]}"','X-Collection-ID':result['collection_id'],'X-Collection-Events':str(result['events']),'X-Collection-Publications':str(result['publications'])})
                    return
                elif p=='/api/extraction/jobs':
                    story_ids=o.get('story_ids')
                    if not isinstance(story_ids,list):raise ValueError('story_ids must be a list')
                    job=store.create_extraction_job(story_ids=story_ids,force_refresh=bool(o.get('force_refresh')),include_pdf=bool(o.get('include_pdf',True)))
                    extraction.start(job['id']);self.send_payload(job,202);return
                elif p.startswith('/api/extraction/jobs/') and p.endswith('/cancel'):
                    parts=p.split('/');self.send_payload(store.cancel_job(parse_job_id(parts[4])));return
                elif p.startswith('/api/article/') and p.endswith('/extract'):
                    parts=p.split('/');aid=int(parts[3])
                    job=store.create_extraction_job(article_ids=[aid],force_refresh=bool(o.get('force_refresh')),include_pdf=bool(o.get('include_pdf',True)))
                    extraction.start(job['id']);self.send_payload(job,202);return
                elif p.startswith('/api/story/'):
                    parts=p.split('/');sid=int(parts[3]);store.detail(sid)
                    if len(parts)==4:store.update_story(sid,o)
                    elif parts[4]=='evidence':store.add_evidence(sid,o)
                    elif parts[4]=='split':store.split(sid,int(o['article_id']))
                    else:raise ValueError('Unknown action')
                else:self.send_payload({'error':'Not found'},404);return
                self.send_payload({'ok':True})
            except PermissionError as e:self.send_payload({'error':str(e)},403)
            except (ValueError,KeyError,IndexError,TypeError,sqlite3.Error) as e:self.send_payload({'error':str(e)},400)
    return Handler

def main():
    p=argparse.ArgumentParser(description='SignalDesk CTI — private local research desk');p.add_argument('--port',type=int,default=8765);p.add_argument('--data',default=str(Path.home()/'.signaldesk'/'signaldesk.db'));p.add_argument('--interval',type=int,default=60,help='Refresh interval in minutes; 0 disables scheduled collection');p.add_argument('--demo',action='store_true');p.add_argument('--no-default-sources',action='store_true');p.add_argument('--recategorize',action='store_true',help='Re-evaluate category tags for existing publications and exit');args=p.parse_args()
    path=Path(args.data).expanduser().resolve();path.parent.mkdir(parents=True,exist_ok=True);store=Store(path)
    if not args.no_default_sources:store.seed_sources()
    if args.recategorize:print(f'Re-categorised {store.recategorize()} publications');return
    if args.demo:store.demo()
    if args.interval>0:
        def loop():
            while True:time.sleep(max(5,args.interval)*60);store.refresh()
        threading.Thread(target=loop,daemon=True).start()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),handler(store,args.port))
    print(f'SignalDesk CTI running at http://127.0.0.1:{args.port}\nData: {path}',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

if __name__=='__main__':main()
