"""Recoverable QR funding and pasted Credit Key exchanges through Clear402."""

import asyncio
import fcntl
import json
import logging
import secrets
import sqlite3
import time
from contextlib import closing

import gateway
import httpx
import qrcode
from credits import CREDITS, token_limit, inspect_token
from change_refresh import GATEWAY, REFRESH, funding_offer
from vault import Conflict, InvalidToken

LOG = logging.getLogger(__name__)


def matrix(code):
    qr = qrcode.QRCode(border=4)
    qr.add_data(code)
    return ["".join("1" if bit else "0" for bit in row) for row in qr.get_matrix()]


async def refresh(credit, token, retry):
    # Pasted tokens and legacy receipts use the same pinned refresh endpoint.
    inspect_token(token, credit)
    async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False) as client:
        response = await client.post(
            GATEWAY + REFRESH,
            headers={"Idempotency-Key": retry},
            json={"token": token},
        )
        return response.raise_for_status().json()


class Funding:
    def __init__(self, vault):
        self.vault = vault
        with closing(vault.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS qr_funding (
                    ref TEXT PRIMARY KEY, balance BLOB NOT NULL, created INTEGER NOT NULL,
                    state TEXT NOT NULL, event TEXT UNIQUE, sealed BLOB NOT NULL,
                    due INTEGER DEFAULT 0);
                CREATE UNIQUE INDEX IF NOT EXISTS qr_active ON qr_funding(balance)
                    WHERE state NOT IN ('complete','expired');
            """)

            # A payable QR addressed to the old service cannot be redirected.
            if db.execute("SELECT 1 FROM qr_funding WHERE state='waiting' LIMIT 1").fetchone():
                raise RuntimeError("Drain outstanding relay requests with the previous Taskwell release first")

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
            if amount is not None and (
                not row or row["state"] in ("complete", "expired")
            ):
                if (
                    type(amount) is not int
                    or not 1 <= amount <= token_limit(credit)
                    or version != state["version"]
                    or state["pending"]
                    or state.get("funding")
                    or state.get("assignment")
                    or len(state["tokens"]) >= 100
                ):
                    raise Conflict
                ref = secrets.token_hex(16)
                data = dict(credit=credit.id, amount=amount)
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
            return result

    async def settle(self, row):
        ref, key = row["ref"], row["balance"]
        data = self.read(row)
        credit = CREDITS[data["credit"]]
        if row["state"] not in ("refreshing", "ready"):
            raise Conflict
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
            if (state.get("assignment") or state["pending"]
                    or (state.get("deposit") and len(state["tokens"]) >= 99)):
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
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(gateway.run(self))
            tasks.create_task(self.run_deposits())

    async def run_deposits(self):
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
            except Exception:
                LOG.warning(
                    "QR funding pending. Retrying without logging payment data."
                )
            await asyncio.sleep(3)


async def deposit_window(credit, amount):
    async with httpx.AsyncClient(timeout=8, trust_env=False, follow_redirects=False) as client:
        info = (await client.get(GATEWAY + "/info")).raise_for_status().json()
    offer = funding_offer(info, credit)
    limit = offer.get("max_refresh_amount", offer["max_amount"])
    window = offer["recovery_seconds"]
    if (offer["refresh"] != REFRESH or type(limit) is not int or amount > limit
            or type(window) is not int or not 0 < window <= 86400):
        raise ValueError("Unsupported refresh terms")
    return window


async def accept_deposit(vault, owner, action, *, before_deposit=None):
    """Journal before tender. A replay always uses the original input and retry key."""
    credit = CREDITS[action["credit"]]
    first = action["op"] == "fund"
    if first:
        try:
            amount, proofs = inspect_token(action["token"], credit)
        except Exception:
            raise InvalidToken from None
        try:
            window = await deposit_window(credit, amount)
        except Exception:
            return {"deposit_status": "unavailable"}

    # Serialize retries across workers without holding a SQLite transaction over HTTP.
    name = vault.tag("deposit", *owner, credit.id).hex()
    with vault.path.with_name(name + ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Conflict from None
        with closing(vault.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            key, state = vault.read(db, owner, credit)
            job = state.get("deposit")
            if state["version"] != action["version"]:
                raise Conflict
            if first:
                if before_deposit:
                    before_deposit(db, owner)
                if (job or state["pending"] or state.get("assignment")
                        or state.get("funding") or len(state["tokens"]) >= 100):
                    raise Conflict
                vault.register_proofs(db, credit, proofs)
                job = state["deposit"] = dict(token=action["token"], amount=amount,
                                              retry=secrets.token_hex(32), deadline=time.time()+window)
                vault.write(db, key, state)
            elif not job or time.time() >= job["deadline"]:
                raise Conflict

        status = "pending"
        try:
            result = await refresh(credit, job["token"], job["retry"])
            value, fresh = inspect_token(result["token"], credit)
            _, original = inspect_token(job["token"], credit)
            if (fresh.isdisjoint(original) and type(result["amount"]) is int
                    and result["amount"] == value == job["amount"]
                    and all(result.get(k) == v for k,v in gateway.terms(credit).items())):
                status = "complete"
        except httpx.HTTPStatusError as exc:
            # A rejection on replay cannot disprove an earlier successful swap.
            if first and exc.response.status_code in (400, 409):
                try:
                    code = exc.response.json()["error"]
                except (ValueError, TypeError, KeyError):
                    code = None
                if exc.response.status_code == 400 and code in ("mint_rejected", "invalid_token", "invalid_request"):
                    status = "rejected"
                elif code == "operation_unavailable":
                    status = "unavailable"
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, OverflowError):
            pass  # Keep the encrypted receipt recoverable, including malformed replies.

        with closing(vault.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            state = vault.read_key(db, key)
            if state.get("deposit") != job:
                raise Conflict
            if status == "complete":
                # The input proofs are already registered. Reuse or overlap rolls back.
                vault.deposit(db, credit, state["tokens"], result["token"], value, fresh)
            elif status in ("rejected", "unavailable"):
                db.executemany("DELETE FROM used WHERE proof=?",
                               [(vault.tag("proof", credit.mint, proof),) for proof in proofs])
            if status != "pending":
                del state["deposit"]
                vault.write(db, key, state)
            return dict(balance=vault.summary(credit, state), deposit_status=status)
