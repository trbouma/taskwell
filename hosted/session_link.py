"""Stateless Session API Key inspection. No vault, funding or inference access."""
import asyncio
import json
import re
import secrets

import httpx
import qwen
import metered
from credits import CREDITS, identity
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from change_refresh import GATEWAY, KEYSET, MINT, UNIT

SPEND = re.compile(rb"sk-[0-9a-f]{64}")
IDENTITY = dict(mint=MINT, unit=UNIT, keyset=KEYSET)


async def read(client, path):
    async with client.stream("GET", path) as response:
        if response.status_code in (401, 403):
            raise HTTPException(401, "Session key rejected")
        if response.status_code != 200:
            raise ValueError
        body = bytearray()
        async for part in response.aiter_bytes():
            body.extend(part)
            if len(body) > 262144:
                raise ValueError
        return json.loads(body)


PINNED = {identity(c): c for c in CREDITS.values()}
LOCAL = "qwen3:8b"
GEMINI = "gemini://gemini-3.1-flash-lite"
PROFILES = {
    "metered-boumster-qwen3-8b-coding": (LOCAL, "ollama", 4096),
    "metered-boumster-qwen3-8b-secondary": (LOCAL, "ollama", 4096),
    "metered-gemini-3-1-flash-lite": (GEMINI, "gemini", 8192),
}


def catalogue(data, credit):
    if data["object"] != "list" or not isinstance(data["data"], list):
        raise ValueError
    models, profiles, seen = [], [], set()
    for row in data["data"]:
        if row.get("session", {}).get("delivery") != "after_settlement":
            continue
        offer, = row["clear402"]
        asset = (offer["mint"], offer["unit"], offer["keyset"])
        if asset not in PINNED:
            raise ValueError
        if asset != identity(credit):
            continue
        model, route = row["id"], offer["route_id"]
        if (not re.fullmatch(r"[a-zA-Z0-9:/_.-]{1,160}", model)
                or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", route)
                or offer["model"] != model or model in seen
                or offer["pricing"] not in ("metered-v1", "metered-v2")):
            raise ValueError
        seen.add(model)
        models.append(dict(model=model, route=route))
        terms = profile(offer, credit)
        if terms:
            profiles.append(terms)
    return models, profiles


def profile(offer, credit):
    route = offer["route_id"]
    try:
        if offer.get("available", True) is not True:
            return None
        if route == qwen.ROUTE:
            version = qwen.check_rates(offer)
            cap = offer.get("max_charge_limit", offer["max_tender"])
            if cap > qwen.CALL_LIMIT or offer["output_limit"] > 16384:
                return None
        elif route in PROFILES:
            model, provider, limit = PROFILES[route]
            row = metered.describe("Coding", offer, {identity(credit): credit.name}, session=True)
            if (row["model"] != model or row["provider"] != provider
                    or not 1 <= row["output_limit"] <= limit
                    or row["max_charge_limit"] > qwen.CALL_LIMIT
                    or metered.positive(offer["prompt_overhead"]) != 256):
                return None
            version, cap = row["rate_version"], row["max_charge_limit"]
        else:
            # New session offers may use our plain-text completion path. Never
            # downgrade a known model with a mismatched route to generic terms.
            if (offer["model"] in (qwen.MODEL, LOCAL, GEMINI)
                    or offer["pricing"] != "metered-v2"
                    or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", offer["provider"])):
                return None
            operation = "Coding" if "coding" in offer else "Text"
            row = metered.describe(operation, offer, {identity(credit): credit.name}, session=True)
            if (row["output_limit"] > 16384 or row["max_charge_limit"] > qwen.CALL_LIMIT
                    or metered.positive(offer["prompt_overhead"]) != 256):
                return None
            version, cap = row["rate_version"], row["max_charge_limit"]
        return dict(rate_version=version, ceiling=cap, tender=offer["max_tender"],
                    model=offer["model"], provider=offer["provider"], route=route,
                    credit=credit.id, name=credit.name, output=offer["output_limit"],
                    **qwen.rate_fields(offer))
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


async def inspect(key, expected=None, *, balance_only=False):
    async with httpx.AsyncClient(
        base_url=GATEWAY, headers={"Authorization": "Bearer " + key},
        follow_redirects=False, trust_env=False, timeout=5,
    ) as client:
        balance = await read(client, "/v1/session/balance")
        credit = PINNED[balance["mint"], balance["unit"], balance["keyset_id"]]
        if expected is not None and (credit, balance["session_id"]) != expected:
            raise ValueError
        if balance["state"] not in ("active", "depleted"):
            raise HTTPException(409, "Session not ready")
        available, reserved = balance["available"], balance["reserved"]
        if (any(type(n) is not int or not 0 <= n < 2**53 for n in (available, reserved))
                or (available and reserved) or (balance["state"] == "depleted" and (available or reserved))):
            raise ValueError
        if balance_only:
            return dict(available=available, reserved=reserved)
        # Only return public fields. Never proxy arbitrary gateway responses.
        data = await read(client, "/v1/models")
        models, profiles = catalogue(data, credit)
        # Older open tabs understand only the original Qwen3 Coder terms.
        terms = next((p for p in profiles if p["route"] == qwen.ROUTE), None)
        return dict(state=balance["state"], available=available, reserved=reserved,
                    mint=credit.mint, unit=credit.unit, name=credit.name,
                    models=models, profiles=profiles, terms=terms)


async def authorize(request, session, site=None, content=None):
    user = await run_in_threadpool(session, request)
    if not user:
        raise HTTPException(401, "Sign in required")
    if site and (request.headers.get("origin") != site or request.url.query
                 or request.headers.get("content-type") != content
                 or not secrets.compare_digest(request.headers.get("x-taskwell-csrf", "").encode(),
                                               user["csrf"].encode())):
        raise HTTPException(403)
    return user


async def body(request, limit):
    value = bytearray()
    async for part in request.stream():
        if len(value) + len(part) > limit:
            raise HTTPException(400)
        value.extend(part)
    return value


async def checked(key, expected=None, *, balance_only=False):
    try:
        return await asyncio.wait_for(inspect(key, expected, balance_only=balance_only), timeout=12)
    except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError,
            AttributeError, RecursionError):
        raise HTTPException(503, "Session inspection unavailable") from None


def install(app, site, session):
    @app.post("/balances/session")
    async def check(request: Request):
        user = await authorize(request, session, site, "text/plain")
        key = await body(request, 67)
        if not SPEND.fullmatch(key):
            raise HTTPException(400)
        result = await checked(key.decode("ascii"))
        if await run_in_threadpool(session, request) != user:
            raise HTTPException(401, "Sign in required")
        return result
