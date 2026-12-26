"""Exercise the hosted QR path with a disposable vault and a simulated Clear402."""

import asyncio
import base64
import hashlib
import json
import os
import unittest
from contextlib import closing
from unittest.mock import patch

import assignments
import cbor2
import funding
import gateway
import httpx
import server
import test_balances as fixture
from credits import inspect_token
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
        self.offer = dict(
            gateway.TERMS,
            fee=0,
            max_amount=1000,
            quote=gateway.QUOTE,
            status=gateway.QUOTE + "/{quote}",
            claim=gateway.CLAIM,
        )
        self.result = fixture.token("replacement", amount=2)
        self.fail = None
        self.qr = (
            "creqA"
            + base64.urlsafe_b64encode(
                cbor2.dumps(
                    {"i": self.ref, "a": 2, "u": A.unit, "m": [A.mint], "s": True}
                )
            ).decode()
        )
        original = httpx.AsyncClient

        def client(**kwargs):
            self.assertFalse(kwargs["trust_env"])
            self.assertFalse(kwargs["follow_redirects"])
            return original(transport=httpx.MockTransport(self.respond), **kwargs)

        mock = patch.object(httpx, "AsyncClient", client)
        mock.start()
        self.addCleanup(mock.stop)

    def reload(self):
        with patch.dict(
            os.environ, TASKWELL_FUNDING_GATEWAY="true", TASKWELL_FUNDING_RELAY=""
        ):
            self.app = server.create_app(self.cache, "test")
        self.client = self.login()
        self.worker = self.app.state.funding

    def respond(self, request):
        self.assertTrue(str(request.url).startswith(gateway.ORIGIN + "/"))
        path = request.url.path
        if path == "/info":
            return httpx.Response(200, json={"funding": self.offer})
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
                    gateway.TERMS,
                    quote=self.ref,
                    status="CLAIMED",
                    amount=inspect_token(self.result, A)[0],
                    funded_amount=2,
                    token=self.result,
                ),
            )
        data = dict(
            gateway.TERMS,
            amount=2,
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
        self.assertEqual(self.post("qr-status", credit=B).json()["state"], "disabled")
        self.assertEqual(self.post("qr-create", credit=B, amount=2).status_code, 409)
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

    def test_existing_direct_request_keeps_its_receiver(self):
        from identity import Identity

        identity = Identity(self.vault, initialize=True)
        old = funding.Funding(self.vault, identity)
        original = old.status(OWNER, A, 0, 2)
        both = funding.Funding(Vault(), identity, enabled=True)
        self.assertEqual(both.status(OWNER, A)["qr"], original["qr"])
        self.assertIn("qr", both.status(OWNER, B, 0, 2))
        self.assertFalse(both.via_gateway(B))
        self.assertTrue(both.via_gateway(A))
