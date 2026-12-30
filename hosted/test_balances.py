"""Synthetic proof envelopes only. No network, wallet or production keys."""
import asyncio
import base64
import httpx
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
import funding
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


def swapped(value):
    obj = cbor2.loads(base64.urlsafe_b64decode(value[6:] + "==="))
    for proof in obj["t"][0]["p"]:
        proof["s"] = "new-" + proof["s"]
    return "cashuB" + base64.urlsafe_b64encode(cbor2.dumps(obj)).decode().rstrip("=")


async def swap(credit, value, retry):
    return dict(funding.gateway.terms(credit), amount=credits.inspect_token(value, credit)[0],
                token=swapped(value))


DIRECTORY = dict(name="Clear402", discovery_version=1, services={
    "fixed": {"catalogue": "/v1/models"},
    "chat": {"endpoints": [{"method": "GET", "path": "/api/terms"}]},
})


real_window = funding.deposit_window
real_refresh = funding.refresh


def before_retirement():
    """Exercise the older purchase engine with synthetic pre-retirement account traffic."""
    from balances import ACCOUNT_ACTIONS
    return patch("balances.ACCOUNT_ACTIONS", ACCOUNT_ACTIONS | {
        "detect", "review", "fund", "qr-create", "assign", "meter",
    })


@before_retirement()
class Balances(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, TASKWELL_BALANCES="true", TASKWELL_BALANCE_DIR=folder.name,
                         TASKWELL_BALANCE_KEY=secrets.token_hex(32))
        env.start()
        self.addCleanup(env.stop)
        self.window = self.enterContext(patch("funding.deposit_window", return_value=86400))
        self.exchange = self.enterContext(patch("funding.refresh", side_effect=swap))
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
        for path in ("/balances/data","/balances/rates","/balances/comparisons","/balances/metered"):
            self.assertEqual(guest.get(path).status_code,401)
        self.assertEqual(self.post("withdraw",client=guest).status_code,401)
        self.assertIn("Available Credits",self.client.get("/").text)
        self.assertEqual(self.client.get("/balances").headers["referrer-policy"],"same-origin")
        self.assertEqual(self.client.get("/balances.js").status_code,200)
        for headers in ({"Origin":server.SITE},dict(self.headers,Origin="https://example.org")):
            self.assertEqual(self.client.post("/balances/data",headers=headers,json={}).status_code,403)
        self.assertEqual(self.post("fund",token=token("a"),sub="other").status_code,400)
        self.assertEqual(self.post("fund",token="a"*9100).status_code,413)

    def test_unadvertised_metering_makes_no_catalogue_requests(self):
        with patch("credits.comparison_get", return_value=DIRECTORY) as get:
            service, = self.client.get("/balances/metered").json()["services"]
            get.assert_awaited_once_with(credits.SERVICE, "/info")
            self.assertEqual(service["rows"], [])
            self.assertIn("No metered coding offers", service["warning"])

    def test_metered_public_gets_only(self):
        import hashlib
        text = "/v1/models?operation=metered"
        coding = "/v1/models?operation=metered-coding"
        calls = []
        async def public(service, path):
            calls.append((service, path))
            if path == "/info":
                return dict(DIRECTORY, services={"metered": {"catalogue": text},
                             "metered-coding": {"catalogue": coding}})
            if path == text:
                raise TimeoutError
            row = dict(provider="openrouter", model="example", route_id="metered",
                       mint=A.mint, unit=A.unit, keyset=A.keyset, friendly_name="Spoofed",
                       pricing="metered-v1", input_per_million=1000000,
                       output_per_million=1000000, denominator=1000000,
                       rounding="ceil_total", usage_fields=["prompt_tokens", "completion_tokens"],
                       output_limit=16384, max_tender=100000, max_charge_limit=10000,
                       coding=dict(version=1, tools=True, max_tokens=16384))
            row["rate_version"] = hashlib.sha256(json.dumps([row],sort_keys=True).encode()).hexdigest()
            return dict(object="list", data=[row])
        with patch("credits.comparison_get", side_effect=public), patch.object(
            Vault, "balances", side_effect=AssertionError
        ), patch("credits.fetch", side_effect=AssertionError):
            result = self.client.get("/balances/metered?origin=https://ignored.test").json()
        self.assertCountEqual(calls, [(credits.SERVICE, path) for path in ("/info", text, coding)])
        service, = result["services"]
        self.assertIn("unavailable", service["warning"])
        row, = service["rows"]
        self.assertIn(A.name, row["rate"])
        self.assertNotIn("Spoofed", str(result))
        self.assertNotIn("enabled", row)
        self.assertNotIn("price", row)

    def detect(self, value, **extra):
        return self.client.post("/balances/data", headers=self.headers,
                                json=dict(op="detect", token=value, **extra))

    def test_sharing_and_recovery(self):
        from token_sharing import shared, standard
        for c in credits.CREDITS.values():
            value = token(c.id, credit=c)
            wrapped = shared(value)
            self.assertTrue(wrapped.startswith("cashub1"))
            self.assertEqual(self.detect(wrapped.upper()).json(), self.detect(value).json())
            self.assertEqual(self.post("review", credit=c, token=wrapped).json()["amount"], 2)
            result = self.post("fund", credit=c, token=wrapped).json()
            self.assertEqual(self.exchange.call_args.args[1], value)
            out = self.post("withdraw", result["balance"]["version"], c).json()
            self.assertEqual(out["token"], swapped(value))
            self.assertEqual(standard(out["shared_token"]), out["token"])
            again = self.post("resume", out["balance"]["version"], c).json()
            self.assertEqual(out, again)
            self.assertNotIn(out["shared_token"], self.client.get("/balances/data").text)
        self.assertEqual(self.exchange.call_count, len(credits.CREDITS))

    def test_invalid_sharing_never_exchanges(self):
        from token_sharing import shared
        wrapped = shared(token("one"))
        for bad in (wrapped[:-1], wrapped[:5].upper()+wrapped[5:], wrapped+"q",
                    wrapped[:-1]+("q" if wrapped[-1] != "q" else "p"), "cashub1"+"q"*9832):
            self.assertEqual(self.detect(bad).status_code, 400)
            self.assertEqual(self.post("fund", token=bad).status_code, 400)
        self.exchange.assert_not_called()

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
        self.assertEqual(self.post("fund", 2, B, token=value).status_code, 200)
        self.assertEqual(self.post("fund", 4, B, token=value).status_code, 409)
        self.assertEqual(self.post("withdraw", 4, B).status_code, 200)
        fresh = token("third", credit=B)
        self.assertEqual(self.detect(fresh).json()["credit"], B.id)
        self.assertEqual(self.post("fund", 5, B, token=fresh).status_code, 409)
        self.assertEqual(self.post("resume", 5, B).json()["token"], swapped(token("first", credit=B)))
        self.assertEqual(self.client.get("/balances/data").json()[0]["available"], 0)

    def test_detect_rejects_untrusted_identity_and_invalid_proofs(self):
        for value in (token("x", m="https://unknown.example"), token("x", u=B.unit),
                      token("x", u="sat"), token("x", "x"), token("x", amount=3),
                      token("x", "y", amount=65536), token("x", t=[]), "cashuBbad", None):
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
        self.assertEqual(self.post("fund",2,token=token("three")).status_code,200)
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

    def test_only_inference_can_exceed_1000(self):
        for credit in credits.CREDITS.values():
            result = self.detect(token("a", "b", amount=512, credit=credit))
            self.assertEqual(result.status_code, 200 if credit == A else 400)

    def test_all_balances_can_cross_one_token_limit_and_cash_out(self):
        for credit in credits.CREDITS.values():
            size = 65536 if credit == A else 512
            first = token(credit.id + "-first", credit=credit, amount=size)
            for version, value in enumerate((first, token(credit.id + "-second", credit=credit, amount=size))):
                result = self.post("fund", version*2, credit, token=value)
                self.assertEqual(result.status_code, 200)
            row = result.json()["balance"]
            self.assertEqual(row["available"], 2 * size)
            self.assertGreater(row["available"], row["qr_limit"])
            self.assertEqual(self.post("withdraw", 4, credit).json()["token"], swapped(first))
            self.assertEqual(self.post("resume", 5, credit).json()["token"], swapped(first))
            self.assertEqual(self.post("ack", 5, credit).json()["balance"]["available"], size)

    def test_invalid_and_overlap_atomic(self):
        for bad in (token("x","x"),token("x",amount=3),token("x",amount=True),
                    token("x",credit=B),token("x",m="https://other"),token("x",u=B.unit),
                    token("x",t=[dict(i=bytes.fromhex(B.keyset),p=[])]),token("x",t=[]),
                    token("[locked]"),"cashuBbad",token("x")+"AA",token("x","y",amount=65536)):
            self.assertEqual(self.post("fund",token=bad).status_code,400)
        self.assertEqual(self.post("fund",token=token("x",amount=65536)).status_code,200)
        self.assertEqual(self.post("fund",2,token=token("x","y")).status_code,409)
        self.assertEqual(self.post("fund",2,token=token("y",amount=65536)).status_code,200)
        self.assertEqual(self.post("fund",4,token=token("y")).status_code,409)

    def test_withdrawal_survives_restart_and_lost_reply(self):
        t = token("a")
        self.post("fund",token=t)
        self.post("fund",2,token=token("b"))
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda c:self.post("withdraw",4,client=c),[self.login(),self.login()]))
        self.assertEqual(sorted(r.status_code for r in replies),[200,409])
        self.app = server.create_app(self.cache,"test")
        self.client = self.login()
        summary = self.client.get("/balances/data").json()[0]
        self.assertEqual((summary["pending"],summary["available"],summary["spent"]),(2,2,0))
        self.assertEqual(self.post("fund",5,token=token("c")).status_code,409)
        self.assertEqual(self.post("resume",5,client=self.login("other")).status_code,409)
        for _ in range(2):
            response = self.post("resume",5)
            self.assertEqual(response.json()["token"],swapped(t))
            self.assertEqual(response.headers["cache-control"],"no-store")
        self.assertEqual(self.post("ack",5).status_code,200)
        self.assertEqual(self.post("fund",6,token=t).status_code,409)
        self.assertEqual(self.post("withdraw",6).json()["token"],swapped(token("b")))
        self.assertEqual(self.post("ack",5).status_code,409)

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

    def test_comparison_transport(self):
        seen = []
        def handle(request):
            seen.append(request)
            return httpx.Response(302, headers={"Location":"https://redirect.test/"})
        client = httpx.AsyncClient
        def local(**kwargs):
            self.assertFalse(kwargs["trust_env"])
            self.assertFalse(kwargs["follow_redirects"])
            return client(transport=httpx.MockTransport(handle), **kwargs)
        with patch("credits.httpx.AsyncClient", side_effect=local):
            result = asyncio.run(credits.comparison("https://one.test"))
        self.assertTrue(result["unavailable"])
        request, = seen
        self.assertEqual((request.method,str(request.url)),("GET","https://one.test/info"))
        self.assertFalse({"authorization","cookie","x-cashu"} & set(request.headers))

    def test_comparison_configuration(self):
        setting = ("HTTPS://ONE.test:443/,https://one.test,https://two.test:8443,"
                   "http://unsafe.test,https://user:pass@bad.test,https://bad.test/path,"
                   "https://bad.test:0,https://bad.test?query,https://bad.test:99999,"
                   "https://three.test,https://four.test,https://five.test," + credits.SERVICE)
        self.assertEqual(credits.comparison_origins(setting), ([
            "https://one.test", "https://two.test:8443", "https://three.test", "https://four.test"], True))
        self.assertEqual(credits.comparison_origins(credits.SERVICE + "/"), ([], False))

    def test_independent_gateways_never_enable_a_purchase(self):
        origins = "https://one.test,https://two.test,https://offline.test,https://user:secret@bad.test"
        calls = []
        async def public(origin, path):
            calls.append((origin,path))
            if "offline" in origin:
                raise TimeoutError
            row = dict(model="shared", provider="test", paid_stub=False, route_id="inference-mistral",
                       mint=A.mint, unit=A.unit, keyset=A.keyset, price=1 if "one" in origin else 2,
                       enabled=True, change=dict(quote="a"*64, max_tender=1000))
            wrong = dict(row, route_id="wrong", keyset=B.keyset, friendly_name=A.name)
            stale = dict(row, route_id="stale")
            if path == "/info":
                return DIRECTORY
            if path == "/v1/models":
                return dict(object="list", data=[dict(id="shared",clear402=[row,wrong,stale])])
            self.assertEqual(path, "/api/terms")
            return dict(preview=False, routes=[row,wrong,dict(stale,price=4)])

        with patch.dict(os.environ, TASKWELL_DISCOVERY_ORIGINS=origins, TASKWELL_ASSIGNMENTS="true"):
            self.app = server.create_app(self.cache, "test")
            client = self.login()
        with patch("credits.comparison_get", side_effect=public), patch("credits.fetch",side_effect=OSError):
            self.assertIn('data-enabled="yes"',client.get("/balances").text)
            result = client.get("/balances/comparisons?url=https://ignored.test").json()
            self.assertTrue(result["invalid"])
            self.assertNotIn("secret", str(result))
            first, second, down = result["services"]
            self.assertTrue(down["unavailable"])
            for service, price in [(first,1),(second,2)]:
                self.assertEqual(service["offers"], [dict(provider="test", model="shared",
                    credit=A.id, price=price, max_tender=1000)])
            self.assertEqual(first["service"],"https://one.test")
            self.assertEqual(second["service"],"https://two.test")
            self.assertEqual(len(calls),7)
            self.assertEqual(client.get("/balances/rates").status_code,503)
            self.assertEqual(len(calls),7)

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
        with patch("credits.fetch",side_effect=[DIRECTORY,models,terms]) as get:
            rows = self.client.get("/balances/rates").json()["offers"]
            self.assertEqual([call.args for call in get.call_args_list],[("/info",),("/v1/models",),("/api/terms",)])
            self.assertEqual([r["credit"] for r in rows if r["model"]=="alpha"],[A.id,B.id])
            self.assertEqual([r["price"] for r in rows if r["credit"]==A.id],[1,2])
            self.assertEqual(len(rows),3)
        with patch("credits.fetch",side_effect=OSError):
            self.assertEqual(self.client.get("/balances/rates").status_code,503)
            self.assertEqual(self.post("fund",token=token("secret")).status_code,200)
            self.assertEqual(self.post("withdraw",2).status_code,200)

    def test_confirm_swaps_through_pinned_gateway_before_credit(self):
        original = token("incoming")
        replacement = swapped(original)
        self.window.side_effect = real_window
        self.exchange.side_effect = real_refresh
        terms = funding.gateway.terms(A)
        offer = dict(terms, fee=0, max_amount=1000, recovery_seconds=86400,
                     refresh="/v1/funding/refresh")
        calls = []
        def respond(request):
            calls.append(str(request.url))
            if request.method == "GET":
                return httpx.Response(200, json={"funding_credits": [offer]})
            self.assertEqual(json.loads(request.content), {"token": original})
            self.assertRegex(request.headers["idempotency-key"], "^[0-9a-f]{64}$")
            return httpx.Response(200, json=dict(terms, amount=2, token=replacement))
        client = httpx.AsyncClient
        with patch.object(httpx, "AsyncClient", side_effect=lambda **kw:
                          client(transport=httpx.MockTransport(respond), **kw)):
            self.detect(original)
            self.assertFalse(calls)
            offer["fee"] = 1
            self.assertEqual(self.post("fund", token=original).json()["deposit_status"], "unavailable")
            offer["fee"] = 0
            result = self.post("fund", token=original)
        self.assertEqual(calls, ["https://compute.safebox.dev/info"]*2 +
                         ["https://compute.safebox.dev/v1/funding/refresh"])
        self.assertEqual(result.json()["deposit_status"], "complete")
        self.assertNotIn("cashuB", result.text)
        self.assertEqual(self.post("withdraw", 2).json()["token"], replacement)

    def test_spent_input_not_credited(self):
        response = httpx.Response(400, json={"error":"mint_rejected"})
        self.exchange.side_effect = httpx.HTTPStatusError("spent", request=None, response=response)
        result = self.post("fund", token=token("spent")).json()
        self.assertEqual(result["deposit_status"], "rejected")
        self.assertEqual(result["balance"]["available"], 0)
        self.assertIsNone(result["balance"]["deposit"])
        self.assertEqual(self.post("resume-deposit", 2).status_code, 409)
        self.exchange.side_effect = swap
        self.assertEqual(self.post("fund", 2, token=token("new")).json()["balance"]["available"], 2)

    def test_lost_refresh_reply_survives_restart_and_replays_once(self):
        from token_sharing import shared
        original = token("timeout")
        self.exchange.side_effect = httpx.ReadTimeout("lost")
        res = self.post("fund", token=shared(original))
        self.assertEqual(res.json()["deposit_status"], "pending")
        key = self.exchange.await_args.args[2]
        for secret in (key, original, shared(original)):
            self.assertNotIn(secret, res.text)
            self.assertNotIn(secret.encode(), self.vault.path.read_bytes())
        self.app = server.create_app(self.cache, "test")
        self.client = self.login()
        row = self.client.get("/balances/data").json()[0]
        self.assertEqual(row["available"], 0)
        self.assertEqual(row["deposit"], {"amount":2,"expired":False})
        self.assertEqual(self.post("resume-deposit", 1, client=self.login("other")).status_code, 409)
        self.assertEqual(self.post("fund", 1, token=original).status_code, 409)
        self.assertEqual(self.post("withdraw", 1).status_code, 409)
        self.exchange.side_effect = swap
        self.window.side_effect = ValueError("offline")
        final = self.post("resume-deposit", 1).json()
        self.assertEqual(final["balance"]["available"], 2)
        self.assertEqual(self.exchange.await_args.args, (A, original, key))
        self.assertEqual(self.post("resume-deposit", 1).status_code, 409)
        self.assertEqual(self.post("resume-deposit", 2).status_code, 409)
        self.assertEqual(self.exchange.await_count, 2)

    def test_mismatched_or_reused_output_never_credited(self):
        original = token("bad-reply")
        self.exchange.side_effect = None
        for i, fields in enumerate([dict(token=original), dict(amount=3),
                                    dict(unit=B.unit), dict(token=token("bad",credit=B))]):
            self.exchange.return_value = {**funding.gateway.terms(A), "amount":2,
                                          "token":swapped(original), **fields}
            r = self.post("resume-deposit", 1) if i else self.post("fund", token=original)
            self.assertEqual(r.json()["deposit_status"], "pending")
            self.assertEqual(r.json()["balance"]["available"], 0)
        with patch("funding.time.time", return_value=4102444800):
            self.assertEqual(self.post("resume-deposit", 1).status_code, 409)
            self.assertTrue(self.client.get("/balances/data").json()[0]["deposit"]["expired"])
        self.assertEqual(self.exchange.await_count, 4)


class CreditKeyHistory(unittest.TestCase):
    def test_month_boundaries_legacy_spend_and_detail_retention(self):
        from vault import record_charge
        state = {"spent": 19}
        job = {"id":"saved", "model":"model", "title":"private", "meter":{"token":"secret"}}
        with patch("vault.time.time_ns", return_value=1735689599000000000):
            record_charge(state, job, 7)
        with patch("vault.time.time_ns", return_value=1735689600000000000):
            for _ in range(100):
                record_charge(state, job, 2)
        self.assertEqual(state["monthly"], {"2024-12":7, "2025-01":200})
        self.assertEqual(state["spent"], 226)
        self.assertEqual(len(state["charges"]), 100)
        self.assertEqual(set(state["charges"][0]), {"task", "model", "at", "amount"})
