"""Local funding adapter for the pinned Clear402 single-token store."""
import base64

import cbor2
from clear402_agent import PolicyError, ReviewRequired
from clear402_agent.protocol import decode


def aligned(state, run, spent):
    # Settlement may have committed before LangGraph saved the matching answer.
    completed = {key for key in state["completed"] if key.startswith(run + ".")}
    return completed == {f"{run}.{n}" for n in range(1, spent + 1)}


def combine(existing, incoming):
    """Repackage the original proofs in order, omitting envelope memos."""
    first, second = (decode(value, "cashuB") for value in (existing, incoming))
    group = first["t"][0]
    payload = {
        "m": first["m"], "u": first["u"],
        "t": [{"i": group["i"], "p": group["p"] + second["t"][0]["p"]}],
    }
    encoded = base64.urlsafe_b64encode(cbor2.dumps(payload)).decode().rstrip("=")
    return "cashuB" + encoded


def top_up(store, current, token, amount):
    """Commit the token, value and proof history together under the SDK writer lock."""
    if type(amount) is not int or not 1 <= amount <= current.top_up_limit:
        raise PolicyError("Outside top-up limit")
    incoming = current.offer.policy.proofs(token, amount)
    with store.transaction() as state:
        if (state["pending"] or state["balance"] != current.available
                or not aligned(state, current.run, current.spent)):
            raise ReviewRequired()
        if not incoming.isdisjoint(state["used"]):
            raise PolicyError("Previously loaded proofs")
        total = current.available + amount
        if current.available:
            existing = current.offer.policy.proofs(state["token"], current.available)
            if not existing.issubset(state["used"]):
                raise ReviewRequired()
            token = combine(state["token"], token)
            if current.offer.policy.proofs(token, total) != existing | incoming:
                raise ReviewRequired()
        elif state["token"] is not None:
            raise ReviewRequired()
        state.update(token=token, balance=total)
        state["used"].extend(incoming)
    return total
