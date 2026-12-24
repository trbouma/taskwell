import json
import threading
import unittest
from argparse import Namespace
from unittest.mock import patch

from clear402_agent import FundingRequired, PaymentPending, ReviewRequired
from textual.widgets import Button

from taskwell.__main__ import command
from taskwell.graph import Paused, custom_plan
from taskwell.tui import Taskwell
from test_barbecue import SimulatedGateway, token


class Assignments(SimulatedGateway, unittest.TestCase):
    def act(self, action, **kwargs):
        return command(Namespace(name="garden", action=action, clipboard=True,
                                 amount=self.left, assignment="x"*320), **kwargs)

    def load(self, amount=10):
        self.left = amount
        with patch("taskwell.__main__.read_token", return_value=token(amount)):
            self.act("fund", report=lambda _: None)

    def test_pause_resume_and_pending(self):
        self.left = 10
        self.plan = json.dumps([c*72 for c in "abcd"])
        self.act("create")
        self.load()
        stop = threading.Event()
        with self.assertRaises(Paused):
            self.act("run", report=lambda msg: stop.set(), stop=stop)
        paused = self.act("inspect")
        self.assertEqual((paused.spent, paused.available), (1, 9))
        self.fail = True
        with patch("taskwell.__main__.time.sleep", side_effect=PaymentPending), self.assertRaises(PaymentPending):
            self.act("run", report=lambda _: None)
        self.assertTrue(self.act("inspect").pending)
        with self.assertRaises(SystemExit):
            self.act("release")
        with self.assertRaises(SystemExit):
            self.act("run", expected_status=paused)
        self.act("run", report=lambda _: None)
        self.act("run", report=lambda _: None)
        state = self.act("inspect")
        self.assertEqual((len(self.calls), state.spent, state.available), (6, 6, 4))
        self.assertIn("## Final answer", state.output.read_text())

    def test_fallback_and_refill(self):
        self.left = 1
        self.act("create")
        self.load(1)
        with self.assertRaises(FundingRequired):
            self.act("run", report=lambda _: None)
        self.assertTrue(self.act("inspect").can_fund)
        self.load(3)
        self.act("run", report=lambda _: None)
        state = self.act("inspect")
        self.assertTrue(state.complete)
        self.assertEqual(state.available, 0)
        self.assertIn("default outline", state.output.read_text())
        with self.assertRaises(SystemExit):
            self.act("create")

    def test_reuse_after_restart_and_pending_recovery(self):
        self.left = 10
        self.plan = '["Research", "Outline"]'
        self.act("create")
        self.load()
        self.act("run", report=lambda _: None)
        first = self.act("inspect")
        original = first.output.read_bytes()
        self.assertEqual((first.spent, first.available), (4, 6))
        with patch("taskwell.__main__.read_token") as read, patch("taskwell.__main__.subprocess.run") as copy:
            second = self.act("next", expected_status=first)
            self.assertEqual(self.act("inspect"), second)
            self.assertEqual((second.number, second.spent, second.available), (2, 0, 6))
            self.assertNotEqual(second.run, first.run)
            self.assertEqual(len(self.calls), 4)
            with self.assertRaises(ReviewRequired):
                self.act("release", expected_run=first.run)
            with self.assertRaises(SystemExit):
                self.act("next", expected_status=first)
            self.fail = True
            with patch("taskwell.__main__.time.sleep", side_effect=PaymentPending), self.assertRaises(PaymentPending):
                self.act("run", report=lambda _: None)
            self.assertTrue(self.act("inspect").pending)
            for action in ("next", "release", "fund"):
                with self.assertRaises(SystemExit):
                    self.act(action)
            self.act("run", report=lambda _: None)
            self.act("run", report=lambda _: None)
            read.assert_not_called()
            copy.assert_not_called()
        done = self.act("inspect")
        self.assertEqual((done.spent, done.available), (4, 2))
        self.assertEqual(len(self.calls), 8)
        self.assertEqual(done.output.name, "result-2.md")
        self.assertTrue(done.output.is_file())
        self.assertEqual(first.output.read_bytes(), original)
        with patch("taskwell.__main__.subprocess.run") as copy:
            self.act("release", report=lambda _: None)
            self.act("release", report=lambda _: None)
            self.assertEqual(*copy.call_args_list)
        with self.assertRaises(SystemExit):
            self.act("next")

    def test_legacy_balance_and_empty_refill(self):
        self.fund()
        self.cli("run")
        def legacy(action):
            return command(Namespace(name="barbecue", action=action, assignment="Plan a concert."),
                           report=lambda _: None)
        first = legacy("inspect")
        self.assertEqual(first.available, 2)
        second = legacy("next")
        self.assertEqual(second.available, 2)
        with self.assertRaises(FundingRequired):
            legacy("run")
        self.assertTrue(legacy("inspect").can_fund)
        with self.assertRaises(SystemExit):
            legacy("next")
        with self.assertRaises(SystemExit):
            self.cli("fund", amount=9)
        self.fund(2)
        legacy("run")
        self.assertEqual(legacy("inspect").available, 0)
        self.assertTrue(first.output.is_file())
        third = legacy("next")
        self.assertEqual(third.number, 3)
        self.assertTrue(third.can_fund)
        self.fund()
        self.assertEqual(legacy("inspect").available, 10)

    def test_reject_unsafe_inputs(self):
        for name, task in (("../escape", "hello"), ("x", token(5)), ("x", "a"*321)):
            with self.assertRaises((SystemExit, ValueError)):
                command(Namespace(name=name, action="create", assignment=task))
        for steps in (["Plan"], ["Final answer"], ["a"]*5, ["a", "a"], ["x\n"], [3]):
            self.assertTrue(custom_plan(json.dumps(steps))[1])
        self.assertFalse(self.calls)


class Console(SimulatedGateway, unittest.IsolatedAsyncioTestCase):
    async def test_console(self):
        self.left = 10
        self.plan = '["List activities", "Estimate time"]'
        app = Taskwell()
        async with app.run_test(size=(80, 24)) as pilot:
            async def click(key):
                self.assertTrue(await pilot.click("#" + key))
                await app.workers.wait_for_complete()
                await pilot.pause()

            app.field("name").value = "fair"
            app.field("assignment").value = "Plan a book fair."
            await click("create")
            self.assertTrue(app.state.can_fund)
            with patch("taskwell.__main__.read_token", return_value=token(10)) as read:
                await click("fund")
                await click("cancel")
                read.assert_not_called()
                await click("fund")
                await click("confirm")
                read.assert_called_once_with(True)
            self.assertEqual(app.state.available, 10)
            await click("run")
            await click("cancel")
            self.assertFalse(self.calls)
            await click("run")
            await click("confirm")
            self.assertEqual((app.state.spent, app.state.available), (4, 6))
            await click("new")
            app.field("name").value = "fair"
            await click("inspect")
            self.assertTrue(app.state.complete)
            self.assertTrue(app.query_one("#run", Button).disabled)
            self.assertIn("Plan a book fair.", app.state.output.read_text())
            await click("next")
            await click("cancel")
            self.assertEqual(app.state.number, 1)
            await click("next")
            app.screen.query_one("#task").value = "Write an invitation."
            await click("save-task")
            self.assertEqual((app.state.number, app.state.available), (2, 6))
            self.assertEqual(len(self.calls), 4)
            self.assertTrue(app.query_one("#next", Button).disabled)
            await click("run")
            await click("confirm")
            self.assertEqual((app.state.spent, app.state.available), (4, 2))
            with patch("taskwell.__main__.subprocess.run") as copy:
                await click("release")
                await click("confirm")
                self.assertTrue(app.state.closed)
                await click("release")
                await click("confirm")
                self.assertEqual(copy.call_count, 2)
                self.assertEqual(*copy.call_args_list)
            self.assertEqual(len(self.calls), 8)
