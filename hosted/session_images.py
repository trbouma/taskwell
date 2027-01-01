"""Fixed-price and metered Clear402 image purchases on the existing session journal."""
import asyncio
import base64
import hashlib
import json
import re
import secrets
import time
import xml.etree.ElementTree as ET

import httpx
from fastapi import HTTPException

import qwen
from credits import session_capacity

MODEL = "openrouter://openai/gpt-image-2"
POST = "/v1/images/generations"
PRICE = 5000
VECTOR_MODEL = "cheaperinference://recraft-v4"
VECTOR_CAP = 1000
SVG_LIMIT = 512 * 1024
SVG_TYPE = "image/svg+xml"
TOKENIZER_SHA256 = "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4"
MAX_BYTES = 6 * 1024 * 1024
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (1024).to_bytes(4, "big") * 2
HEX = re.compile("[0-9a-f]{64}")


def canonical(value):
    return json.dumps(value, sort_keys=True)


def verify_vector(offer):
    rate, tender = offer["output_per_million"], offer["max_tender"]
    if (type(rate) is not int or not 1 <= rate <= 999999999
            or type(tender) is not int or not VECTOR_CAP <= tender <= 100000):
        raise ValueError
    expected = dict(mint=qwen.MINT, unit=qwen.UNIT, keyset_id=qwen.KEYSET,
                    provider="cheaperinference", model=VECTOR_MODEL, n=1, style="vector_illustration",
                    output_format="svg", response_format="b64_json", pricing="metered-svg-v1",
                    max_charge=VECTOR_CAP, output_per_million=rate, denominator=1000000,
                    rounding="ceil_total", max_tender=tender, tokenizer="qwen3",
                    tokenizer_sha256=TOKENIZER_SHA256, token_basis="delivered_svg_utf8",
                    add_special_tokens=False, max_bytes=SVG_LIMIT, download_seconds=86400,
                    max_prompt_chars=1500)
    return verified_version(offer, expected)


def verify(offer):
    tender = offer["max_tender"]
    if type(tender) is not int or not PRICE <= tender <= 100000:
        raise ValueError
    expected = dict(mint=qwen.MINT, unit=qwen.UNIT, keyset_id=qwen.KEYSET,
                    provider="openrouter", model=MODEL, n=1, size="1024x1024",
                    output_format="png", response_format="b64_json", quality="low",
                    max_prompt_chars=1500, download_seconds=86400, price=PRICE, max_tender=tender)
    if "price" not in offer:
        rate = offer["output_per_million"]
        if type(rate) is not int or not 1 <= rate <= 999999999:
            raise ValueError
        expected.update(pricing="metered-v2", input_per_million=0, cached_input_per_million=0,
                        output_per_million=rate, max_charge=expected.pop("price"),
                        denominator=1000000, rounding="ceil_total")
    return verified_version(offer, expected)


def verified_version(offer, expected):
    version = hashlib.sha256(canonical(["session-image-v1", expected]).encode()).hexdigest()
    expected["rate_version"] = version
    if canonical(offer) != canonical(expected):
        raise ValueError
    return expected


async def discover(client, read, available, *, vector=False):
    threshold = VECTOR_CAP if vector else PRICE
    if available < threshold:
        return None
    path = "/v1/images/models" + ("?format=svg" if vector else "")
    try:
        data = await asyncio.wait_for(read(client, path), timeout=2)
        if data["object"] != "list":
            return None
        entry, = data["data"]
        terms = verify_vector(entry) if vector else verify(entry)
        if available <= session_capacity(qwen.CREDIT, terms["max_tender"]):
            return terms
    except (TimeoutError, httpx.HTTPError, HTTPException, ValueError, KeyError, TypeError, RecursionError):
        # Optional catalogue failures must not invalidate the chat catalogue.
        pass
    return None


def expected_charge(offer, receipt):
    if "price" in offer:
        if "usage" in receipt:
            raise ValueError
        return offer["price"]
    usage = receipt["usage"]
    if offer["model"] == VECTOR_MODEL:
        count = usage["svg_tokens"]
        if set(usage) != {"svg_tokens"} or type(count) is not int or not 1 <= count <= SVG_LIMIT:
            raise ValueError
        return min(offer["max_charge"], (count * offer["output_per_million"] + 999999) // 1000000)
    if set(usage) != {"prompt_tokens", "completion_tokens", "total_tokens"}:
        raise ValueError
    i, o = usage["prompt_tokens"], usage["completion_tokens"]
    if (not all(type(n) is int for n in usage.values()) or not 0 <= i <= 1048576
            or not 1 <= o <= 1048576 or i + o != usage["total_tokens"]):
        raise ValueError
    return min(offer["max_charge"], (o * offer["output_per_million"] + 999999) // 1000000)


def validate_svg(raw):
    # Only accept the inert, path-only Clear402 profile. Preserve exact bytes for the receipt.
    text = raw.decode("utf-8")
    if not text.lstrip().startswith("<svg") or any(x in text for x in ("<!", "<?", "\x00")):
        raise ValueError
    try:
        root = ET.fromstring(text)
    except ET.ParseError as error:
        raise ValueError from error
    ns = "{http://www.w3.org/2000/svg}"
    if (root.tag != ns + "svg" or (root.text or "").strip()
            or set(root.attrib) - {"version", "width", "height", "viewBox", "style", "preserveAspectRatio"}
            or root.get("style", "").replace(" ", "") not in ("", "display:block", "display:block;")
            or root.get("width") != "1024" or root.get("height") != "1024"
            or not re.fullmatch(r"0 0 [1-9][0-9]{0,4} [1-9][0-9]{0,4}", root.get("viewBox", ""))):
        raise ValueError
    paths = 0
    for node in root:
        if (node.tail or "").strip() or (node.text or "").strip():
            raise ValueError
        if node.tag == ns + "metadata":
            manifest, = node
            if (node.attrib or manifest.tag != "{http://c2pa.org/manifest}manifest"
                    or manifest.attrib or len(manifest) or (manifest.tail or "").strip()
                    or not re.fullmatch(r"[A-Za-z0-9+/=\s]+", manifest.text or "")):
                raise ValueError
            continue
        if (node.tag != ns + "path" or len(node)
                or set(node.attrib) - {"d", "fill", "transform", "fill-rule"}
                or node.get("fill-rule", "nonzero") not in ("nonzero", "evenodd")
                or not re.fullmatch(r"#[0-9a-fA-F]{6}|rgb\([0-9 ,]+\)", node.get("fill", "#000000"))
                or not re.fullmatch(r"translate\([-0-9., ]+\)", node.get("transform", "translate(0,0)"))
                or not re.fullmatch(r"[Mm][0-9., +\-MmLlHhVvCcSsQqTtAaZzEe]+", node.get("d", ""))):
            raise ValueError
        paths += 1
    if not paths:
        raise ValueError


def purchase(client, headers, job):
    offer = job["terms"]["image"]
    vector = offer["model"] == VECTOR_MODEL
    limit = SVG_LIMIT if vector else MAX_BYTES
    from balances import unique
    with client.stream("POST", POST, headers=headers, json=job["payload"]) as response:
        raw = bytearray()
        for part in response.iter_bytes(chunk_size=65536):
            raw.extend(part)
            if len(raw) > 4 * limit // 3 + 65536:
                raise ValueError
        body = json.loads(raw, object_pairs_hook=unique)
        status = response.status_code
    if status != 200:
        code = body["error"]["code"]
        if (status, code) in {(502, "image_generation_failed"), (502, "image_invalid_usage"), (504, "image_timeout"),
                              (409, "purchase_not_charged")}:
            return None, code
        if not job.get("replaying") and (status, code) in {
            (409, "stale_image_price"), (409, "images_paused"), (429, "image_busy"),
            (402, "insufficient_credits"), (409, "tender_limit_exceeded"),
            (409, "purchase_pending"), (409, "topup_pending"), (409, "purchase_busy"),
            (401, "invalid_api_key"), (403, "unsupported_credit"), (400, "invalid_request"),
        }:
            return None, code
        if (status, code) != (410, "image_expired"):
            raise ValueError

    receipt = body["receipt"]
    charge = expected_charge(offer, receipt)
    fields = {"id", "created", "expires_at", "terms", "charged", "remaining", "sha256"}
    if "price" not in offer:
        fields.add("usage")
    if (set(receipt) != fields
            or canonical(receipt["terms"]) != canonical(offer)
            or not all(type(receipt[k]) is int for k in ("created", "expires_at", "charged", "remaining"))
            or receipt["charged"] != charge or not 0 <= receipt["remaining"] <= session_capacity(qwen.CREDIT, offer["max_tender"]) - charge
            or not 0 < receipt["created"] <= time.time() + 300
            or (status == 410 and receipt["expires_at"] > time.time() + 300)
            or receipt["expires_at"] != receipt["created"] + offer["download_seconds"]
            or not HEX.fullmatch(receipt["id"]) or not HEX.fullmatch(receipt["sha256"])):
        raise ValueError
    if status == 410:
        return dict(receipt=receipt, raw=None), None
    item, = body["data"]
    raw = base64.b64decode(item["b64_json"], validate=True)
    if (item["media_type"] != (SVG_TYPE if vector else "image/png") or len(raw) > limit
            or hashlib.sha256(raw).hexdigest() != receipt["sha256"]):
        raise ValueError
    if vector:
        validate_svg(raw)
    elif not raw.startswith(PNG_HEADER) or not raw.endswith(b"\0\0\0\0IEND\xaeB\x60\x82"):
        raise ValueError
    return dict(receipt=receipt, raw=raw), None


def store(db, vault, owner, reports, image):
    """Commit encrypted bytes with history. Prune expired and evicted files."""
    db.execute("""CREATE TABLE IF NOT EXISTS taskwell_images (
        owner BLOB, report TEXT, expires INTEGER, sealed BLOB,
        PRIMARY KEY(owner, report))""")
    db.execute("DELETE FROM taskwell_images WHERE expires<=?", (int(time.time()),))
    kept = {r["id"] for r in reports if "image" in r or "attachment" in r}
    for (saved,) in db.execute("SELECT report FROM taskwell_images WHERE owner=?", (owner,)).fetchall():
        if saved not in kept:
            db.execute("DELETE FROM taskwell_images WHERE owner=? AND report=?", (owner, saved))
    # Report attachments have no independent deadline and leave with their version.
    expiry = image["receipt"]["expires_at"] if image and "image" in reports[0] else None
    if image and image["raw"] and (expiry is None or expiry > time.time()):
        report = reports[0]["id"]
        nonce = secrets.token_bytes(12)
        sealed = nonce + vault.cipher.encrypt(nonce, image["raw"], owner + report.encode())
        db.execute("INSERT INTO taskwell_images VALUES (?,?,?,?)",
                   (owner, report, expiry, sealed))


def retrieve(db, vault, owner, report):
    state = vault.read_key(db, owner)
    receipt = next((r.get("image") or r.get("attachment") for r in state.get("reports", [])
                    if r["id"] == report), None)
    if not receipt:
        raise HTTPException(404)
    if "expires_at" in receipt and receipt["expires_at"] <= time.time():
        db.execute("PRAGMA secure_delete=ON")
        db.execute("DELETE FROM taskwell_images WHERE expires<=?", (int(time.time()),))
        db.commit()
        raise HTTPException(410)
    row = db.execute("SELECT sealed FROM taskwell_images WHERE owner=? AND report=?",
                     (owner, report)).fetchone()
    if not row:
        raise HTTPException(410)
    raw = row[0]
    data = vault.cipher.decrypt(raw[:12], raw[12:], owner + report.encode())
    if hashlib.sha256(data).hexdigest() != receipt["sha256"]:
        raise HTTPException(503)
    return data, SVG_TYPE if receipt.get("terms", {}).get("model") == VECTOR_MODEL else "image/png"
