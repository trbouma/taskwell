"""Public Clear402 rate snapshots. Nothing here opens an assignment or wallet."""
import json
import os
import re
from datetime import datetime, timezone
from http.client import HTTPSConnection, HTTPException
from urllib.parse import urlsplit

from . import metered, service_directory
from .graph import LIMIT, POLICY
from .offers import OFFERS

MAX_BYTES = 512 * 1024
NOTICE = (f"Comparison only · Sample of {LIMIT} Clear Brazil Inference Credits. "
          "Your balance stays private. Reopen Rates for a fresh snapshot.")


def origin(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"https://[a-zA-Z0-9][a-zA-Z0-9.-]*(?::[0-9]{1,5})?/?", value
    ) or urlsplit(value).port == 0:
        raise ValueError
    return value.rstrip("/").lower()


def public_get(service, path):
    # Direct GET only. No automatic redirects, cookies or ambient credentials.
    conn = HTTPSConnection(urlsplit(service).netloc, timeout=5)
    try:
        conn.request("GET", path, headers={"Accept": "application/json", "Cache-Control": "no-cache"})
        response = conn.getresponse()
        length = response.length
        if response.status != 200 or (length is not None and length > MAX_BYTES):
            raise OSError
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES or (length is not None and length != len(body)):
            raise ValueError
        result = json.loads(body)
        if not isinstance(result, dict):
            raise ValueError
        return result
    finally:
        conn.close()


def label(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 160 or not value.isprintable():
        raise ValueError
    return value


def amount(value, minimum=1):
    if type(value) is not int or not minimum <= value < 2**53:
        raise ValueError
    return value


def describe(service, model, offer, routes):
    unit, keyset = offer["unit"], offer["keyset"]
    mint = origin(offer["mint"])
    if (not isinstance(offer, dict) or offer["model"] != model or not re.fullmatch(r"cmu-[0-9a-f]{16}|sat", unit)
            or not re.fullmatch(r"[0-9a-f]{16}|[0-9a-f]{66}", keyset)
            or offer.get("operation", "chat") != "chat"
            or offer.get("payment_method", "cashu") != "cashu"
            or offer["paid_stub"] is not False):
        raise ValueError
    route = label(offer.get("route_id", unit))
    provider = label(offer.get("provider", "Ollama"))
    price = amount(offer["price"])
    name = label(offer.get("friendly_name") or unit)
    tender = price
    change = "Exact payment"
    if "change" in offer:
        terms = offer["change"]
        if not isinstance(terms, dict):
            raise ValueError
        tender = amount(terms["max_tender"], price)
        if not re.fullmatch(r"[0-9a-f]{64}", terms["quote"]):
            raise ValueError
        change = f"Change available · maximum tender {tender}"
        if unit == "sat":
            change += f" · mint fee cap {amount(terms['max_fee'], 0)} sats"
        elif terms.get("max_fee", 0) or terms.get("input_fee_ppk", 0):
            raise ValueError
    if "lightning_sats" in offer:
        change += f" · Lightning alternative {amount(offer['lightning_sats'])} sats (unsupported)"

    # Clear402 excludes sat bearer routes from the browser terms list.
    matches = [r for r in routes if r.get("route_id", r.get("unit")) == route]
    current = False
    if unit == "sat":
        reason = "Cashu sats unsupported · catalogue only"
    elif len(matches) != 1 or matches[0] != offer:
        reason = "Stale or missing terms · reopen Rates to check again"
    elif mint != POLICY.mint:
        reason = "Different mint"
    elif unit != POLICY.unit:
        reason = "Different credit unit"
    elif keyset != POLICY.keyset:
        reason = "Different keyset"
    else:
        calls = LIMIT // price
        reason = f"Same credits · up to {calls} calls at this rate"
        if tender < LIMIT:
            reason += " · smaller tender required"
        elif (service, route, model, price, provider) == (
            POLICY.gateway, POLICY.route, POLICY.model, POLICY.price, "openrouter"
        ) and "change" in offer:
            current = True
            reason = f"Matches Taskwell’s default · up to {calls} calls"

    approved = OFFERS.get(route)
    if approved and len(matches) == 1 and matches[0] == offer:
        p = approved.policy
        if ((service, model, provider.lower(), price, mint, unit, keyset) ==
                (p.gateway, p.model, approved.provider.lower(), p.price, p.mint, p.unit, p.keyset)
                and tender >= p.max_tender and "route_id" in offer):
            if p.change == "exact":
                reason = f"New balance · {approved.credits} · exact 1-credit tokens only"
            else:
                reason = "New balance · " + reason
        else:
            reason = "Comparison only · " + reason
    else:
        reason = "Comparison only · " + reason
    return dict(model=model, provider=provider, rate=f"{name} · {price} per call",
                reason=reason, current=current, payment=change,
                identity=f"{route} · {mint} · {unit} · {keyset}")


def catalogue(service):
    models_path, terms_path = service_directory.fixed(public_get(service, "/info"))
    models = public_get(service, models_path)
    terms = public_get(service, terms_path)
    routes = terms["routes"]
    if (models.get("object") != "list" or not isinstance(models["data"], list)
            or terms["preview"] is not False or not isinstance(routes, list)
            or not all(isinstance(r, dict) for r in routes) or len(routes) > 256):
        raise ValueError
    rows = []
    skipped = 0
    for item in models["data"]:
        if not isinstance(item, dict) or not isinstance(item.get("clear402"), list):
            skipped += 1
            continue
        for offer in item["clear402"]:
            if len(rows) + skipped >= 256:
                raise ValueError
            try:
                rows.append(describe(service, label(item["id"]), offer, routes))
            except (KeyError, ValueError, TypeError):
                skipped += 1
    rows.sort(key=lambda r: not r["current"])
    warning = f"Skipped {skipped} malformed or unsupported offers." if skipped else ""
    return dict(service=service, rows=rows, warning=warning or ("" if rows else "No offers."))


def metered_catalogue(service):
    paths = service_directory.metered(public_get(service, "/info"))
    documents = dict.fromkeys(paths)
    for operation, path in paths.items():
        if not path:
            continue
        try:
            documents[operation] = public_get(service, path)
        except (OSError, HTTPException, ValueError, RecursionError, OverflowError):
            continue
    return metered.catalogue(service, documents)


def discover(*, usage_based=False):
    configured = os.getenv("TASKWELL_DISCOVERY_ORIGINS", POLICY.gateway).split(",")
    results = []
    if len(configured) > 5:
        raise ValueError("Configure at most five Clear402 origins.")
    for value in dict.fromkeys(configured):
        try:
            service = origin(value.strip())
        except ValueError:
            results.append(dict(service="Invalid configuration", rows=[], warning="Use a bare HTTPS origin."))
            continue
        try:
            results.append(metered_catalogue(service) if usage_based else catalogue(service))
        except (OSError, HTTPException, ValueError, TypeError, KeyError, RecursionError, OverflowError):
            results.append(dict(service=service, rows=[], warning="Service unavailable or invalid catalogue."))
    if usage_based:
        return metered.snapshot(results)
    return dict(checked=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                notice=NOTICE, services=results)


def report(*, usage_based=False):
    try:
        snapshot = discover(usage_based=usage_based)
    except ValueError as exc:
        return str(exc)
    lines = [snapshot["notice"], snapshot["checked"]]
    for entry in snapshot["services"]:
        lines.extend(["", entry["service"]])
        if entry["warning"]:
            lines.append(entry["warning"])
        for row in entry["rows"]:
            lines.extend(["", f"{row['model']} via {row['provider']}", row["rate"],
                          row["reason"], row["payment"], row["identity"]])
    return "\n".join(lines)
