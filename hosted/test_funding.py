"""Cross the real Nostr message boundary with synthetic credits and no network."""

import asyncio
import base64
import json
import os
import unittest
from contextlib import closing
from unittest.mock import AsyncMock, patch

import cbor2
import funding
import server
import test_balances as fixture
from identity import Identity
from stroma import BasicKeySigner, Entities, Event, GiftWrap, Keys
from vault import Conflict, Vault

A = fixture.A


class QR(unittest.TestCase):
    setUp = fixture.Balances.setUp
    post = fixture.Balances.post
    login = fixture.Balances.login

    def enable(self):
        self.identity = Identity(self.vault, initialize=True)
        # Registration captures check_mint in the endpoint closure.
        self.enterContext(patch.object(funding, "check_mint", AsyncMock()))
        with patch.dict(os.environ, TASKWELL_FUNDING_RELAY=funding.RELAY):
            self.app = server.create_app(self.cache, "test")
        self.client = self.login()
        self.worker = self.app.state.funding
        self.worker.relay.query = AsyncMock(return_value=[])

    def create(self):
        response = self.post("qr-create", amount=2)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def row(self):
        with closing(self.worker.connect()) as db:
            return db.execute("SELECT * FROM qr_funding").fetchone()

    def test_opt_in_and_identity(self):
        self.assertEqual(self.post("qr-create", amount=2).status_code, 400)
        self.assertEqual(self.client.get("/funding.js").status_code, 404)
        self.enable()
        info = self.client.get("/info").json()["service_identity"]
        self.assertEqual(info["npub"], Identity(Vault()).npub)
        self.assertNotIn("nsec", str(info))
        self.assertIn("Show payment QR", self.client.get("/balances").text)
        self.assertEqual(self.post("qr-create", amount=True).status_code, 400)
        self.assertEqual(
            self.post("qr-create", amount=2, client=self.login(None)).status_code, 401
        )
        self.assertEqual(
            self.create()["reference"], self.post("qr-status").json()["reference"]
        )
        self.assertEqual(
            self.post("qr-status", client=self.login("other")).json(), {"state": "idle"}
        )
        path = self.vault.path.with_name("service.nsec")
        path.write_text(Keys().private_key_bech32())
        with self.assertRaises(RuntimeError):
            Identity(Vault())

    def test_qr(self):
        self.enable()
        result = self.create()
        self.assertEqual(self.create()["reference"], result["reference"])
        self.assertEqual(self.post("qr-create", amount=3).status_code, 409)
        code = funding.request_code(self.identity, A, 2, result["reference"])
        body = cbor2.loads(base64.urlsafe_b64decode(code[5:]))
        self.assertEqual(
            (body["m"], body["a"], body["u"], body["s"]), ([A.mint], 2, A.unit, True)
        )
        profile = Entities.decode(body["t"][0]["a"])
        self.assertEqual(profile["pubkey"], self.identity.pubkey)
        self.assertIn(funding.RELAY, profile["relay"])
        self.assertEqual(result["qr"], funding.matrix(code))
        with closing(self.worker.connect()) as db, db:
            db.execute("UPDATE qr_funding SET created=0")
        asyncio.run(self.worker.collect())
        self.assertEqual(self.post("qr-status").json()["state"], "expired")

    async def message(self, ref, **overrides):
        payment = dict(
            id=ref,
            mint=A.mint,
            unit=A.unit,
            proofs=[
                dict(amount=2, secret="incoming", C=fixture.SIG.hex(), id=A.keyset)
            ],
        )
        payment.update(overrides)
        signer = BasicKeySigner(Keys())
        message = Event(
            kind=14, content=json.dumps(payment), tags=[["p", self.identity.pubkey]]
        )
        event, _ = await GiftWrap(signer).wrap(message, self.identity.pubkey)
        return event

    def stage(self):
        ref = self.create()["reference"]
        query = self.worker.relay.query
        for changes in (
            dict(mint="https://other.example"),
            dict(id="different"),
            dict(unit="sat"),
            dict(proofs=[]),
        ):
            query.return_value = [asyncio.run(self.message(ref, **changes))]
            asyncio.run(self.worker.collect())
            self.assertEqual(self.row()["state"], "waiting")
        event = asyncio.run(self.message(ref))
        query.return_value = [event, event]
        asyncio.run(self.worker.collect())
        row = self.row()
        self.assertEqual(row["state"], "refreshing")
        self.assertNotIn(b"incoming", row["sealed"])
        return row

    def test_recover_same_mint_request_and_deposit_once(self):
        self.enable()
        row = self.stage()
        result = dict(
            token=fixture.token("new"),
            amount=2,
            keyset_id=A.keyset,
            unit=A.unit,
            mint=A.mint,
        )
        with patch.object(
            funding, "refresh", AsyncMock(side_effect=[TimeoutError, result])
        ) as refresh:
            with self.assertRaises(TimeoutError):
                asyncio.run(self.worker.settle(row))
            self.worker = funding.Funding(Vault(), Identity(Vault()))
            with patch.object(self.worker.vault, "deposit", side_effect=Conflict):
                with self.assertRaises(Conflict):
                    asyncio.run(self.worker.settle(self.row()))
            self.assertEqual(refresh.await_args_list[0], refresh.await_args_list[1])
            ready = self.row()
            self.assertEqual(ready["state"], "ready")
            asyncio.run(self.worker.settle(ready))
            asyncio.run(self.worker.settle(ready))
            self.assertEqual(refresh.await_count, 2)
        self.assertEqual(self.row()["state"], "complete")
        self.assertNotIn("token", self.worker.read(self.row()))
        self.assertEqual(self.post("fund", 1, token=result["token"]).status_code, 409)
        state = self.client.get("/balances/data").json()[0]
        self.assertEqual(
            (state["available"], state["count"], state["version"]), (2, 1, 1)
        )
        self.assertNotIn("cashuB", str(self.post("qr-status").json()))

    def test_pending_withdrawal_does_not_lose_refreshed_funds(self):
        self.enable()
        self.assertEqual(
            self.post("fund", token=fixture.token("original")).status_code, 200
        )
        self.assertEqual(self.post("qr-create", version=1, amount=2).status_code, 200)
        ref = self.row()["ref"]
        self.worker.relay.query.return_value = [asyncio.run(self.message(ref))]
        asyncio.run(self.worker.collect())
        self.assertEqual(self.post("withdraw", 1).status_code, 200)
        result = dict(
            token=fixture.token("fresh"),
            amount=2,
            keyset_id=A.keyset,
            unit=A.unit,
            mint=A.mint,
        )
        with patch.object(
            funding, "refresh", AsyncMock(return_value=result)
        ) as refresh:
            asyncio.run(self.worker.settle(self.row()))
            self.assertEqual(self.row()["state"], "ready")
            self.assertEqual(self.post("ack", 2).status_code, 200)
            asyncio.run(self.worker.settle(self.row()))
            self.assertEqual(refresh.await_count, 1)
            self.assertEqual(self.row()["state"], "complete")

    def test_no_credit_on_wrong_refresh_or_expired_recovery(self):
        self.enable()
        row = self.stage()
        result = dict(
            token=fixture.token("incoming"),
            amount=2,
            keyset_id=A.keyset,
            unit=A.unit,
            mint=A.mint,
        )
        with patch.object(
            funding, "refresh", AsyncMock(return_value=result)
        ) as refresh:
            with self.assertRaises(ValueError):
                asyncio.run(self.worker.settle(row))
            with patch.object(funding.time, "time", return_value=2**35):
                asyncio.run(self.worker.settle(row))
            self.assertEqual(refresh.await_count, 1)
        self.assertEqual(self.row()["state"], "review")
        self.assertEqual(self.client.get("/balances/data").json()[0]["available"], 0)
