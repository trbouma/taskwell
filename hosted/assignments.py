"""One bounded, explicitly approved writing assignment per hosted credit balance."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from copy import deepcopy
from dataclasses import asdict
import fcntl
import hashlib
import json
import re
import secrets
from threading import BoundedSemaphore

import qwen
from credits import CREDITS, SERVICE, INFERENCE_LIMIT, inspect_token
from vault import Conflict, record_charge, save_report, can_cancel
from vendor.clear402 import protocol
from change_refresh import GatewayChange, identity
from vendor.clear402.client import FundedClient as SDKClient, PaymentPending, ReviewRequired
from vendor.clear402.protocol import Policy, PolicyError


class FundedClient(GatewayChange, SDKClient):
    wire = protocol
    approved_credits = frozenset(identity(c) for c in CREDITS.values())


# Discovery can narrow these choices, never authorize another route.
# Unit, provider, model, original tender limit, price per call.
# A unit as the lookup key denotes the unnamed default for that mint and unit.
MISTRAL = "openrouter://mistralai/mistral-small-3.2-24b-instruct"
DEEPSEEK = "numes://deepseek/deepseek-v4.1-flash:free"
RESEARCH = "inference-sonar-pro"
SONAR = "openrouter://perplexity/sonar-pro"
ROUTES = {
    RESEARCH: ("cmu-008057f10479383f", "openrouter", SONAR, INFERENCE_LIMIT, 1),
    "inference-mistral": ("cmu-008057f10479383f", "openrouter", MISTRAL, 1000, 1),
    "inference-deepseek": ("cmu-008057f10479383f", "numes", DEEPSEEK, 1000, 1),
    "inference-numes-mistral-24b": ("cmu-008057f10479383f", "numes-btc",
                                    "numes-btc://mistralai/mistral-small-24b-instruct-2501", 1000, 1),
    "inference-numes-llama-8b": ("cmu-008057f10479383f", "numes-btc",
                                 "numes-btc://meta-llama/llama-3.1-8b-instruct", 1000, 1),
    "brazil-deepseek": ("cmu-0021d2d6267eec95", "numes", DEEPSEEK, 1, 1),
    "imagineif-gemma": ("cmu-00edb0f368474cc2", "ollama", "gemma3:1b", 1, 1),
    "imagineif-gemini": ("cmu-00edb0f368474cc2", "openrouter",
                          "openrouter://google/gemini-2.5-flash-lite", 1000, 2),
    "cmu-00edb0f368474cc2": ("cmu-00edb0f368474cc2", "openrouter",
                             "openrouter://openai/gpt-4.1-nano", 1000, 1),
    "cmu-0021d2d6267eec95": ("cmu-0021d2d6267eec95", "openrouter", MISTRAL, 1000, 1),
    **{unit: (unit, "ollama", "gemma3:1b", 1000, 1) for unit in (
        "cmu-00e2540cd47e5c91", "cmu-000051c14ceac8ee", "cmu-0026af866936b7f9")},
}
POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="assign")
SLOTS = BoundedSemaphore(4)


def valid_tender(route, amount):
    return amount == ROUTES[route][3] or (route != RESEARCH and amount == 1000)


def policy_for(route, credit, *, tender=None):
    # Original clients and interrupted purchases keep their exact-payment
    # policy unless the larger tender was explicitly reviewed.
    unit, provider, model, original, price = ROUTES[route]
    if tender is None:
        tender = original
    if type(tender) is not int or not valid_tender(route, tender):
        raise Conflict
    if credit.unit != unit or sum(c.unit == unit for c in CREDITS.values()) != 1:
        raise Conflict
    return Policy(gateway=SERVICE, route=route, model=model, provider=provider, mint=credit.mint,
                  unit=unit, keyset=credit.keyset, price=price, max_tender=tender,
                  change="mint" if tender > 1 else "exact")


def approved(row):
    if row["route"] not in ROUTES or row["credit"] not in CREDITS:
        return False
    unit, provider, model, _, price = ROUTES[row["route"]]
    return (CREDITS[row["credit"]].unit == unit and row["provider"] == provider
            and row["model"] == model and row["price"] == price
            and valid_tender(row["route"], row["max_tender"] or 1))


def validate(data):
    title = data["title"]
    if (not isinstance(title, str) or not title.strip() or not title.isprintable()
            or len(title) > 320 or re.search("cashu[AB]", title, re.I)
            or type(data["cap"]) is not int or not 1 <= data["cap"] <= 6
            or data["route"] not in ROUTES):
        raise ValueError
    price = ROUTES[data["route"]][4]
    if data["route"] == RESEARCH and (data["cap"] != price or data.get("max_tender") != INFERENCE_LIMIT):
        raise ValueError
    if (data["cap"] % price or type(data.get("price", 1)) is not int
            or data.get("price", 1) != price):
        raise ValueError


def plan(answer, slots):
    try:
        steps = json.loads(answer.strip().removeprefix("\x60\x60\x60json").removesuffix("\x60\x60\x60"))
        if (isinstance(steps, list) and 1 <= len(steps) <= slots
                and all(isinstance(s, str) and s.strip() and s.isprintable() and len(s) <= 72
                        and s not in ("Plan", "Final") and not re.search("cashu[AB]", s, re.I)
                        for s in steps) and len(set(steps)) == len(steps)):
            return steps
    except (ValueError, RecursionError):
        pass
    return ["Draft"]


def messages(job):
    step = job["queue"][0]
    if job["model"] == SONAR:
        instruction = ("Search current sources. Give a market brief under 350 words with numbered citations. "
                       "Prefer primary sources, date figures and distinguish estimates from facts.")
    elif step == "Plan":
        instruction = (f"Return only a JSON array of 1 to {job['cap']-2} short writing step titles. "
                       "A separate final synthesis follows.")
    elif step == "Final":
        instruction = "Deliver the complete answer in under 220 words. Check facts and flag estimates. No external actions."
    else:
        instruction = f"Draft this part in under 120 words. No external actions. {step}"
    history = "\n".join(a["answer"][:1200] for a in job["answers"] if a["step"] != "Plan")
    result = []
    if history:
        result.extend([dict(role="user", content=job["title"]), dict(role="assistant", content=history)])
    result.append(dict(role="user", content=job["title"] + "\n" + instruction))
    return result


def reserve(state, job, policy):
    tokens = state["tokens"]
    eligible = [i for i, t in enumerate(tokens) if policy.price <= t["amount"] <= policy.max_tender]
    if not eligible:
        raise Conflict
    item = tokens.pop(min(eligible, key=lambda i: tokens[i]["amount"]))
    proofs = policy.proofs(item["token"], item["amount"])
    job["reserved"] = item["amount"]
    job["sdk"] = dict(policy=asdict(policy), token=item["token"], balance=item["amount"],
                      pending=None, completed={}, used=sorted(proofs))
    job["step"] = job["id"] + "." + str(len(job["answers"]) + 1)
    job["messages"] = messages(job)


class Journal:
    """SDK transactions snapshot under a per-balance file lock. No SQL lock over HTTP."""
    def __init__(self, vault, owner, credit):
        self.vault, self.owner, self.credit = vault, owner, credit

    @contextmanager
    def edit(self):
        with closing(self.vault.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            key, state = self.vault.read(db, self.owner, self.credit)
            yield db, state
            self.vault.write(db, key, state)

    def current(self):
        with closing(self.vault.connect()) as db:
            return self.vault.read(db, self.owner, self.credit)[1]["assignment"]

    @contextmanager
    def transaction(self):
        job = self.current()
        old = job["sdk"]
        sdk = deepcopy(old)
        yield sdk
        if sdk == old:
            return
        with self.edit() as (db, state):
            live = state["assignment"]
            if live["step"] != job["step"] or live["sdk"] != old:
                raise Conflict
            if sdk["token"] and sdk["token"] != old["token"]:
                try:
                    amount, proofs = inspect_token(sdk["token"], self.credit)
                    if amount != sdk["balance"]:
                        raise ValueError
                    db.executemany("INSERT INTO used VALUES (?)",
                                   [(self.vault.tag("proof", self.credit.mint, s),) for s in proofs])
                except Exception:
                    raise ReviewRequired from None
            live["sdk"] = sdk

    def start(self, data):
        with self.edit() as (db, state):
            if state["version"] != data["version"] or state["pending"] or state.get("funding"):
                raise Conflict
            job = state.get("assignment")
            if data["op"] == "meter":
                if job:
                    raise Conflict
                history = None
                if "parent_store" in data:
                    if state.get("deposit"):
                        raise Conflict
                    history = self.vault.revision_history(db, self.owner, data["parent_store"], data["parent"])
                job = state["assignment"] = qwen.reserve(state, data, history)
            elif data["op"] == "assign":
                if job:
                    raise Conflict
                validate(data)
                policy = policy_for(data["route"], self.credit, tender=data.get("max_tender"))
                cap = data["cap"]
                calls = cap // policy.price
                # A single payment uses one whole token. Two separate singles
                # cannot fund a two-credit call, even if their face values add up.
                if sum(t["amount"] // policy.price for t in state["tokens"]
                       if t["amount"] <= policy.max_tender) < calls:
                    raise Conflict
                queue = {1:["Final"], 2:["Draft", "Final"]}.get(calls, ["Plan"])
                job = state["assignment"] = dict(
                    id=secrets.token_hex(16), title=data["title"], cap=cap,
                    provider=ROUTES[policy.route][1], model=policy.model,
                    answers=[], queue=queue, status="running")
                reserve(state, job, policy)
            elif (not job or data["id"] != job["id"]
                  or job["status"] not in ("running", "pending")):
                raise Conflict
            else:
                if "meter" in job:
                    job.pop("failure", None)
                    job.pop("counts", None)
                job["status"] = "running"
            return job["id"]

    @staticmethod
    def finish(state, status):
        job = state.pop("assignment")
        report = {k: job[k] for k in ("id", "title", "provider", "model", "answers", "cap")}
        report.update(status=status, charged=len(job["answers"]) * job["sdk"]["policy"]["price"])
        save_report(state, report)

    def settle(self, result, policy):
        with self.edit() as (_, state):
            job = state["assignment"]
            sdk = job["sdk"]
            max_calls = job["cap"] // policy.price
            if (job["step"] not in sdk["completed"] or sdk["pending"]
                    or result.charged != policy.price or result.fee or result.model != policy.model
                    or sdk["balance"] != job["reserved"] - policy.price or len(job["answers"]) >= max_calls):
                raise ReviewRequired
            if sdk["balance"]:
                state["tokens"].append(dict(amount=sdk["balance"], token=sdk["token"]))
            record_charge(state, job, policy.price)
            step = job["queue"].pop(0)
            answer = result.choices[0].message.content
            job["answers"].append(dict(step=step, answer=answer[:12000]))
            if step == "Plan":
                job["queue"] = plan(answer, max_calls - 2) + ["Final"]
            if not job["queue"]:
                self.finish(state, "complete")
                return True
            if len(job["answers"]) >= max_calls:
                raise ReviewRequired
            reserve(state, job, policy)
            return False

    def cancel(self, data):
        # Caller holds the worker lock. Never hold a SQLite transaction over HTTP.
        with closing(self.vault.connect()) as db:
            _, state = self.vault.read(db, self.owner, self.credit)
        job = state.get("assignment")
        if (state["version"] != data["version"] or state["pending"] or not can_cancel(job)
                or job["id"] != data["id"]):
            raise Conflict
        if "meter" in job:
            return qwen.cancel(self, state)
        sdk = job["sdk"]
        saved, pending = sdk["policy"], sdk["pending"]
        policy = policy_for(saved["route"], self.credit, tender=saved["max_tender"])
        if saved != asdict(policy) or pending["body"] != protocol.chat_body(
                policy, policy.model, job["messages"]):
            raise Conflict
        token, key = sdk["token"], pending["key"]
        amount, _ = inspect_token(token, self.credit)
        if amount != job["reserved"] or not re.fullmatch("[a-f0-9]{64}", key):
            raise Conflict
        headers = {"X-Cashu": token, "Idempotency-Key": key}
        retry = hashlib.sha256(key.encode()).hexdigest()
        payment = hashlib.sha256(token.encode()).hexdigest()
        if amount == policy.price:
            terms = ["cancel-exact-v1", retry, payment, policy.route, policy.mint,
                     policy.unit, policy.keyset, policy.price]
        else:
            quote = pending["headers"]["X-Clear402-Change"]
            if not re.fullmatch("[a-f0-9]{64}", quote):
                raise Conflict
            headers["X-Clear402-Change"] = quote
            terms = ["cancel-v1", retry, payment, quote]
        binding = hashlib.sha256(json.dumps(terms).encode()).hexdigest()
        receipt = protocol.request(
            policy.gateway, "/v1/payments/cancel" + protocol.selector(policy),
            body={}, headers=headers)
        if (receipt != dict(status="cancelled", charged=0, binding=binding)
                or type(receipt["charged"]) is not int):
            raise Conflict
        with self.edit() as (_, live):
            if live != state:
                raise Conflict
            live["tokens"].append(dict(token=token, amount=amount))
            self.finish(live, "cancelled")
        return {"id": job["id"]}

    def run(self):
        try:
            while True:
                job = self.current()
                if "meter" in job:
                    return qwen.run(self)
                saved = job["sdk"]["policy"]
                policy = policy_for(saved["route"], self.credit, tender=saved["max_tender"])
                if asdict(policy) != saved:
                    raise ReviewRequired
                client = FundedClient(policy=policy, store=self)
                result = client.chat.completions.create(
                    model=policy.model, messages=job["messages"], purchase_id=job["step"])
                if self.settle(result, policy):
                    return
        except PaymentPending:
            status = "pending"
        except PolicyError:
            status = "preflight"
        except (ReviewRequired, Conflict):
            status = "review"
        except Exception:
            # Includes a lost checkpoint write. Reopen the same durable step.
            status = "pending"
        with self.edit() as (_, state):
            job = state["assignment"]
            if "meter" in job:
                job["status"] = "pending"
                return
            sdk = job["sdk"]
            if status == "preflight" and not sdk["pending"] and not sdk["completed"]:
                state["tokens"].append(dict(amount=sdk["balance"], token=sdk["token"]))
                self.finish(state, "stopped")
            else:
                job["status"] = "review" if status == "preflight" else status


def worker(journal, lock):
    try:
        journal.run()
    finally:
        lock.close()
        SLOTS.release()


def submit(vault, owner, data):
    """A crash releases flock. Resume needs the saved version and run ID."""
    if not SLOTS.acquire(blocking=False):
        raise Conflict
    lock = None
    try:
        credit = CREDITS[data["credit"]]
        name = vault.tag("worker", *owner, credit.id).hex()
        lock = vault.path.with_name(name + ".lock").open("a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Conflict from None
        journal = Journal(vault, owner, credit)
        if data["op"] == "cancel":
            result = journal.cancel(data)
            lock.close()
            SLOTS.release()
            return result
        run_id = journal.start(data)
        POOL.submit(worker, journal, lock)
        return {"id":run_id}
    except Exception:
        if lock:
            lock.close()
        SLOTS.release()
        raise


def recoverable(vault, owner, credit_id):
    name = vault.tag("worker", *owner, credit_id).hex()
    with vault.path.with_name(name + ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True
