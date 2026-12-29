"""Stateless Session API Key inspection. No vault, funding or inference access."""
import asyncio
import json
import re
import secrets

import httpx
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
        models = catalogue(await read(client, "/v1/models"))
        return dict(state=balance["state"], available=available, reserved=reserved,
                    mint=MINT, unit=UNIT, models=models)


def install(app, site, session):
    @app.post("/balances/session")
    async def check(request: Request):
        user = await run_in_threadpool(session, request)
        if not user:
            raise HTTPException(401, "Sign in required")
        if (request.headers.get("origin") != site or request.url.query
                or request.headers.get("content-type") != "text/plain"
                or not secrets.compare_digest(request.headers.get("x-taskwell-csrf", "").encode(),
                                              user["csrf"].encode())):
            raise HTTPException(403)
        key = bytearray()
        async for part in request.stream():
            if len(key) + len(part) > 67:
                raise HTTPException(400)
            key.extend(part)
        if not SPEND.fullmatch(key):
            raise HTTPException(400)
        try:
            result = await asyncio.wait_for(inspect(key.decode("ascii")), timeout=12)
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError,
                AttributeError, RecursionError):
            raise HTTPException(503, "Session inspection unavailable") from None
        if await run_in_threadpool(session, request) != user:
            raise HTTPException(401, "Sign in required")
        return result
