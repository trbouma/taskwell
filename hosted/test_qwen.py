"""Metered assignments against simulated Clear402 and encrypted temporary vaults."""

import base64
import json
import os
import time
import unittest
from unittest.mock import Mock, patch

import cbor2
import qwen as q
import server
import test_balances as fixtures
from test_assignments import envelope


class Transport(unittest.TestCase):
    def test_only_known_failure_headers_are_used(self):
        with patch("qwen.HTTPSConnection") as conn:
            response = conn.return_value.getresponse.return_value
            fields = {"X-Clear402-Failure": "coding_output_limit",
                      "X-Clear402-Coding-Limit": "16384", "X-Clear402-Coding-Input": "private",
                      "X-Clear402-Coding-Output": "99999999"}
            response.getheader.side_effect = fields.get
            for status, code in [(502, "coding_output_limit"), (504, "coding_timeout"),
                                 (502, "coding_invalid_response"), (502, "provider_unavailable"),
                                 (409, "purchase_cancelled"), (500, "private")]:
                response.status = status
                fields["X-Clear402-Failure"] = code
                with self.assertRaises(q.CodingFailure) as caught:
                    q.post({"model": q.MODEL}, {})
                self.assertEqual(caught.exception.code, code if status != 500 else "gateway_error")
                self.assertEqual(caught.exception.counts, {"limit": 16384})
            response.read.assert_not_called()


@fixtures.before_retirement()
class Qwen(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(os.environ, TASKWELL_ASSIGNMENTS="true", TASKWELL_METERED_ASSIGNMENTS="true")
        )
        self.f = fixtures.Balances()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.client = self.f.client
        self.asset = {"mint": q.MINT, "unit": q.UNIT, "keyset_id": q.KEYSET}
        self.rate = {
            "model": q.MODEL,
            "route_id": q.ROUTE,
            "mint": q.MINT,
            "unit": q.UNIT,
            "keyset": q.KEYSET,
            "provider": "openrouter",
            "pricing": "metered-v1",
            "input_per_million": 1000000,
            "output_per_million": 1000000,
            "denominator": 1000000,
            "rounding": "ceil_total",
            "max_tender": 100000,
            "output_limit": 16384,
            "max_charge_limit": 10000,
            "prompt_overhead": 256,
            "usage_fields": ["prompt_tokens", "completion_tokens"],
            "coding": {"version": 1, "tools": True, "max_tokens": 16384},
        }
        self.rate["rate_version"] = q.digest(self.rate)
        self.enterContext(patch("qwen.fetch", side_effect=self.fetch))
        self.enterContext(patch("qwen.post", side_effect=self.post))
        self.enterContext(patch("qwen.request", side_effect=self.request))
        self.fault = None
        self.paid, self.refresh = [], []
        self.tender = envelope(1000, "first")
        with fixtures.before_retirement():
            self.assertEqual(self.f.post("fund", token=self.tender).status_code, 200)
        self.tender = fixtures.swapped(self.tender)

    def recipe(self):
        self.rate.pop("coding")
        self.rate.update(model=q.MISTRAL_MODEL, route_id=q.MISTRAL_ROUTE, output_limit=4096)
        self.set_v2(output=1000000)
        self.cache, self.expected_charge = 60, 70

    def fetch(self, path):
        operation = "metered" if self.rate["model"] in q.CHAT_LIMITS else "metered-coding"
        catalogue = "/v1/models?operation=" + operation
        if path == "/info":
            return {
                "name": "Clear402",
                "discovery_version": 1,
                "services": {operation: {"catalogue": catalogue}},
                "funding_credits": [
                    dict(self.asset, fee=0, max_amount=1000, recovery_seconds=86400, refresh=q.REFRESH, **getattr(self, "limits", {}))
                ],
            }
        self.assertEqual(path, catalogue)
        return {"object": "list", "data": [self.rate]}

    def post(self, body, headers, *, unpaid=False):
        payload = dict(body)
        cap = payload.pop("max_charge")
        self.assertNotIn("cashuB", str(body))
        chat = payload["model"] in q.CHAT_LIMITS
        if chat:
            self.assertNotIn(q.MODE, headers)
            self.assertEqual(set(payload), {"model", "messages"})
        if unpaid:
            self.assertNotIn("X-Cashu", headers)
            expiry = int(time.time()) + 300
            self.terms = dict(
                self.rate, expires_at=expiry, request_digest=q.digest(payload), max_charge=cap
            )
            if chat:
                messages = [{"role": "system", "content": q.CHAT_SYSTEM}, *payload["messages"]]
                bound = 256 + sum(len(m["content"].encode()) for m in messages)
                output = min(cap * 1000000 // self.rate["output_per_million"], self.rate["output_limit"])
                if payload["model"] == q.LOCAL_MODEL:
                    context = 8192 if self.rate["output_limit"] == 2048 else 2048
                    output = min(output, context - bound)
                self.terms.update(request_digest=q.digest(messages), input_bound=bound, max_tokens=output)
            elif headers.get(q.MODE) == q.PASS:
                self.terms.update(metering_mode=q.PASS, max_tokens=payload["max_tokens"])
            else:
                bound = 256 + len(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
                available = (cap * 1000000 - bound * self.rate["input_per_million"]) // self.rate["output_per_million"]
                self.terms.update(input_bound=bound, max_tokens=min(payload["max_tokens"], available))
            if self.fault == "quote":
                self.terms["max_charge"] += 1
            h = cbor2.dumps({"a": cap, "u": q.UNIT, "m": [q.MINT]})
            return "creqA" + base64.urlsafe_b64encode(h).decode(), {
                "terms": self.terms,
                "quote": str(expiry) + "." + "b" * 64,
            }
        self.paid.append((body, headers))
        if self.fault == "cutoff":
            response = Mock(status=502)
            response.getheader.side_effect = {
                "X-Clear402-Failure": "coding_output_limit",
                "X-Clear402-Coding-Limit": "16384",
                "X-Clear402-Coding-Output": "16384",
            }.get
            raise q.CodingFailure(response)
        if self.fault == "lost":
            raise TimeoutError
        self.assertEqual(headers["X-Cashu"], self.tender)
        op = q.digest(
            "metered-v1" if chat else "metered-coding-v1",
            q.sha(headers["Idempotency-Key"]),
            q.sha(self.tender),
            headers[q.QUOTE],
            json.dumps(payload, sort_keys=True),
            cap,
        )
        received = q.inspect_token(self.tender, q.CREDIT)[0]
        i, o = getattr(self, "usage", (800, 350)) if q.MODE in headers else getattr(self, "chat_usage", (90, 70))
        charge = getattr(self, "expected_charge", min(i + o, cap))
        usage = {"prompt_tokens": i, "completion_tokens": o, "total_tokens": i + o}
        if hasattr(self, "cache"):
            usage["prompt_tokens_details"] = {"cached_tokens": self.cache}
        pay = {
            "mint": q.MINT,
            "keyset": q.KEYSET,
            "unit": q.UNIT,
            "received": received,
            "charged": charge,
            "change": received - charge,
        }
        if charge < received:
            pay["change_token"] = envelope(received - charge, "change-" + str(received))
        if self.fault == "charge":
            pay["charged"] += 1
        if self.fault == "asset":
            pay["change_token"] = envelope(received - charge, "change", fixtures.B)
        if self.fault == "reused":
            pay["change_token"] = envelope(received - charge, "first")
        return {
            "id": "chatcmpl-" + op[:32],
            "object": "chat.completion",
            "model": payload["model"],
            "usage": usage,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "Done"},
                }
            ],
            "settlement": "settled",
            "payment": pay,
            "metering": self.terms,
        }

    def request(self, origin, path, *, body, headers):
        self.assertEqual(origin, q.GATEWAY)
        if path == q.CANCEL + self.rate["route_id"]:
            self.assertEqual(headers, self.paid[-1][1])
            binding = q.digest(
                "cancel-metered-v1",
                q.sha(headers["Idempotency-Key"]),
                q.sha(self.tender),
                headers[q.QUOTE],
            )
            return {
                "charged": 0,
                "status": "cancelled",
                "binding": "wrong" if self.fault == "binding" else binding,
            }
        self.assertEqual(path, q.REFRESH)
        self.refresh.append((body, headers))
        if self.fault == "refresh":
            raise TimeoutError
        n = q.inspect_token(body["token"], q.CREDIT)[0]
        return dict(self.asset, amount=n, token=envelope(n, "safe" + str(n)))

    def row(self):
        return next(b for b in self.client.get("/balances/data").json() if b["id"] == q.CREDIT.id)

    def start(self, **changes):
        fields = {
            "cap": 800,
            "mode": "standard",
            "title": "A short plan",
            "route": q.ROUTE,
            "rate_version": self.rate["rate_version"],
        }
        return self.f.post("meter", self.row()["version"], **dict(fields, **changes))

    def wait(self, status=None):
        for _ in range(300):
            row = self.row()
            if (row["assignment"] or {}).get("status") == status:
                self.assertNotIn("cashuB", str(row))
                return row
            time.sleep(0.01)
        self.fail(str(row.get("assignment")))

    def retry(self, op="continue"):
        row = self.row()
        return self.f.post(op, row["version"], id=row["assignment"]["id"], client=self.client)

    def restart(self):
        with patch.dict(os.environ, TASKWELL_METERED_ASSIGNMENTS="false"):
            self.f.app = server.create_app(self.f.cache, "test")
            self.client = self.f.login()
        self.assertEqual(self.client.get("/balances/qwen").status_code, 404)

    def test_working_balance_can_revise_session_result_and_recover(self):
        import server
        vault = self.f.vault
        parent = dict(id="a"*32, title="Original", model="other", provider="gemini", mode="session",
                      status="complete", answers=[dict(step="Final", answer="First version")])
        key = vault.tag("session-work-v1", server.ISSUER, "private-test-user")
        with vault.connect() as db, db:
            state = vault.read_key(db, key)
            state["reports"] = [parent]
            vault.write(db, key, state)
        data = dict(parent=parent["id"], parent_store="session", wizard="Game Wizard", instruction="Build a game.")
        self.assertEqual(self.start(**dict(data, parent_store="missing")).status_code, 409)
        self.assertEqual(self.start(**dict(data, instruction="cashuBsecret")).status_code, 400)
        self.assertEqual(self.start(**dict(data, rate_version="0"*64)).status_code, 409)
        self.assertEqual(self.paid, [])
        self.fault = "refresh"
        self.assertEqual(self.start(**data).status_code, 200)
        self.assertEqual(self.wait("pending")["assignment"]["phase"], "refresh")
        self.fault = None
        self.assertEqual(self.retry().status_code, 200)
        child, = self.wait()["reports"]
        self.assertEqual((child["parent_store"], child["root_store"], child["wizard"]),
                         ("session", "session", "Game Wizard"))
        self.assertEqual(len(self.paid), 1)
        self.assertEqual(self.paid[0][0]["messages"][1]["content"], "First version")
        with vault.connect() as db:
            self.assertEqual(vault.read_key(db, key)["reports"], [parent])

    def test_revise_recipe_preserves_versions_and_recovers_refresh(self):
        self.recipe()
        self.assertEqual(self.start(route=q.MISTRAL_ROUTE, title="Make soup for two").status_code, 200)
        original = self.wait()["reports"][0]
        self.tender = envelope(930, "safe930")
        self.fault = "refresh"
        self.assertEqual(self.start(parent=original["id"], route=q.MISTRAL_ROUTE, title="Serve six").status_code, 200)
        row = self.wait("pending")
        self.assertEqual(row["assignment"]["phase"], "refresh")
        self.assertEqual(row["reports"], [original])
        self.assertEqual(row["spent"], 140)
        messages = self.paid[-1][0]["messages"]
        self.assertEqual(messages[:2], [{"role":"user","content":"Make soup for two"},
                                        {"role":"assistant","content":"Done"}])
        self.assertIn("Serve six", messages[2]["content"])
        self.fault = None
        self.assertEqual(self.retry().status_code, 200)
        row = self.wait()
        self.assertEqual((len(self.paid), row["available"], len(row["charges"])), (2, 860, 2))
        revised, saved = row["reports"]
        self.assertEqual(saved, original)
        self.assertEqual(revised["parent"], original["id"])
        self.assertNotEqual(revised["id"], saved["id"])
        self.tender = envelope(860, "safe860")
        self.assertEqual(self.start(parent=revised["id"], route=q.MISTRAL_ROUTE, title="Make it vegan").status_code, 200)
        row = self.wait()
        self.assertEqual(self.paid[-1][0]["messages"][0]["content"], original["title"])
        self.assertEqual(row["reports"][1:], [revised, original])
        self.assertEqual(row["available"], 790)
        self.assertEqual(row["reports"][0]["root"], original["id"])
        latest = row["reports"][0]
        self.assertEqual(self.f.post("delete-report", row["version"], id=revised["id"]).status_code, 200)
        self.assertEqual(self.row()["reports"], [latest, original])
        self.assertEqual(self.start(parent=revised["id"],route=q.MISTRAL_ROUTE,cap=700).status_code,409)
        self.assertEqual(self.row()["available"],790)

    def test_revision_uses_same_coding_purchase_on_retry(self):
        self.set_v2(output=1000000)
        self.cache, self.expected_charge = 60, 70
        self.assertEqual(self.start().status_code, 200)
        original = self.wait()["reports"][0]
        self.tender = envelope(930, "safe930")
        self.fault = "lost"
        self.assertEqual(self.start(parent=original["id"], title="Change colours").status_code, 200)
        self.assertEqual(self.wait("pending")["available"], 0)
        self.assertEqual(self.start(parent=original["id"]).status_code, 409)
        self.fault = None
        self.restart()
        self.assertEqual(self.retry().status_code, 200)
        row = self.wait()
        self.assertEqual(self.paid[1], self.paid[2])
        self.assertEqual(self.paid[1][0]["messages"][1]["content"], "Done")
        self.assertEqual((row["available"],row["spent"]), (860,140))
        self.assertEqual(row["reports"][1], original)

    def test_revision_checks_owner_parent_mode_route_and_version(self):
        self.assertEqual(self.start().status_code, 200)
        row = self.wait()
        parent = row["reports"][0]["id"]
        self.assertEqual(self.start(parent="bad").status_code, 400)
        self.assertEqual(self.start(parent=parent, mode=q.PASS).status_code, 400)
        self.assertEqual(self.start(parent=parent, messages=[]).status_code, 400)
        self.assertEqual(self.start(parent="0"*32).status_code, 409)
        self.assertEqual(self.f.post("meter",0,cap=800,mode="standard",title="Stale",
                                     parent=parent,route=q.ROUTE,rate_version=self.rate["rate_version"]).status_code, 409)
        other = self.f.login("second")
        self.assertEqual(self.f.post("fund",client=other,token=envelope(1000,"other")).status_code,200)
        self.assertEqual(self.f.post("meter",1,client=other,cap=800,mode="standard",title="Leak",
                         parent=parent,route=q.ROUTE,rate_version=self.rate["rate_version"]).status_code,409)
        self.recipe()
        self.assertEqual(self.start(parent=parent, route=q.MISTRAL_ROUTE).status_code,409)
        self.assertEqual(self.row(), row)
        self.assertEqual(len(self.paid),1)

    def test_cancel_revision_keeps_prior_result_and_releases_only_its_reservation(self):
        self.recipe()
        self.assertEqual(self.start(route=q.MISTRAL_ROUTE).status_code,200)
        original = self.wait()["reports"][0]
        self.tender = envelope(930, "safe930")
        self.fault = "lost"
        self.assertEqual(self.start(parent=original["id"], route=q.MISTRAL_ROUTE).status_code,200)
        self.wait("pending")
        self.fault = "binding"
        self.assertEqual(self.retry("cancel").status_code,409)
        self.assertEqual(self.row()["available"],0)
        self.fault = None
        self.assertEqual(self.retry("cancel").status_code,200)
        row = self.row()
        self.assertEqual((row["spent"],row["available"]), (70,930))
        self.assertEqual(row["reports"][1], original)
        self.assertEqual(self.start(parent=row["reports"][0]["id"],route=q.MISTRAL_ROUTE).status_code,409)
        self.assertEqual(len(self.paid),2)

    def test_revision_retention_and_long_result(self):
        import vault
        original = dict(id="a"*32, title="Dinner", model=q.MISTRAL_MODEL, provider="openrouter",
                        mode="standard", status="complete", answers=[dict(step="Final",answer="a"*6000)])
        state = {"reports":[{"id":str(i)} for i in range(9)] + [original]}
        with self.assertRaises(q.RevisionTooLong):
            q.revision(state, dict(parent=original["id"],title="Soup"), q.MISTRAL_MODEL)
        vault.save_report(state,dict(id="new",root=original["id"]))
        self.assertEqual(len(state["reports"]),11)
        vault.save_report(state,dict(id="other"))
        self.assertIn(original,state["reports"])
        self.assertNotIn({"id":"8"},state["reports"])

    def test_gates_and_quote(self):
        self.assertEqual(self.f.login(None).get("/balances/qwen").status_code, 401)
        self.assertEqual(self.client.get("/balances/qwen").json()["route"], q.ROUTE)
        for data in [
            {"cap": True},
            {"cap": 10001},
            {"mode": "auto"},
            {"credit": fixtures.B},
            {"title": "cashuBsecret"},
            {"route": "other"},
        ]:
            self.assertEqual(self.start(**data).status_code, 400)
        self.assertEqual(self.start(rate_version="f" * 64).status_code, 409)
        self.fault = "quote"
        self.assertEqual(self.start().status_code, 200)
        self.assertEqual(self.wait()["available"], 1000)
        self.assertFalse(self.paid)

    def test_disabled_blocks_new_spending(self):
        self.restart()
        self.assertEqual(
            self.f.post(
                "meter",
                self.row()["version"],
                client=self.client,
                mode="standard",
                title="Plan",
                route=q.ROUTE,
                cap=800,
                rate_version=self.rate["rate_version"],
            ).status_code,
            400,
        )
        self.assertEqual(self.row()["available"], 1000)
        self.assertFalse(self.paid)

    def test_multiple_tokens_are_never_combined_or_double_reserved(self):
        self.assertEqual(self.f.post("withdraw", self.row()["version"]).status_code, 200)
        self.assertEqual(self.f.post("ack", self.row()["version"]).status_code, 200)
        for amount in (300, 600):
            self.assertEqual(
                self.f.post(
                    "fund", self.row()["version"], token=envelope(amount, str(amount))
                ).status_code,
                200,
            )
        self.assertEqual(self.start(cap=700).status_code, 409)
        self.tender = fixtures.swapped(envelope(600, "600"))
        self.fault = "lost"
        self.assertEqual(self.start(cap=500, mode=q.PASS).status_code, 200)
        row = self.wait("pending")
        self.assertEqual((row["assignment"]["reserved"], row["available"]), (600, 300))
        self.assertEqual(self.retry("cancel").status_code, 200)
        self.assertEqual(self.row()["available"], 900)

    def test_standard_and_replay(self):
        self.fault = "lost"
        self.assertEqual(self.start().status_code, 200)
        row = self.wait("pending")
        self.assertEqual(row["available"], 0)
        self.assertEqual(row["assignment"]["failure"], "request_timeout")
        self.assertEqual(self.start().status_code, 409)
        self.restart()
        self.fault = None
        self.assertEqual(self.retry().status_code, 200)
        row = self.wait()
        self.assertEqual(self.paid[0], self.paid[1])
        self.assertNotIn(q.MODE, self.paid[0][1])
        self.assertEqual((row["spent"], row["available"]), (160, 840))
        self.assertEqual(row["reports"][0]["answers"][0]["input_tokens"], 90)

    def test_pass_exact(self):
        self.assertEqual(self.start(mode=q.PASS, cap=1000).status_code, 200)
        row = self.wait()
        self.assertEqual((row["spent"], row["available"]), (1000, 0))
        self.assertEqual(row["reports"][0]["charged"], 1000)
        self.assertFalse(self.refresh)

    def test_over_limit_balance_only_reserves_one_token(self):
        self.tender = envelope(100000, "second")
        self.assertEqual(self.f.post("fund", self.row()["version"], token=self.tender).status_code, 200)
        self.tender = fixtures.swapped(self.tender)
        self.limits = {"max_refresh_amount": 100000}
        self.fault = "lost"
        self.assertEqual(self.start(cap=10000).status_code, 200)
        row = self.wait("pending")
        self.assertEqual((row["assignment"]["reserved"], row["available"]), (100000, 1000))
        self.assertEqual(self.retry("cancel").status_code, 200)
        self.assertEqual(self.row()["available"], 101000)

    def test_large_tender_recovery_and_independent_ceiling(self):
        for action in ("withdraw", "ack"):
            self.assertEqual(self.f.post(action, self.row()["version"]).status_code, 200)
        self.tender = envelope(100000, "large")
        self.assertEqual(self.f.post("fund", self.row()["version"], token=self.tender).status_code, 200)
        self.tender = fixtures.swapped(self.tender)
        self.assertEqual(self.row()["fixed_available"], 0)
        self.assertEqual(self.start(cap=10001).status_code, 400)
        self.assertEqual(self.start(cap=10000).status_code, 200)
        self.assertEqual(self.wait()["available"], 100000)
        self.assertFalse(self.paid)
        self.limits = {"max_refresh_amount": 100000}
        self.usage = (12000, 350)
        self.fault = "refresh"
        self.assertEqual(self.start(mode=q.PASS, cap=10000).status_code, 200)
        self.assertEqual(self.wait("pending")["assignment"]["reserved"], 90000)
        self.restart()
        self.fault = None
        self.assertEqual(self.retry().status_code, 200)
        row = self.wait()
        self.assertEqual((row["spent"], row["available"]), (10000, 90000))
        self.assertEqual(self.refresh[0], self.refresh[1])
        self.assertEqual(len(self.paid), 1)

    def test_refresh_only(self):
        self.fault = "refresh"
        self.assertEqual(self.start(mode=q.PASS, cap=500).status_code, 200)
        row = self.wait("pending")
        self.assertEqual(row["assignment"]["reserved"], 500)
        self.assertFalse(row["assignment"]["can_cancel"])
        self.assertEqual(self.retry("cancel").status_code, 409)
        self.restart()
        self.fault = None
        self.assertEqual(self.retry().status_code, 200)
        row = self.wait()
        self.assertEqual((row["spent"], row["available"]), (500, 500))
        self.assertEqual(self.refresh[0], self.refresh[1])
        self.assertEqual(len(self.paid), 1)

    def test_lower_advertised_limit_is_respected(self):
        self.rate.pop("rate_version")
        self.rate["coding"]["max_tokens"] = self.rate["output_limit"] = 2048
        self.rate["rate_version"] = q.digest(self.rate)
        self.assertEqual(self.start(mode=q.PASS).status_code, 200)
        self.wait()
        self.assertEqual(self.paid[0][0]["max_tokens"], 2048)

    def test_full_output_is_capped_and_change_recovered(self):
        self.usage = (60, 16384)
        self.assertEqual(self.start(mode=q.PASS, cap=800).status_code, 200)
        row = self.wait()
        self.assertEqual(self.paid[0][0]["max_tokens"], 16384)
        self.assertEqual((row["spent"], row["available"]), (800, 200))

    def test_cutoff_preserves_reservation_until_verified_cancel(self):
        self.fault = "cutoff"
        self.assertEqual(self.start(mode=q.PASS).status_code, 200)
        row = self.wait("pending")
        self.assertEqual(row["assignment"]["failure"], "coding_output_limit")
        self.assertEqual(row["assignment"]["counts"], {"limit": 16384, "output": 16384})
        self.assertEqual((row["spent"], row["available"]), (0, 0))
        self.restart()
        self.assertEqual(self.retry("cancel").status_code, 200)
        self.assertEqual(self.row()["available"], 1000)

    def test_saved_legacy_quote_and_standard_budget(self):
        for mode, output in ((q.PASS, 512), ("standard", 16384)):
            job = dict(mode=mode, reserved=1000, cap=1000, rate_version=self.rate["rate_version"],
                       meter={"body": dict(model=q.MODEL, max_tokens=output, max_charge=1000,
                                           messages=[dict(role="user", content="Hello")])})
            terms = q.prepare(job)["terms"]
            self.assertEqual(terms["max_tokens"], min(output, 1000 - terms.get("input_bound", 0)))

    def test_verified_cancel(self):
        self.fault = "lost"
        self.assertEqual(self.start(mode=q.PASS).status_code, 200)
        self.assertTrue(self.wait("pending")["assignment"]["can_cancel"])
        self.fault = "binding"
        self.assertEqual(self.retry("cancel").status_code, 409)
        self.assertEqual(self.row()["available"], 0)
        self.fault = None
        self.assertEqual(self.retry("cancel").status_code, 200)
        row = self.wait()
        self.assertEqual((row["available"], row["spent"]), (1000, 0))

    def test_invalid_receipt_or_change_never_releases(self):
        self.fault = "charge"
        self.assertEqual(self.start().status_code, 200)
        for fault in ("asset", "reused", None):
            row = self.wait("pending")
            self.assertEqual((row["available"], row["spent"]), (0, 0))
            self.fault = fault
            self.assertEqual(self.retry().status_code, 200)
        self.assertEqual(self.wait()["available"], 840)

    def set_v2(self, incoming=0, cached=0, output=4000000):
        self.rate.pop("rate_version")
        self.rate.update(pricing="metered-v2", input_per_million=incoming,
                         cached_input_per_million=cached, output_per_million=output,
                         usage_fields=["prompt_tokens", "completion_tokens", "prompt_tokens_details.cached_tokens"])
        self.rate["rate_version"] = q.digest(self.rate)

    def test_output_only_standard_and_stale_version(self):
        old = self.rate["rate_version"]
        self.set_v2()
        self.assertEqual(self.start(rate_version=old).status_code, 409)
        self.assertFalse(self.paid)
        self.assertEqual(self.client.get("/balances/qwen").status_code, 409)
        current = self.client.get("/balances/qwen", headers={"X-Taskwell-Pricing": "metered-v2"})
        self.assertEqual(current.json()["input_per_million"], 0)
        self.cache, self.expected_charge = 60, 280
        self.assertEqual(self.start().status_code, 200)
        row = self.wait()
        self.assertEqual(self.terms["max_tokens"], 200)
        self.assertEqual((row["spent"], row["available"]), (280, 720))
        answer = row["reports"][0]["answers"][0]
        self.assertEqual(answer["cached_tokens"], 60)
        self.assertEqual(answer["rates"]["output_per_million"], 4000000)

    def test_cache_discount_recovery_after_repricing(self):
        self.set_v2(1000000, 100000, 1000000)
        self.cache, self.usage, self.expected_charge = 6208, (6267, 300), 980
        self.fault = "lost"
        self.assertEqual(self.start(mode=q.PASS, cap=1000).status_code, 200)
        self.wait("pending")
        self.restart()
        self.set_v2()
        self.fault = None
        self.assertEqual(self.retry().status_code, 200)
        row = self.wait()
        self.assertEqual(self.paid[0], self.paid[1])
        self.assertEqual((row["spent"], row["available"]), (980, 20))
        self.assertEqual(row["reports"][0]["answers"][0]["rates"]["cached_input_per_million"], 100000)

    def test_missing_or_invalid_cache_counts_stay_reserved(self):
        self.set_v2()
        self.expected_charge = 800
        self.assertEqual(self.start(mode=q.PASS).status_code, 200)
        for cached in (-1, True, 801, "42", 0):
            row = self.wait("pending")
            self.assertEqual((row["available"], row["spent"]), (0, 0))
            self.assertFalse(self.refresh)
            self.cache = cached
            self.assertEqual(self.retry().status_code, 200)
        row = self.wait()
        self.assertEqual((row["spent"], row["available"]), (800, 200))

    def local(self):
        self.recipe()
        self.rate.update(model=q.LOCAL_MODEL, route_id=q.LOCAL_ROUTE, provider="ollama", output_limit=512)
        self.set_v2(output=1000000)
        self.cache = 0

    def test_expanded_local_prompt_and_revision(self):
        self.local()
        self.assertEqual(self.start(route=q.LOCAL_ROUTE, title="x"*1077, cap=512).status_code, 200)
        report = self.wait()["reports"][0]
        self.tender = envelope(930, "safe930")
        self.assertEqual(self.start(route=q.LOCAL_ROUTE, title="y"*1001, parent=report["id"]).status_code, 400)
        self.assertEqual(self.start(route=q.LOCAL_ROUTE, title="Shorter", parent=report["id"], cap=512).status_code, 200)
        self.assertEqual(self.wait()["available"], 860)

    def test_expanded_recipe_prompt(self):
        self.recipe()
        self.assertEqual(self.start(route=q.MISTRAL_ROUTE, title="x"*2150).status_code, 200)
        self.assertEqual(self.wait()["available"], 930)

    def test_local_half_rate_discovery_quote_and_odd_output_change(self):
        self.local()
        self.rate["output_limit"] = 2048
        self.set_v2(output=1000000)
        old = q.discover(q.LOCAL_ROUTE)
        self.set_v2(output=500000)
        rate = q.discover(q.LOCAL_ROUTE)
        self.assertEqual(rate["output_per_million"], 500000)
        self.assertNotEqual(old["rate_version"], rate["rate_version"])
        self.assertEqual(self.start(route=q.LOCAL_ROUTE, rate_version=old["rate_version"]).status_code, 409)
        self.assertFalse(self.paid)
        self.chat_usage, self.expected_charge = (90, 71), 36
        self.assertEqual(self.start(route=q.LOCAL_ROUTE, cap=300).status_code, 200)
        row = self.wait()
        self.assertEqual(self.terms["max_tokens"], 600)
        self.assertEqual((row["spent"], row["available"]), (36, 964))
        self.assertEqual(len(self.refresh), 1)

    def test_local_saved_full_price_payment_after_rate_change(self):
        self.local()
        self.rate["output_limit"] = 2048
        self.set_v2(output=1000000)
        self.fault = "lost"
        self.assertEqual(self.start(route=q.LOCAL_ROUTE, cap=800).status_code, 200)
        self.assertEqual(self.wait("pending")["available"], 0)
        self.restart()
        self.set_v2(output=500000)
        self.fault = None
        self.assertEqual(self.retry().status_code, 200)
        self.assertEqual(self.wait()["available"], 930)
        self.assertEqual(self.paid[0], self.paid[1])
        self.assertEqual(len(self.refresh), 1)

    def test_local_expanded_answer_and_short_balance(self):
        self.local()
        self.rate["output_limit"] = 2048
        self.set_v2(output=1000000)
        rate = q.discover(q.LOCAL_ROUTE)
        self.assertEqual(rate["output_limit"], 2048)
        self.limits = {"max_refresh_amount": 100000}
        for cap in (300, 2048):
            job = dict(mode="standard", reserved=3000, cap=cap, rate_version=rate["rate_version"],
                       meter={"body": dict(model=q.LOCAL_MODEL, max_charge=cap,
                                           messages=[dict(role="user", content="Hello")])})
            self.assertEqual(q.prepare(job)["terms"]["max_tokens"], cap)
        self.assertEqual(self.start(route=q.LOCAL_ROUTE, cap=1000).status_code, 200)
        self.assertEqual(self.wait()["available"], 930)
        self.assertEqual(self.terms["max_tokens"], 1000)

    def test_saved_local_payment_survives_larger_offer(self):
        self.local()
        self.fault = "lost"
        self.assertEqual(self.start(route=q.LOCAL_ROUTE, cap=512).status_code, 200)
        self.assertEqual(self.wait("pending")["available"], 0)
        self.restart()
        self.rate["output_limit"] = 2048
        self.set_v2(output=1000000)
        self.fault = None
        self.assertEqual(self.retry().status_code, 200)
        self.assertEqual(self.wait()["available"], 930)
        self.assertEqual(self.paid[0], self.paid[1])
        self.assertEqual(len(self.refresh), 1)

    def test_local_wizard_chat_and_revision(self):
        self.local()
        headers = {"X-Taskwell-Pricing": "metered-v2"}
        rate = self.client.get("/balances/local", headers=headers).json()
        self.assertEqual((rate["route"], rate["output_limit"], rate["provider"]), (q.LOCAL_ROUTE, 512, "ollama"))
        self.assertEqual(self.start(route=q.LOCAL_ROUTE, mode=q.PASS).status_code, 400)
        self.assertEqual(self.start(route=q.LOCAL_ROUTE, cap=512).status_code, 200)
        row = self.wait()
        self.assertEqual((row["spent"], row["available"]), (70, 930))
        self.assertEqual(self.terms["max_tokens"], 512)
        report = row["reports"][0]
        self.assertEqual(report["provider"], "ollama")
        self.tender = envelope(930, "safe930")
        self.assertEqual(self.start(route=q.LOCAL_ROUTE, cap=512, parent=report["id"]).status_code, 200)
        self.assertEqual(self.wait()["available"], 860)
        self.assertEqual(len(self.refresh), 2)

    def test_local_wizard_oversized_revision_keeps_credit_key(self):
        self.local()
        parent = dict(id="a"*32, title="Example", model=q.LOCAL_MODEL, provider="ollama",
                      status="complete", mode="standard", answers=[dict(step="Final", answer="界"*600)])
        state = dict(reports=[parent], tokens=[dict(amount=1000, token=self.tender)])
        with self.assertRaises(q.RevisionTooLong):
            q.reserve(state, dict(parent=parent["id"], title="Simplify", mode="standard", cap=512, output_limit=512,
                                  credit=q.CREDIT.id, route=q.LOCAL_ROUTE, rate_version=self.rate["rate_version"]))
        self.assertEqual(state["tokens"][0]["token"], self.tender)

    def test_local_wizard_wrong_backend_or_price_never_pays(self):
        self.local()
        self.rate["provider"] = "openrouter"
        self.set_v2(output=1000000)
        self.assertEqual(self.start(route=q.LOCAL_ROUTE).status_code, 503)
        self.rate["provider"] = "ollama"
        self.set_v2(output=2000000)
        self.assertEqual(self.start(route=q.LOCAL_ROUTE).status_code, 503)
        self.assertFalse(self.paid)

    def test_local_wizard_utf8_context_reduces_quote(self):
        self.local()
        self.assertEqual(self.start(route=q.LOCAL_ROUTE, cap=512, title="😀"*310).status_code, 200)
        self.assertEqual(self.wait()["available"], 930)
        self.assertLess(self.terms["max_tokens"], 512)
        self.assertEqual(self.terms["max_tokens"] + self.terms["input_bound"], 2048)

    def test_recipe_quote_and_output_only_settlement(self):
        self.recipe()
        headers = {"X-Taskwell-Pricing":"metered-v2"}
        self.assertEqual(self.client.get("/balances/mistral").status_code, 409)
        rate = self.client.get("/balances/mistral", headers=headers).json()
        self.assertEqual(rate["route"], q.MISTRAL_ROUTE)
        self.assertEqual(rate["output_per_million"], 1000000)
        self.assertEqual(self.start(route=q.MISTRAL_ROUTE, mode=q.PASS).status_code, 400)
        self.assertEqual(self.start(route=q.MISTRAL_ROUTE, rate_version="f"*64).status_code, 409)
        self.assertFalse(self.paid)
        self.assertEqual(self.start(route=q.MISTRAL_ROUTE, title="Soupe à la tomate").status_code, 200)
        row = self.wait()
        self.assertEqual((row["spent"], row["available"]), (70, 930))
        self.assertEqual(row["reports"][0]["model"], q.MISTRAL_MODEL)
        self.assertEqual(self.terms["max_tokens"], 800)
        self.assertEqual(len(self.paid), 1)
        self.assertEqual(len(self.refresh), 1)

    def test_recipe_wrong_price_or_quote_never_pays(self):
        self.recipe()
        self.set_v2(output=2000000)
        self.assertEqual(self.start(route=q.MISTRAL_ROUTE).status_code, 503)
        self.set_v2(output=1000000)
        self.fault = "quote"
        self.assertEqual(self.start(route=q.MISTRAL_ROUTE).status_code, 200)
        self.assertEqual(self.wait()["available"], 1000)
        self.assertFalse(self.paid)

    def test_recipe_retry_then_refresh_after_restart(self):
        self.recipe()
        self.fault = "lost"
        self.assertEqual(self.start(route=q.MISTRAL_ROUTE).status_code, 200)
        self.assertEqual(self.wait("pending")["available"], 0)
        self.restart()
        self.fault = "refresh"
        self.assertEqual(self.retry().status_code, 200)
        pending = self.wait("pending")
        self.assertEqual(pending["spent"], 70)
        self.assertEqual([c["amount"] for c in pending["charges"]], [70])
        self.assertEqual(self.paid[0], self.paid[1])
        self.fault = None
        self.assertEqual(self.retry().status_code, 200)
        final = self.wait()
        self.assertEqual(final["available"], 930)
        self.assertEqual(final["charges"], pending["charges"])
        self.assertEqual(sum(final["monthly"].values()), 70)
        self.assertEqual(final["charges"][0]["task"], final["reports"][0]["id"])
        self.assertGreaterEqual(final["reports"][0]["finished_at"], final["charges"][0]["at"])
        self.assertEqual(len(self.paid), 2)
        self.assertEqual(self.refresh[0], self.refresh[1])

    def test_recipe_unconfirmed_payment_requires_verified_cancellation(self):
        self.recipe()
        self.fault = "charge"
        self.assertEqual(self.start(route=q.MISTRAL_ROUTE).status_code, 200)
        self.assertEqual(self.wait("pending")["available"], 0)
        self.fault = "binding"
        self.assertEqual(self.retry("cancel").status_code, 409)
        self.fault = None
        self.assertEqual(self.retry("cancel").status_code, 200)
        self.assertEqual(self.row()["available"], 1000)
        self.assertEqual(self.row()["charges"], [])

    def test_metered_workspace_rejects_fixed_price_tabs(self):
        self.recipe()
        result = self.f.post("assign", self.row()["version"], title="Plan", cap=1,
                             price=1, route="inference-mistral")
        self.assertEqual(result.status_code, 400)
        self.assertEqual(self.row()["available"], 1000)
        self.assertFalse(self.paid)
