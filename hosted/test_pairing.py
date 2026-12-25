import json
import os
import secrets
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx
import pairing
import server
from test_server import Cache


class Pairing(unittest.TestCase):
    def setUp(self):
        self.secret = secrets.token_hex(32)
        env = patch.dict(os.environ, TASKWELL_ACORN_PAIRING="true",
                         TASKWELL_ACORN_SECRET=self.secret,
                         TASKWELL_ACORN_BINDING_KEY=secrets.token_hex(32))
        env.start()
        self.addCleanup(env.stop)
        self.sessions = Cache()
        self.browser = self.client()
        self.origin = {"Origin": server.SITE}
        self.csrf = server.random_id()
        self.login("one")
        self.invite = pairing.PREFIX + secrets.token_hex(32)
        self.scan = dict(action="scan", csrf=self.csrf, invitation=self.invite, days="7")

    def client(self):
        return TestClient(server.create_app(self.sessions, "test"), base_url=server.SITE, follow_redirects=False)

    def login(self, sub, issuer=server.ISSUER):
        sid = server.random_id()
        self.sessions[server.key("session", sid)] = json.dumps(
            dict(sub=sub, iss=issuer, name="Demo", csrf=self.csrf))
        self.browser.cookies.set(server.SESSION, sid)

    def test_off_missing_keys_and_sign_out(self):
        for override in (dict(TASKWELL_ACORN_PAIRING="false"), dict(TASKWELL_ACORN_SECRET=""),
                         dict(TASKWELL_ACORN_BINDING_KEY=self.secret)):
            with patch.dict(os.environ, **override):
                client = self.client()
                self.assertEqual(client.get(pairing.PATH).status_code, 404)
                self.assertEqual(client.get("/").status_code, 200)
        self.assertIn("Connect Acorn", self.browser.get("/").text)
        self.assertEqual(self.browser.get("/jsQR.js").status_code, 200)
        self.assertEqual(self.browser.get("/pairing.js").status_code, 200)
        self.assertEqual(self.browser.post("/logout", headers=self.origin, data={"csrf":self.csrf}).status_code,303)
        self.assertEqual(self.browser.get(pairing.PATH).status_code,303)
        self.assertNotIn("Connect Acorn", self.browser.get("/").text)

    def test_reject_before_network(self):
        with patch.object(pairing.httpx, "AsyncClient") as client:
            for update in ({"csrf":"bad"}, {"invitation":"https://example.org"},
                           {"invitation":self.invite+"#fragment"}, {"days":"60"},
                           {"account":"other"}, {"session":"other"}):
                result = self.browser.post(pairing.PATH, data={**self.scan, **update}, headers=self.origin)
                self.assertIn(result.status_code, (400,403))
            self.assertEqual(self.browser.post(pairing.PATH,data=self.scan).status_code,403)
            client.assert_not_called()

    def test_binding_and_uncertain_delivery(self):
        with patch.object(pairing.httpx, "AsyncClient") as client:
            post = client.return_value.__aenter__.return_value.post
            post.return_value = httpx.Response(200,json={"state":"Disconnected"})
            page = self.browser.get(pairing.PATH)
            self.assertEqual(page.headers["referrer-policy"], "same-origin")
            self.assertNotIn(self.secret, page.text)
            self.assertEqual(post.call_args.args, (pairing.ENDPOINT,))
            first = post.call_args.kwargs["json"]
            self.assertNotIn("sub", first)
            self.csrf = server.random_id()
            self.login("one")
            self.browser.get(pairing.PATH)
            second = post.call_args.kwargs["json"]
            self.assertNotEqual(first["session"], second["session"])
            self.assertEqual(first["account"], second["account"])
            for sub, issuer in (("two", server.ISSUER), ("one", "other")):
                self.login(sub, issuer)
                self.browser.get(pairing.PATH)
                self.assertNotEqual(first["account"], post.call_args.kwargs["json"]["account"])
            post.side_effect = httpx.ReadTimeout("timeout")
            result = self.browser.post(pairing.PATH, data={**self.scan, "csrf":self.csrf}, headers=self.origin)
            self.assertIn("Connection unconfirmed",result.text)
            self.assertNotIn(self.invite,result.text)
            self.assertEqual(post.call_count,5)
