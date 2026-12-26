import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi.testclient import TestClient
from app import create_app
from store import Store, RateLimit

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(str(Path(self.temp.name)/"db.sqlite"),"s"*40)
        self.token="a"*40
        self.client=TestClient(create_app(self.store,self.token))
        self.headers={"Authorization":"Bearer "+self.token}
    def tearDown(self):
        self.client.close()
        self.temp.cleanup()
    def test_domain_only(self):
        for value in ["1234567890123456","https://example.com","a@b.com","example.com/path"]:
            with self.assertRaises(ValueError): self.store.submit(1,"phishing",value)
    def test_duplicate(self):
        first=self.store.submit(1,"phishing","Example.com")
        self.assertEqual(self.store.submit(1,"phishing","example.com"),(first[0],False))
    def test_limit(self):
        for n in range(10): self.store.submit(1,"phishing",f"site{n}.example.com")
        with self.assertRaises(RateLimit): self.store.submit(1,"phishing","extra.example.com")
    def test_concurrent(self):
        with ThreadPoolExecutor(max_workers=20) as pool:
            result=list(pool.map(lambda i:self.store.submit(i+1,"phishing","example.com"),range(100)))
        self.assertEqual(len(set(x[0] for x in result)),100)
    def test_duplicate_concurrent(self):
        with ThreadPoolExecutor(max_workers=12) as pool:
            result=list(pool.map(lambda i:self.store.submit(1,"phishing","example.com"),range(30)))
        self.assertEqual(sum(x[1] for x in result),1)
    def test_auth(self):
        self.assertEqual(self.client.get("/api/reports").status_code,401)
        self.assertEqual(self.client.get("/api/reports",headers=self.headers).json(),[])
    def test_audit_and_no_actor(self):
        report_id,_=self.store.submit(1,"phishing","example.com")
        row=self.client.get("/api/reports",headers=self.headers).json()[0]
        self.assertNotIn("actor",row)
        r=self.client.patch(f"/api/reports/{report_id}",headers=self.headers,json={"status":"closed","reason":"reviewed"})
        self.assertEqual(r.json(),{"changed":True})
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM audit").fetchone()[0],1)
    def test_health(self):
        self.assertEqual(self.client.get("/health").json(),{"ok":True})
        self.assertIn("frame-ancestors",self.client.get("/").headers["content-security-policy"])

if __name__=="__main__": unittest.main()
