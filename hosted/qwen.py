"""One metered answer per assignment. Only the encrypted vault holds bearer state."""

import hashlib
import json
import re
import secrets
import time
from http.client import HTTPSConnection
from urllib.parse import urlsplit

import metered
import service_directory
from change_refresh import GATEWAY, KEYSET, MINT, REFRESH, UNIT, funding_offer, identity
from credits import CREDITS, DEFAULT_LIMIT, INFERENCE_LIMIT, fetch, inspect_token
from vault import Conflict, record_charge, save_report
from vendor.clear402.protocol import decode, positive, request, require

MODEL = "openrouter://qwen/qwen3-coder"
ROUTE = "metered-openrouter-qwen3-coder"
MISTRAL_MODEL = "openrouter://mistralai/mistral-small-3.2-24b-instruct"
MISTRAL_ROUTE = "metered-openrouter-mistral-small"
MISTRAL_OUTPUT = 4096
LOCAL_ROUTE = "metered-boumster-qwen25-coder-7b"
LOCAL_MODEL = "qwen2.5-coder:7b"
# The output profile determines the input bound of the signed quote.
LOCAL_CONTEXTS = {512: 2048, 2048: 8192}
CHAT_LIMITS = {MISTRAL_MODEL: MISTRAL_OUTPUT, LOCAL_MODEL: max(LOCAL_CONTEXTS)}
# Clear402 conversation.messages prepends this text before binding the quote.
# A gateway change must fail the unpaid check until the new digest is verified.
CHAT_SYSTEM = (
    "Answer briefly. This is Clear402. Each question requires payment in Clear Mint Notes "
    "accepted by Acorn after HTTP 402. Repeating the same paid request returns the saved response."
)
MODELS = {ROUTE: MODEL, MISTRAL_ROUTE: MISTRAL_MODEL, LOCAL_ROUTE: LOCAL_MODEL}
ROUTES = {model: route for route, model in MODELS.items()}
CHAT = "/v1/chat/completions?route="
CANCEL = "/v1/payments/cancel?route="
(CREDIT,) = (c for c in CREDITS.values() if identity(c) == (MINT, UNIT, KEYSET))
PASS = "pass-through"
MODE = "X-Clear402-Metering"
QUOTE = "X-Clear402-Metered"
CALL_LIMIT = 10_000
OUTPUT = 16_384
MIN_OUTPUT = 512
FAILURES = {
    502: {"coding_output_limit", "coding_invalid_response", "provider_unavailable"},
    504: {"coding_timeout"},
    409: {"purchase_cancelled"},
}


class RevisionTooLong(Exception):
    """The full prior result cannot fit the gateway conversation."""


class CodingFailure(Exception):
    """Only expose known gateway codes and bounded token counts."""

    def __init__(self, response):
        code = response.getheader("X-Clear402-Failure")
        self.code = code if code in FAILURES.get(response.status, ()) else "gateway_error"
        super().__init__(self.code)
        self.counts = {}
        for label in ("Limit", "Input", "Output"):
            value = response.getheader("X-Clear402-Coding-" + label)
            if value and re.fullmatch(r"[0-9]{1,7}", value) and int(value) <= 1_048_576:
                self.counts[label.lower()] = int(value)


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def digest(*parts):
    return sha(json.dumps(parts, sort_keys=True))


def check_rates(offer, route=ROUTE):
    chat = MODELS[route] in CHAT_LIMITS
    row = metered.describe("Text" if chat else "Coding", offer, {(MINT, UNIT, KEYSET): CREDIT.name})
    require(
        row["model"] == MODELS[route]
        and row["route_id"] == route
        and row["provider"] == ("ollama" if route == LOCAL_ROUTE else "openrouter")
        and (offer["pricing"] == "metered-v2"
             or row["input_per_million"] == row["output_per_million"] == metered.SCALE)
        and row["max_tender"] >= DEFAULT_LIMIT
        and row["max_charge_limit"] >= DEFAULT_LIMIT
        and row["output_limit"] >= MIN_OUTPUT
        and positive(offer["prompt_overhead"])
    )
    if chat:
        require(offer["pricing"] == "metered-v2"
                and row["input_per_million"] == row["cached_input_per_million"] == 0
                and (row["output_per_million"] == metered.SCALE
                     or (route == LOCAL_ROUTE and row["output_limit"] == 2048
                         and row["output_per_million"] == 500_000))
                and row["output_limit"] <= CHAT_LIMITS[row["model"]])
        if route == LOCAL_ROUTE:
            require(offer["prompt_overhead"] == 256 and "coding" not in offer
                    and row["output_limit"] in LOCAL_CONTEXTS)
    return row["rate_version"]


def rate_fields(offer):
    return {k: offer[k] for k in (
        "pricing", "input_per_million", "cached_input_per_million", "output_per_million"
    ) if k in offer}


def discover(route=ROUTE):
    paths = service_directory.metered(fetch("/info"))
    path = paths.get("Text" if MODELS[route] in CHAT_LIMITS else "Coding")
    require(bool(path))
    data = fetch(path)
    require(data["object"] == "list" and isinstance(data["data"], list) and len(data["data"]) <= 256)
    (offer,) = (r for r in data["data"] if isinstance(r, dict) and r.get("route_id") == route)
    return {
        "model": MODELS[route],
        "route": route,
        "provider": "ollama" if route == LOCAL_ROUTE else "openrouter",
        "credit": CREDIT.id,
        "rate_version": check_rates(offer, route),
        **rate_fields(offer),
        "max_charge": min(CALL_LIMIT, offer.get("max_charge_limit", offer["max_tender"])),
        "max_tender": min(INFERENCE_LIMIT, offer["max_tender"]),
        "output_limit": min(OUTPUT, offer["output_limit"]),
        "metered": True,
        "enabled": True,
    }


def validate_wizard(data):
    for field, limit in (("wizard", 200), ("instruction", 256)):
        text = data[field]
        if (not isinstance(text, str) or not text.strip() or len(text) > limit
                or not text.isprintable() or re.search(r"cashu[ab]|(?:sk|rk)-[a-f0-9]{64}", text, re.I)):
            raise ValueError


def validate(data):
    title = data["title"]
    # New tasks include the wizard guidance. Revisions carry just the user text.
    limit = 1000 if data["route"] == LOCAL_ROUTE else 2000
    if "parent" not in data:
        limit += 160
    if (
        data["credit"] != CREDIT.id
        or data["route"] not in tuple(MODELS)
        or (data["route"] != ROUTE and data["mode"] != "standard")
        or data["mode"] not in ("standard", PASS)
        or ("parent" in data and (data["mode"] != "standard"
                                 or not re.fullmatch("[a-f0-9]{32}", data["parent"])))
        or not isinstance(title, str)
        or not title.strip()
        or not title.isprintable()
        or len(title) > limit
        or re.search("cashu[AB]", title, re.IGNORECASE)
        or not positive(data["cap"])
        or data["cap"] > CALL_LIMIT
        or not re.fullmatch("[a-f0-9]{64}", data["rate_version"])
    ):
        raise ValueError


def revision(state, data, model, *, provider=None, explicit_target=False):
    # Resolve only inside this owner's saved history. Never accept
    # client-supplied history, prices from the old purchase or recovery data.
    reports = {r["id"]: r for r in state.get("reports", [])}
    provider = provider or ("ollama" if model == LOCAL_MODEL else "openrouter")
    parent = reports.get(data["parent"])
    if state.get("deposit") or not parent or parent["status"] != "complete":
        raise Conflict
    if not explicit_target and (not parent.get("mode") or parent["model"] != model
                                or parent["provider"] != provider or len(parent["answers"]) != 1):
        raise Conflict
    # Legacy fixed-price results can also include drafts and a plan.
    finals = [a["answer"] for a in parent["answers"] if a["step"] == "Final"]
    if len(finals) != 1:
        raise Conflict
    root = parent.get("root", parent["id"])
    original = reports.get(root, parent)
    question = original["title"]
    answer = finals[0]
    if not answer.strip() or (model in CHAT_LIMITS and len(question) + len(answer) > 6000):
        raise RevisionTooLong
    messages = [
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer},
        {"role": "user", "content": "Revise the previous result. Return the complete updated result in the same format. "
         "No external actions. Requested change: " + data["title"].strip()},
    ]
    link = {"parent": parent["id"], "root": root}
    if "parent_store" in data:
        link.update(parent_store=data["parent_store"], root_store=parent.get("root_store", data["parent_store"]))
    elif "root_store" in parent:
        link["root_store"] = parent["root_store"]
    return link, messages


def reserve(state, data, history=None):
    validate(data)
    if not state["tokens"]:
        raise Conflict
    model = MODELS[data["route"]]
    maximum = CHAT_LIMITS.get(model, OUTPUT)
    output = data.get("output_limit", maximum)
    require(positive(output) and MIN_OUTPUT <= output <= maximum)
    item = max(state["tokens"], key=lambda t: t["amount"])
    amount, _ = inspect_token(item["token"], CREDIT)
    if amount != item["amount"] or data["cap"] > amount:
        raise Conflict
    link = {}
    if "parent" in data:
        if history is None:
            link, messages = revision(state, data, model)
        else:
            link, messages = revision(history, data, model, explicit_target=True)
            link["wizard"] = data["wizard"]
            messages[-1]["content"] += (
                " Use this Wizard guidance in place of any earlier Wizard defaults. " + data["instruction"])
    else:
        messages = [{"role": "user", "content": data["title"] + "\nGive one concise answer. No external actions."}]
    if model == LOCAL_MODEL:
        # Reject a long revision before moving a Credit Key into the journal.
        bound = 256 + len(CHAT_SYSTEM.encode()) + sum(len(m["content"].encode()) for m in messages)
        require(output in LOCAL_CONTEXTS)
        if bound >= LOCAL_CONTEXTS[output]:
            raise RevisionTooLong
    payload = {
        "model": model,
        **({"max_tokens": output} if model == MODEL else {}),
        "messages": messages,
    }
    if link and model == MODEL and len(json.dumps(payload, ensure_ascii=False, separators=(",", ":"))) > 65536:
        raise RevisionTooLong
    state["tokens"].remove(item)
    return {
        **link,
        "id": secrets.token_hex(16),
        "title": data["title"],
        "model": model,
        "provider": "ollama" if model == LOCAL_MODEL else "openrouter",
        "cap": data["cap"],
        "reserved": amount,
        "status": "running",
        "mode": data["mode"],
        "rate_version": data["rate_version"],
        "charged": 0,
        "answers": [],
        "meter": {
            "phase": "quote",
            "token": item["token"],
            "body": dict(payload, max_charge=data["cap"]),
        },
    }


def mode_headers(job):
    return {MODE: PASS} if job["mode"] == PASS else {}


def post(body, headers, *, unpaid=False):
    # The fixed-price SDK reads just the 402 header. Metered quotes also bind
    # the request and rates in the JSON body and need a longer coding timeout.
    conn = HTTPSConnection(urlsplit(GATEWAY).netloc, timeout=10 if unpaid else 270)
    try:
        conn.request(
            "POST", CHAT + ROUTES[body["model"]], json.dumps(body).encode(), {"Content-Type": "application/json", **headers}
        )
        response = conn.getresponse()
        if response.status != (402 if unpaid else 200):
            raise CodingFailure(response)
        size = response.length
        raw = response.read(1_048_577)
        require(len(raw) <= 1_048_576 and (size is None or size == len(raw)))
        data = json.loads(raw)
        return (response.getheader("X-Cashu"), data) if unpaid else data
    finally:
        conn.close()


def prepare(job):
    m = job["meter"]
    funding = funding_offer(fetch("/info"), CREDIT)
    window = funding["recovery_seconds"]
    refresh_limit = funding.get("max_refresh_amount", funding["max_amount"])
    require(
        funding["refresh"] == REFRESH
        and positive(window)
        and window <= 86400
        and positive(refresh_limit)
        and refresh_limit >= job["reserved"] - 1
    )
    header, data = post(m["body"], mode_headers(job), unpaid=True)
    challenge = decode(header, "creqA")
    require(positive(challenge["a"]) and challenge == {"a": job["cap"], "u": UNIT, "m": [MINT]})
    terms, quote = data["terms"], data["quote"]
    expiry = terms["expires_at"]
    require(
        positive(expiry)
        and time.time() < expiry <= time.time() + 330
        and re.fullmatch(str(expiry) + r"\.[a-f0-9]{64}", quote)
    )
    offer = dict(terms)
    fields = ["max_charge", "max_tokens", "expires_at", "request_digest"]
    fields.append("metering_mode" if job["mode"] == PASS else "input_bound")
    for key in fields:
        offer.pop(key)
    model = m["body"]["model"]
    require(check_rates(offer, ROUTES[model]) == job["rate_version"])
    require(job["cap"] <= min(CALL_LIMIT, offer.get("max_charge_limit", offer["max_tender"]))
            and job["reserved"] <= min(INFERENCE_LIMIT, offer["max_tender"]))
    payload = dict(m["body"])
    cap = payload.pop("max_charge")
    # Replay the saved request exactly, including pre-upgrade 512-token quotes.
    require(job.get("model", model) == model and cap == job["cap"])
    chat = model in CHAT_LIMITS
    if chat:
        require(job["mode"] == "standard")
        canonical = [{"role": "system", "content": CHAT_SYSTEM}, *payload["messages"]]
        output = offer["output_limit"]
    else:
        canonical = payload
        output = payload["max_tokens"]
    require(positive(output) and output <= min(OUTPUT, offer["output_limit"]))
    expected = dict(offer, request_digest=digest(canonical), max_charge=cap, expires_at=expiry)
    if job["mode"] == PASS:
        expected.update(metering_mode=PASS, max_tokens=output)
    else:
        if chat:
            size = sum(len(message["content"].encode()) for message in canonical)
        else:
            size = len(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())
        bound = offer["prompt_overhead"] + size
        if model == LOCAL_MODEL:
            output = min(output, LOCAL_CONTEXTS[output] - bound)
            require(output > 0)
        # Budget for a cache miss. Actual cache reads are known only at settlement.
        remaining = cap * metered.SCALE - bound * offer["input_per_million"]
        available = remaining // offer["output_per_million"]
        require(available > 0)
        expected.update(input_bound=bound, max_tokens=min(output, available))
    require(digest(expected) == digest(terms))
    return {
        "phase": "pay",
        "quote": quote,
        "terms": terms,
        "key": secrets.token_hex(32),
        "window": window,
    }


def headers(job):
    m = job["meter"]
    return {**mode_headers(job), QUOTE: m["quote"], "X-Cashu": m["token"], "Idempotency-Key": m["key"]}


def receipt(job, result):
    m = job["meter"]
    terms = m["terms"]
    payload = dict(m["body"])
    cap = payload.pop("max_charge")
    operation = digest(
        "metered-v1" if job["model"] in CHAT_LIMITS else "metered-coding-v1",
        sha(m["key"]),
        sha(m["token"]),
        m["quote"],
        json.dumps(payload, sort_keys=True),
        cap,
    )
    require(
        result["id"] == "chatcmpl-" + operation[:32]
        and result["model"] == job["model"] == payload["model"]
        and result["object"] == "chat.completion"
        and result["settlement"] == "settled"
        and digest(result["metering"]) == digest(terms)
    )
    (choice,) = result["choices"]
    msg = choice["message"]
    text = msg["content"]
    require(
        choice["finish_reason"] == "stop"
        and msg["role"] == "assistant"
        and not msg.get("tool_calls")
        and not msg.get("function_call")
        and isinstance(text, str)
        and text.strip()
    )
    text = re.sub(r"cashu[AB][A-Za-z0-9_-]{40,}={0,2}", "[token omitted]", text)
    usage = result["usage"]
    i, o = usage["prompt_tokens"], usage["completion_tokens"]
    require(
        positive(i)
        and positive(o)
        and i <= terms.get("input_bound", 1048576)
        and o <= terms["max_tokens"]
        and positive(usage["total_tokens"])
        and usage["total_tokens"] == i + o
    )
    cached = (usage["prompt_tokens_details"]["cached_tokens"]
              if terms["pricing"] == "metered-v2" else 0)
    charge = metered.charge(terms, i, o, cached)
    if job["mode"] == PASS:
        charge = min(charge, cap)
    change = job["reserved"] - charge
    pay = result["payment"]
    expected = {
        "mint": MINT,
        "unit": UNIT,
        "keyset": KEYSET,
        "received": job["reserved"],
        "charged": charge,
        "change": change,
    }
    if change:
        expected["change_token"] = pay["change_token"]
    require(0 < charge <= cap and digest(pay) == digest(expected))
    return {
        "step": "Final",
        "answer": text,
        "input_tokens": i,
        "rates": rate_fields(terms),
        **({"cached_tokens": cached} if terms["pricing"] == "metered-v2" else {}),
        "output_tokens": o,
        "charged": charge,
    }, change


def finish(state, job, status):
    report = {
        k: job[k]
        for k in (
            "id",
            "title",
            "model",
            "provider",
            "cap",
            "mode",
            "rate_version",
            "answers",
            "charged",
        )
    }
    if "parent" in job:
        report.update({k: job[k] for k in ("parent", "root", "parent_store", "root_store", "wizard") if k in job})
    report["status"] = status
    save_report(state, report)
    state.pop("assignment")


def cancel(journal, state):
    job = state["assignment"]
    m = job["meter"]
    require(m["phase"] == "pay")
    binding = digest("cancel-metered-v1", sha(m["key"]), sha(m["token"]), m["quote"])
    path = CANCEL + ROUTES[job["model"]]
    result = request(GATEWAY, path, body={}, headers=headers(job))
    if digest(result) != digest({"status": "cancelled", "charged": 0, "binding": binding}):
        raise Conflict
    release(journal, job, "cancelled")
    return {"id": job["id"]}


def release(journal, job, status):
    with journal.edit() as (_, state):
        if state["assignment"] != job:
            raise Conflict
        state["tokens"].append({"amount": job["reserved"], "token": job["meter"]["token"]})
        finish(state, job, status)


def run(journal):
    job = journal.current()
    if job["meter"]["phase"] == "quote":
        try:
            prepared = prepare(job)
        except Exception:  # noqa: BLE001 - never expose transport errors or prompt data.
            # Only the unpaid request has left the process.
            release(journal, job, "stopped")
            return
        with journal.edit() as (_, state):
            state["assignment"]["meter"].update(prepared)
        job = journal.current()
    try:
        m = job["meter"]
        if m["phase"] == "pay":
            result = post(m["body"], headers(job))
            answer, amount = receipt(job, result)
            with journal.edit() as (db, state):
                live = state["assignment"]
                live["answers"].append(answer)
                live["charged"] = answer["charged"]
                record_charge(state, live, answer["charged"])
                if not amount:
                    finish(state, live, "complete")
                    return
                token = result["payment"]["change_token"]
                journal.vault.register_proofs(db, CREDIT, checked(token, amount))
                live.update(
                    reserved=amount,
                    meter={
                        "phase": "refresh",
                        "token": token,
                        "key": secrets.token_hex(32),
                        "deadline": int(time.time()) + m["window"],
                    },
                )
            job = journal.current()
        m = job["meter"]
        require(m["phase"] == "refresh" and time.time() < m["deadline"])
        result = request(
            GATEWAY, REFRESH, body={"token": m["token"]}, headers={"Idempotency-Key": m["key"]}
        )
        amount = job["reserved"]
        require(
            (result["mint"], result["unit"], result["keyset_id"]) == identity(CREDIT)
            and positive(result["amount"])
            and result["amount"] == amount
        )
        token = result["token"]
        with journal.edit() as (db, state):
            journal.vault.deposit(db, CREDIT, state["tokens"], token, amount, checked(token, amount))
            finish(state, state["assignment"], "complete")
    except Exception as exc:  # All ambiguous outcomes must remain reserved.
        # Never free a tender on a failed response or retry a settled purchase.
        with journal.edit() as (_, state):
            live = state["assignment"]
            if live["meter"]["phase"] == "pay":
                if isinstance(exc, CodingFailure):
                    live["failure"] = exc.code
                    live["counts"] = exc.counts
                else:
                    live["failure"] = "request_timeout" if isinstance(exc, TimeoutError) else "unconfirmed"
            live["status"] = (
                "review"
                if (live["meter"]["phase"] == "refresh" and time.time() >= live["meter"]["deadline"])
                else "pending"
            )


def checked(token, amount):
    value, proofs = inspect_token(token, CREDIT)
    require(value == amount)
    return proofs
