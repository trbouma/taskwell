import secrets
import unittest
from argparse import Namespace
from unittest.mock import patch

from clear402_agent import FundingRequired, PaymentPending, PolicyError
from taskwell.__main__ import command
from taskwell.offers import DEFAULT, DEEPSEEK, GEMMA, INFERENCE_DEEPSEEK, select
from taskwell.tui import Taskwell
from test_barbecue import SimulatedGateway, encode, token


def terms(offer):
    p = offer.policy
    return dict(route_id=p.route, model=p.model, provider=offer.provider.lower(),
                unit=p.unit, mint=p.mint, keyset=p.keyset, price=1,
                preview=False, paid_stub=False, early_reply=False,
                challenge="creqA" + encode({"a": 1, "u": p.unit, "m": [p.mint]}))


def credit(offer):
    p = offer.policy
    proof = {"a": 1, "s": secrets.token_hex(16), "c": b"\x02" + bytes(32)}
    data = {"m": p.mint, "u": p.unit, "t": [{"i": bytes.fromhex(p.keyset), "p": [proof]}]}
    return "cashuB" + encode(data)


class Selection(SimulatedGateway, unittest.TestCase):
    def act(self, action, **kwargs):
        args = Namespace(action=action, name="barbecue", clipboard=True, **kwargs)
        return command(args, report=lambda _: None)

    def create(self, offer):
        self.selected = offer
        self.terms = terms(offer)
        self.ids = []
        with patch("taskwell.discovery.public_get", return_value=self.terms):
            state = self.act("create", offer=offer.policy.route, assignment="Organize a fair.")
        self.assertEqual(state.offer, offer)
        self.assertEqual(state.top_up_limit, 1)

    def request(self, origin, path, *, body=None, headers=None, status=200):
        p = self.selected.policy
        self.assertEqual(origin, p.gateway)
        if path == "/api/terms?route=" + p.route:
            return self.terms
        self.assertEqual(path, "/v1/chat/completions?route=" + p.route)
        self.assertEqual(body["model"], p.model)
        if status == 402:
            return self.terms["challenge"]
        pid = headers["Idempotency-Key"]
        self.ids.append(pid)
        if pid not in self.calls:
            text = '["Plan venue"]' if not self.calls else "Draft"
            self.calls[pid] = dict(model=p.model, object="chat.completion", settlement="settled",
                                   id="chatcmpl-" + secrets.token_hex(16),
                                   choices=[dict(message=dict(role="assistant", content=text))])
        if self.fail:
            raise TimeoutError()
        return self.calls[pid]

    def test_numes_btc_selection(self):
        from taskwell.offers import NUMES_LLAMA, NUMES_MISTRAL
        for offer in (NUMES_MISTRAL, NUMES_LLAMA):
            data = dict(terms(offer), change=dict(max_tender=1000, quote="a"*64))
            with patch("taskwell.discovery.public_get", return_value=data):
                self.assertEqual(select(offer.policy.route), offer)
                data["provider"] = "numes"
                with self.assertRaises(SystemExit):
                    select(offer.policy.route)

    def add(self):
        with patch("taskwell.__main__.read_token", return_value=credit(self.selected)):
            self.act("top-up", amount=1)
        self.assertEqual(self.act("inspect").top_up_limit, 0)

    def test_inference_deepseek_change_and_binding(self):
        offer = INFERENCE_DEEPSEEK
        route = offer.policy.route
        valid = dict(change=dict(max_tender=1000, quote="a"*64))
        for override in (dict(change=None), dict(change=dict(max_tender=1, quote="a"*64)),
                         dict(change=dict(max_tender=1000, quote="bad")), dict(price=2),
                         dict(provider="openrouter"), dict(unit=DEEPSEEK.policy.unit)):
            with patch("taskwell.discovery.public_get", return_value={**terms(offer), **valid, **override}):
                with self.assertRaises(SystemExit):
                    select(route)
        with patch("taskwell.discovery.public_get", return_value={**terms(offer), **valid}):
            state = self.act("create", offer=route, assignment="Plan a fair.")
        self.assertEqual((state.offer, state.top_up_limit), (offer, 10))
        with patch("taskwell.__main__.read_token", return_value=token(10)):
            self.act("top-up", amount=10)
        state = self.act("inspect")
        self.assertEqual((state.offer, state.available), (offer, 10))

    def test_invalid_or_changed_offer_never_creates_balance(self):
        for override in [dict(price=2), dict(keyset=DEFAULT.policy.keyset),
                         dict(model="unknown"), dict(provider="other"), dict(challenge="invalid")]:
            with patch("taskwell.discovery.public_get", return_value={**terms(GEMMA), **override}):
                with self.assertRaises(SystemExit):
                    self.act("create", offer=GEMMA.policy.route, assignment="Organize a fair.")
            self.assertFalse(self.folder.exists())
        with self.assertRaises(SystemExit):
            select("https://unknown.example")

    def test_exact_credit_replenishment_and_revision(self):
        self.create(GEMMA)
        with patch("taskwell.__main__.read_token", return_value=token(1)) as read:
            with self.assertRaises(SystemExit):
                self.act("top-up", amount=2)
            read.assert_not_called()
            with self.assertRaises(SystemExit):
                self.act("top-up", amount=1)
        for i in range(3):
            self.add()
            if i < 2:
                with self.assertRaises(FundingRequired):
                    self.act("run")
            else:
                self.act("run")
            self.assertEqual(len(self.calls), i+1)
        saved = self.act("inspect")
        self.assertTrue(saved.complete)
        self.assertIn(GEMMA.title, saved.output.read_text())
        self.add()
        before = self.act("inspect")
        command(Namespace(name="barbecue", action="revise", assignment="Make it shorter."),
                expected_status=before, report=lambda _: None)
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.act("next", assignment="Write a notice.").offer, GEMMA)
        self.assertEqual(self.act("inspect").offer, GEMMA)

    def test_pending_pinned_and_price_change(self):
        self.create(DEEPSEEK)
        self.add()
        self.terms["price"] = 2
        with self.assertRaises(PolicyError):
            self.act("run")
        self.assertFalse(self.ids)
        self.terms["price"] = 1
        self.fail = True
        with patch("taskwell.__main__.time.sleep"), self.assertRaises(PaymentPending):
            self.act("run")
        self.assertTrue(self.act("inspect").pending)
        with self.assertRaises(SystemExit):
            self.act("run", offer=GEMMA.policy.route)
        self.fail = False
        with patch("taskwell.discovery.public_get", side_effect=AssertionError), self.assertRaises(FundingRequired):
            self.act("run")
        self.assertEqual(len(set(self.ids)), 1)
        state = self.act("inspect")
        self.assertEqual((state.offer, state.spent, state.available), (DEEPSEEK, 1, 0))
        self.assertFalse(state.pending)


class Terminal(SimulatedGateway, unittest.IsolatedAsyncioTestCase):
    async def test_choose_before_save(self):
        app = Taskwell()
        with patch("taskwell.discovery.public_get", return_value=terms(DEEPSEEK)):
            async with app.run_test(size=(80, 24)) as pilot:
                app.field("name").value = "fair"
                app.field("assignment").value = "Plan a fair."
                self.assertTrue(await pilot.click("#offer"))
                self.assertTrue(await pilot.click("#brazil-deepseek"))
                await pilot.pause()
                self.assertEqual(app.draft_offer, DEEPSEEK)
                self.assertTrue(await pilot.click("#create"))
                await app.workers.wait_for_complete()
                await pilot.pause()
                self.assertEqual(app.state.offer, DEEPSEEK)
                self.assertFalse(app.query_one("#offer").display)
                self.assertEqual(app.field("amount").value, "1")
