"""Taskwell change transport shared by the local and hosted Clear402 clients."""
from dataclasses import replace
from http.client import HTTPException
import secrets
import time

UNIT = "cmu-008057f10479383f"
MINT = "https://brazil-mint.safebox.dev"
KEYSET = "01cce3f368fe30d2557424c024ad6f6d5320f7934129c7d6b914fd9e2e5e3354e7"
GATEWAY = "https://compute.safebox.dev"
REFRESH = "/v1/funding/refresh"


def identity(credit):
    return (credit.mint, credit.unit, credit.keyset)


def funding_offer(info, credit):
    """Discovery can confirm a locally pinned credit, never select a replacement."""
    if not isinstance(info, dict):
        raise ValueError("Invalid funding discovery")
    expected = identity(credit)
    if "funding_credits" in info:
        offers = info["funding_credits"]
    elif expected == (MINT, UNIT, KEYSET):
        offers = [info["funding"]]
    else:
        raise ValueError("No funding offer for this credit")
    if not isinstance(offers, list) or not all(isinstance(o, dict) for o in offers):
        raise ValueError("Invalid funding catalogue")
    (offer,) = (
        o for o in offers
        if (o.get("mint"), o.get("unit"), o.get("keyset_id")) == expected
    )
    if type(offer.get("fee")) is not int or offer["fee"] != 0:
        raise ValueError("Expected zero-fee funding")
    return offer


class GatewayChange:
    """Keep the SDK's payment, checkpoint and proof-reuse checks intact."""

    approved_credits = frozenset({(MINT, UNIT, KEYSET)})

    def _check_route(self):
        p = self.policy
        self.wire.require(p.gateway == GATEWAY and identity(p) in self.approved_credits)

    def _prepare(self, state, step, body):
        p, wire = self.policy, self.wire
        if p.change != "mint" or state["balance"] <= p.price:
            return super()._prepare(state, step, body)

        try:
            self._check_route()
            cap = funding_offer(wire.request(GATEWAY, "/info"), p)
            p.check_asset(cap, "keyset_id")
            window = cap["recovery_seconds"]
            refresh_limit = cap.get("max_refresh_amount", cap["max_amount"])
            wire.require(
                cap["refresh"] == REFRESH
                and wire.positive(window) and window <= 86400
                and wire.positive(refresh_limit)
                and state["balance"] - p.price <= refresh_limit
            )
            # Skip only the SDK's direct mint discovery. The actual payment
            # retains change="mint" so the SDK checkpoints before refreshing.
            headers, early, _, fee = wire.preflight(
                replace(p, change="direct"), body, state["balance"]
            )
        except (OSError, HTTPException, ValueError, TypeError, IndexError,
                KeyError, AttributeError, RecursionError, OverflowError):
            raise wire.PolicyError("Could not verify the offer and change refresh") from None

        # Bind transport before tender. A lost payment reply must resume
        # with the same route even if discovery is temporarily unavailable.
        state["pending"] = {
            "id": step, "body": body, "phase": "pay", "early": early,
            "headers": headers, "key": secrets.token_hex(32), "window": window,
            "fee": fee, "refresh_via": REFRESH,
        }

    def _refresh(self, state, job):
        # Legacy checkpoints have no route marker. Clear402 forwards the
        # original idempotency key and bearer unchanged to the same mint.
        self._check_route()
        wire = self.wire
        wire.require(job.get("refresh_via", REFRESH) == REFRESH and time.time() < job["deadline"])
        result = wire.request(
            GATEWAY, REFRESH, body={"token": state["token"]},
            headers={"Idempotency-Key": job["refresh_key"]},
        )
        self.policy.check_asset(result, "keyset_id")
        wire.require(wire.positive(result["amount"]) and result["amount"] == state["balance"])
        self._replace(state, result["token"], state["balance"])
        self._finish(state, job, keep_change=True)
