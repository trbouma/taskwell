"""Stateless Session API Key inspection. No vault, funding or inference access."""
import asyncio
import json
import re
import secrets

import httpx
import qwen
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


def catalogue(data):
    if data["object"] != "list" or not isinstance(data["data"], list):
        raise ValueError
    models = []
    for row in data["data"]:
        if row.get("session", {}).get("delivery") != "after_settlement":
            continue
        offer, = row["clear402"]
        model, route = row["id"], offer["route_id"]
        if (not re.fullmatch(r"[a-zA-Z0-9:/_.-]{1,160}", model)
                or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", route)
                or offer["model"] != model or not IDENTITY.items() <= offer.items()
                or offer["pricing"] not in ("metered-v1", "metered-v2")):
            raise ValueError
        models.append(dict(model=model, route=route))
    return models


def profile(offer):
    if offer.get("model") != qwen.MODEL or offer.get("route_id") != qwen.ROUTE:
        return None
    try:
        version = qwen.check_rates(offer)
        cap = offer.get("max_charge_limit", offer["max_tender"])
        if cap > qwen.CALL_LIMIT or offer["output_limit"] > 16384:
            return None
        return dict(rate_version=version, ceiling=cap, tender=offer["max_tender"],
                    output=offer["output_limit"], **qwen.rate_fields(offer))
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


async def inspect(key):
    async with httpx.AsyncClient(
        base_url=GATEWAY, headers={"Authorization": "Bearer " + key},
        follow_redirects=False, trust_env=False, timeout=5,
    ) as client:
        balance = await read(client, "/v1/session/balance")
        if (balance["mint"], balance["unit"], balance["keyset_id"]) != (MINT, UNIT, KEYSET):
            raise ValueError
        if balance["state"] not in ("active", "depleted"):
            raise HTTPException(409, "Session not ready")
        available, reserved = balance["available"], balance["reserved"]
        if (any(type(n) is not int or not 0 <= n < 2**53 for n in (available, reserved))
                or (available and reserved) or (balance["state"] == "depleted" and (available or reserved))):
            raise ValueError
        # Only return public fields. Never proxy arbitrary gateway responses.
        data = await read(client, "/v1/models")
        models = catalogue(data)
        offers = [row for row in data["data"] if row.get("id") == qwen.MODEL]
        terms = None
        if len(offers) == 1 and offers[0].get("session", {}).get("delivery") == "after_settlement":
            terms = profile(offers[0]["clear402"][0])
        return dict(state=balance["state"], available=available, reserved=reserved,
                    mint=MINT, unit=UNIT, models=models, terms=terms)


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


async def checked(key):
    try:
        return await asyncio.wait_for(inspect(key), timeout=12)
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
