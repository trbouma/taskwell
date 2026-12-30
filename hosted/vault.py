"""Single-host pilot. Only keyed indexes and authenticated ciphertext reach SQLite."""
from contextlib import closing
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from credits import CREDITS, DEFAULT_LIMIT, token_limit, inspect_token


class Conflict(Exception):
    pass


class InvalidToken(Exception):
    pass


def record_charge(state, job, amount):
    """Record verified spend in the same encrypted checkpoint as the payment."""
    now = time.time_ns() // 1_000_000
    month = time.strftime("%Y-%m", time.gmtime(now // 1000))
    state["spent"] += amount
    monthly = state.setdefault("monthly", {})
    monthly[month] = monthly.get(month, 0) + amount
    # No duplicate prompts, keys, payment proofs or recovery material.
    entry = dict(at=now, task=job["id"], model=job["model"], amount=amount)
    state["charges"] = [entry, *state.get("charges", [])][:100]


def save_report(state, report):
    report["finished_at"] = time.time_ns() // 1_000_000
    # A new version counts toward the same history slot as its original.
    # Store each answer once. Deletion and downloads still use the version ID.
    reports = [report, *state.get("reports", [])]
    recent = set()
    kept = []
    failed = set()
    for row in reports:
        root = row.get("root", row["id"])
        if root not in recent and len(recent) >= 10:
            continue
        # Unpaid retries must not grow the encrypted record indefinitely.
        # Pending payments live separately and never enter this list.
        if "parent" in row and row["status"] != "complete":
            if root in failed:
                continue
            failed.add(root)
        recent.add(root)
        kept.append(row)
    state["reports"] = kept


def can_cancel(job):
    if not job or job["status"] != "pending":
        return False
    if "meter" in job:
        return job["meter"]["phase"] == "pay"
    sdk = job["sdk"]
    pending = sdk.get("pending") or {}
    policy = sdk["policy"]
    exact = job["reserved"] == policy["price"] and pending.get("headers") == {}
    change = (job["reserved"] > policy["price"] and policy["change"] == "mint"
              and "X-Clear402-Change" in pending.get("headers", {}))
    return (pending.get("phase") == "pay" and pending.get("id") == job["step"]
            and sdk["balance"] == job["reserved"] and not sdk["completed"]
            and policy["unit"].startswith("cmu-") and (exact or change))


class Vault:
    def __init__(self, initialize=False):
        key = os.environ.get("TASKWELL_BALANCE_KEY", "")
        if not re.fullmatch("[0-9a-f]{64}", key) or key == os.getenv("TASKWELL_CLIENT_SECRET"):
            raise RuntimeError("Configure a separate Taskwell balance key.")
        self.path = Path(os.getenv("TASKWELL_BALANCE_DIR", "/var/lib/taskwell")) / "balances.sqlite3"
        self.index = hmac.digest(bytes.fromhex(key), b"taskwell-index-v1", "sha256")
        self.cipher = AESGCM(hmac.digest(bytes.fromhex(key), b"taskwell-data-v1", "sha256"))
        if initialize:
            self.path.touch(mode=0o600, exist_ok=False)
            with closing(self.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("CREATE TABLE metadata (check_key BLOB NOT NULL)")
                db.execute("INSERT INTO metadata VALUES (?)", (self.tag("verification"),))
                db.execute("CREATE TABLE balances (id BLOB PRIMARY KEY, sealed BLOB NOT NULL)")
                db.execute("CREATE TABLE used (proof BLOB PRIMARY KEY)")
        with closing(self.connect()) as db:
            if db.execute("SELECT check_key FROM metadata").fetchall() != [(self.tag("verification"),)]:
                raise RuntimeError("Taskwell balance key mismatch.")

    def connect(self):
        return sqlite3.connect(self.path.resolve().as_uri() + "?mode=rw", uri=True)

    def tag(self, *parts):
        return hmac.digest(self.index, json.dumps(parts).encode(), "sha256")

    def read(self, db, owner, credit):
        key = self.tag("balance", *owner, credit.id)
        return key, self.read_key(db, key)

    def revision_history(self, db, owner, store, parent_id):
        # Only resolve saved reports in the authenticated workspace. Never copy
        # a source balance, payment job or session credential into the destination.
        def reports(source):
            if source == "session":
                state = self.read_key(db, self.tag("session-work-v1", *owner))
            elif source in CREDITS:
                state = self.read(db, owner, CREDITS[source])[1]
            else:
                raise Conflict
            return state.get("reports", [])

        rows = reports(store)
        parent = next((r for r in rows if r["id"] == parent_id), None)
        if not parent or parent["status"] != "complete":
            raise Conflict
        root_store = parent.get("root_store", store)
        if root_store != store:
            rows = [parent, *(r for r in reports(root_store) if r["id"] == parent["root"])]
        return {"reports": rows}

    def read_key(self, db, key):
        row = db.execute("SELECT sealed FROM balances WHERE id=?", (key,)).fetchone()
        if row is None:
            return dict(version=0, tokens=[], pending=None, spent=0)
        raw = row[0]
        return json.loads(self.cipher.decrypt(raw[:12], raw[12:], key))

    def write(self, db, key, state):
        state["version"] += 1
        nonce = secrets.token_bytes(12)
        sealed = nonce + self.cipher.encrypt(nonce, json.dumps(state).encode(), key)
        db.execute("INSERT OR REPLACE INTO balances VALUES (?,?)", (key, sealed))

    @staticmethod
    def summary(credit, state):
        tokens = state["tokens"]
        job = state.get("assignment")
        # Never expose SDK checkpoints, requests, tokens or recovery keys.
        visible = None
        if job:
            visible = {k: job[k] for k in ("id", "title", "model", "provider", "cap", "status", "reserved")}
            visible["can_cancel"] = can_cancel(job)
            if "meter" in job:
                visible.update(charged=job["charged"], mode=job["mode"], phase=job["meter"]["phase"])
                if job.get("failure"):
                    visible.update(failure=job["failure"], counts=job.get("counts", {}))
            else:
                pending = job["sdk"].get("pending") or {}
                if pending.get("phase") == "pay" and pending.get("failure") in (
                        "provider_unavailable", "purchase_cancelled"):
                    visible["failure"] = pending["failure"]
                visible["charged"] = len(job["answers"]) * job["sdk"]["policy"]["price"]
        swap = state.get("deposit")
        fixed = [t["amount"] for t in tokens if t["amount"] <= DEFAULT_LIMIT]
        return dict(credit.public(), qr_limit=token_limit(credit),
                    fixed_available=sum(fixed), fixed_largest=max(fixed, default=0), assignment=visible, funding=state.get("funding", {}).get("amount", 0),
                    deposit=(dict(amount=swap["amount"], expired=time.time() >= swap["deadline"])
                             if swap else None),
                    reports=state.get("reports", []),
                    monthly=state.get("monthly", {}), charges=state.get("charges", []),
                    pairs=sum(amount // 2 for amount in fixed),
                    singles=sum(t["amount"] == 1 for t in tokens),
                    largest=max((t["amount"] for t in tokens), default=0), version=state["version"], spent=state["spent"],
                    available=sum(t["amount"] for t in tokens), count=len(tokens),
                    next=tokens[0]["amount"] if tokens else 0,
                    pending=state["pending"]["amount"] if state["pending"] else 0)

    def balances(self, owner):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            return [self.summary(c, self.read(db, owner, c)[1]) for c in CREDITS.values()]

    def deposit(self, db, credit, items, token, amount, proofs):
        if len(items) >= 100 or not 1 <= amount <= token_limit(credit):
            raise Conflict
        self.register_proofs(db, credit, proofs)
        items.append(dict(token=token, amount=amount))

    def register_proofs(self, db, credit, proofs):
        try:
            db.executemany("INSERT INTO used VALUES (?)",
                           [(self.tag("proof", credit.mint, s),) for s in proofs])
        except sqlite3.IntegrityError:
            raise Conflict from None

    def apply(self, owner, command):
        credit = CREDITS[command["credit"]]
        op = command["op"]
        if op == "review":
            try:
                amount, _ = inspect_token(command["token"], credit)
            except Exception:
                raise InvalidToken from None
            return dict(amount=amount, credit=credit.id)
        with closing(self.connect()) as db, db:
            if op == "delete-report":
                db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            key, state = self.read(db, owner, credit)
            if command["version"] != state["version"] or state.get("assignment") or state.get("funding"):
                raise Conflict
            items = state["tokens"]
            pending = state["pending"]
            if op == "delete-report":
                if pending or state.get("deposit"):
                    raise Conflict
                reports = state.get("reports", [])
                matches = [r for r in reports if r["id"] == command["id"]]
                if len(matches) != 1 or matches[0]["status"] != "complete":
                    raise Conflict
                reports.remove(matches[0])
                # Keep the financial record without a pointer to the deleted work.
                for entry in state.get("charges", []):
                    if entry.get("task") == command["id"]:
                        entry.pop("task")
            elif op == "withdraw" and items and not pending:
                state["pending"] = items.pop(0)
            elif op == "resume" and pending:
                return dict(balance=self.summary(credit, state), token=pending["token"])
            elif op == "ack" and pending:
                state["pending"] = None
            else:
                raise Conflict
            self.write(db, key, state)
            result = dict(balance=self.summary(credit, state))
            if op == "withdraw":
                result["token"] = state["pending"]["token"]
            return result


if __name__ == "__main__":
    import sys
    if sys.argv[1:] != ["init"]:
        raise SystemExit("Use vault.py init only on first installation.")
    Vault(initialize=True)
