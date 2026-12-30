"""Approved denominations and public, read-only Clear402 chat prices."""
import asyncio
import base64
import hashlib
import io
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

import cbor2
import httpx

import metered
import service_directory
from change_refresh import KEYSET, MINT, UNIT, identity
from cryptography.hazmat.primitives.asymmetric import ec

DEFAULT_LIMIT = 1_000
INFERENCE_LIMIT = 100_000


def token_limit(credit):
    """Maximum supported single envelope, independent of stored balance."""
    return INFERENCE_LIMIT if identity(credit) == (MINT, UNIT, KEYSET) else DEFAULT_LIMIT


SERVICE = "https://compute.safebox.dev"
BRAZIL = "https://brazil-mint.safebox.dev"
CLEAR = "https://clear.safebox.dev"


@dataclass(frozen=True)
class Credit:
    name: str
    mint: str
    unit: str
    keyset: str

    @property
    def id(self):
        return hashlib.sha256(json.dumps([self.mint, self.unit, self.keyset]).encode()).hexdigest()

    def public(self):
        return dict(asdict(self), id=self.id)


# Retain old identities for withdrawal even if a route disappears.
CREDITS = {c.id: c for c in (
    Credit("Inference Credits", BRAZIL, "cmu-008057f10479383f",
           "01cce3f368fe30d2557424c024ad6f6d5320f7934129c7d6b914fd9e2e5e3354e7"),
    Credit("Clear Brazil", BRAZIL, "cmu-0021d2d6267eec95",
           "01340db02a2c4e5a08056b788f3462898d676e58f7b37c5032c503fb2ccc3fb793"),
    Credit("ImagineIF Credits", CLEAR, "cmu-00edb0f368474cc2",
           "01e1d7fa7201104d180a8c8e4f1bc00e0c67b8a662b4e5e8d950914651b3d40dfa"),
    Credit("Compute Credits", CLEAR, "cmu-00e2540cd47e5c91",
           "016cd89a1ea8e7f2bb099c983eca5471a3f521e0ef3c6b08f47d20ed495afb8b18"),
    Credit("Clear Credits", CLEAR, "cmu-000051c14ceac8ee",
           "016b09b41b6d290f9a5b6a6f96a98aa7f89b313dbc40a6ef33c68f669ebcf4e41b"),
    Credit("Satellite Shares", CLEAR, "cmu-0026af866936b7f9",
           "0148b2005de0e4ba8226867f4dc03bb3aedd08562c41de9e174eb1ee0d605ca851"),
)}


def _decode_token(token):
    """Strict offline envelope checks only. No mint contact or claim of settlement."""
    if not isinstance(token, str) or len(token) > 8192 or not re.fullmatch(r"cashuB[A-Za-z0-9_-]+={0,2}", token):
        raise ValueError
    data = token[6:]
    stream = io.BytesIO(base64.b64decode(data + "=" * (-len(data) % 4), altchars=b"-_", validate=True))
    obj = cbor2.CBORDecoder(stream, max_depth=10, allow_indefinite=False,
                            allow_duplicate_keys=False).decode()
    if (stream.read(1) or not isinstance(obj, dict) or set(obj) - {"m","u","t","d"}
            or not isinstance(obj.get("d", ""), str) or not isinstance(obj["t"], list)):
        raise ValueError
    group, = obj["t"]
    if (not isinstance(group, dict) or set(group) != {"i","p"}
            or not isinstance(group["i"], bytes) or not isinstance(group["p"], list)
            or not 1 <= len(group["p"]) <= 128):
        raise ValueError
    return obj["m"], obj["u"], group["i"].hex(), group["p"]


def token_identity(token):
    """Read the claimed mint, unit and keyset. This grants no payment authority."""
    return _decode_token(token)[:3]


def detect_token(token):
    mint, unit, keyset, proofs = _decode_token(token)
    credit, = (c for c in CREDITS.values() if (c.mint, c.unit, c.keyset) == (mint, unit, keyset))
    amount, _ = _inspect_proofs(proofs, token_limit(credit))
    return dict(amount=amount, credit=credit.id)


def session_capacity(credit, tender):
    # Clear402 can consolidate full-sized Inference Credit deposits into one
    # larger session token. A direct deposit still has its own envelope limit.
    if tender == INFERENCE_LIMIT and identity(credit) == (MINT, UNIT, KEYSET):
        return 2**31 - 1
    return tender


def inspect_token(token, credit, *, session_refund=False):
    mint, unit, keyset, proofs = _decode_token(token)
    if (credit.mint, credit.unit, credit.keyset) != (mint, unit, keyset):
        raise ValueError
    limit = token_limit(credit)
    return _inspect_proofs(proofs, session_capacity(credit, limit) if session_refund else limit)


def _inspect_proofs(proofs, limit):
    total, secrets = 0, set()
    for proof in proofs:
        amount, secret, sig = proof["a"], proof["s"], proof["c"]
        if (set(proof) - {"a","s","c","d"} or type(amount) is not int
                or not 1 <= amount <= limit or amount & (amount - 1)
                or not isinstance(secret, str) or not 1 <= len(secret) <= 512
                or secret.lstrip().startswith(("[","{")) or secret in secrets
                or not isinstance(sig, bytes) or len(sig) != 33 or sig[0] not in (2,3)):
            raise ValueError
        if "d" in proof:
            dleq = proof["d"]
            if (not isinstance(dleq, dict) or set(dleq) != {"e", "s", "r"}
                    or not all(isinstance(v, bytes) and len(v) == 32 for v in dleq.values())):
                raise ValueError
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256K1(), sig)
        secrets.add(secret)
        total += amount
    if total > limit:
        raise ValueError
    return total, secrets


def fetch(path):
    with httpx.stream("GET", SERVICE + path, timeout=5, trust_env=False,
                      follow_redirects=False, headers={"Accept-Encoding":"identity"}) as response:
        if response.status_code != 200:
            raise ValueError
        body = bytearray()
        for chunk in response.iter_raw():
            body.extend(chunk)
            if len(body) > 524288:
                raise ValueError
        return json.loads(body)


def discover_fixed():
    models, terms = service_directory.fixed(fetch("/info"))
    return parse_catalogue(fetch(models), fetch(terms), SERVICE)


def catalogue():
    # Assignment authorization stays pinned, independent of discovery links.
    models, terms = fetch("/v1/models"), fetch("/api/terms")
    return parse_catalogue(models, terms, SERVICE)


def parse_catalogue(models, terms, service):
    routes = terms["routes"]
    if (models["object"] != "list" or terms["preview"] is not False
            or not isinstance(routes, list) or len(routes) > 256
            or not all(isinstance(r, dict) for r in routes)
            or not isinstance(models["data"], list) or len(models["data"]) > 256):
        raise ValueError
    rows = []
    for item in models["data"]:
        for o in item["clear402"]:
            if not isinstance(o, dict) or o.get("unit") == "sat":
                continue
            route = o.get("route_id", o.get("unit"))
            if "route_id" in o and route == o.get("unit"):
                continue  # Reserved for default mint/unit selection.
            matches = [r for r in routes if r.get("route_id", r.get("unit")) == route]
            provider, model = o.get("provider","ollama"), item["id"]
            price = o.get("price")
            if (len(matches) != 1 or json.dumps(matches[0],sort_keys=True) != json.dumps(o,sort_keys=True)
                    or not all(isinstance(v,str) and 0 < len(v) <= 160 and v.isprintable()
                               for v in (provider, model, route))
                    or o.get("model") != model or o.get("paid_stub") is not False
                    or o.get("payment_method","cashu") != "cashu" or o.get("operation","chat") != "chat"
                    or type(price) is not int or not 1 <= price < 2**53):
                continue
            credit = Credit("", o["mint"], o["unit"], o["keyset"])
            if credit.id not in CREDITS:
                continue
            limit = None
            if "change" in o:
                change = o["change"]
                limit = change["max_tender"]
                if (type(limit) is not int or not price <= limit < 2**53 or change.get("max_fee",0)
                        or change.get("input_fee_ppk",0) or not re.fullmatch("[a-f0-9]{64}",change["quote"])):
                    continue
            rows.append(dict(provider=provider, model=model, credit=credit.id, route=route,
                             price=price, max_tender=limit))
            if len(rows) > 256:
                raise ValueError
    return dict(service=service, checked=datetime.now(timezone.utc).strftime("%H:%M UTC"), offers=rows)


def comparison_origins(setting):
    """Only operator-configured HTTPS origins. Never expose rejected input."""
    origins = []
    invalid = False
    for raw in setting.split(","):
        value = raw.strip().lower()
        if not value:
            continue
        match = re.fullmatch(
            r"https://([a-z0-9.-]{1,253})(?::([0-9]{1,5}))?/?", value)
        if not match:
            invalid = True
            continue
        host, port = match.groups()
        port = int(port or "443")
        if not 1 <= port <= 65535 or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in host.split(".")
        ):
            invalid = True
            continue
        origin = "https://" + host + (f":{port}" if port != 443 else "")
        if origin == SERVICE or origin in origins:
            continue
        if len(origins) == 4:
            invalid = True
            continue
        origins.append(origin)
    return origins, invalid


async def comparison_get(service, path):
    # A fresh client per GET also prevents an origin setting cookies for the next call.
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=5) as client:
        async with client.stream("GET", service + path, headers={
            "Accept": "application/json", "Accept-Encoding": "identity", "Cache-Control": "no-cache"
        }) as response:
            if response.status_code != 200:
                raise ValueError
            body = bytearray()
            async for chunk in response.aiter_raw():
                body.extend(chunk)
                if len(body) > 524288:
                    raise ValueError
            return json.loads(body)


async def comparison(service):
    try:
        async with asyncio.timeout(8):
            paths = service_directory.fixed(await comparison_get(service, "/info"))
            models = await comparison_get(service, paths[0])
            terms = await comparison_get(service, paths[1])
            result = parse_catalogue(models, terms, service)
            # No route, quote or authorization crosses into the assignment UI.
            for row in result["offers"]:
                del row["route"]
            return result
    except (httpx.HTTPError, OSError, KeyError, ValueError, TypeError, AttributeError,
            RecursionError, OverflowError):
        return dict(service=service, offers=[], unavailable=True)


async def metered_catalogue(service):
    async def read(path):
        try:
            async with asyncio.timeout(8):
                return await comparison_get(service, path)
        except (httpx.HTTPError, OSError, ValueError, RecursionError, OverflowError):
            return None

    try:
        paths = service_directory.metered(await read("/info"))
    except ValueError:
        return dict(service=service, rows=[], warning="Service directory unavailable or invalid.")
    docs = dict.fromkeys(paths)
    valid = {name: path for name, path in paths.items() if path}
    docs.update(zip(valid, await asyncio.gather(*(read(path) for path in valid.values()))))
    names = {(c.mint, c.unit, c.keyset): c.name for c in CREDITS.values()}
    return metered.catalogue(service, docs, names)
