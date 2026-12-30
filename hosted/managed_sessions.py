"""Signed-in, gateway-only sessions. All secrets stay in the encrypted work vault."""
import asyncio
import hashlib
import json
import re
import secrets
from dataclasses import asdict

import cbor2
import httpx
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

import session_link
from change_refresh import GATEWAY, identity
from credits import CREDITS, Credit, token_identity, inspect_token
from token_sharing import MAX_SHARED, shared, standard
from vault import Conflict

HANDLE = re.compile(r"managed:[0-9a-f]{32}")


def saved_credit(cid, item):
    if "asset" not in item:
        return CREDITS[cid]
    credit = Credit(**item["asset"])
    if credit.id != cid:
        raise ValueError
    return credit


def summaries(state):
    return [dict(handle=item["handle"], name=saved_credit(cid, item).name, credit=cid,
                 action=item.get("pending", {}).get("op"), refund=item.get("refund"))
            for cid, item in state.get("managed", {}).items()]


def find(state, handle):
    for cid, item in state.get("managed", {}).items():
        if item["handle"] == handle:
            return saved_credit(cid, item), item
    raise HTTPException(409, "Refresh your managed Inference Sessions.")


def resolve(state, handle):
    credit, item = find(state, handle)
    if "pending" in item or "refund" in item:
        raise HTTPException(409, "Finish the pending operation first.")
    return credit, item["spend"]


def check_asset(body, credit):
    if (body["mint"], body["unit"], body["keyset_id"]) != identity(credit):
        raise ValueError


async def post(op, item):
    headers = {}
    payload = None
    if op == "inspect":
        payload = {"token": item}
    else:
        pending = item["pending"]
        headers["Authorization"] = "Bearer " + (item["spend"] if op == "topup" else item["recovery"])
        if op != "close":
            headers["Idempotency-Key"] = pending["retry"]
            payload = {"token": pending["token"]}
            if op == "create":
                payload["api_key_hash"] = hashlib.sha256(item["spend"][3:].encode()).hexdigest()
            else:
                payload["amount"] = pending["amount"]
    from balances import unique
    async with httpx.AsyncClient(base_url=GATEWAY, trust_env=False, follow_redirects=False,
                                 timeout=25) as client:
        async with client.stream("POST", "/v1/session/" + op, headers=headers, json=payload) as r:
            body = bytearray()
            async for part in r.aiter_bytes():
                body.extend(part)
                if len(body) > 32768:
                    raise ValueError
            return r.status_code, json.loads(body, object_pairs_hook=unique)


async def decode(value):
    try:
        token = standard(value)
        asset = token_identity(token)
        if not all(isinstance(v, str) for v in asset):
            raise ValueError
        amount, proofs = inspect_token(token, Credit("", *asset))
        if amount <= 0:
            raise ValueError
        credit, limit = await session_link.discover_credit(asset)
        return credit, token, amount, proofs, limit
    except (ValueError, KeyError, TypeError, OverflowError, cbor2.CBORDecodeError):
        raise HTTPException(400, "Check the Credit Key and its amount.") from None


async def finish(history, state, credit, item):
    pending = item["pending"]
    op = pending["op"]
    status, result = await post(op, item)
    if status == 400 and op != "close" and result.get("error") in (
        "unsupported_credit", "combined_limit", "invalid_credit", "credit_mismatch"
    ):
        # These errors precede any mint operation. Ambiguous failures stay sealed.
        if pending.get("uncertain"):
            raise ValueError
        history.release(state, credit, item)
        raise HTTPException(409, "Clear402 declined funding. Check the credit and Inference Session limit.")
    if status == 409 and result.get("error") == "review_required":
        raise HTTPException(409, "Clear402 requires review. Keep your original Credit Key and do not spend it again.")
    if status != 200:
        raise ValueError
    check_asset(result, credit)
    sid = result["session_id"]
    if not re.fullmatch("[0-9a-f]{32}", sid) or sid != item.get("session_id", sid):
        raise ValueError
    if type(result["reserved"]) is not int or result["reserved"] != 0:
        raise ValueError
    if op == "close":
        amount = result["refund"]
        if result["state"] != "closed" or type(amount) is not int or amount != pending["amount"]:
            raise ValueError
        if amount:
            token = standard(result["token"])
            if inspect_token(token, credit, session_refund=True)[0] != amount:
                raise ValueError
            item.clear()
            item.update(handle=pending["handle"], refund=amount, token=token)
            if credit.id not in CREDITS:
                item["asset"] = asdict(credit)
        else:
            del state["managed"][credit.id]
        history.save(state)
        return {"closed": True, "refund": amount}
    if op == "topup":
        if result["amount"] != pending["amount"]:
            raise ValueError
        if result["status"] == "REJECTED":
            history.release(state, credit, item)
            raise HTTPException(409, "Clear402 rejected the top-up. Your Inference Session is unchanged.")
        if result["status"] != "CLAIMED":
            raise ValueError
    if (result["state"] != "active" or type(result["available"]) is not int
            or result["available"] != pending["before"] + pending["amount"]):
        raise ValueError
    item["session_id"] = sid
    del item["pending"]
    history.save(state)
    return dict(handle=item["handle"], available=result["available"], name=credit.name)


async def operate(history, data):
    op = data["op"]
    with history.lock():
        state = history.read()
        items = state.setdefault("managed", {})
        if op == "connect":
            credit, key = resolve(state, data["handle"])
            expected = (credit, items[credit.id]["session_id"])
            try:
                return await session_link.checked(key, expected)
            except HTTPException as exc:
                if exc.status_code != 503:
                    raise
                # A catalogue outage must not prevent collecting the balance.
                balance = await session_link.checked(key, expected, balance_only=True)
                return dict(balance, mint=credit.mint, unit=credit.unit, name=credit.name,
                            state="models unavailable", models=[], profiles=[], terms=None)
        if type(data["version"]) is not int or state["version"] != data["version"] or state.get("job"):
            raise HTTPException(409, "Refresh Taskwell History or finish the pending request.")
        if op in ("review", "fund"):
            credit, token, amount, proofs, limit = await decode(data["token"])
            item = items.get(credit.id)
            before = 0
            if item:
                _, key = resolve(state, item["handle"])
                balance = await session_link.checked(key, (credit, item["session_id"]), balance_only=True)
                if balance["reserved"]:
                    raise ValueError
                before = balance["available"]
            action = "topup" if item else "create"
            review = history.vault.tag("managed-review-v1", history.index.hex(), state["version"],
                                       action, before, token).hex()
            if limit is not None:
                if before + amount > limit:
                    raise HTTPException(400, f"This Inference Session can hold up to {limit:,} credits.")
                review = history.vault.tag("managed-independent-v1", review, credit.name, limit).hex()
            if op == "review":
                return dict(review=review, action=action, amount=amount, name=credit.name,
                            mint=credit.mint, unit=credit.unit, before=before,
                            independent_limit=limit)
            if data["review"] != review:
                raise HTTPException(409, "Review the Credit Key again.")
            status, inspected = await post("inspect", token)
            if status == 400:
                raise HTTPException(400, "Clear402 does not accept this Credit Key or amount for Inference Sessions.")
            if status != 200 or type(inspected["amount"]) is not int or inspected["amount"] != amount:
                raise ValueError
            check_asset(inspected, credit)
            if not item:
                item = items[credit.id] = dict(handle="managed:" + secrets.token_hex(16),
                    spend="sk-" + secrets.token_hex(32), recovery="rk-" + secrets.token_hex(32))
                if limit is not None:
                    item["asset"] = asdict(credit)
            item["pending"] = dict(op=action, token=token, amount=amount, before=before,
                                   retry=secrets.token_hex(32))
            history.save(state, register=(credit, proofs))
        else:
            credit, item = find(state, data["handle"])
            if op in ("collect", "ack"):
                if "refund" not in item:
                    raise HTTPException(409)
                if op == "collect":
                    return dict(token=shared(item["token"]), amount=item["refund"], name=credit.name)
                del items[credit.id]
                history.save(state)
                return {"confirmed": True}
            if op == "close":
                _, key = resolve(state, item["handle"])
                balance = await session_link.checked(key, (credit, item["session_id"]), balance_only=True)
                if (type(data["amount"]) is not int or balance["reserved"]
                        or balance["available"] != data["amount"]):
                    raise HTTPException(409, "Refresh the Inference Session before closing.")
                item["pending"] = dict(op="close", amount=balance["available"], handle=item["handle"])
                history.save(state)
            elif op != "resume" or "pending" not in item:
                raise HTTPException(409)
            else:
                item["pending"]["uncertain"] = True
        return await finish(history, state, credit, item)


def install(app, site, session, vault):
    from balances import unique
    from session_work import History

    @app.post("/balances/session/managed")
    async def manage(request: Request):
        user = await session_link.authorize(request, session, site, "application/json")
        try:
            data = json.loads((await session_link.body(request, MAX_SHARED + 512)).decode(),
                              object_pairs_hook=unique)
            fields = {"review": {"token"}, "fund": {"token", "review"}, "connect": {"handle"},
                      "resume": {"handle"}, "close": {"handle", "amount"},
                      "collect": {"handle"}, "ack": {"handle"}}[data["op"]]
            if set(data) != fields | {"op", "version"}:
                raise ValueError
        except (KeyError, TypeError, ValueError, RecursionError):
            raise HTTPException(400) from None
        try:
            result = await asyncio.wait_for(operate(History(vault, user), data), timeout=65)
        except Conflict:
            raise HTTPException(409, "This Credit Key has already been submitted.") from None
        except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            raise HTTPException(503, "Could not verify the Inference Session. Check pending operations before retrying.") from None
        if await run_in_threadpool(session, request) != user:
            raise HTTPException(401)
        return result
