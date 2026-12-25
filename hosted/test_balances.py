"""Synthetic proof envelopes only. No network, wallet or production keys."""
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
import secrets
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import cbor2
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

import credits
import server
from test_server import Cache
from vault import Vault

A, B, *_ = credits.CREDITS.values()
SIG = ec.generate_private_key(ec.SECP256K1()).public_key().public_bytes(
    Encoding.X962, PublicFormat.CompressedPoint)


def token(*names, credit=A, amount=2, **options):
    proofs = [dict(a=amount, s=name, c=SIG) for name in names]
    payload = dict(m=credit.mint, u=credit.unit, t=[dict(i=bytes.fromhex(credit.keyset), p=proofs)])
    payload.update(options)
    return "cashuB" + base64.urlsafe_b64encode(cbor2.dumps(payload)).decode().rstrip("=")


class Balances(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, TASKWELL_BALANCES="true", TASKWELL_BALANCE_DIR=folder.name,
                         TASKWELL_BALANCE_KEY=secrets.token_hex(32), TASKWELL_ACORN_PAIRING="false")
        env.start()
        self.addCleanup(env.stop)
        self.vault = Vault(initialize=True)
        self.cache = Cache()
        self.app = server.create_app(self.cache, "test")
        self.client = self.login()
        self.headers = {"Origin":server.SITE, "X-Taskwell-CSRF":"test-csrf"}

    def login(self, sub="private-test-user", issuer=server.ISSUER):
        client = TestClient(self.app, base_url=server.SITE, follow_redirects=False)
        if sub:
            sid = server.random_id()
            self.cache[server.key("session",sid)] = json.dumps(dict(
                sub=sub, iss=issuer, name="Demo", csrf="test-csrf"))
            client.cookies.set(server.SESSION, sid)
        return client

    def post(self, op, version=0, credit=A, client=None, **fields):
        return (client or self.client).post("/balances/data", headers=self.headers,
            json=dict(op=op,version=version,credit=credit.id,**fields))

    def test_guard(self):
        with patch.dict(os.environ, TASKWELL_BALANCES="false"):
            disabled = TestClient(server.create_app(self.cache,"test"), base_url=server.SITE)
            self.assertEqual(disabled.get("/balances/data").status_code,404)
        guest = self.login(None)
        self.assertEqual(guest.get("/balances").status_code,303)
        for path in ("/balances/data","/balances/rates"):
            self.assertEqual(guest.get(path).status_code,401)
        self.assertEqual(self.post("withdraw",client=guest).status_code,401)
        self.assertIn("Working balances",self.client.get("/").text)
        self.assertEqual(self.client.get("/balances").headers["referrer-policy"],"same-origin")
        self.assertEqual(self.client.get("/balances.js").status_code,200)
        for headers in ({"Origin":server.SITE},dict(self.headers,Origin="https://example.org")):
            self.assertEqual(self.client.post("/balances/data",headers=headers,json={}).status_code,403)
        self.assertEqual(self.post("fund",token=token("a"),sub="other").status_code,400)
        self.assertEqual(self.post("fund",token="a"*9100).status_code,413)

    def detect(self, value, **extra):
        return self.client.post("/balances/data", headers=self.headers,
                                json=dict(op="detect", token=value, **extra))

    def test_detect_supported_tokens_without_deposit(self):
        for credit in credits.CREDITS.values():
            value = token("one", "two", credit=credit)
            self.assertEqual(self.detect(value).json(), {"amount": 4, "credit": credit.id})
        self.assertFalse(any(b["version"] or b["available"]
                             for b in self.client.get("/balances/data").json()))

    def test_detect_then_confirm_uses_destination_version_and_revalidates(self):
        self.assertEqual(self.post("fund", credit=B, token=token("first", credit=B)).status_code, 200)
        value = token("second", credit=B)
        review = self.detect(value).json()
        self.assertEqual(review["credit"], B.id)
        self.assertEqual(self.post("fund", credit=A, token=value).status_code, 400)
        self.assertEqual(self.post("fund", 0, B, token=value).status_code, 409)
        self.assertEqual(self.post("fund", 1, B, token=value).status_code, 200)
        self.assertEqual(self.post("fund", 2, B, token=value).status_code, 409)
        self.assertEqual(self.post("withdraw", 2, B).status_code, 200)
        fresh = token("third", credit=B)
        self.assertEqual(self.detect(fresh).json()["credit"], B.id)
        self.assertEqual(self.post("fund", 3, B, token=fresh).status_code, 409)
        self.assertEqual(self.post("resume", 3, B).json()["token"], token("first", credit=B))
        self.assertEqual(self.client.get("/balances/data").json()[0]["available"], 0)

    def test_detect_rejects_untrusted_identity_and_invalid_proofs(self):
        for value in (token("x", m="https://unknown.example"), token("x", u=B.unit),
                      token("x", u="sat"), token("x", "x"), token("x", amount=3),
                      token("x", "y", amount=512), token("x", t=[]), "cashuBbad", None):
            response = self.detect(value)
            self.assertEqual(response.status_code, 400)
            self.assertNotIn("cashuB", response.text)
        self.assertEqual(self.detect(token("x"), credit=A.id).status_code, 400)
        self.assertEqual(self.detect(token("x"), sub="someone").status_code, 400)

    def test_review_fund_topup_isolation(self):
        t = token("one","two")
        self.assertEqual(self.post("review",token=t).json()["amount"],4)
        self.assertEqual(self.client.get("/balances/data").json()[0]["available"],0)
        self.assertEqual(self.post("fund",token=t).status_code,200)
        self.assertEqual(self.post("fund",1,token=token("three")).status_code,200)
        self.assertEqual(self.post("fund",credit=B,token=token("four",credit=B)).status_code,200)
        result = self.login().get("/balances/data")
        self.assertEqual([r["available"] for r in result.json()][:2],[6,2])
        self.assertNotIn(t,result.text)
        for marker in (t.encode(),b"private-test-user",b"cashuB"):
            self.assertNotIn(marker,self.vault.path.read_bytes())
        for other in (self.login("other"),self.login(issuer="other")):
            self.assertFalse(any(b["available"] for b in other.get("/balances/data").json()))
            self.assertEqual(self.post("fund",client=other,token=t).status_code,409)
            self.assertEqual(self.post("withdraw",client=other).status_code,409)

    def test_invalid_and_overlap_atomic(self):
        for bad in (token("x","x"),token("x",amount=3),token("x",amount=True),
                    token("x",credit=B),token("x",m="https://other"),token("x",u=B.unit),
                    token("x",t=[dict(i=bytes.fromhex(B.keyset),p=[])]),token("x",t=[]),
                    token("[locked]"),"cashuBbad",token("x")+"AA",token("x","y",amount=512)):
            self.assertEqual(self.post("fund",token=bad).status_code,400)
        self.assertEqual(self.post("fund",token=token("x",amount=512)).status_code,200)
        self.assertEqual(self.post("fund",1,token=token("x","y")).status_code,409)
        self.assertEqual(self.post("fund",1,token=token("y",amount=512)).status_code,409)
        self.assertEqual(self.post("fund",1,token=token("y")).status_code,200)

    def test_withdrawal_survives_restart_and_lost_reply(self):
        t = token("a")
        self.post("fund",token=t)
        self.post("fund",1,token=token("b"))
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda c:self.post("withdraw",2,client=c),[self.login(),self.login()]))
        self.assertEqual(sorted(r.status_code for r in replies),[200,409])
        self.app = server.create_app(self.cache,"test")
        self.client = self.login()
        summary = self.client.get("/balances/data").json()[0]
        self.assertEqual((summary["pending"],summary["available"],summary["spent"]),(2,2,0))
        self.assertEqual(self.post("fund",3,token=token("c")).status_code,409)
        self.assertEqual(self.post("resume",3,client=self.login("other")).status_code,409)
        for _ in range(2):
            response = self.post("resume",3)
            self.assertEqual(response.json()["token"],t)
            self.assertEqual(response.headers["cache-control"],"no-store")
        self.assertEqual(self.post("ack",3).status_code,200)
        self.assertEqual(self.post("fund",4,token=t).status_code,409)
        self.assertEqual(self.post("withdraw",4).json()["token"],token("b"))
        self.assertEqual(self.post("ack",3).status_code,409)

    def test_storage_errors_fail_closed(self):
        with self.assertRaises(FileExistsError):
            Vault(initialize=True)
        with patch.dict(os.environ,TASKWELL_BALANCE_KEY=secrets.token_hex(32)):
            with self.assertRaises(RuntimeError):
                Vault()
        self.post("fund",token=token("secret"))
        with self.vault.connect() as db:
            db.execute("UPDATE balances SET sealed=randomblob(60)")
        self.assertEqual(self.client.get("/balances/data").status_code,503)
        self.assertEqual(self.post("fund",1,token=token("other")).status_code,503)

    def test_discovery_both_directions_and_outage(self):
        def offer(c,route,model):
            return dict(model=model,route_id=route,mint=c.mint,unit=c.unit,keyset=c.keyset,
                        price=1,provider="test",paid_stub=False)
        first, second, third = offer(A,"a","alpha"),offer(B,"b","alpha"),offer(A,"c","beta")
        third.update(price=2,change=dict(max_tender=1000,quote="a"*64))
        bad = offer(A,"bad","beta")
        stale = offer(B,"old","beta")
        models = dict(object="list",data=[dict(id="alpha",clear402=[first,second]),
            dict(id="beta",clear402=[third,bad,stale])])
        terms = dict(preview=False,routes=[first,second,third,bad,bad,dict(stale,price=2)])
        with patch("credits.fetch",side_effect=[models,terms]) as get:
            rows = self.client.get("/balances/rates").json()["offers"]
            self.assertEqual([call.args for call in get.call_args_list],[("/v1/models",),("/api/terms",)])
            self.assertEqual([r["credit"] for r in rows if r["model"]=="alpha"],[A.id,B.id])
            self.assertEqual([r["price"] for r in rows if r["credit"]==A.id],[1,2])
            self.assertEqual(len(rows),3)
        with patch("credits.fetch",side_effect=OSError):
            self.assertEqual(self.client.get("/balances/rates").status_code,503)
            self.assertEqual(self.post("fund",token=token("secret")).status_code,200)
            self.assertEqual(self.post("withdraw",1).status_code,200)
