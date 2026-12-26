"""One budget, one pending step, one durable checkpoint per remote effect."""

import re
import secrets
import time
from dataclasses import asdict, dataclass
from http.client import HTTPException

from . import protocol
from .protocol import PolicyError, chat_body, positive, require


class FundingRequired(RuntimeError):
    """The sponsor must fund this budget before the next purchase."""


class PaymentPending(RuntimeError):
    """Retry the same step or resume it from the journal."""


class ReviewRequired(RuntimeError):
    """Stop spending and reconcile the pending operation."""


@dataclass(frozen=True)
class Message:
    content: str
    role: str = "assistant"


@dataclass(frozen=True)
class Choice:
    message: Message


@dataclass(frozen=True)
class Completion:
    id: str
    model: str
    choices: tuple[Choice, ...]
    charged: int
    fee: int = 0


@dataclass(frozen=True)
class Decision:
    model: str
    question_id: str
    estimate: float
    charged: int
    calibrated: bool = False


class _Completions:
    def __init__(self, client):
        self._client = client

    def create(self, *, model, messages, purchase_id, stream=False, n=1):
        require(stream is False and type(n) is int and n == 1)
        body = chat_body(self._client.policy, model, messages)
        return self._client._run(purchase_id, body)


class _Chat:
    def __init__(self, client):
        self.completions = _Completions(client)


class FundedClient:
    def __init__(self, *, policy: protocol.Policy, store):
        self._policy = policy
        self._store = store
        self.chat = _Chat(self)
        with store.transaction() as state:
            if not state:
                state.update(
                    policy=asdict(policy),
                    balance=0,
                    token=None,
                    pending=None,
                    completed={},
                    used=[],
                )
            self._check(state)

    @property
    def policy(self):
        return self._policy

    def _check(self, state):
        # Version 0.1 Clear budgets predate the explicit zero fee cap.
        saved = state["policy"]
        if self.policy.unit != "sat":
            saved = {"max_fee": 0, **saved}
        if saved != asdict(self.policy):
            raise PolicyError("Budget belongs to another policy")

    @property
    def remaining_credits(self):
        """Backward-compatible balance in the policy's unit."""
        return self.remaining_amount

    @property
    def remaining_amount(self):
        """Available face value. A pending operation locks the whole token."""
        with self._store.transaction() as state:
            self._check(state)
            return 0 if state["pending"] else state["balance"]

    @property
    def pending_purchase_id(self):
        with self._store.transaction() as state:
            self._check(state)
            return state["pending"]["id"] if state["pending"] else None

    def fund(self, token: str, *, amount: int) -> None:
        """Load one sponsor-supplied token into an empty budget."""
        proofs = self.policy.proofs(token, amount)
        if self.policy.unit == "sat":
            require(amount > self.policy.price)
        require(
            amount >= self.policy.price
            and (amount == self.policy.price or self.policy.change != "exact")
        )
        with self._store.transaction() as state:
            self._check(state)
            if state["pending"] or state["balance"]:
                raise PolicyError("Budget is already funded or pending")
            require(proofs.isdisjoint(state["used"]))
            state.update(balance=amount, token=token)
            state["used"].extend(proofs)

    def decide(
        self, *, state, question_id: str, instructions: str, purchase_id: str
    ) -> Decision:
        """Buy one uncalibrated yes/no assessment under this budget's policy."""
        body = protocol.decision_body(self.policy, state, question_id, instructions)
        return self._run(purchase_id, body)

    def resume(self, purchase_id: str) -> Completion | Decision:
        """Continue a saved operation, including polling an early reply."""
        return self._run(purchase_id, None)

    def _run(self, step, body):
        require(isinstance(step, str) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", step))
        while True:
            with self._store.transaction() as state:
                self._check(state)
                if step in state["completed"]:
                    saved = state["completed"][step]
                    require(body is None or body == saved["body"])
                    if "questions" in saved["body"]:
                        return Decision(
                            self.policy.model,
                            next(iter(saved["body"]["questions"])),
                            saved["estimate"],
                            self.policy.price,
                        )
                    return Completion(
                        saved["id"],
                        self.policy.model,
                        (Choice(Message(saved["answer"])),),
                        self.policy.price,
                        saved.get("fee", 0),
                    )
                job = state["pending"]
                if not job:
                    require(body is not None)
                    if state["balance"] < self.policy.price or (
                        self.policy.unit == "sat"
                        and state["balance"] == self.policy.price
                    ):
                        raise FundingRequired("Insufficient funds for this offer")
                    self._prepare(state, step, body)
                    # Commit the private key and exact request before any payment.
                    continue
                if job["id"] != step:
                    raise PaymentPending("Another purchase owns this token")
                require(body is None or job["body"] == body)
                if job["phase"] == "review":
                    raise ReviewRequired("Purchase requires reconciliation")
                # Serialized across processes. Always reload after a commit.
                outcome = self._advance(state, job)
                if outcome == "review":
                    job["phase"] = "review"
            if outcome == "pending":
                raise PaymentPending("Resume this purchase before spending again")
            if outcome == "review":
                raise ReviewRequired("Purchase requires reconciliation")

    def _prepare(self, state, step, body):
        try:
            count = (
                len(self.policy.proofs(state["token"], state["balance"]))
                if self.policy.unit == "sat"
                else 0
            )
            headers, early, window, fee = protocol.preflight(
                self.policy, body, state["balance"], proof_count=count
            )
            if (
                self.policy.unit == "sat"
                and state["balance"] <= self.policy.price + fee
            ):
                raise FundingRequired(
                    "Insufficient sats for price, fee and positive change"
                )
        except (
            OSError,
            HTTPException,
            ValueError,
            TypeError,
            IndexError,
            KeyError,
            AttributeError,
            RecursionError,
            OverflowError,
        ):
            # No bearer material was submitted. Do not include remote diagnostics.
            raise PolicyError(
                "Could not verify the offer and payment challenge"
            ) from None
        else:
            state["pending"] = {
                "id": step,
                "body": body,
                "phase": "pay",
                "early": early,
                "headers": headers,
                "key": secrets.token_hex(32),
                "window": window,
                "fee": fee,
            }
            return

    def _advance(self, state, job):
        try:
            if job["phase"] == "pay":
                return self._pay(state, job)
            if job["phase"] == "ticket":
                result = protocol.request(
                    self.policy.gateway,
                    "/api/settlement",
                    headers={"X-Clear402-Ticket": job["ticket"]},
                )
                if result["settlement"] == "pending":
                    return "pending"
                require(result["settlement"] == "settled")
                self._finish(state, job)
                return
            require(job["phase"] == "refresh")
            self._refresh(state, job)
        except protocol.PurchaseFailure as exc:
            if job["phase"] == "pay":
                job["failure"] = str(exc)
            return "pending"
        except (OSError, HTTPException):
            job.pop("failure", None)
            return "pending"
        except (
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
            RecursionError,
        ):
            # A received but inconsistent response is not permission to retry
            # with new funds. Preserve the original request for reconciliation.
            return "review"

    def _pay(self, state, job):
        p = self.policy
        data = protocol.request(
            p.gateway,
            protocol.endpoint(job["body"]) + protocol.selector(p),
            body=job["body"],
            headers={
                **job["headers"],
                "Idempotency-Key": job["key"],
                "Authorization": "Bearer " + state["token"],
            },
        )
        if "questions" in job["body"]:
            name = next(iter(job["body"]["questions"]))
            require(
                data["model"] == p.model
                and data["calibrated"] is False
                and data["settlement"] == "settled"
                and set(data["answers"]) == {name}
            )
            answer = data["answers"][name]
            require(
                set(answer) == {"type", "noul"}
                and answer["type"] == "noul"
                and type(answer["noul"]) in (float, int)
                and 0 <= answer["noul"] <= 1
            )
            job["result"] = {"estimate": answer["noul"], "body": job["body"]}
        else:
            require(
                data["model"] == p.model
                and data["object"] == "chat.completion"
                and re.fullmatch(r"chatcmpl-[0-9a-f]{32}", data["id"])
            )
            (choice,) = data["choices"]
            msg = choice["message"]
            text = msg["content"]
            require(
                msg["role"] == "assistant" and isinstance(text, str) and text.strip()
            )
            require(
                job["key"] not in text
                and ("ticket" not in data or data["ticket"] not in text)
                and not re.search(r"cashuB[A-Za-z0-9_-]{40,}", text)
            )
            job["result"] = {"id": data["id"], "answer": text, "body": job["body"]}
        status = data.get("settlement")
        if state["balance"] == p.price:
            require("payment" not in data)
            if status == "pending":
                require(
                    re.fullmatch("[0-9a-f]{64}", data["ticket"])
                    and data["ticket"] not in text
                )
                job.update(phase="ticket", ticket=data["ticket"])
                return "continue"
            require(
                status == "settled" or ("settlement" not in data and not job["early"])
            )
            self._finish(state, job)
            return

        require(status == "settled")
        paid = data["payment"]
        p.check_asset(paid)
        amounts = [paid[k] for k in ("received", "charged", "change")]
        fee = job.get("fee", 0)
        if p.unit == "sat":
            require(type(paid["fee"]) is int and paid["fee"] == fee)
            job["result"]["fee"] = fee
        change = state["balance"] - p.price - fee
        require(
            all(map(positive, amounts))
            and amounts == [state["balance"], p.price, change]
        )
        self._replace(state, paid["change_token"], change)
        if p.change == "mint":
            job.update(
                phase="refresh",
                refresh_key=secrets.token_hex(32),
                deadline=time.time() + job["window"],
            )
        else:
            self._finish(state, job, keep_change=True)

    def _replace(self, state, token, amount):
        proofs = self.policy.proofs(token, amount)
        require(proofs.isdisjoint(state["used"]))
        state["used"].extend(proofs)
        state.update(token=token, balance=amount)

    def _refresh(self, state, job):
        require(time.time() < job["deadline"])
        result = protocol.request(
            self.policy.mint,
            "/v1/token/refresh",
            body={"token": state["token"]},
            headers={"Idempotency-Key": job["refresh_key"]},
        )
        self.policy.check_asset(result, "keyset_id")
        require(positive(result["amount"]) and result["amount"] == state["balance"])
        self._replace(state, result["token"], state["balance"])
        self._finish(state, job, keep_change=True)

    @staticmethod
    def _finish(state, job, keep_change=False):
        if not keep_change:
            state.update(token=None, balance=0)
        state["completed"][job["id"]] = job["result"]
        state["pending"] = None
