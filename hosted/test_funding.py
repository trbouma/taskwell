"""Identity compatibility and recovery of deposits recorded before the gateway."""

import asyncio
import json
import os
import time
import unittest
from contextlib import closing
from unittest.mock import AsyncMock, patch

import httpx
import funding
import server
import test_balances as fixture
from identity import Identity, encode_key
from vault import Conflict, Vault

A = fixture.A


REAL_REFRESH = funding.refresh


@fixture.before_retirement()
class QR(unittest.TestCase):
    setUp = fixture.Balances.setUp
    post = fixture.Balances.post
    login = fixture.Balances.login

    def enable(self):
        self.identity = Identity(self.vault, initialize=True)
        self.enterContext(patch.object(funding.gateway, "preflight", AsyncMock()))
        with patch.dict(os.environ, TASKWELL_FUNDING_GATEWAY="true"):
            self.app = server.create_app(self.cache, "test")
        self.client = self.login()
        self.worker = self.app.state.funding

    def create(self):
        response = self.post("qr-create", amount=2)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def row(self):
        with closing(self.worker.connect()) as db:
            return db.execute("SELECT * FROM qr_funding").fetchone()

    def test_existing_service_identity_is_unchanged(self):
        # Synthetic key with known pre-upgrade public identity.
        path = self.vault.path.with_name("service.nsec")
        path.touch(mode=0o600)
        path.write_text(encode_key("nsec", bytes([1]) * 32) + "\n")
        original = path.read_bytes()
        for _ in range(2):
            info = Identity(Vault()).public()
            self.assertEqual(info["npub"], "npub1rwzv24nmzfjypx2a8m264ws9vht3uxp5vpypnluuzl67n4waq78suk0wul")
            self.assertEqual(info["fips_ipv6_address"], "fdec:3925:bdbd:24aa:1cfd:2f:9ccf:52f2")
            self.assertEqual(path.read_bytes(), original)

    def test_opt_in_and_identity(self):
        self.assertEqual(self.post("qr-create", amount=2).status_code, 400)
        self.assertEqual(self.client.get("/funding.js").status_code, 404)
        self.enable()
        info = self.client.get("/info").json()["service_identity"]
        self.assertEqual(info["npub"], Identity(Vault()).npub)
        self.assertNotIn("nsec", str(info))
        self.assertNotIn("Show payment QR", self.client.get("/balances").text)
        self.assertIn("Check payment", self.client.get("/balances").text)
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
        path.write_text(encode_key("nsec", bytes([1])*32))
        with self.assertRaises(RuntimeError):
            Identity(Vault())

    def stage(self):
        if self.row() is None:
            self.create()
        row = self.row()
        data = dict(credit=A.id, amount=2, token=fixture.token("incoming"),
                    retry="a"*64, deadline=int(time.time())+600)
        sealed = self.worker.seal(row["ref"], row["balance"], data)
        with closing(self.worker.connect()) as db, db:
            db.execute("UPDATE qr_funding SET state='refreshing',sealed=?", (sealed,))
        return self.row()

    def test_old_deposit_uses_gateway_with_saved_key(self):
        self.enable()
        row = self.stage()
        def respond(request):
            self.assertEqual(str(request.url), "https://compute.safebox.dev/v1/funding/refresh")
            self.assertEqual(request.headers["Idempotency-Key"], "a"*64)
            self.assertEqual(json.loads(request.content), {"token": fixture.token("incoming")})
            return httpx.Response(200, json=dict(funding.gateway.terms(A),
                                  token=fixture.token("fresh"), amount=2))
        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch.object(httpx, "AsyncClient", return_value=client), patch.object(funding, "refresh", REAL_REFRESH):
            asyncio.run(self.worker.settle(row))
        self.assertEqual(self.row()["state"], "complete")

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
            self.worker = funding.Funding(Vault())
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
        self.assertEqual(self.post("qr-create", version=2, amount=2).status_code, 200)
        self.stage()
        self.assertEqual(self.post("withdraw", 2).status_code, 200)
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
            self.assertEqual(self.post("ack", 3).status_code, 200)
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
