import threading
import unittest
from argparse import Namespace
from unittest.mock import patch

from clear402_agent import FundedClient, PaymentPending, ReviewRequired
from clear402_agent.protocol import decode
from textual.widgets import Button

from taskwell.__main__ import command
from taskwell.graph import POLICY, Paused
from taskwell.tui import Taskwell
from test_barbecue import SimulatedGateway, encode, token


class Balance(SimulatedGateway):
    def setUp(self):
        super().setUp()
        self.plan = '["Outline", "Costs", "Timetable"]'
        self.left = 0
        self.act("create")

    def act(self, action, amount=0, **kwargs):
        return command(Namespace(name="local", action=action, amount=amount, clipboard=True,
                                 assignment="Plan a weekend."), report=lambda _: None, **kwargs)

    def add(self, n, value=None, **kwargs):
        with patch("taskwell.__main__.read_token", return_value=value or token(n)):
            self.act("top-up", n, **kwargs)
        self.left += n


class TopUp(Balance, unittest.TestCase):
    def test_duplicates_limits_and_cash_out(self):
        first, second = token(1), token(2)
        self.add(1, first)
        before = self.act("inspect")
        from taskwell.token_sharing import shared, standard
        self.add(2, shared(second).upper())
        self.assertEqual(self.act("inspect").available, 3)
        partial = decode(token(2), "cashuB")
        partial["t"][0]["p"][0] = decode(first, "cashuB")["t"][0]["p"][0]
        wrong_key = decode(token(2), "cashuB")
        wrong_key["t"][0]["i"] = bytes(33)
        wrong_mint = decode(token(2), "cashuB")
        wrong_mint["m"] = "https://example.invalid"
        for n, raw in [(1, first), (2, second), (2, token(2, "sat")), (2, token(1)),
                       (2, "cashuB" + encode(partial)), (2, "cashuB" + encode(wrong_key)),
                       (2, "cashuB" + encode(wrong_mint)), (2, "cashuBbad")]:
            with self.assertRaises(SystemExit):
                self.add(n, raw)
        with patch("taskwell.__main__.read_token") as read:
            for n in [0, -1, 8]:
                with self.assertRaises(SystemExit):
                    self.act("top-up", n)
            with self.assertRaises(SystemExit):
                self.act("top-up", 1, expected_status=before)
            read.assert_not_called()
        with patch("taskwell.__main__.subprocess.run") as copy:
            self.act("release")
            self.act("release")
            self.assertEqual(*copy.call_args_list)
            combined = standard(copy.call_args.kwargs["input"].decode())
            self.assertEqual(POLICY.proofs(combined, 3),
                             POLICY.proofs(first, 1) | POLICY.proofs(second, 2))
        with self.assertRaises(SystemExit):
            self.add(1)
        self.assertFalse(self.calls)

    def test_combined_payment_retry_and_per_assignment_limit(self):
        old = token(2)
        self.add(2, old)
        self.add(3)
        self.fail = True
        with patch("taskwell.__main__.time.sleep", side_effect=PaymentPending), self.assertRaises(PaymentPending):
            self.act("run")
        with self.assertRaises(SystemExit):
            self.add(1)
        stop = threading.Event()
        with self.assertRaises(Paused):
            command(Namespace(name="local", action="run"), lambda _: stop.set(), stop)
        self.assertEqual(len(self.calls), 1)
        state = self.act("inspect")
        self.assertEqual((state.spent, state.available, state.top_up_limit), (1, 4, 5))
        with self.assertRaises(SystemExit):
            self.add(2, old)
        with self.assertRaises(SystemExit):
            self.add(6)
        self.add(5)
        self.act("run")
        self.assertEqual((len(self.calls), self.act("inspect").available), (5, 5))

    def test_crash_before_checkpoint_blocks_import(self):
        self.add(6)
        original = FundedClient._run

        def crash(*args):
            original(*args)
            raise RuntimeError("interrupted")

        with patch.object(FundedClient, "_run", crash), self.assertRaises(RuntimeError):
            self.act("run")
        self.assertEqual(self.act("inspect").top_up_limit, 0)
        with self.assertRaises(SystemExit):
            self.add(1)
        self.act("run")
        self.assertEqual((len(self.calls), self.act("inspect").available), (5, 1))

    def test_invalid_repack_rolls_back(self):
        self.add(1)
        extra = token(2)
        with patch("taskwell.topup.combine", return_value=token(3)), self.assertRaises(ReviewRequired):
            self.add(2, extra)
        self.assertEqual(self.act("inspect").available, 1)
        self.add(2, extra)
        self.assertEqual(self.act("inspect").available, 3)


class ConsoleTopUp(Balance, unittest.IsolatedAsyncioTestCase):
    async def test_completed_one_plus_nine(self):
        self.add(6)
        self.act("run")
        first = self.act("inspect")
        report = first.output.read_bytes()
        self.assertEqual(first.available, 1)
        app = Taskwell()
        async with app.run_test(size=(80, 24)) as pilot:
            async def click(key):
                self.assertTrue(await pilot.click("#" + key))
                await app.workers.wait_for_complete()
                await pilot.pause()

            app.field("name").value = "local"
            await click("inspect")
            self.assertEqual(app.field("amount").value, "9")
            with patch("taskwell.__main__.read_token", return_value=token(9)) as read:
                await click("fund")
                await click("cancel")
                read.assert_not_called()
                await click("fund")
                await click("confirm")
                read.assert_called_once_with(True)
            self.assertEqual(app.state.available, 10)
            self.assertTrue(app.query_one("#fund", Button).disabled)
            self.assertFalse(app.query_one("#next", Button).disabled)
        self.assertEqual(self.act("inspect").available, 10)
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(first.output.read_bytes(), report)
        self.assertEqual(self.act("next").available, 10)
        self.left = 10
        self.act("run")
        self.assertEqual(self.act("inspect").available, 6)
