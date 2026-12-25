import os
import unittest
from unittest.mock import patch

import httpx

import library
import test_pairing
import server


class Library(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, TASKWELL_ACORN_RECORDS="true")
        env.start()
        self.addCleanup(env.stop)
        self.account = test_pairing.Pairing()
        self.account.setUp()
        self.addCleanup(self.account.doCleanups)
        self.client = self.account.browser
        self.headers = {"Origin":server.SITE, "X-Taskwell-CSRF":self.account.csrf}
        self.link = dict(state="Active",id="b"*32,allowed=["report.list"])
        self.command = dict(op="report.list",id=self.link["id"])

    def test_ui_and_switches(self):
        for switch in ("TASKWELL_ACORN_RECORDS","TASKWELL_ACORN_PAIRING"):
            with patch.dict(os.environ, **{switch:"false"}):
                client = self.account.client()
                self.assertEqual(client.get("/library").status_code,404)
                self.assertEqual(client.get("/library/data").status_code,404)
        guest = self.account.client()
        self.assertEqual(guest.get("/library").status_code,303)
        self.assertEqual(guest.get("/library/data").status_code,401)
        self.assertNotIn("My Acorn",guest.get("/").text)
        self.assertIn("My Acorn",self.client.get("/").text)
        self.assertIn("save-sample",self.client.get("/").text)
        self.assertEqual(self.client.get("/library").headers["cache-control"],"no-store")
        self.assertNotIn(self.account.secret,self.client.get("/library").text)
        self.assertEqual(self.client.get("/library.js").status_code,200)

    def test_session_and_permissions(self):
        with patch.object(library.httpx,"AsyncClient") as client:
            post = client.return_value.__aenter__.return_value.post
            post.return_value = httpx.Response(200,json=self.link)
            for headers in ({}, {"Origin":server.SITE}, {**self.headers,"Origin":"https://other.example"}):
                self.assertEqual(self.client.post("/library/data",json=self.command,headers=headers).status_code,403)
            for kw in ({"account":"injected"},{"op":"wallet.spend"},{"relay":"other"}):
                self.assertEqual(self.client.post("/library/data",json={**self.command,**kw},headers=self.headers).status_code,400)
            post.assert_not_called()
            for kw in ({"id":"a"*32},{"op":"report.create"}):
                self.assertEqual(self.client.post("/library/data",json={**self.command,**kw},headers=self.headers).status_code,403)
            self.assertTrue(all(call.args[0]==library.ENDPOINT for call in post.call_args_list))
            post.side_effect = [httpx.Response(200,json=self.link),httpx.Response(200,json={"reports":[]})]
            response = self.client.post("/library/data",json=self.command,headers=self.headers)
            self.assertEqual(response.json(),{"reports":[]})
            self.assertEqual(post.call_args.args[0],library.ENDPOINT+"/records")
            self.assertNotIn("sub",post.call_args.kwargs["json"])

    def test_session_loss_during_read_and_no_automatic_retry(self):
        with patch.object(library.httpx,"AsyncClient") as client:
            post = client.return_value.__aenter__.return_value.post
            async def reply(url,**kwargs):
                if url == library.ENDPOINT:
                    return httpx.Response(200,json=self.link)
                self.account.sessions.clear()
                return httpx.Response(200,json={"reports":["private"]})
            post.side_effect=reply
            response=self.client.post("/library/data",json=self.command,headers=self.headers)
            self.assertEqual(response.status_code,401)
            self.assertNotIn("private",response.text)
            self.assertEqual(post.call_count,2)
