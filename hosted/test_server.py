import base64
import hashlib
import json
import re
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from redis import RedisError

import server as s


class Cache(dict):
    def ping(self):
        return True

    def getdel(self, name):
        return self.pop(name, None)

    def setex(self, name, ttl, value):
        self[name] = value

    def delete(self, name):
        self.pop(name, None)


class Auth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(cls.key.public_key()))
        cls.jwk.update(kid="test", use="sig", alg="RS256")

    def setUp(self):
        self.cache = Cache()
        self.app = s.create_app(self.cache, "test")
        self.browser = self.client()

    def client(self):
        return TestClient(self.app, base_url=s.SITE, follow_redirects=False)

    def test_model_disclaimer_is_public_and_static(self):
        self.assertIn('href="/model-disclaimer"', self.browser.get("/").text)
        response = self.browser.get("/model-disclaimer")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/html"))
        self.assertEqual(response.headers["referrer-policy"], "no-referrer")
        self.assertNotIn("set-cookie", response.headers)
        self.assertNotIn("<script", response.text)
        self.assertFalse(self.cache)
        for fragment in ("privacy", "guidance", "lingsante"):
            self.assertIn(f'id="{fragment}"', response.text)
            self.assertIn(f'href="#{fragment}"', response.text)
        self.assertIn("LingSante 3.1 Air VL", response.text)
        self.assertIn("does not guarantee anonymity", response.text)
        self.assertIn("deletes its stored image and disables its share link", response.text)

    def start(self):
        response = self.browser.get("/login")
        self.assertTrue(response.headers["location"].startswith(s.OIDC + "/auth?"))
        params = parse_qs(urlsplit(response.headers["location"]).query)
        self.assertEqual(params["client_id"], [s.CLIENT])
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertEqual(params["redirect_uri"], [s.CALLBACK])
        self.state = params["state"][0]
        self.nonce = params["nonce"][0]
        self.challenge = params["code_challenge"][0]
        self.callback = s.CALLBACK + "?code=demo&state=" + self.state

    def finish(self, **overrides):
        now = int(time.time())
        claims = dict(iss=s.ISSUER, sub="abc", aud=s.CLIENT, iat=now, exp=now+120,
                      nonce=self.nonce, given_name="<Ada>")
        claims.update(overrides)
        token = jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "test"})
        def respond(request):
            if request.method == "POST":
                self.assertEqual(str(request.url), s.OIDC + "/token")
                form = parse_qs(request.content)
                digest = hashlib.sha256(form[b"code_verifier"][0]).digest()
                self.assertEqual(base64.urlsafe_b64encode(digest).decode().rstrip("="), self.challenge)
                return httpx.Response(200, json={"id_token": token, "access_token": "never-store"})
            self.assertEqual(str(request.url), s.OIDC + "/certs")
            return httpx.Response(200, json={"keys": [self.jwk]})
        api = httpx.Client(transport=httpx.MockTransport(respond))
        with patch.object(s.httpx, "Client", return_value=api):
            return self.browser.get(self.callback)

    def test_home_story_and_demo(self):
        page = self.browser.get("/")
        self.assertIn("Can you do a Taskwell?", page.text)
        self.assertEqual(page.text.count('src="/flower-shop.jpg"'), 3)
        self.assertIn('id="advance"', page.text)
        self.assertIn('href="/login"', page.text)
        art = self.browser.get("/flower-shop.jpg")
        self.assertEqual(art.status_code, 200)
        self.assertEqual(art.headers["content-type"], "image/jpeg")
        self.assertTrue(art.content.startswith(b"\xff\xd8"))

    def test_sign_in_isolation_logout(self):
        self.assertEqual(self.browser.get("/account").status_code, 303)
        self.start()
        other = self.client()
        self.assertEqual(other.get(self.callback).headers["location"], "/sign-in-failed")
        response = self.finish()
        self.assertEqual(response.headers["location"], "/account")
        self.assertEqual(response.headers["referrer-policy"], "no-referrer")
        for path in ("/", "/account"):
            self.assertEqual(self.browser.get(path).headers["referrer-policy"], "same-origin")
        for flag in ("Secure", "HttpOnly", "SameSite=lax", "Max-Age=1800"):
            self.assertIn(flag, response.headers["set-cookie"])
        self.assertNotIn("never-store", str(self.cache))
        self.assertEqual(other.get("/account").status_code, 303)
        self.assertEqual(self.browser.get(self.callback).headers["location"], "/sign-in-failed")
        page = self.browser.get("/account")
        self.assertIn("&lt;Ada&gt;", page.text)
        self.assertEqual(page.headers["cache-control"], "no-store")
        csrf = re.search('name="csrf" value="([^"]+)"', page.text)[1]
        self.assertEqual(self.browser.post("/logout", data={"csrf": csrf}).status_code, 403)
        for origin in ("null", "https://other.example"):
            denied = self.browser.post("/logout", data={"csrf": csrf}, headers={"Origin": origin})
            self.assertEqual(denied.status_code, 403)
        headers = {"Origin": s.SITE}
        self.assertEqual(self.browser.post("/logout", data={"csrf": "bad"}, headers=headers).status_code, 403)
        self.assertEqual(self.browser.post("/logout", data={"csrf": csrf}, headers=headers).status_code, 303)
        self.assertFalse(self.cache)
        self.assertEqual(self.browser.get("/account").status_code, 303)

    def test_old_pairing_settings_cannot_enable_wallet_access(self):
        with patch.dict("os.environ", TASKWELL_ACORN_PAIRING="true", TASKWELL_ACORN_RECORDS="true"):
            self.app = s.create_app(self.cache, "test")
            self.browser = self.client()
            self.start()
            self.finish()
            page = self.browser.get("/account")
            self.assertIn("Signed in as", page.text)
            self.assertNotIn("Acorn", page.text)
            for path in ("/connect-acorn", "/library", "/library/data", "/library.js",
                         "/pairing.js", "/jsQR.js"):
                self.assertEqual(self.browser.get(path).status_code, 404)
            for path in ("/connect-acorn", "/library/data"):
                self.assertEqual(self.browser.post(path).status_code, 404)

    def test_header_identity(self):
        self.assertNotIn("Signed in as", self.browser.get("/").text)
        self.start()
        self.finish(preferred_username="ada<test>@example.org")
        for path in ("/", "/account"):
            self.assertIn("Signed in as<bdi>ada&lt;test&gt;@example.org</bdi>", self.browser.get(path).text)
        self.assertNotIn("Signed in as", self.client().get("/").text)
        sid = self.browser.cookies[s.SESSION]
        key = s.key("session", sid)
        legacy = json.loads(self.cache[key])
        legacy.pop("username")
        self.cache[key] = json.dumps(legacy)
        self.assertIn("Signed in as<bdi>&lt;Ada&gt;</bdi>", self.browser.get("/").text)

    def test_wrong_claims(self):
        for values in [dict(iss="other"), dict(aud="oakgate-web"), dict(azp="oakgate-web"),
                       dict(nonce="other"), dict(exp=1), dict(sub="")]:
            with self.subTest(values=values):
                self.start()
                self.assertEqual(self.finish(**values).headers["location"], "/sign-in-failed")
                self.assertNotIn(s.SESSION, self.browser.cookies)

    def test_invalid_state_and_denial(self):
        self.start()
        for suffix in ("wrong", "&code=other", "&iss=wrong", "&state=other", "&error=denied"):
            with patch.object(s, "exchange") as exchange:
                self.assertEqual(self.browser.get(self.callback + suffix).headers["location"], "/sign-in-failed")
                exchange.assert_not_called()
        self.assertEqual(self.browser.get("/account").status_code, 303)

    def test_fail_closed(self):
        with patch.object(self.cache, "ping", side_effect=RedisError):
            self.assertEqual(self.browser.get("/health").status_code, 503)
        self.assertEqual(self.browser.get("/", headers={"host": "other"}).status_code, 400)
        for path in ("/api", "/.env", "/server.py", "/openapi.json", "/docs"):
            self.assertEqual(self.browser.get(path).status_code, 404)
        self.start()
        self.finish()
        self.cache.clear()
        self.assertEqual(self.browser.get("/account").status_code, 303)
