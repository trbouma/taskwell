"""Synthetic signed-in and anonymous visitors. No external services or payments."""
from contextlib import closing
import hashlib
import os
import time
import unittest
from unittest.mock import patch

import server
import session_images
import test_balances

RID = "a"*32
OWNER = (server.ISSUER, "private-test-user")
ORIGIN = {"Origin": server.SITE}


class Shares(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, TASKWELL_ASSIGNMENTS="true",
                                    TASKWELL_METERED_ASSIGNMENTS="true", TASKWELL_TESTDRIVE="true"))
        self.f = test_balances.Balances()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.v = self.f.vault
        self.guest = self.f.login(None)
        self.idx = self.v.tag("session-work-v1", *OWNER)
        self.report = dict(id=RID, status="complete", model="demo", title="Private instructions",
                           source="private-handle", parent="parent-id", charged=600,
                           answers=[dict(step="Draft", answer="Private draft"),
                                    dict(step="Final", answer="# Final result")])
        self.store([self.report])

    def store(self, rows, idx=None):
        with closing(self.v.connect()) as db, db:
            self.v.write(db, idx or self.idx, dict(version=0, reports=rows))

    def owner(self, op, client=None, store="session", headers=None):
        return (client or self.f.client).post("/balances/shares/"+store+"/"+RID+"/"+op, json={},
                                              headers=self.f.headers if headers is None else headers)

    def visit(self, url):
        return self.guest.post("/share/result", headers=ORIGIN, json=url.split("#")[1])

    def test_share_version_revoke_and_replace(self):
        self.assertIsNone(self.owner("status").json()["url"])
        url = self.owner("create").json()["url"]
        self.assertTrue(url.startswith(server.SITE+"/share#"))
        self.assertEqual(self.owner("create").json()["url"], url)
        self.assertEqual(self.owner("status").json()["url"], url)
        self.assertNotIn(url.split("#")[1].encode(), self.v.path.read_bytes())
        other = dict(self.report, id="b"*32, parent=RID, answers=[dict(step="Final",answer="other")])
        self.store([other,self.report])
        response = self.visit(url)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.json(),dict(answer="# Final result",research=False,
                         parts=[dict(tag="h1", children=["Final result"])]))
        self.assertIsNone(self.owner("revoke").json()["url"])
        self.assertEqual(self.visit(url).status_code,404)
        replacement = self.owner("create").json()["url"]
        self.assertNotEqual(replacement,url)
        self.assertEqual(self.visit(url).status_code,404)
        self.store([other])
        self.assertEqual(self.visit(replacement).status_code,404)
        self.f.exchange.assert_not_called()

    def test_access(self):
        url = self.owner("create").json()["url"]
        for op in ("create","status","revoke"):
            self.assertEqual(self.owner(op,self.guest).status_code,401)
            self.assertEqual(self.owner(op,self.f.login("someone-else")).status_code,404)
            self.assertEqual(self.owner(op,headers=ORIGIN).status_code,403)
            self.assertEqual(self.owner(op,headers={**self.f.headers,"Origin":"https://example.org"}).status_code,403)
        self.assertEqual(self.visit(url).status_code,200)
        self.assertEqual(self.visit(url[:-1]+"!").status_code,404)
        self.assertEqual(self.visit("#"+"Z"*43).status_code,404)
        self.assertEqual(self.guest.post("/share/result",json=url.split("#")[1]).status_code,403)
        shell = self.guest.get("/share")
        self.assertEqual(shell.status_code,200)
        self.assertIn("noindex",shell.headers["X-Robots-Tag"])
        self.assertEqual(shell.headers["Referrer-Policy"],"no-referrer")
        self.assertNotIn("taskwell-csrf",shell.text)
        self.assertNotIn("set-cookie",shell.headers)

    def test_working_balance_and_incomplete(self):
        idx = self.v.tag("balance", *OWNER, test_balances.A.id)
        def create():
            return self.owner("create",store=test_balances.A.id)
        for row in [dict(self.report,status="pending"),dict(self.report,answers=self.report["answers"][:1])]:
            self.store([row],idx)
            self.assertEqual(create().status_code,404)
        self.store([self.report],idx)
        url = create().json()["url"]
        self.assertEqual(self.visit(url).json()["answer"],"# Final result")
        self.assertIsNone(self.owner("status").json()["url"])
        self.store([],idx)
        self.assertEqual(self.visit(url).status_code,404)

    def test_shared_vector_and_revocation(self):
        raw = b'<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024"><path d="M0 0L5 0L5 5Z"/></svg>'
        receipt = dict(expires_at=int(time.time())+200, sha256=hashlib.sha256(raw).hexdigest(),
                       terms=dict(model=session_images.VECTOR_MODEL))
        rows = [dict(self.report, image=receipt, answers=[])]
        self.store(rows)
        with closing(self.v.connect()) as db, db:
            session_images.store(db, self.v, self.idx, rows, dict(receipt=receipt, raw=raw))
        url = self.owner("create").json()["url"]
        response = self.visit(url)
        self.assertEqual(response.content, raw)
        self.assertEqual(response.headers["Content-Type"], "image/svg+xml")
        self.assertIn("sandbox", response.headers["Content-Security-Policy"])
        self.owner("revoke")
        self.assertEqual(self.visit(url).status_code, 404)

    def test_image_deadline(self):
        png = b"synthetic PNG"
        expiry = int(time.time()) + 200
        receipt = dict(expires_at=expiry, sha256=hashlib.sha256(png).hexdigest(), remaining=123)
        rows = [dict(self.report, image=receipt, answers=[])]
        self.store(rows)
        with closing(self.v.connect()) as db, db:
            session_images.store(db,self.v,self.idx,rows,dict(receipt=receipt,raw=png))
        data = self.owner("create").json()
        self.assertEqual(data["expires"],expiry)
        response = self.visit(data["url"])
        self.assertEqual(response.headers["Content-Type"],"image/png")
        self.assertEqual(response.content,png)
        with patch("shares.time.time",return_value=expiry+1):
            self.assertEqual(self.visit(data["url"]).status_code,410)
            self.assertEqual(self.owner("create").status_code,410)
