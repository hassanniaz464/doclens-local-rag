import contextlib
import io
import json
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
import zipfile
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from doclens_core.documents import chunk_units, iter_documents, units_from_bytes, SENSITIVE
from doclens_core.index import Index, answer_extractive
from doclens_core.generate import answer, safe_model
from doclens_core.web import handler_for

class DocLensTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.base=Path(self.tmp.name)
        self.docs=self.base/"docs"
        self.docs.mkdir()
        (self.docs/"admissions.md").write_text("# Admissions\nThe application deadline is March 15, 2027.\nFinal results must arrive by August 10.\n",encoding="utf-8")
        (self.docs/"refund.txt").write_text("Refund policy\nWorkshop registrations are refundable until seven days before the event.\n",encoding="utf-8")
        self.index=Index(self.base/"index.sqlite3")
        self.index.update(self.docs)
    def tearDown(self):
        self.tmp.cleanup()
    def test_search_citation(self):
        hits=self.index.search("What is the application deadline?")
        self.assertEqual(hits[0].citation,1)
        self.assertIn("admissions.md",hits[0].filename)
        self.assertIn("March 15",hits[0].text)
        self.assertTrue(hits[0].location.startswith("lines"))
    def test_extractive_answer(self):
        r=answer_extractive("application deadline",self.index.search("application deadline"))
        self.assertIn("March 15, 2027",r["answer"])
        self.assertIn("[1]",r["answer"])
        self.assertEqual(r["engine"],"extractive")
    def test_refundable_inflection(self):
        r=answer_extractive("refund policy",self.index.search("refund policy"))
        self.assertIn("seven days",r["answer"])
    def test_no_evidence(self):
        r=answer_extractive("zebra volcano",self.index.search("zebra volcano"))
        self.assertFalse(r["grounded"])
        self.assertEqual(r["sources"],[])
    def test_incremental_update_and_delete(self):
        self.assertEqual(self.index.update(self.docs)["unchanged"],2)
        (self.docs/"admissions.md").write_text("The application deadline is April 20, 2027.",encoding="utf-8")
        self.assertEqual(self.index.update(self.docs)["indexed"],1)
        a=self.index.search("application deadline")[0].text
        self.assertIn("April 20",a)
        self.assertNotIn("March 15",a)
        (self.docs/"admissions.md").unlink()
        self.assertEqual(self.index.update(self.docs)["removed"],1)
        self.assertEqual(self.index.search("application deadline"),[])
    def test_sensitive_names_and_hiding(self):
        for name in ("passport.txt","EID.pdf","bank_statement.txt",".env.txt","passwords.json"):
            (self.docs/name).write_text("PRIVATE-SYNTHETIC",encoding="utf-8")
        names={p.name for p in iter_documents(self.docs)}
        self.assertEqual(names,{"admissions.md","refund.txt"})
        self.index.update(self.docs)
        self.assertFalse(self.index.search("PRIVATE-SYNTHETIC"))
    def test_symlink_skip(self):
        outside=self.base/"outside.txt"
        outside.write_text("not indexed",encoding="utf-8")
        try:
            (self.docs/"link.txt").symlink_to(outside)
        except OSError:
            self.skipTest("Symlinks unavailable on this system")
        self.assertNotIn("link.txt",{p.name for p in iter_documents(self.docs)})
    def test_file_filter_and_query_injection(self):
        self.assertFalse(self.index.search("application deadline",document_filter="refund"))
        self.index.search('"; DROP TABLE documents; --')
        self.assertEqual(self.index.stats()["documents"],2)
    def test_long_line_chunks(self):
        chunks=list(chunk_units([("word "*900,None)],target_chars=500))
        self.assertGreater(len(chunks),1)
        self.assertTrue(all(c.location=="line 1" for c in chunks))
        self.assertTrue(all(len(c.text)<=500 for c in chunks))
    def test_docx_extraction(self):
        p=self.docs/"sample.docx"
        with zipfile.ZipFile(p,"w") as z:
            z.writestr("word/document.xml",'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Project titanium</w:t></w:r></w:p></w:body></w:document>')
        self.index.update(self.docs)
        hit=self.index.search("titanium")[0]
        self.assertEqual(hit.location,"paragraph 1")
        self.assertIn("Project titanium",hit.text)
    def test_clear_does_not_delete_sources(self):
        self.index.clear()
        self.assertEqual(self.index.stats(),{"documents":0,"chunks":0})
        self.assertTrue((self.docs/"admissions.md").exists())
    def test_offline_generation_guard(self):
        hits=self.index.search("application deadline")
        with patch("doclens_core.generate.ollama_json") as req:
            r=answer("application deadline",hits,"some-model",False)
            req.assert_not_called()
        self.assertEqual(r["engine"],"extractive")
        self.assertFalse(safe_model("foo:cloud", [{"name":"foo:cloud","size":1}]))
        self.assertTrue(safe_model("foo:latest", [{"name":"foo:latest","size":1}]))
    def test_generation_validates_citation_ids(self):
        hits=self.index.search("application deadline")
        tags={"models":[{"name":"test:latest","size":100}]}
        with patch("doclens_core.generate.ollama_json",side_effect=[tags,{"done":True,"response":"March 15, 2027. [1]"}]):
            r=answer("application deadline",hits,"test:latest",True)
        self.assertEqual(r["engine"],"ollama:test:latest")
        with patch("doclens_core.generate.ollama_json",side_effect=[tags,{"done":True,"response":"March 15. [999]"}]):
            r=answer("application deadline",hits,"test:latest",True)
        self.assertEqual(r["engine"],"extractive")
    def test_browser_api_loopback_and_no_cross_origin(self):
        server=ThreadingHTTPServer(("127.0.0.1",0),None)
        port=server.server_port
        server.RequestHandlerClass=handler_for(self.index.db,port)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            base=f"http://127.0.0.1:{port}"
            with urllib.request.urlopen(base+"/api/stats",timeout=3) as r:
                self.assertEqual(json.load(r)["documents"],2)
            data=json.dumps({"query":"application deadline","limit":3}).encode()
            req=urllib.request.Request(base+"/api/ask",data=data,headers={"Content-Type":"application/json"})
            with urllib.request.urlopen(req,timeout=3) as r:
                self.assertIn("March 15",json.load(r)["answer"])
            bad=urllib.request.Request(base+"/api/ask",data=data,headers={"Content-Type":"application/json","Origin":"https://example.com"})
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(bad,timeout=3)
            self.assertEqual(e.exception.code,403)
        finally:
            server.shutdown();server.server_close();thread.join(timeout=3)

if __name__=="__main__":
    unittest.main()
