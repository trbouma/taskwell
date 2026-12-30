"""Synthetic Session API Keys and in-memory Clear402 responses. No live network."""
import hashlib
import json
import os
import time
import unittest
from unittest.mock import patch

import httpx
import credits
import qwen
import server
import test_balances as fixture
import token_sharing

PATH = "/balances/session/managed"
WORK = "/balances/session/work"
A = qwen.CREDIT
B = next(c for c in credits.CREDITS.values() if c.name == "ImagineIF Credits")


CARE = credits.Credit("ClearCare - for Healthcare", credits.CLEAR, "cmu-000f9493cb4bc7f6",
                      "0158adaf66b8f8e007cf4056ec66c02ef1acfba8676fb87c274bc545ed95367ba2")


class Managed(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, TASKWELL_ASSIGNMENTS="true",
                                     TASKWELL_METERED_ASSIGNMENTS="true", TASKWELL_TESTDRIVE="true"))
        self.f = fixture.Balances()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.offer = dict(mint=CARE.mint, unit=CARE.unit, keyset_id=CARE.keyset, fee=0,
                          refresh="/v1/funding/refresh", recovery_seconds=86400, max_amount=1000,
                          session_funding=dict(name=CARE.name, allow_without_models=True))
        self.offers = [self.offer]
        self.sessions = {}
        self.calls = []
        self.replay = {}
        self.lose = self.reject = None
        self.headers = self.f.headers
        self.client = self.f.client
        real = httpx.AsyncClient
        def transport(**kwargs):
            self.assertEqual(kwargs["base_url"], "https://compute.safebox.dev")
            self.assertFalse(kwargs["trust_env"] or kwargs["follow_redirects"])
            return real(transport=httpx.MockTransport(self.gateway), **kwargs)
        self.enterContext(patch("managed_sessions.httpx.AsyncClient", side_effect=transport))

    def gateway(self, request):
        op = request.url.path.split("/")[-1]
        auth = request.headers.get("Authorization", "")
        body = json.loads(request.content or b"{}")
        retry = request.headers.get("Idempotency-Key")
        self.calls.append((op, auth, retry, body))
        if op == "info":
            self.assertEqual(str(request.url), "https://compute.safebox.dev/info")
            self.assertEqual(request.method, "GET")
            self.assertFalse(auth or retry or request.content)
            if self.offers is None:
                return httpx.Response(503)
            return httpx.Response(200, json=dict(name="Clear402", discovery_version=1,
                services=dict(funding=dict(credits="#/funding_credits")), funding_credits=self.offers))
        if op in ("inspect", "create"):
            c, = (c for c in (A, B, CARE) if credits.identity(c) == credits.token_identity(body["token"]))
            amount = credits.inspect_token(body["token"], c)[0]
            asset = dict(mint=c.mint, unit=c.unit, keyset_id=c.keyset)
            if op == "inspect":
                self.assertFalse(auth or retry)
                return httpx.Response(200, json=dict(asset, amount=amount))
        if op in ("create", "close"):
            self.assertRegex(auth, "^Bearer rk-[0-9a-f]{64}$")
        else:
            self.assertRegex(auth, "^Bearer sk-[0-9a-f]{64}$")
        if op in ("create", "topup"):
            self.assertRegex(retry, "^[0-9a-f]{64}$")
            if retry in self.replay:
                prior, result = self.replay[retry]
                self.assertEqual(prior, self.calls[-1])
                return httpx.Response(200, json=result)
        if op == "create":
            sid = body["api_key_hash"]
            self.assertNotIn(sid, self.sessions)
            self.sessions[sid] = (auth, dict(asset, session_id=sid[:32], state="active",
                                              available=amount, reserved=0))
        elif op == "close":
            sid, = (k for k,(rk,_) in self.sessions.items() if rk == auth)
        else:
            sid = hashlib.sha256(auth[10:].encode()).hexdigest()
        _, balance = self.sessions[sid]
        result = balance.copy()
        if op == "models" and balance["unit"] == CARE.unit:
            return httpx.Response(200, json=dict(object="list", data=[]))
        if op == "models":
            c = A if balance["unit"] == A.unit else B
            offer = dict(provider="ollama", model="qwen3:8b", mint=c.mint, keyset=c.keyset, unit=c.unit,
                route_id="metered-boumster-qwen3-8b-" + ("coding" if c == A else "secondary"),
                pricing="metered-v2", input_per_million=0, cached_input_per_million=0,
                output_per_million=5000, max_charge_limit=21, denominator=1000000, rounding="ceil_total",
                max_tender=1000, output_limit=4096, prompt_overhead=256,
                usage_fields=["prompt_tokens","completion_tokens","prompt_tokens_details.cached_tokens"],
                coding=dict(version=1, tools=True, max_tokens=4096))
            offer["rate_version"] = qwen.digest(offer)
            result = dict(object="list", data=[dict(id=offer["model"], clear402=[offer],
                                                       session=dict(delivery="after_settlement"))])
        if op == "topup":
            if self.reject == "limit":
                return httpx.Response(400, json={"error":"combined_limit"})
            if not self.reject:
                balance.update(state="active", available=balance["available"] + body["amount"])
            result = dict(balance, status="REJECTED" if self.reject else "CLAIMED", amount=body["amount"])
        if op == "close":
            if balance["state"] != "closed":
                amount = balance["available"]
                balance.update(state="closed", available=0, refund=amount)
                if amount:
                    balance["token"] = fixture.token("refund", amount=amount, credit=next(c for c in (A, B, CARE) if c.unit == balance["unit"]))
            result = balance.copy()
        if retry:
            self.replay[retry] = (self.calls[-1],result.copy())
        if self.lose == op:
            self.lose = None
            raise httpx.ReadTimeout("lost")
        return httpx.Response(200,json=result)

    def state(self):
        return self.client.get(WORK).json()

    def post(self, op, **params):
        params.setdefault("version", self.state()["version"])
        r = self.client.post(PATH, headers=self.headers, json=dict(op=op,**params))
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertNotIn("rk-", r.text)
        self.assertNotIn("sk-", r.text)
        if op != "collect":
            self.assertNotIn("cashu", r.text.lower())
        return r

    def fund(self, token, action="create", status=200):
        review = self.post("review",token=token).json()
        self.assertEqual(review["action"],action)
        result = self.post("fund",token=token,review=review["review"])
        self.assertEqual(result.status_code,status,result.text)
        return result.json()

    def test_funding_without_models_and_offline_recovery(self):
        self.assertNotIn(CARE.id, credits.CREDITS)
        initial = self.client.get("/balances/data").json()
        token = token_sharing.shared(fixture.token("care", credit=CARE))
        review = self.post("review", token=token).json()
        self.assertEqual((review["name"], review["independent_limit"]), (CARE.name, 1000))
        self.assertEqual([r[0] for r in self.calls], ["info"])
        self.lose = "create"
        self.fund(token, status=503)
        self.offers = None
        self.f.app = server.create_app(self.f.cache, "test")
        self.client = self.f.login()
        handle = self.state()["managed"][0]["handle"]
        self.assertEqual(self.post("resume", handle=handle).json()["available"], 2)
        connected = self.post("connect", handle=handle).json()
        self.assertEqual((connected["models"], connected["profiles"], connected["name"]), ([], [], CARE.name))
        key = self.calls[-1][1][7:]
        extra = fixture.token("extra", credit=CARE)
        self.assertEqual(self.post("review", token=extra).status_code, 503)
        self.offers = [self.offer]
        external = self.client.post("/balances/session", content=key,
                                    headers={**self.headers, "Content-Type":"text/plain"})
        self.assertEqual(external.json(), dict(connected, reference=self.state()["managed"][0]["reference"]))
        self.reject = "limit"
        self.fund(extra, "topup", 409)
        self.reject = None
        self.assertEqual(self.fund(extra, "topup")["available"], 4)
        self.offers = []
        self.lose = "close"
        self.assertEqual(self.post("close", amount=4, handle=handle).status_code, 503)
        self.assertEqual(self.post("resume", handle=handle).json()["refund"], 4)
        change = self.post("collect", handle=handle).json()
        self.assertEqual(token_sharing.standard(change["token"]), fixture.token("refund", amount=4, credit=CARE))
        self.assertEqual(self.post("ack", handle=handle).status_code, 200)
        self.assertEqual(self.state()["managed"], [])
        self.assertEqual(self.client.get("/balances/data").json(), initial)

    def test_require_explicit_unambiguous_funding_authority(self):
        token = fixture.token("care", credit=CARE, amount=512)
        good = self.offer
        for offers in ([], [good, good], [dict(good, fee=1)], [dict(good, mint=credits.BRAZIL)],
                       [dict(good, unit=B.unit)], [dict(good, keyset_id=B.keyset)],
                       [dict(good, session_funding={})], [dict(good, max_amount=511)],
                       [dict(good, session_funding=dict(name="Care", allow_without_models=1))]):
            self.offers = offers
            self.assertEqual(self.post("review", token=token).status_code, 400)
        self.offers = [good]
        review = self.post("review", token=token).json()
        good["max_amount"] = 999
        self.assertEqual(self.post("fund", token=token, review=review["review"]).status_code, 409)
        self.assertTrue(all(c[0] == "info" for c in self.calls))
        self.fund(token)
        self.assertEqual(self.post("review", token=fixture.token("other", credit=CARE, amount=512)).status_code, 400)

    def test_multi_credit_and_isolation(self):
        initial = self.client.get("/balances/data").json()
        token = fixture.token("one",credit=B)
        review = self.post("review",token=token).json()
        self.assertFalse(self.calls)
        self.assertEqual(self.post("fund",token=fixture.token("different"),review=review["review"]).status_code,409)
        one = self.fund(token_sharing.shared(token))
        two = self.fund(fixture.token("two"))
        self.assertNotEqual(one["handle"],two["handle"])
        top = self.fund(fixture.token("three",credit=B),"topup")
        self.assertEqual(top["handle"],one["handle"])
        self.assertEqual(top["available"],4)
        self.assertEqual(self.post("connect",handle=two["handle"]).json()["available"],2)
        self.fund(token,"topup",409)
        self.assertEqual(len(self.sessions),2)
        self.assertEqual(self.client.get("/balances/data").json(),initial)
        self.f.exchange.assert_not_called()
        other = self.f.login("else")
        self.assertEqual(other.get(WORK).json()["managed"],[])
        self.assertEqual(other.post(PATH,headers=self.headers,json=dict(op="connect",handle=one["handle"],version=0)).status_code,409)
        public = self.client.get(WORK).text
        for _,auth,_,_ in self.calls:
            if auth:
                self.assertNotIn(auth[7:],public)
                self.assertNotIn(auth[7:].encode(),self.f.vault.path.read_bytes())
        self.assertNotIn(token,public)

    def test_large_session_refund_is_recoverable_but_not_one_deposit(self):
        self.fund(fixture.token("first", amount=65536))
        self.fund(fixture.token("second", amount=65536), "topup")
        handle = self.state()["managed"][0]["handle"]
        self.lose = "close"
        self.assertEqual(self.post("close", amount=131072, handle=handle).status_code, 503)
        self.assertEqual(self.post("resume", handle=handle).json()["refund"], 131072)
        result = self.post("collect", handle=handle).json()
        self.assertEqual(result, self.post("collect", handle=handle).json())
        self.assertEqual(result["amount"], 131072)
        self.assertEqual(self.post("review", token=result["token"]).status_code, 400)

    def test_recovery_and_collection(self):
        self.lose = "create"
        self.fund(fixture.token("initial"),status=503)
        handle = self.state()["managed"][0]["handle"]
        self.assertEqual(self.post("connect",handle=handle).status_code,409)
        self.f.app = server.create_app(self.f.cache,"test")
        self.client = self.f.login()
        self.assertEqual(self.post("resume",handle=handle).json()["available"],2)
        self.lose = "topup"
        self.fund(fixture.token("extra"),"topup",503)
        self.assertEqual(self.post("resume",handle=handle).json()["available"],4)
        self.assertEqual(len(self.replay),2)
        self.assertEqual(self.post("close",amount=2,handle=handle).status_code,409)
        self.lose = "close"
        self.assertEqual(self.post("close",amount=4,handle=handle).status_code,503)
        self.assertEqual(self.post("resume",handle=handle).json()["refund"],4)
        change = self.post("collect",handle=handle).json()
        self.assertEqual(change,self.post("collect",handle=handle).json())
        self.assertEqual(token_sharing.standard(change["token"]),fixture.token("refund",amount=4))
        self.assertEqual(self.post("ack",handle=handle).status_code,200)
        self.assertEqual(self.state()["managed"],[])
        self.assertEqual(self.post("collect",handle=handle).status_code,409)

    def test_rejection_depleted_and_stale_version(self):
        token = fixture.token("more")
        handle = self.fund(fixture.token("first"))["handle"]
        self.reject = "limit"
        self.fund(token,"topup",409)
        self.reject = True
        self.fund(token,"topup",409)
        self.reject = None
        _, balance = next(iter(self.sessions.values()))
        balance.update(available=0,state="depleted")
        self.assertEqual(self.fund(token,"topup")["available"],2)
        self.assertEqual(self.post("close",handle=handle,amount=2,version=0).status_code,409)
        self.assertEqual(self.post("connect",handle=handle).json()["available"],2)

    def test_catalogue_outage_does_not_block_closure(self):
        handle = self.fund(fixture.token("deposit"))["handle"]
        real = self.gateway
        def offline(request):
            if request.url.path.endswith("/models"):
                return httpx.Response(503)
            return real(request)
        with patch.object(self, "gateway", offline):
            result = self.post("connect",handle=handle).json()
            self.assertEqual(result["profiles"], [])
            self.assertEqual(result["available"], 2)
            self.assertEqual(self.post("close",handle=handle,amount=2).json()["refund"],2)

    def test_guards(self):
        self.assertEqual(self.f.login(None).post(PATH).status_code,401)
        self.assertEqual(self.client.post(PATH,json={}).status_code,403)
        self.assertEqual(self.client.post("/testdrive/session/managed").status_code,404)
        page = self.client.get("/balances").text
        guest = self.client.get("/testdrive").text
        self.assertIn('<textarea id="managedToken"', page)
        self.assertIn('<input id="sessionKey" type="password"', page)
        self.assertEqual(page.count('id="funding"'), 1)
        self.assertNotIn('id="newWork"', page)
        self.assertLess(page.index('id="myCredits"'), page.index('id="clearSession"'))
        self.assertLess(page.index('id="clearSession"'), page.index('id="work"'))
        for label in ('href="#myCredits">My Credits', 'href="#clearSession">My Wizards',
                      'href="#work">My Taskwells', 'id="sharedCredits"', 'id="manageCredits"',
                      'id="workingTools"', 'id="sessionResume"', 'id="managedToken"'):
            self.assertIn(label, page)
            self.assertNotIn(label, guest)
        self.assertEqual(self.post("review",token="sk-"+"f"*64).status_code,400)
        self.assertEqual(self.post("review",token="cashuBxx").status_code,400)
        self.assertEqual(self.post("fund",token=fixture.token("key"),review="wrong").status_code,409)
        self.assertFalse(self.calls)

    def test_run_managed(self):
        handle = self.fund(fixture.token("initial",credit=B))["handle"]
        snapshot = self.post("connect",handle=handle).json()
        terms, = snapshot["profiles"]
        data = dict(op="start", key=handle, title="Hello", rate_version=terms["rate_version"],
                    version=self.state()["version"])
        def run(key,job):
            self.assertIn(hashlib.sha256(key[3:].encode()).hexdigest(),self.sessions)
            self.assertEqual(job["payload"]["model"],"qwen3:8b")
            return dict(step="Final",answer="Hello",input_tokens=5,output_tokens=10,estimate=1),None
        with patch("session_work.purchase",side_effect=run):
            self.assertEqual(self.client.post(WORK,headers=self.headers,json=data).status_code,202)
            for _ in range(100):
                if not self.state()["running"]:
                    break
                time.sleep(.02)
        self.assertEqual(self.state()["reports"][0]["name"],B.name)

    def test_switch_managed_session_and_recover_only_on_new_key(self):
        first = self.fund(fixture.token("first", credit=B))["handle"]
        second = self.fund(fixture.token("second"))["handle"]
        a, = self.post("connect", handle=first).json()["profiles"]
        b, = self.post("connect", handle=second).json()["profiles"]
        requests = []
        def purchase(key, job):
            requests.append((key, job["retry"], job["payload"]))
            if len(requests) == 2:
                raise httpx.ReadTimeout("lost revision")
            return dict(step="Final", answer="Done", input_tokens=5, output_tokens=10, estimate=1), None
        def submit(handle, **data):
            return self.client.post(WORK, headers=self.headers, json=dict(
                key=handle, version=self.state()["version"], **data)).status_code
        def wait():
            for _ in range(100):
                state = self.state()
                if not state["running"]:
                    return state
                time.sleep(.02)
            self.fail("worker did not finish")
        with patch("session_work.purchase", side_effect=purchase):
            self.assertEqual(submit(first, op="start", title="Poem", rate_version=a["rate_version"]), 202)
            original, = wait()["reports"]
            target = {k:b[k] for k in ("model","provider","route","credit")}
            target.update(wizard="Local Wizard", instruction="Be brief.")
            data = dict(op="start", parent=original["id"], title="Shorter", target=target,
                        rate_version=b["rate_version"])
            self.assertEqual(submit(first, **data), 409)
            self.assertEqual(submit(second, **data), 202)
            pending = wait()
            self.assertEqual(pending["reports"], [original])
            self.assertEqual(pending["job"]["source"], second)
            self.assertEqual(submit(second, **data), 409)
            resume = dict(op="resume", id=pending["job"]["id"])
            self.assertEqual(submit(first, **resume), 409)
            self.assertEqual(submit(second, **resume), 202)
            revised, prior = wait()["reports"]
        self.assertEqual(prior, original)
        self.assertEqual((revised["source"], revised["credit"]), (second, A.id))
        self.assertNotEqual(requests[0][0], requests[1][0])
        self.assertEqual(requests[1], requests[2])
        self.assertEqual(len(requests), 3)

    def test_discovery_cannot_redirect_a_pending_purchase(self):
        one = self.fund(fixture.token("first", credit=B))["handle"]
        two = self.fund(fixture.token("second"))["handle"]
        terms, = self.post("connect",handle=one).json()["profiles"]
        data = dict(op="start", title="Poem", rate_version=terms["rate_version"],
                    version=self.state()["version"])
        def submit(**kwargs):
            return self.client.post(WORK, headers=self.headers, json=kwargs).status_code
        def wait():
            for _ in range(100):
                state = self.state()
                if not state["running"]:
                    return state
                time.sleep(.02)
            self.fail("worker did not finish")
        requests = []
        def purchase(key,job):
            requests.append((key,job["retry"],job["payload"]))
            if len(requests) == 1:
                raise httpx.ReadTimeout("lost response")
            return dict(step="Final",answer="Done",input_tokens=5,output_tokens=10,estimate=1),None
        with patch("session_work.purchase",side_effect=purchase):
            self.assertEqual(submit(key=two, **data), 409)
            self.assertEqual(submit(key=one, **data), 202)
            pending = wait()
            self.assertEqual(pending["job"]["source"],one)
            self.post("connect",handle=two)
            self.assertEqual(pending,self.state())
            resume = dict(op="resume",id=pending["job"]["id"],version=pending["version"])
            self.assertEqual(submit(key=two, **resume),409)
            self.assertEqual(submit(key=one, **resume),202)
            self.assertEqual(wait()["reports"][0]["source"],one)
        self.assertEqual(len(requests),2)
        self.assertEqual(requests[0],requests[1])
