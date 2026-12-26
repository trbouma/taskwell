"""Approved one-credit chat offers. Public discovery cannot authorize a payee."""
from dataclasses import asdict, dataclass, replace
import re
from http.client import HTTPException

from clear402_agent import Policy, ReviewRequired
from clear402_agent.protocol import decode

from .graph import LIMIT, POLICY


@dataclass(frozen=True)
class Offer:
    provider: str
    model: str
    credits: str
    policy: Policy

    @property
    def title(self):
        return f"{self.provider} · {self.model} · {self.credits}"

    @property
    def terms(self):
        p = self.policy
        payment = ("Exact 1-credit token. Top up after each call." if p.change == "exact"
                   else f"Up to {p.max_tender} credits per token with mint-refreshed change.")
        return (f"{p.gateway} · {self.title} · 1 credit per call · no fees · "
                f"{LIMIT}-credit task cap. {payment}")

    def public(self):
        p = self.policy
        return dict(route=p.route, title=self.title, terms=self.terms, credits=self.credits,
                    identity=f"{p.route} · {p.model} · {p.mint} · {p.unit} · {p.keyset}")


DEFAULT = Offer("OpenRouter", "Mistral Small 3.2", "Inference Credits", POLICY)
DEEPSEEK = Offer("Numes", "DeepSeek V4.1 Flash", "Clear Brazil", Policy(
    gateway=POLICY.gateway, route="brazil-deepseek",
    model="numes://deepseek/deepseek-v4.1-flash:free", mint=POLICY.mint,
    unit="cmu-0021d2d6267eec95",
    keyset="01340db02a2c4e5a08056b788f3462898d676e58f7b37c5032c503fb2ccc3fb793",
    price=1, max_tender=1, change="exact",
))
GEMMA = Offer("Ollama", "Gemma 3 1B", "ImagineIF Credits", Policy(
    gateway=POLICY.gateway, route="imagineif-gemma",
    model="gemma3:1b", mint="https://clear.safebox.dev", unit="cmu-00edb0f368474cc2",
    keyset="01e1d7fa7201104d180a8c8e4f1bc00e0c67b8a662b4e5e8d950914651b3d40dfa",
    price=1, max_tender=1, change="exact",
))
INFERENCE_DEEPSEEK = Offer(
    DEEPSEEK.provider, DEEPSEEK.model, DEFAULT.credits,
    replace(POLICY, route="inference-deepseek", model=DEEPSEEK.policy.model),
)
NUMES_MISTRAL = Offer(
    "Numes-BTC", "Mistral Small 24B (2501)", DEFAULT.credits,
    replace(POLICY, route="inference-numes-mistral-24b",
            model="numes-btc://mistralai/mistral-small-24b-instruct-2501"),
)
NUMES_LLAMA = Offer(
    "Numes-BTC", "Llama 3.1 8B Instruct", DEFAULT.credits,
    replace(POLICY, route="inference-numes-llama-8b",
            model="numes-btc://meta-llama/llama-3.1-8b-instruct"),
)
OFFERS = {o.policy.route: o for o in (
    DEFAULT, DEEPSEEK, GEMMA, INFERENCE_DEEPSEEK, NUMES_MISTRAL, NUMES_LLAMA,
)}


def select(route):
    """Validate new alternatives before creating files. Never called for recovery."""
    from .discovery import public_get

    if not isinstance(route, str) or route not in OFFERS:
        raise SystemExit("Choose a supported Taskwell offer.")
    offer = OFFERS[route]
    if offer == DEFAULT:
        # Preserve offline creation. The SDK checks fresh terms before paying.
        return offer
    p = offer.policy
    try:
        terms = public_get(p.gateway, "/api/terms?route=" + p.route)
        p.check_asset(terms)
        if p.change == "mint":
            change = terms.get("change")
            if (not isinstance(change, dict) or type(change.get("max_tender")) is not int
                    or change["max_tender"] < p.max_tender or change.get("max_fee", 0)
                    or change.get("input_fee_ppk", 0)
                    or not re.fullmatch("[a-f0-9]{64}", change.get("quote", ""))):
                raise ValueError
        challenge = decode(terms["challenge"], "creqA")
        if (terms["model"] != p.model or terms["route_id"] != p.route
                or terms.get("provider", "ollama") != offer.provider.lower()
                or terms.get("operation", "chat") != "chat"
                or type(terms["price"]) is not int or terms["price"] != p.price
                or terms["preview"] is not False or terms["paid_stub"] is not False
                or type(terms["early_reply"]) is not bool
                or type(challenge.get("a")) is not int
                or challenge != {"a": p.price, "m": [p.mint], "u": p.unit}):
            raise ValueError
    except (OSError, HTTPException, ValueError, TypeError, KeyError, RecursionError, OverflowError):
        raise SystemExit("Cannot verify the selected offer. Check Rates and try again.") from None
    return offer


def bound_offer(store):
    """Only reopen exact policies from the authenticated budget, never the network."""
    with store.transaction() as state:
        saved = state.get("policy")
        if not isinstance(saved, dict):
            raise ReviewRequired()
        for offer in OFFERS.values():
            if {"max_fee": 0, **saved} == asdict(offer.policy):
                return offer
    raise ReviewRequired()
