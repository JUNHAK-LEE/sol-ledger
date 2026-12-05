"""Local integration checks covering JSON, access restrictions, and demo provenance."""
import json
import threading
import unittest
from http.client import HTTPConnection
from server import local_server, ROOT
from engine import build_report

class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sample=json.loads((ROOT/'examples/illustrative.json').read_text())
        cls.server=local_server(0,lambda address:dict(build_report(cls.sample), synthetic=True))
        cls.worker=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.worker.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.worker.join()
    def query(self,path,headers=None):
        c=HTTPConnection('127.0.0.1',self.server.server_port,timeout=4)
        try:
            c.request('GET',path,headers=headers or {})
            r=c.getresponse()
            return r.status,r.read()
        finally: c.close()
    def test_demo(self):
        status,body=self.query('/demo.js')
        self.assertEqual(status,200)
        obj=json.loads(body.decode().partition('=')[2].strip().rstrip(';'))
        self.assertIs(obj['synthetic'],True)
        self.assertEqual(obj['event_count'],3)
        self.assertAlmostEqual(obj['change_usd'],160.99871)
    def test_address(self):
        status,_=self.query('/api/report?address=invalid')
        self.assertEqual(status,400)
    def test_no_env(self):
        self.assertEqual(self.query('/.env')[0],404)
    def test_external(self):
        for h in [{'Host':'example.org'},{'Origin':'https://example.org'},{'Sec-Fetch-Site':'cross-site'}]:
            self.assertEqual(self.query('/api/report?address='+'1'*32,h)[0],403)
    def test_endpoint(self):
        status,body=self.query('/api/report?address='+'1'*32)
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body)['scope'],'native_SOL')
