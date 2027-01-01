"""Stateless Session API Key inspection. No vault, funding or inference access."""
import asyncio
import json
import re
import secrets

import httpx
import qwen
import metered
import service_directory
import session_images
from credits import CREDITS, Credit, identity, token_limit, session_capacity, INFERENCE_LIMIT
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from change_refresh import GATEWAY, KEYSET, MINT, UNIT, REFRESH, funding_offer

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
        from balances import unique
        return json.loads(body, object_pairs_hook=unique)


PINNED = {identity(c): c for c in CREDITS.values()}
LOCAL = "qwen3:8b"
GEMINI = "gemini://gemini-3.1-flash-lite"
CLAUDE = "openrouter://anthropic/claude-sonnet-4.6"
CLAUDE_ROUTE = "metered-openrouter-claude-sonnet-4-6"
MUSE = "cheaperinference://muse-spark-1.3"
MUSE_ROUTE = "metered-cheaperinference-muse-spark-1-3"
HEALTH = "openrouter://inclusionai/lingsante-3.1-air-vl"
HEALTH_ROUTE = "metered-openrouter-lingsante-3-1-air-vl"
HEALTH_ROUTES = (HEALTH_ROUTE, MUSE_ROUTE)
CLEARCARE = ("https://clear.safebox.dev", "cmu-000f9493cb4bc7f6",
             "0158adaf66b8f8e007cf4056ec66c02ef1acfba8676fb87c274bc545ed95367ba2")
HEALTH_IMAGE = dict(transport="data_url", formats=["image/jpeg", "image/png"],
                    max_images=1, max_bytes=2 * 1024 * 1024, max_side=1024)
PROFILES = {
    MUSE_ROUTE: (MUSE, "cheaperinference", 8192),
    HEALTH_ROUTE: (HEALTH, "openrouter", 8192),
    CLAUDE_ROUTE: (CLAUDE, "openrouter", 16384),
    "metered-boumster-qwen3-8b-coding": (LOCAL, "ollama", 4096),
    "metered-boumster-qwen3-8b-secondary": (LOCAL, "ollama", 4096),
    "metered-gemini-3-1-flash-lite": (GEMINI, "gemini", 8192),
}


def independent_credit(info, asset):
    """Only the configured gateway can advertise a new session denomination."""
    directory = service_directory.services(info)["funding"]
    if directory["credits"] != "#/funding_credits":
        raise ValueError
    mint, unit, keyset = asset
    if (not re.fullmatch(r"https://[A-Za-z0-9][A-Za-z0-9.-]*(?::[0-9]{1,5})?", mint)
            or not re.fullmatch(r"cmu-[0-9a-f]{16}", unit)
            or not re.fullmatch(r"01[0-9a-f]{64}", keyset)):
        raise ValueError
    offer = funding_offer(info, Credit("", *asset))
    policy = offer["session_funding"]
    name = policy["name"]
    if (policy["allow_without_models"] is not True or not isinstance(name, str)
            or not 1 <= len(name) <= 80 or not name.isprintable() or name.strip() != name
            or offer["refresh"] != REFRESH or offer["recovery_seconds"] != 86400
            or type(offer["recovery_seconds"]) is not int):
        raise ValueError
    credit = Credit(name, *asset)
    limit = min(token_limit(credit), metered.positive(offer["max_amount"]),
                metered.positive(offer.get("max_refresh_amount", offer["max_amount"])))
    return credit, limit


async def discover_credit(asset):
    # Preserve legacy checks and availability without adding a catalogue dependency.
    if asset in PINNED:
        return PINNED[asset], None
    # Never forward a Session API Key or Credit Key to public discovery.
    try:
        async with httpx.AsyncClient(base_url=GATEWAY, follow_redirects=False,
                                     trust_env=False, timeout=5) as client:
            info = await asyncio.wait_for(read(client, "/info"), timeout=8)
    except (httpx.HTTPError, TimeoutError, ValueError, HTTPException, RecursionError):
        raise HTTPException(503, "Cannot check supported session credits. Try again later.") from None
    try:
        return independent_credit(info, asset)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(400, "Clear402 has no verified session funding offer for this credit.") from None


def catalogue(data, credit):
    if data["object"] != "list" or not isinstance(data["data"], list):
        raise ValueError
    models, profiles, seen = [], [], set()
    for row in data["data"]:
        if row.get("session", {}).get("delivery") != "after_settlement":
            continue
        offer, = row["clear402"]
        asset = (offer["mint"], offer["unit"], offer["keyset"])
        if asset != identity(credit):
            if asset not in PINNED:
                raise ValueError
            continue
        model, route = row["id"], offer["route_id"]
        if (not re.fullmatch(r"[a-zA-Z0-9:/_.-]{1,160}", model)
                or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", route)
                or offer["model"] != model or model in seen
                or offer["pricing"] not in ("metered-v1", "metered-v2")):
            raise ValueError
        seen.add(model)
        terms = profile(offer, credit)
        if model in (HEALTH, MUSE) or route in HEALTH_ROUTES:
            if not terms or "image" not in row.get("architecture", {}).get("input_modalities", []):
                continue
        models.append(dict(model=model, route=route))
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
            limit_per_call = qwen.CALL_LIMIT
            if route in HEALTH_ROUTES:
                if (identity(credit) != CLEARCARE or offer["pricing"] != "metered-v2"
                        or offer["coding"].get("image_input") != HEALTH_IMAGE
                        or offer["input_per_million"] != 0 or offer["cached_input_per_million"] != 0
                        or offer["output_per_million"] != 5000 or offer["max_tender"] != 1000
                        or (route == MUSE_ROUTE and offer["output_limit"] != 8192)
                        or (offer["output_limit"], offer["max_charge_limit"]) not in
                        ((4096, 21), (8192, 41))):
                    return None
            if route == CLAUDE_ROUTE:
                if (credit != qwen.CREDIT or offer["pricing"] != "metered-v2"
                        or not 1 <= metered.positive(offer["max_charge_limit"]) <= offer["max_tender"]):
                    return None
                limit_per_call = INFERENCE_LIMIT
            if (row["model"] != model or row["provider"] != provider
                    or not 1 <= row["output_limit"] <= limit
                    or row["max_charge_limit"] > limit_per_call
                    or metered.positive(offer["prompt_overhead"]) != 256):
                return None
            version, cap = row["rate_version"], row["max_charge_limit"]
        else:
            # New session offers may use our plain-text completion path. Never
            # downgrade a known model with a mismatched route to generic terms.
            if (offer["model"] in (qwen.MODEL, LOCAL, GEMINI, CLAUDE, HEALTH, MUSE)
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
                    balance_limit=session_capacity(credit, offer["max_tender"]),
                    model=offer["model"], provider=offer["provider"], route=route,
                    credit=credit.id, name=credit.name, output=offer["output_limit"],
                    **qwen.rate_fields(offer))
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


async def inspect(key, expected=None, *, balance_only=False, images=True, identify=False):
    async with httpx.AsyncClient(
        base_url=GATEWAY, headers={"Authorization": "Bearer " + key},
        follow_redirects=False, trust_env=False, timeout=5,
    ) as client:
        balance = await read(client, "/v1/session/balance")
        asset = balance["mint"], balance["unit"], balance["keyset_id"]
        if expected is None:
            credit, _ = await discover_credit(asset)
        else:
            # Saved identity is authoritative for recovery, even after delisting.
            credit, session_id = expected
            if identity(credit) != asset or balance["session_id"] != session_id:
                raise ValueError
        if balance["state"] not in ("active", "depleted"):
            raise HTTPException(409, "Session not ready")
        available, reserved = balance["available"], balance["reserved"]
        if (any(type(n) is not int or not 0 <= n < 2**53 for n in (available, reserved))
                or (available and reserved) or (balance["state"] == "depleted" and (available or reserved))):
            raise ValueError
        if identify:
            # Internal binding for opt-in storage. Never return the upstream ID to the browser.
            if not re.fullmatch("[0-9a-f]{32}", balance["session_id"]):
                raise ValueError
            return credit, balance["session_id"]
        if balance_only:
            return dict(available=available, reserved=reserved)
        # Only return public fields. Never proxy arbitrary gateway responses.
        data = await read(client, "/v1/models")
        models, profiles = catalogue(data, credit)
        # Older open tabs understand only the original Qwen3 Coder terms.
        terms = next((p for p in profiles if p["route"] == qwen.ROUTE), None)
        image = vector = None
        if images and credit == qwen.CREDIT and not reserved:
            image, vector = await asyncio.gather(
                session_images.discover(client, read, available),
                session_images.discover(client, read, available, vector=True))
        return dict(state=balance["state"], available=available, reserved=reserved, image=image, vector=vector,
                    mint=credit.mint, unit=credit.unit, name=credit.name, credit=credit.id,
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


async def checked(key, expected=None, *, balance_only=False, images=True, identify=False):
    try:
        return await asyncio.wait_for(inspect(key, expected, balance_only=balance_only, images=images, identify=identify), timeout=14 if images and not balance_only else 12)
    except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError,
            AttributeError, RecursionError):
        raise HTTPException(503, "Session inspection unavailable") from None


def reference(vault, owner, key):
    # Match a tab-only connection to the same saved key without exposing the
    # credential, upstream session ID or a cross-account correlation identifier.
    return vault.tag("session-display-v1", *owner, key).hex()


def install(app, site, session, vault):
    @app.post("/balances/session")
    async def check(request: Request):
        user = await authorize(request, session, site, "text/plain")
        key = await body(request, 67)
        if not SPEND.fullmatch(key):
            raise HTTPException(400)
        result = await checked(key.decode("ascii"))
        result["reference"] = reference(vault, (user["iss"], user["sub"]), key.decode("ascii"))
        if await run_in_threadpool(session, request) != user:
            raise HTTPException(401, "Sign in required")
        return result
