"""Run real SDK state transitions against synthetic Clear402 and mint responses."""
import base64
import hashlib
import json
import os
import threading
import time
import unittest
from unittest.mock import patch

import cbor2

import assignments
import server
import test_balances as fixtures
from credits import inspect_token
from vendor.clear402 import protocol

A, B = fixtures.A, fixtures.B
ROUTE = "inference-mistral"


def envelope(n, label, credit=A):
    return "cashuB" + base64.urlsafe_b64encode(cbor2.dumps(dict(
        m=credit.mint, u=credit.unit, t=[dict(i=bytes.fromhex(credit.keyset),
        p=[dict(a=1 << bit, s=label+str(bit), c=fixtures.SIG)
           for bit in range(n.bit_length()) if n & (1 << bit)])]))).decode()


@fixtures.before_retirement()
class Assignments(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, TASKWELL_ASSIGNMENTS="true"))
        self.f = fixtures.Balances()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.post = self.f.post
        self.client = self.f.client
        self.credit, self.route = A, ROUTE
        self.client_secret = "secret-test"
        self.configure()
        self.calls, self.refreshes = [], []
        self.fault = None
        self.enterContext(patch("balances.catalogue",side_effect=lambda:dict(offers=[self.row.copy()])))
        self.enterContext(patch.object(protocol,"request",side_effect=self.remote))

    def test_preview_policy_is_limited_to_static_shell(self):
        shell = self.client.get("/html-preview")
        self.assertEqual(shell.status_code, 200)
        policy = shell.headers["Content-Security-Policy"]
        for rule in ("sandbox allow-scripts", "frame-ancestors 'self'", "default-src 'none'",
                     "connect-src 'none'", "form-action 'none'", "frame-src 'none'"):
            self.assertIn(rule, policy)
        self.assertIn('sandbox="allow-scripts"', shell.text)
        self.assertNotIn("allow-same-origin", policy + shell.text)
        self.assertNotIn("taskwell-csrf", shell.text)
        self.assertNotIn("set-cookie", shell.headers)
        self.assertIn("clipboard-read=()", shell.headers["Permissions-Policy"])
        for path in ("/balances", "/assignments.js", "/balances/data"):
            self.assertEqual(self.client.get(path).headers["Content-Security-Policy"],
                             server.HEADERS["Content-Security-Policy"])

    def configure(self):
        p = assignments.policy_for(self.route,self.credit)
        self.row = dict(route=p.route,model=p.model,price=p.price,provider=assignments.ROUTES[p.route][1],
                        credit=self.credit.id,max_tender=p.max_tender if p.change=="mint" else None)
        self.p = p

    def remote(self, origin, path, *, body=None, headers=None, status=200):
        p = self.p
        asset = dict(mint=p.mint,unit=p.unit,keyset=p.keyset)
        challenge = "creqA"+base64.urlsafe_b64encode(cbor2.dumps(dict(a=p.price,m=[p.mint],u=p.unit))).decode()
        if path.startswith("/v1/payments/cancel"):
            self.assertEqual(path, "/v1/payments/cancel"+protocol.selector(p))
            self.assertEqual(body, {})
            self.assertEqual(headers["Idempotency-Key"], self.calls[-1][0])
            self.assertEqual(headers["X-Cashu"], self.calls[-1][2][7:])
            if self.fault == "lost_cancel":
                raise TimeoutError
            retry = hashlib.sha256(headers["Idempotency-Key"].encode()).hexdigest()
            payment = hashlib.sha256(headers["X-Cashu"].encode()).hexdigest()
            if inspect_token(headers["X-Cashu"],self.credit)[0] == p.price:
                self.assertNotIn("X-Clear402-Change", headers)
                terms = ["cancel-exact-v1",retry,payment,p.route,p.mint,p.unit,p.keyset,p.price]
            else:
                terms = ["cancel-v1",retry,payment,headers["X-Clear402-Change"]]
            binding = hashlib.sha256(json.dumps(terms).encode()).hexdigest()
            return dict(status="cancelled", charged=0, binding="bad" if self.fault=="bad_cancel" else binding)
        if path.startswith("/api/terms"):
            if p.route == p.unit:
                from urllib.parse import parse_qs, urlsplit
                self.assertEqual(parse_qs(urlsplit(path).query), {"unit":[p.unit],"mint":[p.mint]})
            else:
                asset["route_id"] = p.route
            return dict(**asset,challenge=challenge,model=p.model,
                        provider="changed" if self.fault=="provider" else p.provider,
                        early_reply=False,price=p.price+1 if self.fault=="price" else p.price,preview=False,
                        paid_stub=False,change=dict(max_tender=max(1000,p.max_tender),quote="f"*64))
        if path == "/info":
            self.assertEqual(origin, p.gateway)
            offers = [dict(mint=c.mint,unit=c.unit,keyset_id=c.keyset,
                           refresh="/v1/funding/refresh",max_amount=1000,
                           **({"max_refresh_amount":100000} if p.route==assignments.RESEARCH else {}),
                           fee=1 if self.fault=="fee" else 0,recovery_seconds=86400)
                      for c in fixtures.credits.CREDITS.values()]
            if self.fault == "missing":
                return dict(funding=offers[0], funding_credits=offers[:1])
            return dict(funding=offers[0], funding_credits=offers[::-1])
        self.assertNotEqual(origin, p.mint)
        if path.startswith("/v1/chat/completions"):
            self.assertEqual(path, "/v1/chat/completions"+protocol.selector(p))
        if status==402:
            return challenge
        if path == "/v1/funding/refresh":
            self.assertEqual(origin, p.gateway)
            self.assertEqual(set(body), {"token"})
            self.assertEqual(set(headers), {"Idempotency-Key"})
            n,_=inspect_token(body["token"],self.credit)
            self.refreshes.append((headers["Idempotency-Key"],body["token"]))
            if self.fault in ("refresh", "legacy_timeout"):
                raise OSError
            return dict(mint=p.mint,unit=p.unit,keyset_id=p.keyset,amount=n+1 if self.fault=="bad_refresh" else n,
                        token=envelope(n,"safe"+headers["Idempotency-Key"],self.credit))
        if path=="/api/settlement":
            return dict(settlement="pending" if self.fault=="ticket" else "settled")
        n,_=inspect_token(headers["Authorization"][7:],self.credit)
        key=headers["Idempotency-Key"]
        self.calls.append((key,body,headers["Authorization"]))
        if self.fault=="busy" and len(self.calls)==2:
            raise protocol.PurchaseFailure("provider_unavailable")
        if self.fault=="pay":
            raise OSError
        if self.fault=="hold":
            self.entered.set()
            self.release.wait(5)
        reply = dict(model=p.model, object="chat.completion", id="chatcmpl-"+"a"*32,
            choices=[dict(message=dict(role="assistant",content='["Outline"]' if len(self.calls)==1 else "Answer"))],
            settlement="settled")
        if n>p.price:
            reply["payment"] = dict(**asset,received=n,charged=p.price,change=n-p.price,
                change_token=envelope(n-p.price,"direct"+key,self.credit))
            if self.fault=="invalid":
                reply["payment"]["charged"]=2
        elif self.fault=="ticket":
            reply.update(settlement="pending",ticket="b"*64)
        return reply

    def get(self):
        rows=self.client.get("/balances/data").json()
        return next(r for r in rows if r["id"]==self.credit.id)

    def fund(self, n=100, label="start"):
        r=self.post("fund",self.get()["version"],self.credit,token=envelope(n,label,self.credit))
        self.assertEqual(r.status_code,200,r.text)

    def start(self, cap=1, **fields):
        data=dict(title="Plan a garden party",cap=cap,route=self.route)
        data.update(fields)
        return self.post("assign",self.get()["version"],self.credit,**data)

    def resume(self):
        row=self.get()
        return self.post("continue",row["version"],self.credit,id=row["assignment"]["id"])

    def wait(self, status=None):
        for _ in range(200):
            row=self.get()
            if (row["assignment"] or {}).get("status")==status:
                return row
            time.sleep(.01)
        self.fail("Unexpected state " + str(row))

    def test_workspace_is_assignment_first(self):
        self.assertIn('href="/balances">My Taskwells', self.client.get("/account").text)
        page = self.client.get("/balances").text
        self.assertIn("<h1>My Taskwells</h1>", page)
        self.assertIn("<h2>Taskwell History</h2>", page)
        self.assertIn("<h2>Credit Key History</h2>", page)
        self.assertLess(page.index('id="newWork"'), page.index('id="work"'))
        self.assertLess(page.index('id="work"'), page.index('id="spending"'))
        self.assertIn("<h2>New Taskwell</h2>", page)
        self.assertIn('id="run" disabled>Do a Taskwell</button>', page)
        self.assertIn("<h2>Available Credits</h2>", page)
        self.assertNotIn("No paid requests run from this page", page)
        self.assertIn('src="/assignments.js"', page)
        self.assertLess(page.index('id="reports"'), page.index('id="funds"'))
        self.assertLess(page.index('id="funding"'), page.index('id="funds"'))

    def test_assignment_approval_independent_of_directory(self):
        self.fund()
        with patch("balances.discover_fixed", side_effect=OSError) as discover:
            self.assertEqual(self.client.get("/balances/rates").status_code, 503)
            self.assertEqual(self.start(6).status_code, 200)
            self.assertEqual(self.wait()["spent"], 3)
            discover.assert_called_once_with()

    def test_complete_and_cash_out(self):
        self.fund()
        self.assertEqual(self.start(6).status_code,200)
        row=self.wait()
        self.assertEqual((row["available"],row["spent"],len(self.calls),len(self.refreshes)),(97,3,3,3))
        self.assertEqual(row["reports"][0]["answers"][-1]["answer"],"Answer")
        self.assertEqual([c["amount"] for c in row["charges"]], [1, 1, 1])
        self.assertNotIn("cashuB",json.dumps(row))
        self.assertNotIn(self.calls[0][0],json.dumps(row))
        self.assertNotIn(b"garden party",self.f.vault.path.read_bytes())
        self.assertNotIn("garden party",self.f.login("other").get("/balances/data").text)
        self.assertEqual(self.post("assign",1,A,title="Duplicate",cap=1,route=ROUTE).status_code,409)
        direct=self.refreshes[-1][1]
        self.assertEqual(self.post("fund",row["version"],token=direct).status_code,409)
        cash=self.post("withdraw",row["version"]).json()
        self.assertEqual(cash["token"],envelope(97,"safe"+self.refreshes[-1][0]))

    def test_saved_report_export_belongs_to_signed_in_user(self):
        self.fund()
        self.assertEqual(self.start(1).status_code,200)
        row = self.wait()
        report = row["reports"][0]
        path = f"/balances/reports/{self.credit.id}/{report['id']}/"
        other, anonymous = self.f.login("other"), self.f.login(None)
        for kind in ("formatted", "pdf"):
            self.assertEqual(other.get(path+kind).status_code,404)
            self.assertEqual(anonymous.get(path+kind).status_code,401)
        self.assertEqual(self.client.get(path+"formatted").json()[0]["tag"], "p")
        result = self.client.get(path+"pdf")
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.headers["content-type"],"application/pdf")
        self.assertEqual(result.headers["cache-control"],"no-store")
        self.assertIn("attachment",result.headers["content-disposition"])
        self.assertTrue(result.content.startswith(b"%PDF-"))
        self.assertNotIn(b"cashuB",result.content)
        self.assertEqual(self.get(),row)
        self.assertEqual(len(self.calls),1)

    def test_delete_completed_work_from_vault(self):
        from contextlib import closing
        self.fund()
        self.assertEqual(self.start(3, title="Private dinner plan").status_code, 200)
        row = self.wait()
        saved = row["reports"][0]
        rid = saved["id"]
        path = f"/balances/reports/{self.credit.id}/{rid}/"
        self.assertEqual(self.client.get(path + "pdf").status_code, 200)
        self.assertEqual(self.post("delete-report", 0, id=rid, client=self.f.login("other")).status_code, 409)
        self.assertEqual(self.post("delete-report", row["version"]-1, id=rid).status_code, 409)
        self.assertEqual(self.post("delete-report", row["version"], id=rid, extra=True).status_code, 400)
        self.assertEqual(self.get(), row)
        self.assertEqual(self.post("delete-report", row["version"], id=rid).status_code, 200)
        self.f.app = server.create_app(self.f.cache, "test")
        self.client = self.f.client = self.f.login()
        after = self.get()
        self.assertEqual(after["reports"], [])
        for field in ("spent", "available", "monthly", "count"):
            self.assertEqual(after[field], row[field])
        self.assertEqual(after["charges"], [{k:v for k,v in e.items() if k != "task"} for e in row["charges"]])
        for kind in ("pdf", "formatted"):
            self.assertEqual(self.client.get(path + kind).status_code, 404)
        with closing(self.f.vault.connect()) as db:
            _, state = self.f.vault.read(db, (server.ISSUER, "private-test-user"), self.credit)
        self.assertEqual(state["spent"], row["spent"])
        self.assertNotIn("Private dinner plan", json.dumps(state))
        self.assertNotIn(rid, json.dumps(state))
        self.assertEqual(self.post("delete-report", after["version"], id=rid).status_code, 409)

    def test_delete_blocks_pending_and_cancelled_work(self):
        self.fund()
        self.fault = "pay"
        self.start()
        row = self.wait("pending")
        rid = row["assignment"]["id"]
        self.assertEqual(self.post("delete-report", row["version"], id=rid).status_code, 409)
        self.assertEqual(self.get(), row)
        self.fault = None
        self.assertEqual(self.post("cancel", row["version"], id=rid).status_code, 200)
        row = self.get()
        self.assertEqual(self.post("delete-report", row["version"], id=rid).status_code, 409)
        self.assertEqual(self.get(), row)

    def test_lost_payment_and_restart(self):
        self.fund()
        self.fault="pay"
        self.start()
        row=self.wait("pending")
        self.assertEqual((row["available"],row["assignment"]["reserved"]),(0,100))
        self.assertEqual(self.post("withdraw",row["version"]).status_code,409)
        self.assertEqual(self.post("fund",row["version"],token=envelope(2,"x")).status_code,409)
        self.assertEqual(self.start().status_code,409)
        self.assertEqual(self.post("continue",row["version"],id="bad").status_code,409)
        self.f.app=server.create_app(self.f.cache,"test")
        self.f.client=self.client=self.f.login()
        self.fault=None
        self.assertEqual(self.resume().status_code,200)
        self.assertEqual(self.wait()["available"],99)
        self.assertEqual(self.calls[0],self.calls[1])

    def test_metered_switch_preserves_prior_fixed_payment(self):
        self.fund()
        self.fault = "pay"
        self.assertEqual(self.start().status_code, 200)
        self.wait("pending")
        with patch.dict(os.environ, TASKWELL_METERED_ASSIGNMENTS="true"):
            self.f.app = server.create_app(self.f.cache, "test")
            self.f.client = self.client = self.f.login()
            self.fault = None
            self.assertEqual(self.resume().status_code, 200)
            self.assertEqual(self.wait()["available"], 99)
            self.assertEqual(self.calls[0], self.calls[1])
            self.assertEqual(self.start().status_code, 400)
            self.assertEqual(len(self.calls), 2)

    def test_cancel_busy_deepseek_retains_plan_and_releases_once(self):
        self.choose("inference-deepseek")
        self.fund(89)
        self.fault = "busy"
        self.assertEqual(self.start(3,max_tender=1000).status_code, 200)
        row = self.wait("pending")
        job = row["assignment"]
        self.assertTrue(job["can_cancel"])
        self.assertEqual(job["failure"], "provider_unavailable")
        self.assertEqual((row["spent"],row["available"],job["reserved"]), (1,0,88))
        def cancel():
            return self.post("cancel",row["version"],id=job["id"])
        self.assertEqual(self.post("cancel",row["version"],id="other").status_code,409)
        self.assertEqual(self.post("cancel",row["version"],id=job["id"],
                                   client=self.f.login("other")).status_code,409)
        self.fault = "lost_cancel"
        self.assertEqual(cancel().status_code,503)
        self.fault = "bad_cancel"
        self.assertEqual(cancel().status_code,409)
        self.assertEqual(self.get(),row)
        self.fault = None
        self.assertEqual(cancel().status_code,200)
        self.assertEqual(cancel().status_code,409)
        released = self.get()
        self.assertEqual((released["spent"],released["available"],released["assignment"]), (1,88,None))
        report = released["reports"][0]
        self.assertEqual((report["status"], report["charged"], len(report["answers"])),("cancelled",1,1))
        self.assertNotIn("cashuB",json.dumps(released))
        self.assertEqual(len(self.calls),2)
        self.choose(ROUTE)
        self.assertEqual(self.start(1,max_tender=1000).status_code,200)
        self.assertEqual(self.wait()["available"],87)

    def test_exact_cancel_preserves_other_tokens_and_releases_once(self):
        self.choose("inference-deepseek")
        self.fund(1)
        self.fund(108,"other")
        self.fault = "pay"
        self.start(3,max_tender=1000)
        row = self.wait("pending")
        job = row["assignment"]
        self.assertTrue(job["can_cancel"])
        self.assertEqual((row["available"],job["reserved"]), (108,1))
        def cancel():
            return self.post("cancel",row["version"],id=job["id"])
        for fault,code in (("lost_cancel",503),("bad_cancel",409)):
            self.fault = fault
            self.assertEqual(cancel().status_code,code)
            self.assertEqual(self.get(),row)
        self.fault = None
        self.assertEqual(cancel().status_code,200)
        self.assertEqual(cancel().status_code,409)
        released = self.get()
        self.assertEqual((released["available"],released["spent"],released["assignment"]),(109,0,None))
        self.assertEqual(released["reports"][0]["charged"],0)
        self.assertEqual(len(self.calls),1)

    def test_cancel_refuses_refresh_pending(self):
        self.fund(5,"additional")
        self.fault = "refresh"
        self.start()
        row = self.wait("pending")
        self.assertFalse(row["assignment"]["can_cancel"])
        self.assertEqual(self.post("cancel",row["version"],id=row["assignment"]["id"]).status_code,409)
        self.fault = None
        self.resume()
        self.assertEqual(self.wait()["available"],4)

    def test_gateway_fee_stops_before_tender(self):
        self.fund()
        self.fault = "fee"
        self.start()
        row = self.wait()
        self.assertEqual((row["available"], self.calls, self.refreshes), (100, [], []))

    def test_wrong_gateway_amount_locks_change(self):
        self.fund()
        self.fault = "bad_refresh"
        self.start()
        self.assertEqual(self.wait("review")["available"], 0)
        self.assertEqual((len(self.calls), len(self.refreshes)), (1, 1))

    def test_legacy_checkpoint_resumes_through_gateway(self):
        self.check_legacy_refresh()

    def check_legacy_refresh(self):
        self.fund()
        self.fault = "legacy_timeout"
        prepare = assignments.FundedClient._prepare
        def legacy(client, state, step, body):
            prepare(client, state, step, body)
            del state["pending"]["refresh_via"]
        with patch.object(assignments.FundedClient, "_prepare", legacy):
            self.start()
            self.wait("pending")
        self.fault = "legacy"
        self.resume()
        self.assertEqual(self.wait()["available"], 99)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.refreshes[0], self.refreshes[1])

    def test_pre_upgrade_imagineif_refresh_resumes_through_gateway(self):
        self.choose("cmu-00edb0f368474cc2")
        self.check_legacy_refresh()

    def test_satellite_offer_missing_stops_before_payment(self):
        self.choose("cmu-0026af866936b7f9")
        self.fund(10)
        self.fault = "missing"
        self.start()
        row = self.wait()
        self.assertEqual((row["available"], self.calls, self.refreshes), (10, [], []))
        self.fault = None
        self.start()
        self.assertEqual(self.wait()["available"], 9)
        self.assertEqual(len(self.refreshes), 1)

    def test_pending_gateway_refresh(self):
        self.fund()
        self.fault="refresh"
        self.start()
        self.wait("pending")
        self.fault=None
        self.resume()
        self.assertEqual(self.wait()["available"],99)
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.refreshes[0],self.refreshes[1])

    def test_settled_sdk_checkpoint_without_accounting(self):
        self.fund()
        with patch.object(assignments.Journal,"settle",side_effect=OSError):
            self.start()
            self.wait("pending")
        self.resume()
        self.assertEqual(self.wait()["spent"],1)
        self.assertEqual((len(self.calls),len(self.refreshes)),(1,1))

    def test_exclusive_and_unrelated_access(self):
        self.fund()
        self.fault="hold"
        self.entered,self.release=threading.Event(),threading.Event()
        self.start()
        try:
            self.assertTrue(self.entered.wait(2))
            self.assertEqual(self.resume().status_code,409)
            self.assertEqual(self.post("fund",0,B,token=envelope(1,"b",B)).status_code,200)
        finally:
            self.release.set()
        self.wait()
        self.assertEqual(len(self.calls),1)

    def test_exact_and_settlement_ticket(self):
        self.credit,self.route=B,"brazil-deepseek"
        self.configure()
        self.fund(10)
        self.assertEqual(self.start().status_code,409)
        self.fund(1,"one")
        self.fund(1,"two")
        self.fault="ticket"
        self.start(2)
        self.wait("pending")
        self.row["max_tender"] = 1000  # Outstanding exact ticket retains its policy.
        self.fault=None
        self.resume()
        row=self.wait()
        self.assertEqual((row["available"],row["spent"],len(self.calls)),(10,2,2))

    def test_change_on_additional_routes_and_recovery(self):
        for route, credit in (("brazil-deepseek", B),
                              ("imagineif-gemma", list(fixtures.credits.CREDITS.values())[2])):
            with self.subTest(route=route):
                self.credit, self.route = credit, route
                self.configure()
                self.fund(32)
                self.assertEqual(self.start(max_tender=1000).status_code, 409)
                self.row["max_tender"] = 1000
                self.assertEqual(self.start(max_tender=1001).status_code, 400)
                # A stale page that only confirmed singles cannot expose a larger token.
                self.assertEqual(self.start().status_code, 409)
                self.fault = "refresh"
                before = len(self.calls)
                self.assertEqual(self.start(max_tender=1000).status_code, 200)
                self.wait("pending")
                self.fault = None
                self.assertEqual(self.resume().status_code, 200)
                row = self.wait()
                self.assertEqual((row["available"], row["spent"]), (31, 1))
                self.assertEqual(len(self.calls), before + 1)
                self.assertEqual(self.refreshes[-1], self.refreshes[-2])

    def choose(self, route):
        self.route = route
        self.credit = next(c for c in fixtures.credits.CREDITS.values()
                           if c.unit == assignments.ROUTES[route][0])
        self.configure()

    def test_research_one_report_and_recovery(self):
        self.choose(assignments.RESEARCH)
        self.assertIn('id="rateDetails" hidden', self.client.get("/balances").text)
        self.assertTrue(assignments.approved(self.row))
        for bad in (dict(max_tender=1000),dict(price=2),dict(model=assignments.MISTRAL)):
            self.assertFalse(assignments.approved({**self.row,**bad}))
        self.fund(100000)
        self.assertEqual(self.start(2, price=1, max_tender=100000).status_code,400)
        self.assertEqual(self.start(1, price=1, max_tender=1000).status_code,400)
        self.assertEqual(self.start(1, price=1).status_code,400)
        self.fault="pay"
        self.assertEqual(self.start(1, price=1, max_tender=100000, title="a"*320).status_code,200)
        self.wait("pending")
        self.fault=None
        self.assertEqual(self.resume().status_code,200)
        row=self.wait()
        self.assertEqual(self.calls[0], self.calls[1])
        self.assertIn("Search current sources",self.calls[0][1]["messages"][0]["content"])
        self.assertEqual((row["available"],row["spent"],len(self.refreshes)),(99999,1,1))
        self.assertEqual(len(row["reports"][0]["answers"]),1)

    def test_inference_deepseek_recovery_and_shared_balance(self):
        self.choose("inference-deepseek")
        self.assertTrue(assignments.approved(self.row))
        self.assertEqual((self.credit, self.p.model, self.p.provider, self.p.price),
                         (A, "numes://deepseek/deepseek-v4.1-flash:free", "numes", 1))
        for bad in (dict(credit=B.id), dict(price=2), dict(provider="openrouter"),
                    dict(model=assignments.MISTRAL), dict(max_tender=None)):
            self.assertFalse(assignments.approved({**self.row, **bad}))
        self.fund(10)
        self.fault = "pay"
        self.assertEqual(self.start(max_tender=1000, price=1).status_code, 200)
        self.wait("pending")
        # A different offer in the catalogue must not redirect the saved purchase.
        self.row["route"] = ROUTE
        self.fault = None
        self.assertEqual(self.resume().status_code, 200)
        row = self.wait()
        self.assertEqual(self.calls[0], self.calls[1])
        self.assertEqual((row["spent"], row["available"], len(self.refreshes)), (1, 9, 1))
        self.assertEqual(row["reports"][0]["model"], self.p.model)
        self.choose(ROUTE)
        self.assertEqual(self.start(max_tender=1000, price=1).status_code, 200)
        row = self.wait()
        self.assertEqual((row["spent"], row["available"]), (2, 8))

    def test_numes_btc_recovery_with_shared_inference_balance(self):
        self.fund(10)
        for spent, route in enumerate(("inference-numes-mistral-24b", "inference-numes-llama-8b"), 1):
            self.choose(route)
            self.assertEqual((self.credit, self.p.provider, self.p.price), (A, "numes-btc", 1))
            for bad in (dict(provider="numes"), dict(price=2), dict(model=assignments.MISTRAL)):
                self.assertFalse(assignments.approved({**self.row, **bad}))
            self.fault = "pay"
            self.assertEqual(self.start(max_tender=1000, price=1).status_code, 200)
            self.wait("pending")
            self.fault = None
            self.assertEqual(self.resume().status_code, 200)
            row = self.wait()
            self.assertEqual(self.calls[-2], self.calls[-1])
            self.assertEqual((row["spent"], row["available"], len(self.refreshes)),
                             (spent, 10 - spent, spent))

    def test_default_mint_unit_purchases(self):
        for route in assignments.ROUTES:
            if not route.startswith("cmu-"):
                continue
            with self.subTest(route=route):
                self.choose(route)
                single = self.credit.name == "Satellite Shares"
                self.fund(1 if single else 5, route)
                self.assertEqual(self.start(max_tender=1000, price=1).status_code, 200)
                result = self.wait()
                self.assertEqual(result["available"], 0 if single else 4)
                self.assertEqual(result["reports"][0]["charged"], 1)
        self.assertEqual((len(self.calls), len(self.refreshes)), (5, 4))

    def test_satellite_retry_preserves_payment_and_selector(self):
        self.choose("cmu-0026af866936b7f9")
        self.fund(1)
        self.fault = "pay"
        self.assertEqual(self.start(1, max_tender=1000, price=1).status_code, 200)
        self.wait("pending")
        self.fault = None
        self.assertEqual(self.resume().status_code, 200)
        row = self.wait()
        self.assertEqual(self.calls[0], self.calls[1])
        self.assertEqual((row["spent"], row["available"]), (1, 0))

    def test_two_credit_calls_respect_cap_and_recover_change(self):
        self.choose("imagineif-gemini")
        self.fund(7)
        for cap in (1, 3, 5, 8):
            self.assertEqual(self.start(cap, price=2).status_code, 400)
        self.assertEqual(self.start(2).status_code, 400)
        self.assertEqual(self.start(2, price=1).status_code, 400)
        self.fault = "refresh"
        self.assertEqual(self.start(6, price=2, max_tender=1000).status_code, 200)
        self.wait("pending")
        self.fault = None
        self.assertEqual(self.resume().status_code, 200)
        row = self.wait()
        self.assertEqual((len(self.calls), row["spent"], row["available"]), (3, 6, 1))
        self.assertEqual(row["reports"][0]["charged"], 6)
        self.assertEqual(self.refreshes[0], self.refreshes[1])

    def test_two_credit_price_cannot_pool_singles(self):
        self.choose("imagineif-gemini")
        self.fund(1, "a")
        self.fund(1, "b")
        self.assertEqual(self.get()["pairs"], 0)
        self.assertEqual(self.start(2, price=2).status_code, 409)
        self.fund(2, "c")
        self.assertEqual(self.start(2, price=2).status_code, 200)
        row = self.wait()
        self.assertEqual((len(self.calls), row["available"], row["spent"]), (1, 2, 2))
        self.assertEqual(len(self.refreshes), 0)

    def test_bad_settlement_is_locked(self):
        self.fund()
        self.fault="invalid"
        self.start()
        row=self.wait("review")
        self.assertEqual(row["available"],0)
        self.assertEqual(self.resume().status_code,409)
        self.assertEqual(self.post("withdraw",row["version"]).status_code,409)

    def test_guardrails(self):
        self.fund(3)
        for cap in (False,0,7,2.5):
            self.assertEqual(self.start(cap).status_code,400)
        self.assertEqual(self.start(4).status_code,409)
        self.assertEqual(self.start(title="cashuBsecret").status_code,400)
        self.assertEqual(self.start(route="imagineif-gemma").status_code,409)
        self.assertEqual(self.start(client=self.f.login(None)).status_code,401)
        self.assertEqual(self.start(owner="other").status_code,400)
        self.row["provider"]="unexpected"
        self.assertEqual(self.start().status_code,409)
        self.configure()
        self.fault="price"
        self.start()
        row=self.wait()
        self.assertEqual((row["available"],row["reports"][0]["status"],self.calls),(3,"stopped",[]))

    def test_provider_drift_before_tender(self):
        self.fund()
        self.fault="provider"
        self.start()
        row=self.wait()
        self.assertEqual((row["available"],row["reports"][0]["status"],self.calls),(100,"stopped",[]))

    def test_interrupted_before_first_request_and_flag_off(self):
        self.fund()
        with patch.object(assignments.Journal,"run",return_value=None):
            self.assertEqual(self.start().status_code,200)
            row=self.wait("interrupted")
        with patch.dict(os.environ,TASKWELL_ASSIGNMENTS="false"):
            app=self.f.app
            self.f.app=server.create_app(self.f.cache,"test")
            disabled=self.f.login()
            self.assertEqual(self.post("withdraw",row["version"],client=disabled).status_code,409)
            self.assertEqual(self.post("continue",row["version"],client=disabled,id=row["assignment"]["id"]).status_code,400)
            self.f.app=app
        self.assertEqual(self.resume().status_code,200)
        self.assertEqual(self.wait()["available"],99)
        self.assertEqual(len(self.calls),1)

    def test_multiple_assignments_and_top_up(self):
        self.fund(3)
        self.fund(1,"extra")
        self.start(2)
        row=self.wait()
        self.assertEqual((row["spent"],row["available"]),(2,2))
        self.fund(2,"more")
        self.start(1)
        row=self.wait()
        self.assertEqual((row["spent"],row["available"],len(row["reports"])),(3,3,2))

    def test_flag_off_and_cashout_exclusion(self):
        self.fund()
        self.assertEqual(self.post("withdraw", self.get()["version"]).status_code, 200)
        self.assertEqual(self.start().status_code,409)
        with patch.dict(os.environ,TASKWELL_ASSIGNMENTS="false"):
            self.f.app=server.create_app(self.f.cache,"test")
            self.f.client=self.client=self.f.login()
            self.assertEqual(self.start().status_code,400)
            self.assertEqual(self.client.get("/assignments.js").status_code,404)
            page = self.client.get("/balances").text
            self.assertIn("<h1>Available Credits</h1>", page)
            self.assertNotIn('id="newWork"', page)
            self.assertNotIn('src="/assignments.js"', page)
            self.assertEqual(self.post("resume",3).status_code,200)
