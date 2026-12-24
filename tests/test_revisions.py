import threading
import unittest
from argparse import Namespace
from unittest.mock import patch

from clear402_agent import FundedClient, PaymentPending
from textual.widgets import Button

from taskwell.__main__ import command
from taskwell.graph import Paused
from taskwell.tui import Taskwell
from test_barbecue import token
from test_topup import Balance


class Revisions(Balance, unittest.TestCase):
    def revise(self, request, previous=None, **kwargs):
        return command(Namespace(name="local", action="revise", assignment=request),
                       expected_status=previous or self.act("inspect"), report=lambda _: None, **kwargs)

    def test_follow_ups_and_cap(self):
        self.add(6)
        with self.assertRaises(SystemExit):
            self.revise("Rewrite")
        self.act("run")
        first = self.act("inspect")
        original = first.output.read_bytes()
        for invalid in ("", "a"*321, token(1)):
            with self.assertRaises(ValueError):
                self.revise(invalid)
        self.revise("Reduce the budget.")
        second = self.act("inspect")
        self.assertTrue(second.complete)
        self.assertEqual((second.spent, second.available), (6, 0))
        self.assertFalse(second.can_revise)
        self.assertEqual(first.output.read_bytes(), original)
        self.assertIn("Reduce the budget.", second.output.read_text())
        with self.assertRaises(SystemExit):
            self.revise("Do it again")
        self.add(10)
        with self.assertRaises(SystemExit):
            self.revise("Stale", second)
        with patch("clear402_agent.protocol.request", wraps=self.request) as network:
            self.revise("Keep the budget and change the date.")
        messages = next(call.kwargs["body"]["messages"] for call in network.call_args_list
                        if "Authorization" in (call.kwargs.get("headers") or {}))
        self.assertEqual(messages[0]["content"], first.assignment)
        self.assertIn("Reduce the budget.", messages[1]["content"])
        self.assertIn("Draft 5", messages[1]["content"])
        self.assertIn("change the date", messages[2]["content"])
        for i in range(3):
            self.revise(str(i)*320)
        last = self.act("inspect")
        self.assertEqual((last.spent, last.available, len(self.calls)), (10, 6, 10))
        self.assertFalse(last.can_revise)
        with self.assertRaises(SystemExit):
            self.revise("Over cap")
        self.assertEqual(self.act("next").revisions, ())

    def test_lost_response_and_report_rebuild(self):
        self.add(7)
        self.act("run")
        first = self.act("inspect")
        self.fail = True
        with patch("taskwell.__main__.time.sleep", side_effect=PaymentPending), self.assertRaises(PaymentPending):
            self.revise("Shorten the schedule")
        current = self.act("inspect")
        self.assertTrue(current.pending and current.revising)
        self.assertEqual(current.recovery.step, "Revision 1")
        self.assertFalse(current.can_continue or current.can_revise or current.top_up_limit)
        with self.assertRaises(SystemExit):
            self.revise("Another one")
        with self.assertRaises(SystemExit):
            self.act("release")
        self.act("run")
        done = self.act("inspect")
        self.assertEqual((done.available, len(self.calls)), (1, 6))
        self.assertEqual(done.output.name, "result-revision-1.md")
        self.assertTrue(first.output.exists())
        done.output.unlink()
        self.act("run")
        self.assertTrue(done.output.exists())
        self.assertEqual(len(self.calls), 6)

    def test_final_credit_interrupted_after_settlement(self):
        self.add(6)
        self.act("run")
        original = FundedClient._run

        def crash(*args):
            original(*args)
            raise RuntimeError("interrupted")

        with patch.object(FundedClient, "_run", crash), self.assertRaises(RuntimeError):
            self.revise("Shorter, please")
        self.assertFalse(self.act("inspect").synchronized)
        self.act("run")
        state = self.act("inspect")
        self.assertTrue(state.complete)
        self.assertEqual((state.available, state.spent, len(self.calls)), (0, 6, 6))

    def test_pause_with_replenished_balance(self):
        self.add(6)
        self.act("run")
        self.add(9)
        stop = threading.Event()
        stop.set()
        with self.assertRaises(Paused):
            self.revise("Change the venue", stop=stop)
        self.assertEqual(len(self.calls), 5)
        self.act("run")
        self.assertEqual(self.act("inspect").available, 9)

    def test_barbecue(self):
        self.fund()
        self.cli("run")
        args = Namespace(action="inspect", name="barbecue")
        first = command(args)
        command(Namespace(action="revise", name="barbecue", assignment="Change the menu"),
                expected_status=first, report=lambda _: None)
        state = command(args)
        self.assertEqual(state.output.name, "barbecue-revision-1.md")
        self.assertIn("outdoors only", state.output.read_text())
        self.assertTrue(first.output.exists())


class RevisionConsole(Balance, unittest.IsolatedAsyncioTestCase):
    async def test_review_and_cancel(self):
        self.add(6)
        self.act("run")
        app = Taskwell()
        async with app.run_test(size=(80, 24)) as pilot:
            async def click(key):
                self.assertTrue(await pilot.click("#" + key))
                await app.workers.wait_for_complete()
                await pilot.pause()
            app.field("name").value = "local"
            await click("inspect")
            for choice in ("cancel", "confirm"):
                await click("revise")
                app.screen.query_one("#task").value = "Give me a checklist."
                await click("save-task")
                self.assertEqual(len(self.calls), 5)
                await click(choice)
            self.assertEqual(len(self.calls), 6)
            self.assertEqual(app.state.available, 0)
            self.assertTrue(app.query_one("#revise", Button).disabled)
