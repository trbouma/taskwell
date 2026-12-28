"""Clear402 funding for approved credits. Browser clients see only public QR state."""

import asyncio
import base64
import hashlib
import logging
import re
import secrets
import time
from contextlib import closing

import cbor2
import httpx
from bech32 import bech32_encode, convertbits
from identity import decode_key

from change_refresh import funding_offer
from credits import BRAZIL, CLEAR, CREDITS, DEFAULT_LIMIT, _decode_token, balance_limit, inspect_token
from vault import Conflict

# Same Beelink host over its private interface. Never accept an origin from a payment.
ORIGIN = "http://100.70.55.66:3341"
RELAY = "wss://spurline.safebox.dev"
RECEIVERS = {
    BRAZIL: "npub146jxggcq8l034yjdsydzuwe4c3n5sc7zpk6msrsh4r9ar4n0flzstw7vl7",
    CLEAR: "npub1lnlr84f0j4upaxtdcyvjyknpt438d03w5pp2tdhjxzr5anm59llskvcm6c",
}
QUOTE = "/v1/funding/quote"
CLAIM = "/v1/funding/claim"


def payment_profile(mint):
    """Pin the entire NIP-19 profile, including the single permitted relay."""
    relay = RELAY.encode()
    tlv = bytes([0, 32]) + decode_key("npub", RECEIVERS[mint]) + bytes([1, len(relay)]) + relay
    return bech32_encode("nprofile", convertbits(tlv, 8, 5))


def new_request():
    return {
        "origin": ORIGIN,
        "secret": secrets.token_hex(32),
        "creation": secrets.token_hex(32),
        "retry": secrets.token_hex(32),
    }


def check(ok):
    if not ok:
        raise ValueError("Unexpected funding response")


def terms(credit):
    return {"mint": credit.mint, "unit": credit.unit, "keyset_id": credit.keyset}


async def preflight(credit, amount):
    async with httpx.AsyncClient(
        timeout=8, trust_env=False, follow_redirects=False
    ) as client:
        info = (await client.get(ORIGIN + "/info")).raise_for_status().json()
    offer = funding_offer(info, credit)
    expected = dict(
        receiver=RECEIVERS[credit.mint],
        relay=RELAY,
        quote=QUOTE,
        status=QUOTE + "/{quote}",
        claim=CLAIM,
        max_amount=DEFAULT_LIMIT,
    )
    check(all(offer.get(k) == v for k, v in expected.items()))
    limit = offer.get("max_quote_amount", offer["max_amount"])
    check(type(limit) is int and type(amount) is int and 1 <= amount <= min(limit, balance_limit(credit)))


def bundle(items, credit):
    """Repackage disjoint proofs without spending them. Keep oversized lists separate."""
    if len(items) == 1:
        check(inspect_token(items[0]["token"], credit)[0] == items[0]["amount"])
        return items[0]["token"]
    proofs = []
    for item in items:
        check(inspect_token(item["token"], credit)[0] == item["amount"])
        proofs.extend(_decode_token(item["token"])[3])
    body = {
        "m": credit.mint,
        "u": credit.unit,
        "t": [{"i": bytes.fromhex(credit.keyset), "p": proofs}],
    }
    token = "cashuB" + base64.urlsafe_b64encode(cbor2.dumps(body)).decode().rstrip("=")
    if len(token) <= 8192 and len(proofs) <= 128:
        inspect_token(token, credit)
        return token


async def exchange(data):
    credit = CREDITS[data["credit"]]
    auth = {"Authorization": "Bearer " + data["secret"]}
    async with httpx.AsyncClient(
        base_url=ORIGIN, timeout=12, trust_env=False, follow_redirects=False
    ) as client:
        if "quote" not in data:
            hashed = hashlib.sha256(bytes.fromhex(data["secret"])).hexdigest()
            response = await client.post(
                QUOTE,
                headers={"Idempotency-Key": data["creation"]},
                json={
                    "unit": credit.unit,
                    "keyset_id": credit.keyset,
                    "amount": data["amount"],
                    "claim_hash": hashed,
                },
            )
        elif "claim" in data:
            response = await client.post(
                CLAIM,
                headers={**auth, "Idempotency-Key": data["retry"]},
                json=data["claim"],
            )
        else:
            response = await client.get(QUOTE + "/" + data["quote"], headers=auth)
    if response.status_code in (400, 404, 409) and response.json().get("error") not in (
        "claim_in_progress",
        "not_paid",
    ):
        return None
    response.raise_for_status()
    check(response.status_code == 200)
    return response.json()


def validate_quote(data, reply):
    credit = CREDITS[data["credit"]]
    check(
        type(reply["amount"]) is int
        and reply["amount"] == data["amount"]
        and type(reply["expires"]) is int
        and re.fullmatch("[0-9a-f]{32}", reply["quote"])
        and reply["expires"] == data.get("expires", reply["expires"])
    )
    data.update(quote=reply["quote"], expires=reply["expires"])
    status = reply["status"]
    if status == "UNPAID":
        if data.get("detected"):
            # The mint discarded a competing spend. Keep the QR hidden while
            # checking for a valid payment or authoritative expiry.
            return "gw_detected"
        code = data.get("request") or reply["request"]
        check(code.startswith("creqA") and len(code) <= 2048)
        qr = cbor2.loads(
            base64.urlsafe_b64decode(code[5:] + "=" * (-len(code[5:]) % 4))
        )
        check(
            qr["i"] == data["quote"]
            and qr["u"] == credit.unit
            and qr["m"] == [credit.mint]
            and type(qr["a"]) is int and qr["a"] == data["amount"]
            and qr.get("mp", False) is False
            and qr["s"] is True
        )
        # Check the actual NUT-18 recipient before showing a payable QR.
        transport, = qr["t"]
        check(transport["t"] == "nostr" and ["n", "17"] in transport["g"])
        check(transport["a"] == payment_profile(credit.mint))
        data["request"] = code
        return "gw_wait"
    data.pop("request", None)
    if status == "EXPIRED":
        return "expired"
    if status == "DETECTED":
        data["detected"] = True
        return "gw_detected"
    check(status in ("PAID", "CLAIMED"))
    return "gw_paid"


def reserve(vault, db, row, data):
    credit = CREDITS[data["credit"]]
    key = row["balance"]
    state = vault.read_key(db, key)
    if state["pending"] or state.get("assignment") or state.get("funding"):
        return "gw_paid"
    items = state["tokens"]
    total = sum(i["amount"] for i in items)
    data["claim"] = {"quote": data["quote"]}
    # The QR override does not raise the combined-claim limit.
    if items and total + data["amount"] <= DEFAULT_LIMIT:
        old = bundle(items, credit)
        if old:
            check(inspect_token(old, credit)[0] == total)
            # Persist the exact tender and remove it from spendable funds in one commit.
            data["claim"]["token"] = old
            state.update(tokens=[], funding={"ref": row["ref"], "amount": total})
            vault.write(db, key, state)
    return "gw_claim"


def deposit(vault, db, row, data, reply):
    credit = CREDITS[data["credit"]]
    amount, proofs = inspect_token(reply["token"], credit)
    old = data["claim"].get("token")
    previous = inspect_token(old, credit)[0] if old else 0
    check(
        reply["status"] == "CLAIMED"
        and type(reply["amount"]) is int
        and type(reply["funded_amount"]) is int
        and reply["funded_amount"] == data["amount"]
        and reply["amount"] == amount == previous + data["amount"]
    )
    key = row["balance"]
    state = vault.read_key(db, key)
    if old:
        check(
            state.pop("funding") == {"ref": row["ref"], "amount": previous}
            and not state["tokens"]
            and not state["pending"]
            and not state.get("assignment")
        )
    elif (
        state["pending"]
        or state.get("assignment")
        or len(state["tokens"]) >= 100
        or sum(i["amount"] for i in state["tokens"]) + amount > balance_limit(credit)
    ):
        # Reuse the existing encrypted queue until the balance has room.
        return "ready", {"credit": credit.id, "amount": amount, "token": reply["token"]}
    vault.deposit(db, credit, state["tokens"], reply["token"], amount, proofs)
    vault.write(db, key, state)
    return "complete", {"credit": credit.id, "amount": data["amount"]}


def save(worker, row, data, phase, delay=0, reply=None):
    with closing(worker.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        # Ignore stale replies, including those from another worker after a restart.
        if not db.execute(
            "SELECT 1 FROM qr_funding WHERE ref=? AND state=? AND sealed=?",
            (row["ref"], row["state"], row["sealed"]),
        ).fetchone():
            return
        if phase == "gw_paid":
            phase = reserve(worker.vault, db, row, data)
            delay = 4 if phase == "gw_paid" else 0
        elif phase == "deposit":
            phase, data = deposit(worker.vault, db, row, data, reply)
        if phase == "expired":
            data = {"credit": data["credit"], "amount": data["amount"]}
        sealed = worker.seal(row["ref"], row["balance"], data)
        db.execute(
            "UPDATE qr_funding SET state=?, sealed=?, due=? WHERE ref=?",
            (phase, sealed, int(time.time()) + delay, row["ref"]),
        )


async def advance(worker, row):
    data = worker.read(row)
    credit = CREDITS[data["credit"]]
    check(data["origin"] == ORIGIN)
    if row["state"] == "gw_paid":
        return save(worker, row, data, "gw_paid")
    try:
        reply = await exchange(data)
        check(
            reply is not None
            and all(reply[k] == v for k, v in terms(credit).items())
            and reply["quote"] == data.get("quote", reply["quote"])
        )
        if "claim" in data:
            save(worker, row, data, "deposit", reply=reply)
        else:
            phase = validate_quote(data, reply)
            save(worker, row, data, phase, 4)
    except (KeyError, ValueError, TypeError, Conflict, cbor2.CBORDecodeError):
        # Retain the original encrypted claim even on an invalid or replayed result.
        save(worker, row, worker.read(row), "review")


async def run(worker):
    while True:
        try:
            with closing(worker.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                now = int(time.time())
                row = db.execute(
                    "SELECT * FROM qr_funding WHERE state GLOB 'gw_*' AND due<=? "
                    "ORDER BY due,created LIMIT 1",
                    (now,),
                ).fetchone()
                if row:
                    db.execute(
                        "UPDATE qr_funding SET due=? WHERE ref=?",
                        (now + 15, row["ref"]),
                    )
            if row:
                await advance(worker, row)
                continue
        except Exception:  # noqa: BLE001 - isolate worker failures without logging bearer data
            logging.getLogger(__name__).warning(
                "Gateway funding pending. Retrying saved request."
            )
        await asyncio.sleep(1)
