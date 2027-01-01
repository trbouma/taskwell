"""No external network, production credentials or real payments."""
import hashlib
import json
import time
import unittest
from threading import Event
from unittest.mock import patch

import httpx
import qwen
import session_link
import test_session_link as link

PATH = link.PATH + "/work"


class SessionWork(unittest.TestCase):
    def setUp(self):
        fixture = self.f = link.SessionLink()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.client = fixture.client
        self.headers = {**fixture.headers, "Content-Type": "application/json"}
        offer = fixture.models["data"][0]["clear402"][0]
        offer.update(provider="openrouter", input_per_million=0, cached_input_per_million=0,
                     output_per_million=1000000, denominator=1000000, rounding="ceil_total",
                     max_tender=100000, output_limit=16384, max_charge_limit=10000, prompt_overhead=256,
                     usage_fields=["prompt_tokens","completion_tokens","prompt_tokens_details.cached_tokens"],
                     coding=dict(version=1, tools=True, max_tokens=16384))
        offer["rate_version"] = qwen.digest(offer)
        self.data = dict(op="start", version=0, key=link.KEY, title="Make a clock",
                         rate_version=offer["rate_version"])
        self.calls = []
        self.results = {}
        self.before = self.client.get("/balances/data").json()
        real = httpx.Client
        def transport(**kwargs):
            self.assertFalse(kwargs["trust_env"])
            self.assertFalse(kwargs["follow_redirects"])
            return real(transport=httpx.MockTransport(self.mock), **kwargs)
        self.enterContext(patch("session_work.httpx.Client", side_effect=transport))

    def mock(self, request):
        self.assertEqual(str(request.url), "https://compute.safebox.dev/v1/chat/completions")
        self.assertEqual(request.headers["authorization"], "Bearer " + link.KEY)
        self.assertNotIn("x-cashu", request.headers)
        self.assertNotIn(link.KEY.encode(), request.content)
        key = request.headers["idempotency-key"]
        if "clear402_lookup" in json.loads(request.content):
            return httpx.Response(404)
        self.calls.append((key, json.loads(request.content)))
        if key not in self.results:
            self.f.balance["available"] -= 4 if self.calls[-1][1]["model"] == session_link.LOCAL else 8
            self.results[key] = dict(model=self.calls[-1][1]["model"], usage=dict(prompt_tokens=50, completion_tokens=8),
                choices=[dict(message=dict(role="assistant", content="# Clock"), finish_reason="stop")])
        return httpx.Response(200,json=self.results[key])

    def post(self, **changes):
        return self.client.post(PATH, headers=self.headers, json={**self.data, **changes})

    def read(self):
        for _ in range(100):
            r = self.client.get(PATH)
            self.assertEqual(r.status_code, 200)
            self.assertNotIn(link.KEY, r.text)
            self.assertNotIn("retry", r.text)
            if not r.json()["running"]:
                return r.json()
            time.sleep(.02)
        self.fail("worker did not finish")

    def test_other_routes_reject_pdf_text(self):
        self.assertEqual(self.post(pdf_text="example").status_code, 400)
        self.assertFalse(self.calls)

    def test_text_route_rejects_attachment(self):
        self.assertEqual(self.post(attachment="data:image/png;base64,AA==").status_code, 400)
        self.assertFalse(self.calls)

    def test_success_version_history_and_isolation(self):
        self.assertEqual(self.f.check().json()["terms"]["ceiling"], 10000)
        self.assertEqual(self.post().status_code, 202)
        first = self.read()
        report, = first["reports"]
        self.assertEqual(report["answers"][0]["estimate"], 8)
        self.assertEqual(report["delivery"], "normal")
        self.assertNotIn("lookup_id", report)
        self.assertEqual(self.f.check().json()["available"], 22)
        self.assertEqual(self.post().status_code, 409)
        self.assertEqual(self.post(version=first["version"], parent=report["id"], title="Blue").status_code,202)
        state = self.read()
        self.assertEqual(len(state["reports"]),2)
        self.assertEqual(self.calls[1][1]["messages"][1]["content"], "# Clock")
        self.assertNotEqual(self.calls[0][0], self.calls[1][0])
        self.assertEqual(self.client.get("/balances/data").json(),self.before)
        self.f.exchange.assert_not_called()
        path = "/balances/reports/session/" + report["id"] + "/pdf"
        self.assertEqual(self.client.get(path).status_code,200)
        self.assertEqual(self.f.login("other").get(path).status_code,404)
        self.assertEqual(self.f.login("other").get(PATH).json()["reports"],[])
        self.assertEqual(self.client.post(PATH, headers=self.headers,
            json=dict(op="delete",id=report["id"],version=state["version"])).status_code,202)
        self.assertEqual(self.client.get(path).status_code,404)
        self.assertEqual(len(self.calls),2)

    def test_session_revises_legacy_multistep_result_without_source_funds(self):
        import server
        from vault import Vault
        vault = Vault()
        owner = (server.ISSUER, "private-test-user")
        parent = dict(id="a"*32, title="Original", model="retired", provider="old", charged=3, cap=3,
                      status="complete", answers=[dict(step="Draft", answer="Private draft"),
                                                  dict(step="Final", answer="Published result")])
        with vault.connect() as db, db:
            key, state = vault.read(db, owner, qwen.CREDIT)
            state["reports"] = [parent]
            vault.write(db, key, state)
        before = self.client.get("/balances/data").json()
        terms, = self.f.check().json()["profiles"]
        target = {k: terms[k] for k in ("model", "provider", "route", "credit")}
        target.update(wizard="Web App Wizard", instruction="Make a page.")
        data = dict(parent=parent["id"], target=target, parent_store=qwen.CREDIT.id)
        other = self.f.login("other")
        self.assertEqual(other.post(PATH, headers=self.headers, json={**self.data, **data}).status_code, 409)
        self.assertEqual(self.post(**dict(data, parent_store="unknown")).status_code, 409)
        self.assertEqual(self.post(**dict(data, parent_store=[])).status_code, 400)
        self.assertEqual(self.post(**data).status_code, 202)
        first = self.read()
        child, = first["reports"]
        self.assertEqual((child["parent_store"], child["root_store"]), (qwen.CREDIT.id, qwen.CREDIT.id))
        self.assertEqual(self.client.get("/balances/data").json(), before)
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("Private draft", str(self.calls))
        self.assertEqual(self.calls[0][1]["messages"][1]["content"], "Published result")
        self.assertEqual(self.post(version=first["version"], parent=child["id"], target=target,
                                   parent_store="session", title="Add colour").status_code, 202)
        second = self.read()
        self.assertEqual(second["reports"][0]["root"], parent["id"])
        self.assertEqual(self.calls[-1][1]["messages"][0]["content"], "Original")
        with vault.connect() as db, db:
            key, state = vault.read(db, owner, qwen.CREDIT)
            state["reports"].clear()
            vault.write(db, key, state)
        self.assertEqual(self.post(**data, version=second["version"]).status_code, 409)
        self.assertEqual(len(self.calls), 2)

    def test_explicit_revision_changes_model_and_credit_without_rewriting_history(self):
        self.assertEqual(self.post().status_code, 202)
        first = self.read()
        original, = first["reports"]
        offer = self.local_offer()
        terms, = self.f.check().json()["profiles"]
        target = {k: terms[k] for k in ("model", "provider", "route", "credit")}
        target.update(wizard="Local Wizard", instruction="Give a complete, practical answer.")
        data = dict(version=first["version"], parent=original["id"], title="Show seconds",
                    rate_version=offer["rate_version"])
        self.assertEqual(self.post(**data).status_code, 409)
        for field in ("model", "route", "credit", "provider"):
            self.assertEqual(self.post(**data, target={**target, field:"wrong"}).status_code, 409)
        self.assertEqual(self.post(**data, target=dict(target, instruction=link.KEY)).status_code, 400)
        self.assertEqual(self.post(**data, target=dict(target, messages=[])).status_code, 400)
        self.assertEqual(self.post(**dict(data, parent="missing"), target=target).status_code, 409)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.post(**data, target=target).status_code, 202)
        current, prior = self.read()["reports"]
        self.assertEqual(prior, original)
        self.assertEqual((current["parent"], current["root"]), (prior["id"], prior["id"]))
        self.assertEqual((current["wizard"], current["model"], current["name"]),
                         ("Local Wizard", session_link.LOCAL, "ImagineIF Credits"))
        self.assertNotEqual(current["credit"], prior["credit"])
        payload = self.calls[-1][1]
        self.assertEqual(payload["model"], session_link.LOCAL)
        self.assertEqual(payload["max_tokens"], terms["output"])
        messages = payload["messages"]
        self.assertEqual([m["content"] for m in messages[:2]], ["Make a clock", "# Clock"])
        self.assertIn("Show seconds", messages[2]["content"])
        self.assertIn(target["instruction"], messages[2]["content"])
        self.assertEqual(self.client.get("/balances/data").json(), self.before)
        self.f.exchange.assert_not_called()

    def test_automatic_lookup_after_gateway_timeout(self):
        requests = []
        original = self.mock

        def lost(request):
            requests.append(request)
            if len(requests) == 1:
                original(request)
                return httpx.Response(504, text="Gateway timeout")
            binding = json.loads(request.content)["clear402_lookup"]
            return httpx.Response(200, json=dict(binding=binding, answer=self.results[self.calls[0][0]]))

        with patch.object(self, "mock", lost):
            self.assertEqual(self.post().status_code, 202)
            state = self.read()
        self.assertIsNone(state["job"])
        self.assertEqual(len(state["reports"]), 1)
        self.assertEqual(state["reports"][0]["delivery"], "recovered")
        self.assertNotIn("lookup_id", state["reports"][0])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0].headers["idempotency-key"], requests[1].headers["idempotency-key"])
        self.assertEqual(requests[0].headers["authorization"], requests[1].headers["authorization"])
        binding = hashlib.sha256(json.dumps([self.calls[0][1]], sort_keys=True).encode()).hexdigest()
        self.assertEqual(json.loads(requests[1].content), {"clear402_lookup": binding})

    def test_timeout_during_manual_resume_records_both_steps(self):
        original = self.mock
        lookups = []
        def lost(request):
            body = json.loads(request.content)
            if "clear402_lookup" not in body:
                original(request)
                raise httpx.ReadTimeout("response lost")
            lookups.append(body)
            if len(lookups) == 1:
                return httpx.Response(404)
            return httpx.Response(200, headers={"X-Clear402-Lookup-ID": "unexpected"},
                json=dict(binding=body["clear402_lookup"], answer=self.results[self.calls[0][0]]))

        with patch.object(self, "mock", lost):
            self.assertEqual(self.post().status_code, 202)
            pending = self.read()
            self.assertFalse(pending["reports"])
            self.data = dict(op="resume", version=pending["version"], id=pending["job"]["id"], key=link.KEY)
            self.assertEqual(self.post().status_code, 202)
            report, = self.read()["reports"]
        self.assertEqual(report["delivery"], "resume_recovered")
        self.assertNotIn("lookup_id", report)
        self.assertEqual(self.calls[0], self.calls[1])
        self.assertEqual(lookups[0], lookups[1])
        self.assertEqual(len(self.results), 1)

    def test_wrong_lookup_binding_leaves_job_pending(self):
        seen = []
        original = self.mock

        def lost(request):
            seen.append(json.loads(request.content))
            if len(seen) == 1:
                original(request)
                raise httpx.ReadTimeout("response lost")
            return httpx.Response(200, json=dict(binding="0"*64, answer=self.results[self.calls[0][0]]))

        with patch.object(self, "mock", lost):
            self.assertEqual(self.post().status_code, 202)
            state = self.read()
        self.assertTrue(state["job"])
        self.assertFalse(state["reports"])
        self.assertEqual(len(seen), 2)
        self.assertEqual(set(seen[1]), {"clear402_lookup"})

    def test_uncertain_replay_after_depletion(self):
        self.f.balance["available"] = 8
        real = self.mock
        def lost(request):
            real(request)
            raise httpx.ReadTimeout("lost")
        with patch.object(self, "mock", lost):
            self.assertEqual(self.post().status_code,202)
            pending = self.read()
        self.assertEqual(pending["reports"],[])
        self.assertEqual(self.f.balance["available"],0)
        self.data = dict(op="resume", version=pending["version"], id=pending["job"]["id"], key=link.KEY)
        self.assertEqual(self.post(key="sk-"+"b"*64).status_code,409)
        self.assertEqual(self.post(title="another").status_code,400)
        self.assertEqual(self.post().status_code,202)
        saved, = self.read()["reports"]
        self.assertEqual(saved["delivery"], "resumed")
        self.assertEqual(self.calls[0],self.calls[1])
        self.assertEqual(len(self.results),1)
        self.assertEqual(self.post().status_code,409)

    def test_guards(self):
        self.assertEqual(self.f.login(None).post(PATH).status_code,401)
        self.assertEqual(self.client.post("/testdrive/session/work").status_code,404)
        self.assertEqual(self.client.post(PATH,json=self.data).status_code,403)
        for extra in (dict(key="rk-"+"a"*64), dict(model="another"), dict(title=link.KEY)):
            self.assertEqual(self.post(**extra).status_code,400)
        self.assertEqual(self.post(rate_version="obsolete").status_code,409)
        self.f.balance.update(available=0, reserved=30)
        self.assertEqual(self.post().status_code,409)
        self.f.balance.update(reserved=0, state="depleted")
        self.assertEqual(self.post().status_code,409)
        self.assertEqual(self.calls,[])
        self.assertEqual(self.read()["version"],0)

    def test_parallel_and_rejection(self):
        entered, release = Event(), Event()
        def reject(request):
            entered.set()
            release.wait(3)
            return httpx.Response(402, json={"error":{"code":"insufficient_credits"}})
        with patch.object(self, "mock", reject):
            self.assertEqual(self.post().status_code,202)
            self.assertTrue(entered.wait(2))
            try:
                self.assertEqual(self.post().status_code,409)
            finally:
                release.set()
            self.assertEqual(self.read()["failure"],"insufficient_credits")

    def local_offer(self, name="ImagineIF Credits", tender=1000):
        credit = next(c for c in session_link.PINNED.values() if c.name == name)
        self.f.balance.update(mint=credit.mint, unit=credit.unit, keyset_id=credit.keyset)
        entry = link.model()
        entry["id"] = session_link.LOCAL
        offer = dict(self.f.models["data"][0]["clear402"][0],
            mint=credit.mint, unit=credit.unit, keyset=credit.keyset, model=entry["id"],
            route_id="metered-boumster-qwen3-8b-secondary" if credit != qwen.CREDIT else "metered-boumster-qwen3-8b-coding",
            provider="ollama", output_limit=4096, max_tender=tender, max_charge_limit=2048,
            output_per_million=500000, coding=dict(version=1, tools=True, max_tokens=4096))
        del offer["rate_version"]
        offer["rate_version"] = qwen.digest(offer)
        entry["clear402"] = [offer]
        self.f.models["data"].append(entry)
        return offer

    def test_imagineif_filters_runs_and_revises(self):
        offer = self.local_offer()
        result = self.f.check().json()
        self.assertEqual(result["name"], "ImagineIF Credits")
        self.assertEqual([r["model"] for r in result["models"]], ["qwen3:8b"])
        self.assertIsNone(result["terms"])
        self.assertEqual(result["profiles"][0]["ceiling"], 1000)
        self.assertEqual(self.post().status_code, 409)
        self.assertFalse(self.calls)
        self.data["rate_version"] = offer["rate_version"]
        self.assertEqual(self.post().status_code, 202)
        first = self.read()
        report, = first["reports"]
        self.assertEqual(report["name"], "ImagineIF Credits")
        self.assertEqual(report["answers"][0]["estimate"], 4)
        self.assertEqual(self.calls[0][1]["model"], "qwen3:8b")
        self.assertEqual(self.post(version=first["version"], parent=report["id"]).status_code, 202)
        second = self.read()
        self.assertEqual(len(second["reports"]), 2)
        other = self.local_offer("Inference Credits", 100000)
        self.assertEqual(len(self.f.check().json()["profiles"]), 2)
        self.assertEqual(self.post(version=second["version"], parent=report["id"],
                                   rate_version=other["rate_version"]).status_code, 409)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.client.get("/balances/data").json(), self.before)
        self.f.exchange.assert_not_called()

    def test_claude_session_uses_verified_ceiling_and_large_balance(self):
        row = self.f.models["data"][0]
        row["id"] = session_link.CLAUDE
        offer = row["clear402"][0]
        offer.update(model=row["id"], route_id=session_link.CLAUDE_ROUTE,
                     input_per_million=300000, cached_input_per_million=30000,
                     output_per_million=1500000, max_charge_limit=30000)
        offer["coding"]["timeout_seconds"] = 600
        del offer["rate_version"]
        offer["rate_version"] = qwen.digest(offer)
        self.f.balance["available"] = 145611
        profile, = self.f.check().json()["profiles"]
        self.assertEqual(profile["ceiling"], 30000)
        for change in (dict(provider="other"), dict(route_id="generic", max_charge_limit=5000),
                       dict(max_charge_limit=100001), dict(max_charge_limit=True)):
            invalid = dict(offer, **change)
            del invalid["rate_version"]
            invalid["rate_version"] = qwen.digest(invalid)
            self.assertIsNone(session_link.profile(invalid, qwen.CREDIT))
        self.assertEqual(profile["tender"], 100000)
        self.f.balance.update(available=0, reserved=145611)
        self.assertEqual(self.post(rate_version=offer["rate_version"]).status_code, 409)
        self.assertFalse(self.calls)
        self.f.balance.update(available=145611, reserved=0)
        self.assertEqual(self.post(rate_version=offer["rate_version"]).status_code, 202)
        report, = self.read()["reports"]
        self.assertEqual(report["model"], session_link.CLAUDE)
        self.assertEqual(self.calls[0][1]["max_tokens"], 16384)
        self.assertEqual(len(self.calls), 1)

    def test_large_tender_and_changed_rate(self):
        offer = self.local_offer(tender=100000)
        self.f.balance["available"] = 90000
        self.assertEqual(self.f.check().json()["profiles"][0]["ceiling"], 2048)
        offer["output_per_million"] += 1
        self.assertEqual(self.post(rate_version=offer["rate_version"]).status_code, 409)
        self.assertFalse(self.calls)

    def test_imagineif_output_only_rate_experiment(self):
        import session_work
        offer = self.local_offer()
        offer.update(output_per_million=5000, max_charge_limit=21)
        del offer["rate_version"]
        offer["rate_version"] = qwen.digest(offer)
        terms, = self.f.check().json()["profiles"]
        self.assertEqual(terms["ceiling"], 21)
        job = dict(terms=terms, payload=dict(model=session_link.LOCAL, max_tokens=4096))
        for count, expected in [(1, 1), (200, 1), (201, 2), (4000, 20), (4096, 21)]:
            response = dict(model=session_link.LOCAL, usage=dict(prompt_tokens=500, completion_tokens=count),
                            choices=[dict(message=dict(role="assistant", content="OK"), finish_reason="stop")])
            self.assertEqual(session_work.answer(response, job)["estimate"], expected)

    def test_new_verified_session_model_and_changed_terms(self):
        row = self.f.models["data"][0]
        offer = row["clear402"][0]
        row["id"] = "example/new-model"
        offer.update(model=row["id"], route_id="example-v2", provider="example")
        def sign():
            offer.pop("rate_version", None)
            offer["rate_version"] = qwen.digest(offer)
        sign()
        first, = self.f.check().json()["profiles"]
        self.assertEqual(first["model"], row["id"])
        offer.update(output_per_million=500000)
        sign()
        self.assertEqual(self.post(rate_version=first["rate_version"]).status_code,409)
        self.assertFalse(self.calls)
        self.assertEqual(self.post(rate_version=offer["rate_version"]).status_code,202)
        report, = self.read()["reports"]
        self.assertEqual(report["source"], "external")
        self.assertEqual(report["answers"][0]["estimate"],4)
        self.assertEqual(self.calls[0][1]["model"],row["id"])

    def test_general_session_model_requires_supported_contract(self):
        row = self.f.models["data"][0]
        row["id"] = "example/new-model"
        offer = dict(row["clear402"][0], model=row["id"], route_id="example-v2", provider="example")
        offer.pop("rate_version")
        for changes in (dict(max_charge_limit=10001), dict(prompt_overhead=300),
                        dict(available=False), dict(coding={"version":2,"tools":True,"max_tokens":16384}),
                        dict(route_id=qwen.ROUTE), dict(output_limit=20000),
                        dict(cached_input_per_million=10)):
            with self.subTest(changes=changes):
                bad = dict(offer, **changes)
                bad["rate_version"] = qwen.digest(bad)
                row["clear402"] = [bad]
                self.assertEqual(self.f.check().json()["profiles"],[])
                self.assertEqual(self.post(rate_version=bad["rate_version"]).status_code,409)
        self.assertFalse(self.calls)
