"""Local read-only web server. Run python3 server.py (no pip installation)."""
import argparse
import json
import os
from pathlib import Path
import re
from threading import BoundedSemaphore
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from engine import build_report
from sources import SourceError

ROOT = Path(__file__).resolve().parent
WEB = ROOT/'web'
ALLOWED_KEYS = {'SOLANA_RPC_URL','COINGECKO_DEMO_API_KEY','COINGECKO_PRO_API_KEY'}
GATE = BoundedSemaphore(1)

def load_local_config():
    """Only explicitly allowlisted data-provider settings. No shell execution."""
    file = ROOT/'.env'
    if not file.is_file():
        return
    for line in file.read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.lstrip().startswith('#') or '=' not in line:
            continue
        key, val = line.split('=',1)
        if key.strip() in ALLOWED_KEYS and val.strip():
            val = val.strip()
            if val[0:1] in ("'",'"') and len(val)>=2 and val[-1:]==val[:1]:
                val = val[1:-1]
            os.environ.setdefault(key.strip(), val)

def get_live(address):
    from sources import fetch_snapshot
    snap = fetch_snapshot(address, days=7)
    return dict(build_report(snap), synthetic=False, data_kind='live')

class Handler(BaseHTTPRequestHandler):
    server_version='WalletReport/1'
    def log_message(self, *args):
        pass  # Never log addresses, query strings or provider keys.
    def send_bytes(self,status,body,kind):
        self.send_response(status)
        self.send_header('Content-Type',kind)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Frame-Options','DENY')
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):
            pass
    def send_json(self,status,obj):
        self.send_bytes(status,json.dumps(obj,ensure_ascii=False,allow_nan=False).encode('utf-8'),'application/json; charset=utf-8')
    def do_GET(self):
        if len(self.path)>512:
            return self.send_json(414,{'error':'Request too long.'})
        if self.headers.get('Host') not in self.server.allowed_hosts:
            return self.send_json(403,{'error':'Use the local server address printed in your terminal.'})
        if self.headers.get('Sec-Fetch-Site','')=='cross-site' and self.path.startswith('/api/'):
            return self.send_json(403,{'error':'Open the report from this local server.'})
        origin=self.headers.get('Origin')
        if origin and origin != 'http://'+self.headers.get('Host',''):
            return self.send_json(403,{'error':'Cross-origin requests are disabled.'})
        try:
            u=urlsplit(self.path)
        except ValueError:
            return self.send_json(400,{'error':'Invalid path.'})
        assets={'/':('index.html','text/html; charset=utf-8'),'/index.html':('index.html','text/html; charset=utf-8'),
                '/demo.js':('demo.js','text/javascript; charset=utf-8')}
        if u.path in assets:
            name,mime=assets[u.path]
            return self.send_bytes(200,(WEB/name).read_bytes(),mime)
        if u.path=='/favicon.ico':
            return self.send_bytes(204,b'','image/x-icon')
        if u.path!='/api/report':
            return self.send_json(404,{'error':'Unknown endpoint.'})
        q=parse_qs(u.query,keep_blank_values=True)
        if set(q)!={'address'} or len(q['address'])!=1 or not re.fullmatch('[1-9A-HJ-NP-Za-km-z]{32,44}',q['address'][0]):
            return self.send_json(400,{'error':'공개 Solana 주소 하나만 입력하세요. Enter one public Solana address.'})
        if not GATE.acquire(blocking=False):
            return self.send_json(429,{'error':'다른 리포트 조회가 진행 중입니다. Please try again in a moment.'})
        try:
            report=self.server.make_report(q['address'][0])
            return self.send_json(200,report)
        except SourceError as exc:
            return self.send_json(503,{'error':str(exc)})
        except ValueError as exc:
            return self.send_json(422,{'error':str(exc)})
        except Exception:
            return self.send_json(503,{'error':'자료를 완전히 검증하지 못했습니다. No report was issued.'})
        finally:
            GATE.release()

def local_server(port,make_report=get_live):
    srv=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    port=srv.server_address[1]
    srv.allowed_hosts={f'127.0.0.1:{port}',f'localhost:{port}'}
    srv.make_report=make_report
    return srv

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port',type=int,default=8765)
    args=p.parse_args()
    load_local_config()
    with local_server(args.port) as app:
        print(f'Open http://127.0.0.1:{app.server_port} in your browser. Stop with Ctrl-C.',flush=True)
        try:
            app.serve_forever()
        except KeyboardInterrupt:
            pass
