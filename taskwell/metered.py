"""Clear402 metered catalogue validation and whole-credit pricing."""
import hashlib
import json
import re
from datetime import datetime, timezone

NOTICE = ("Comparison only · No metered purchases. Sample cost uses 1,000 uncached input "
          "and 250 output tokens, rounded up once. Compare like credits only.")
SCALE = 1_000_000


def positive(value):
    if type(value) is not int or not 1 <= value < 2**53:
        raise ValueError
    return value


def label(value):
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value) > 160:
        raise ValueError
    return value


def rates(fields):
    """Validate the pricing version before using offer or saved receipt rates."""
    inputs = fields["input_per_million"]
    output = positive(fields["output_per_million"])
    usage = ["prompt_tokens", "completion_tokens"]
    if fields["pricing"] == "metered-v1":
        positive(inputs)
        if "cached_input_per_million" in fields:
            raise ValueError
        cached = None
    elif fields["pricing"] == "metered-v2":
        cached = fields["cached_input_per_million"]
        if (type(inputs) is not int or type(cached) is not int
                or not 0 <= cached <= inputs <= 999_999_999 or output > 999_999_999):
            raise ValueError
        usage.append("prompt_tokens_details.cached_tokens")
    else:
        raise ValueError
    if (fields["usage_fields"] != usage or positive(fields["denominator"]) != SCALE
            or fields["rounding"] != "ceil_total"):
        raise ValueError
    return inputs, cached, output


def charge(fields, inputs, outputs, cached):
    incoming, reuse, outgoing = rates(fields)
    if type(cached) is not int or not 0 <= cached <= inputs or (reuse is None and cached):
        raise ValueError
    weighted = (inputs - cached) * incoming + cached * (reuse or 0) + outputs * outgoing
    return (weighted + SCALE - 1) // SCALE


def describe(operation, offer, names, *, session=False):
    if not isinstance(offer, dict):
        raise ValueError
    fields = offer.copy()
    version = fields.pop("rate_version")
    expected = hashlib.sha256(json.dumps([fields], sort_keys=True).encode()).hexdigest()
    if version != expected or fields.get("paid_stub", False) is not False:
        raise ValueError
    incoming, cached, outgoing = rates(fields)
    output = positive(fields["output_limit"])
    if operation == "Coding":
        coding = fields["coding"]
        if (not isinstance(coding, dict) or positive(coding["version"]) != 1
                or coding["tools"] is not True or positive(coding["max_tokens"]) != output):
            raise ValueError
    elif "coding" in fields:
        raise ValueError
    mint, unit, keyset = (label(fields[k]) for k in ("mint", "unit", "keyset"))
    if (not re.fullmatch(r"https://[a-zA-Z0-9][a-zA-Z0-9.-]*(?::[0-9]{1,5})?", mint)
            or not re.fullmatch(r"cmu-[a-f0-9]{16}", unit)
            or not re.fullmatch(r"[a-f0-9]{16}|[a-f0-9]{66}", keyset)):
        raise ValueError
    name = label(fields.get("friendly_name") or unit)
    if names is not None:
        name = names[mint, unit, keyset]
    route = label(fields["route_id"])
    reading = (f"{incoming:,} input" if cached is None else
               f"{incoming:,} uncached input / {cached:,} cached input")
    tender = positive(fields["max_tender"])
    cap = positive(fields.get("max_charge_limit", tender))
    # A session model's output ceiling may exceed this credit's tender.
    # Keep the complete offer intact for rate_version verification above.
    if session:
        cap = min(cap, tender)
    if cap > tender:
        raise ValueError
    sample = charge(fields, 1000, 250, 0)
    example = f"Sample cost · {sample:,} " + ("credit" if sample == 1 else "credits")
    if output < 250 or sample > cap:
        example = "Sample exceeds published limits"
    return dict(operation=operation, model=label(fields["model"]), provider=label(fields["provider"]),
                mint=mint, unit=unit, keyset=keyset, route_id=route, rate_version=version,
                input_per_million=incoming, cached_input_per_million=cached, output_per_million=outgoing,
                max_tender=tender, max_charge_limit=cap, output_limit=output,
                rate=f"{operation} · {name} · {reading} / {outgoing:,} output credits per million tokens",
                reason=example, current=False,
                payment=f"Maximum per call {cap:,} credits · Maximum tender {tender:,} credits · Output limit {output:,} tokens",
                identity=f"{route} · {mint} · {unit} · {keyset} · Rate version {version}")


def catalogue(service, documents, names=None):
    rows, warnings = [], []
    for operation in ("Text", "Coding"):
        if operation not in documents:
            warnings.append(f"No metered {operation.lower()} offers.")
            continue
        doc = documents.get(operation)
        if (not isinstance(doc, dict) or doc.get("object") != "list"
                or not isinstance(doc.get("data"), list) or len(doc["data"]) > 256):
            warnings.append(f"{operation} rates unavailable.")
            continue
        skipped = 0
        for offer in doc["data"]:
            try:
                rows.append(describe(operation, offer, names))
            except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
                skipped += 1
        if skipped:
            warnings.append(f"{operation} · Skipped {skipped} unsupported or invalid offers.")
        if not doc["data"]:
            warnings.append(f"No metered {operation.lower()} offers.")
    return dict(service=service, rows=rows, warning=" ".join(warnings))


def snapshot(services):
    return dict(checked=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                notice=NOTICE, services=services)
