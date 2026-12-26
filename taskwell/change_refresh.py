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


class GatewayChange:
    """Keep the SDK's payment, checkpoint and proof-reuse checks intact."""

    def _check_route(self):
        p = self.policy
        self.wire.require((p.gateway, p.mint, p.unit, p.keyset) == (GATEWAY, MINT, UNIT, KEYSET))

    def _prepare(self, state, step, body):
        p, wire = self.policy, self.wire
        if p.unit != UNIT or p.change != "mint" or state["balance"] <= p.price:
            return super()._prepare(state, step, body)

        try:
            self._check_route()
            cap = wire.request(GATEWAY, "/info")["funding"]
            p.check_asset(cap, "keyset_id")
            window = cap["recovery_seconds"]
            wire.require(
                cap["refresh"] == REFRESH
                and type(cap["fee"]) is int and cap["fee"] == 0
                and wire.positive(window) and window <= 86400
                and wire.positive(cap["max_amount"])
                and state["balance"] - p.price <= cap["max_amount"]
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
        if "refresh_via" not in job:
            # Other credits and purchases started before gateway support.
            return super()._refresh(state, job)
        self._check_route()
        wire = self.wire
        wire.require(job["refresh_via"] == REFRESH and time.time() < job["deadline"])
        result = wire.request(
            GATEWAY, REFRESH, body={"token": state["token"]},
            headers={"Idempotency-Key": job["refresh_key"]},
        )
        self.policy.check_asset(result, "keyset_id")
        wire.require(wire.positive(result["amount"]) and result["amount"] == state["balance"])
        self._replace(state, result["token"], state["balance"])
        self._finish(state, job, keep_change=True)
