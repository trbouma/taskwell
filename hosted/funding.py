"""Receive one Clear NUT-18 payment per request. No wallet, clipboard or camera."""

import asyncio
import base64
import json
import logging
import secrets
import sqlite3
import time
from contextlib import closing

import cbor2
import gateway
import httpx
import qrcode
from credits import CREDITS, inspect_token
from stroma import BasicKeySigner, Entities, GiftWrap, RelayClient
from vault import Conflict

RELAY = "wss://spurline.safebox.dev"
WINDOW = 300
GRACE = 120
LOG = logging.getLogger(__name__)


def request_code(identity, credit, amount, reference):
    profile = Entities.encode("nprofile", {"pubkey": identity.pubkey, "relay": [RELAY]})
    payload = {
        "i": reference,
        "a": amount,
        "u": credit.unit,
        "m": [credit.mint],
        "mp": False,
        "s": True,
        "d": "Taskwell top-up",
        "t": [{"t": "nostr", "a": profile, "g": [["n", "17"]]}],
    }
    return (
        "creqA"
        + base64.urlsafe_b64encode(cbor2.dumps(payload, canonical=True)).decode()
    )


def matrix(code):
    qr = qrcode.QRCode(border=4)
    qr.add_data(code)
    return ["".join("1" if bit else "0" for bit in row) for row in qr.get_matrix()]


def received_token(payment, credit, amount):
    # The message is untrusted. Never make network calls to a supplied mint.
    if payment["mint"] != credit.mint or payment["unit"] != credit.unit:
        raise ValueError
    proofs = payment["proofs"]
    if not isinstance(proofs, list) or not 1 <= len(proofs) <= 128:
        raise ValueError
    notes = []
    for p in proofs:
        if p["id"] != credit.keyset or p.get("witness"):
            raise ValueError
        notes.append({"a": p["amount"], "c": bytes.fromhex(p["C"]), "s": p["secret"]})
    obj = {
        "m": credit.mint,
        "u": credit.unit,
        "t": [{"i": bytes.fromhex(credit.keyset), "p": notes}],
    }
    token = "cashuB" + base64.urlsafe_b64encode(cbor2.dumps(obj)).decode().rstrip("=")
    if inspect_token(token, credit)[0] != amount:
        raise ValueError
    return token


async def check_mint(credit):
    async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
        info = (await client.get(credit.mint + "/v1/info")).raise_for_status().json()
        keys = (await client.get(credit.mint + "/v1/keysets")).raise_for_status().json()
    cap = info["clear_token_refresh"]
    active = [
        k for k in keys["keysets"] if k["active"] is True and k["unit"] == credit.unit
    ]
    if not (
        info["mint_url"] == credit.mint
        and cap["path"] == "/v1/token/refresh"
        and cap["mode"] == "on"
        and cap["fee"] == 0
        and cap["recovery_seconds"] >= 86400
        and len(active) == 1
        and active[0]["id"] == credit.keyset
        and active[0]["input_fee_ppk"] == 0
    ):
        raise ValueError("Unsupported refresh")


async def refresh(credit, token, retry):
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        response = await client.post(
            credit.mint + "/v1/token/refresh",
            headers={"Idempotency-Key": retry},
            json={"token": token},
        )
        return response.raise_for_status().json()


class Funding:
    def via_gateway(self, credit):
        return self.enabled and CREDITS.get(credit.id) == credit

    def __init__(self, vault, identity, *, direct=True, enabled=False):
        self.direct = direct
        self.enabled = enabled
        if direct and not identity.npub:
            raise RuntimeError("Initialize the Taskwell service identity first")
        self.vault = vault
        self.identity = identity
        if direct:
            signer = BasicKeySigner(identity.key)
            self.wrapper = GiftWrap(signer)
            self.relay = RelayClient(RELAY, signer=signer, timeout=8)
        with closing(vault.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS qr_funding (
                    ref TEXT PRIMARY KEY, balance BLOB NOT NULL, created INTEGER NOT NULL,
                    state TEXT NOT NULL, event TEXT UNIQUE, sealed BLOB NOT NULL,
                    due INTEGER DEFAULT 0);
                CREATE UNIQUE INDEX IF NOT EXISTS qr_active ON qr_funding(balance)
                    WHERE state NOT IN ('complete','expired');
            """)

    def seal(self, ref, key, data):
        nonce = secrets.token_bytes(12)
        return nonce + self.vault.cipher.encrypt(
            nonce, json.dumps(data).encode(), b"qr:" + ref.encode() + key
        )

    def read(self, row):
        raw = row["sealed"]
        return json.loads(
            self.vault.cipher.decrypt(
                raw[:12], raw[12:], b"qr:" + row["ref"].encode() + row["balance"]
            )
        )

    def connect(self):
        db = self.vault.connect()
        db.row_factory = sqlite3.Row
        return db

    def status(self, owner, credit, version=None, amount=None):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE" if amount is not None else "BEGIN")
            key, state = self.vault.read(db, owner, credit)
            row = db.execute(
                "SELECT * FROM qr_funding WHERE balance=? ORDER BY rowid DESC LIMIT 1",
                (key,),
            ).fetchone()
            if not self.direct and not self.via_gateway(credit):
                if amount is not None:
                    raise Conflict
                return {"state": "disabled"}
            if amount is not None and (
                not row or row["state"] in ("complete", "expired")
            ):
                if (
                    type(amount) is not int
                    or not 1 <= amount <= 1000
                    or version != state["version"]
                    or state["pending"]
                    or state.get("funding")
                    or state.get("assignment")
                    or len(state["tokens"]) >= 100
                    or sum(t["amount"] for t in state["tokens"]) + amount > 1000
                ):
                    raise Conflict
                ref = secrets.token_hex(16)
                data = dict(credit=credit.id, amount=amount)
                phase = "waiting"
                if self.via_gateway(credit):
                    phase = "gw_create"
                    data.update(gateway.new_request())
                db.execute(
                    "INSERT INTO qr_funding(ref,balance,created,state,sealed) VALUES(?,?,?,?,?)",
                    (ref, key, int(time.time()), phase, self.seal(ref, key, data)),
                )
                row = db.execute(
                    "SELECT * FROM qr_funding WHERE ref=?", (ref,)
                ).fetchone()
            if not row:
                return {"state": "idle"}
            data = self.read(row)
            if data["credit"] != credit.id or (
                amount is not None and data["amount"] != amount
            ):
                raise Conflict
            result = dict(
                state=row["state"], amount=data["amount"], reference=row["ref"]
            )
            if state.get("funding"):
                result["reserved"] = state["funding"]["amount"]
            if row["state"].startswith("gw_"):
                phase = row["state"]
                if phase == "gw_wait":
                    left = data["expires"] - int(time.time())
                    result["state"] = "checking"
                    if left > 0:
                        result.update(state="waiting", qr=matrix(data["request"]), remaining=left)
                else:
                    result["state"] = {"gw_create": "preparing", "gw_paid": "ready"}.get(
                        phase, "refreshing")
            elif row["state"] == "waiting" and self.direct:
                left = row["created"] + WINDOW - int(time.time())
                if left > 0:
                    code = request_code(
                        self.identity, credit, data["amount"], row["ref"]
                    )
                    result.update(qr=matrix(code), remaining=left)
                else:
                    result["state"] = "checking"
            return result

    async def collect(self):
        with closing(self.connect()) as db:
            waiting = {
                r["ref"]: r
                for r in db.execute("SELECT * FROM qr_funding WHERE state='waiting'")
            }
        if not waiting:
            return
        now = int(time.time())
        since = min(row["created"] for row in waiting.values()) - 60
        events = await self.relay.query(
            {
                "kinds": [1059],
                "#p": [self.identity.pubkey],
                "since": since,
                "until": now,
                "limit": 256,
            }
        )
        for event in events:
            try:
                if event.kind != 1059:
                    continue
                message = await self.wrapper.unwrap(event)
                if (
                    message.kind != 14
                    or message.tags.get_tag_value_pos("p") != self.identity.pubkey
                ):
                    continue
                payment = json.loads(message.content)
                ref = payment["id"]
                row = waiting.get(ref)
                if (
                    not row
                    or not row["created"] - 60
                    <= int(event.created_at)
                    <= row["created"] + WINDOW + GRACE
                ):
                    continue
                data = self.read(row)
                token = received_token(payment, CREDITS[data["credit"]], data["amount"])
            except Exception:
                # Unrelated, malformed and incorrectly addressed messages are never credited.
                continue
            data.update(token=token, retry=secrets.token_hex(32), deadline=now + 86300)
            with closing(self.connect()) as db, db:
                db.execute(
                    """UPDATE OR IGNORE qr_funding SET state='refreshing',event=?,sealed=?
                              WHERE ref=? AND state='waiting'""",
                    (event.id, self.seal(ref, row["balance"], data), ref),
                )
        # Do not expire an order after a partial relay read. Avoid touching any
        # request created while the query was in flight.
        if len(events) < 256:
            with closing(self.connect()) as db, db:
                db.executemany(
                    "UPDATE qr_funding SET state='expired' WHERE ref=? AND state='waiting'",
                    [
                        (r["ref"],)
                        for r in waiting.values()
                        if r["created"] <= now - WINDOW - GRACE
                    ],
                )

    async def settle(self, row):
        ref, key = row["ref"], row["balance"]
        data = self.read(row)
        credit = CREDITS[data["credit"]]
        if row["state"] == "refreshing":
            if time.time() >= data["deadline"]:
                with closing(self.connect()) as db, db:
                    db.execute(
                        "UPDATE qr_funding SET state='review' WHERE ref=? AND state='refreshing'",
                        (ref,),
                    )
                return
            try:
                result = await refresh(credit, data["token"], data["retry"])
            except httpx.HTTPStatusError as error:
                if error.response.status_code not in (400, 409):
                    raise
                with closing(self.connect()) as db, db:
                    db.execute(
                        "UPDATE qr_funding SET state='review' WHERE ref=? AND state='refreshing'",
                        (ref,),
                    )
                return
            if (
                result["mint"],
                result["unit"],
                result["keyset_id"],
                result["amount"],
            ) != (credit.mint, credit.unit, credit.keyset, data["amount"]):
                raise ValueError
            amount, proofs = inspect_token(result["token"], credit)
            if (
                amount != data["amount"]
                or proofs & inspect_token(data["token"], credit)[1]
            ):
                raise ValueError
            data = dict(credit=credit.id, amount=amount, token=result["token"])
            with closing(self.connect()) as db, db:
                if not db.execute(
                    """UPDATE qr_funding SET state='ready',sealed=?
                                     WHERE ref=? AND state='refreshing'""",
                    (self.seal(ref, key, data), ref),
                ).rowcount:
                    return
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "SELECT 1 FROM qr_funding WHERE ref=? AND state='ready'", (ref,)
            ).fetchone():
                return
            state = self.vault.read_key(db, key)
            if state.get("assignment") or state["pending"]:
                return
            amount, proofs = inspect_token(data["token"], credit)
            self.vault.deposit(
                db, credit, state["tokens"], data["token"], amount, proofs
            )
            self.vault.write(db, key, state)
            del data["token"]
            db.execute(
                "UPDATE qr_funding SET state='complete',sealed=? WHERE ref=?",
                (self.seal(ref, key, data), ref),
            )

    async def run(self):
        # Keep replaying saved gateway jobs even when new requests switch back to direct.
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(gateway.run(self))
            tasks.create_task(self.run_direct())

    async def run_direct(self):
        while True:
            try:
                with closing(self.connect()) as db, db:
                    row = db.execute(
                        """SELECT * FROM qr_funding WHERE state IN ('refreshing','ready')
                                        AND due<=? ORDER BY due,created LIMIT 1""",
                        (int(time.time()),),
                    ).fetchone()
                    if row:
                        db.execute(
                            "UPDATE qr_funding SET due=? WHERE ref=?",
                            (int(time.time()) + 20, row["ref"]),
                        )
                if row:
                    await self.settle(row)
                    continue
                if self.direct:
                    await self.collect()
            except Exception:
                LOG.warning(
                    "QR funding pending. Retrying without logging payment data."
                )
            await asyncio.sleep(3)
