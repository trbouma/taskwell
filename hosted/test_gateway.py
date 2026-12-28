"""Exercise the hosted QR path with a disposable vault and a simulated Clear402."""

import asyncio
import hashlib
import json
import os
import unittest
from contextlib import closing
from unittest.mock import patch
import base64
import cbor2

import assignments
import funding
import gateway
import httpx
import server
import test_balances as fixture
from test_assignments import envelope
from credits import CREDITS, inspect_token
from vault import Conflict, Vault

A, B = fixture.A, fixture.B
OWNER = (server.ISSUER, "private-test-user")


class Gateway(unittest.TestCase):
    login = fixture.Balances.login
    post = fixture.Balances.post

    def setUp(self):
        fixture.Balances.setUp(self)
        self.reload()
        self.calls = []
        self.ref = "b" * 32
        self.status = "UNPAID"
        self.amount = 2
        self.credit = A
        self.offers = [dict(gateway.terms(c), receiver=gateway.RECEIVERS[c.mint],
                            relay=gateway.RELAY, fee=0, max_amount=1000,
                            quote=gateway.QUOTE, status=gateway.QUOTE + "/{quote}",
                            claim=gateway.CLAIM) for c in reversed(list(CREDITS.values()))]
        self.offer = self.offers[-1]
        self.info = {"funding":self.offer, "funding_credits":self.offers}
        self.result = fixture.token("replacement", amount=2)
        self.fail = None
        self.qr = self.code(A)
        original = httpx.AsyncClient

        def client(**kwargs):
            self.assertFalse(kwargs["trust_env"])
            self.assertFalse(kwargs["follow_redirects"])
            return original(transport=httpx.MockTransport(self.respond), **kwargs)

        mock = patch.object(httpx, "AsyncClient", client)
        mock.start()
        self.addCleanup(mock.stop)

    def code(self, credit, receiver=None):
        # Fixed NIP-19 fixtures from the former receiver implementation.
        profiles = {
            gateway.BRAZIL: "nprofile1qqs2afryyvqrlhc6jfxczx3w8v6uge6gv0pqmddcpct63j736eh5l3gprfmhxue69uhhxur4wfkxjmn99eekzen9vfhhstnyv4mqcft54d",
            gateway.CLEAR: "nprofile1qqs0el3n65he27q7n9kuzxfztfs46cnkhch2qs49kmerpp6wea6zllcprfmhxue69uhhxur4wfkxjmn99eekzen9vfhhstnyv4mqvlettt",
        }
        profile = profiles[receiver or credit.mint]
        request = dict(i=self.ref, a=self.amount, u=credit.unit, m=[credit.mint], s=True,
                       t=[dict(t="nostr", a=profile, g=[["n", "17"]])])
        return "creqA" + base64.urlsafe_b64encode(cbor2.dumps(request)).decode()

    def reload(self):
        with patch.dict(
            os.environ, TASKWELL_FUNDING_GATEWAY="true"
        ):
            self.app = server.create_app(self.cache, "test")
        self.client = self.login()
        self.worker = self.app.state.funding

    def respond(self, request):
        self.assertTrue(str(request.url).startswith(gateway.ORIGIN + "/"))
        path = request.url.path
        if path == "/info":
            return httpx.Response(200, json=self.info)
        self.calls.append(
            (
                path,
                request.headers.get("Authorization"),
                request.headers.get("Idempotency-Key"),
                json.loads(request.content or b"{}"),
            )
        )
        if self.fail:
            return httpx.Response(self.fail, json={"error": "review_required"})
        if path == gateway.CLAIM:
            return httpx.Response(
                200,
                json=dict(
                    gateway.terms(self.credit),
                    quote=self.ref,
                    status="CLAIMED",
                    amount=inspect_token(self.result, self.credit)[0],
                    funded_amount=self.amount,
                    token=self.result,
                ),
            )
        data = dict(
            gateway.terms(self.credit),
            amount=self.amount,
            expires=2100000000,
            quote=self.ref,
            status=self.status,
        )
        if path == gateway.QUOTE:
            data["request"] = self.qr
        else:
            self.assertEqual(path, gateway.QUOTE + "/" + self.ref)
        return httpx.Response(200, json=data)

    def row(self):
        with closing(self.worker.connect()) as db:
            return db.execute("SELECT * FROM qr_funding").fetchone()

    def step(self):
        asyncio.run(gateway.advance(self.worker, self.row()))

    def balance(self):
        with closing(self.worker.connect()) as db:
            return self.worker.vault.read(db, OWNER, A)[1]

    def start(self, version=0):
        result = self.post("qr-create", version=version, amount=2)
        self.assertEqual(result.json()["state"], "preparing")
        self.assertEqual(self.calls, [])

    def test_top_up_preserves_small_token_above_combined_limit(self):
        self.offer["max_quote_amount"] = 100000
        self.assertEqual(self.post("fund", token=envelope(99998, "old")).status_code, 200)
        self.assertEqual(self.post("qr-create", version=1, amount=3).status_code, 409)
        self.start(version=1)
        self.step()
        self.status = "PAID"
        self.step()
        self.step()
        self.assertEqual(self.calls[-1][3], {"quote": self.ref})
        row = self.client.get("/balances/data").json()[0]
        self.assertEqual((row["available"], row["fixed_available"], row["count"]), (100000, 2, 2))

    def test_large_quote_and_claim(self):
        self.amount = 100000
        self.qr = self.code(A)
        self.result = envelope(self.amount, "large")
        self.assertEqual(self.post("qr-create", amount=self.amount).status_code, 503)
        self.offer["max_quote_amount"] = self.amount
        self.assertEqual(self.post("qr-create", amount=100001).status_code, 400)
        self.assertEqual(self.post("qr-create", amount=self.amount).status_code, 200)
        self.step()
        self.status = "PAID"
        self.step()
        claim = self.row()
        self.reload()
        self.step()
        asyncio.run(gateway.advance(self.worker, claim))
        self.assertEqual(self.calls[-1][3], {"quote": self.ref})
        self.assertEqual(self.balance()["tokens"], [{"amount": self.amount, "token": self.result}])
        self.assertEqual(self.post("qr-create", version=1, amount=1).status_code, 409)

    def test_restart_replay_and_single_deposit(self):
        self.start()
        self.fail = 503
        with self.assertRaises(httpx.HTTPStatusError):
            self.step()
        self.reload()
        self.fail = None
        self.step()
        self.assertEqual(self.calls[0], self.calls[1])
        self.assertEqual(self.post("qr-status").json()["qr"], funding.matrix(self.qr))
        self.assertEqual(
            self.post("qr-status", client=self.login("other")).json(), {"state": "idle"}
        )
        self.status = "DETECTED"
        self.step()
        self.assertEqual(self.post("qr-status").json()["state"], "refreshing")
        self.status = "PAID"
        self.step()
        claim = self.row()
        self.step()
        asyncio.run(gateway.advance(self.worker, claim))
        self.assertEqual(self.calls[-1], self.calls[-2])
        self.assertEqual(self.calls[-1][3], {"quote": self.ref})
        self.assertNotEqual(self.calls[-1][2], self.calls[0][2])
        secret = self.calls[-1][1].removeprefix("Bearer ")
        self.assertEqual(
            hashlib.sha256(bytes.fromhex(secret)).hexdigest(),
            self.calls[0][3]["claim_hash"],
        )
        self.assertNotIn(secret.encode(), self.vault.path.read_bytes())
        self.assertEqual(
            self.balance()["tokens"], [{"amount": 2, "token": self.result}]
        )
        self.assertEqual(self.balance()["version"], 1)
        public = self.post("qr-status").json()
        self.assertEqual(set(public), {"state", "reference", "amount"})
        self.assertEqual(public["state"], "complete")
        self.assertEqual(self.worker.read(self.row()), {"credit": A.id, "amount": 2})

    def test_multiple_tokens_and_uncertain_claim(self):
        for i in range(2):
            self.assertEqual(
                self.post(
                    "fund", version=i, token=fixture.token(str(i), amount=1)
                ).status_code,
                200,
            )
        self.start(2)
        self.step()
        self.status = "PAID"
        self.step()
        self.assertFalse(self.balance()["tokens"])
        self.assertEqual(self.post("qr-status").json()["reserved"], 2)
        self.assertEqual(
            self.post("fund", version=3, token=fixture.token("busy")).status_code, 409
        )
        self.assertEqual(self.post("withdraw", version=3).status_code, 409)
        with self.assertRaises(Conflict):
            assignments.Journal(self.vault, OWNER, A).start(
                {"version": 3, "op": "assign"}
            )
        self.fail = 502
        with self.assertRaises(httpx.HTTPStatusError):
            self.step()
        self.reload()
        self.fail = None
        self.result = fixture.token("new", amount=4)
        self.step()
        self.assertEqual(self.calls[-1], self.calls[-2])
        old = self.calls[-1][3]["token"]
        self.assertEqual(inspect_token(old, A), (2, {"0", "1"}))
        self.assertNotIn(old.encode(), self.vault.path.read_bytes())
        self.assertEqual(
            self.balance()["tokens"], [{"amount": 4, "token": self.result}]
        )
        self.assertEqual(self.post("qr-status").json()["amount"], 2)
        self.assertEqual(self.post("withdraw", version=4).json()["token"], self.result)

    def test_invalid_result_keeps_reservation(self):
        self.post("fund", token=fixture.token("previous"))
        self.start(1)
        self.status = "PAID"
        self.step()
        self.step()  # Only 2 returned instead of 4.
        self.assertEqual(self.row()["state"], "review")
        self.assertEqual(
            self.worker.read(self.row())["claim"]["token"], fixture.token("previous")
        )
        self.assertFalse(self.balance()["tokens"])

    def test_withdrawal_wins_before_claim(self):
        self.post("fund", token=fixture.token("previous"))
        self.start(1)
        self.post("withdraw", version=1)
        self.status = "PAID"
        self.step()
        self.assertEqual(self.row()["state"], "gw_paid")
        self.post("ack", version=2)
        self.step()
        self.step()
        self.assertNotIn("token", self.calls[-1][3])
        self.assertEqual(self.balance()["tokens"][0]["amount"], 2)

    def test_credit_isolation_and_expiry(self):
        self.assertEqual(self.post("qr-status", credit=B).json()["state"], "idle")
        self.info = {"funding": self.offer}
        self.assertEqual(self.post("qr-create", credit=B, amount=2).status_code, 503)
        self.offer["unit"] = B.unit
        self.assertEqual(self.post("qr-create", amount=2).status_code, 503)
        self.assertIsNone(self.row())
        self.offer["unit"] = A.unit
        self.start()
        self.step()
        self.status = "EXPIRED"
        self.step()
        self.assertEqual(self.post("qr-status").json()["state"], "expired")
        self.assertEqual(self.balance()["version"], 0)

    def test_large_legacy_balance_stays_separate(self):
        for i in range(16):
            token = fixture.token(str(i).zfill(2) * 250, amount=1)
            self.assertEqual(self.post("fund", version=i, token=token).status_code, 200)
        self.start(16)
        self.status = "PAID"
        self.step()
        self.step()
        self.assertNotIn("token", self.calls[-1][3])
        self.assertEqual(len(self.balance()["tokens"]), 17)

    def test_uncollected_relay_request_requires_drain_without_replacement(self):
        self.start()
        with closing(self.worker.connect()) as db, db:
            db.execute("UPDATE qr_funding SET state='waiting'")
        before = self.row()
        with self.assertRaisesRegex(RuntimeError, "Drain"):
            funding.Funding(Vault())
        self.assertEqual(dict(before), dict(self.row()))
        self.assertFalse(self.calls)

    def test_all_credits_claim_consolidate_and_recover(self):
        for c in CREDITS.values():
            with self.subTest(credit=c.name):
                self.credit = c
                self.status = "UNPAID"
                self.ref = c.id[:32]
                self.qr = self.code(c)
                self.result = fixture.token("new"+c.id, credit=c, amount=4)
                old = fixture.token("old"+c.id, credit=c, amount=2)
                self.assertEqual(self.post("fund", credit=c, token=old).status_code, 200)
                self.assertEqual(self.post("qr-create", credit=c, version=1, amount=2).json()["state"], "preparing")

                def step():
                    with closing(self.worker.connect()) as db:
                        row = db.execute("SELECT * FROM qr_funding WHERE state GLOB 'gw_*'").fetchone()
                    asyncio.run(gateway.advance(self.worker, row))

                step()
                self.assertEqual(self.calls[-1][3]["unit"], c.unit)
                self.assertEqual(self.calls[-1][3]["keyset_id"], c.keyset)
                self.assertEqual(self.post("qr-status", credit=c).json()["qr"], funding.matrix(self.qr))
                self.status = "PAID"
                step()
                self.fail = 503
                with self.assertRaises(httpx.HTTPStatusError):
                    step()
                self.reload()
                self.fail = None
                step()
                self.assertEqual(self.calls[-1], self.calls[-2])
                self.assertEqual(self.calls[-1][3], {"quote":self.ref, "token":old})
                self.assertEqual(self.post("qr-status", credit=c).json()["state"], "complete")
                with closing(self.worker.connect()) as db:
                    state = self.worker.vault.read(db, OWNER, c)[1]
                self.assertEqual(state["tokens"], [{"amount":4, "token":self.result}])

    def test_duplicate_or_untrusted_discovery_stops_before_quote(self):
        for offers in ([], [self.offer]*2, [dict(self.offer,receiver="wrong")],
                       [dict(self.offer, relay="wss://wrong.invalid")],
                       [dict(self.offer, keyset_id=B.keyset)], [dict(self.offer,fee=False)]):
            self.info["funding_credits"] = offers
            self.assertEqual(self.post("qr-create", amount=2).status_code,503)
        self.assertIsNone(self.row())
        self.assertFalse(self.calls)

    def test_wrong_qr_recipient_hidden(self):
        self.qr = self.code(A, gateway.CLEAR)
        self.start()
        self.step()
        self.assertEqual(self.row()["state"], "review")
        self.assertNotIn("qr",self.post("qr-status").json())

    def test_wrong_credit_claim_locks_reservation(self):
        self.post("fund", token=fixture.token("reserved"))
        self.start(1)
        self.status = "PAID"
        self.step()
        self.credit = B
        self.result = fixture.token("wrong",credit=B,amount=4)
        self.step()
        self.assertEqual(self.row()["state"], "review")
        self.assertEqual(self.balance()["funding"]["amount"],2)
        self.assertFalse(self.balance()["tokens"])
