"""Test the signed-in recovery boundary with synthetic pre-upgrade journals."""
import os
import unittest
from unittest.mock import patch

import httpx
import server
import test_assignments
import test_balances as legacy
import test_gateway
import test_qwen


class Retirement(unittest.TestCase):
    def fixture(self, case=legacy.Balances):
        f = case()
        self.addCleanup(f.doCleanups)
        f.setUp()
        return f

    def test_account_and_guest_have_separate_payment_paths(self):
        with patch.dict(os.environ, TASKWELL_ASSIGNMENTS="true", TASKWELL_TESTDRIVE="true",
                        TASKWELL_METERED_ASSIGNMENTS="true", TASKWELL_FUNDING_GATEWAY="true"):
            f = self.fixture()
        page = f.client.get("/balances").text
        self.assertIn('data-recovery-only="yes"', page)
        for control in ("input", "review", "confirm-deposit", "qr-create", "qr-form"):
            self.assertNotIn(f'id="{control}"', page)
        for control in ("managedToken", "sessionKey", "withdraw", "resume-deposit", "qr-check"):
            self.assertIn(f'id="{control}"', page)
        guest = f.login(None).get("/testdrive").text
        self.assertIn('id="confirm-deposit"', guest)
        self.assertNotIn("data-recovery-only", guest)
        for op in ("review", "fund"):
            self.assertEqual(f.post(op, token=legacy.token("rejected")).status_code,409)
        self.assertEqual(f.post("qr-create", amount=1).status_code,409)
        f.exchange.assert_not_called()

    def test_lost_deposit_then_repeatable_cashout(self):
        f = self.fixture()
        with legacy.before_retirement():
            f.exchange.side_effect = httpx.ReadTimeout("lost")
            self.assertEqual(f.post("fund", token=legacy.token("prior")).json()["deposit_status"], "pending")
        f.app = server.create_app(f.cache, "test")
        f.client = f.login()
        f.exchange.side_effect = legacy.swap
        self.assertEqual(f.post("resume-deposit",1).json()["balance"]["available"], 2)
        self.assertEqual(f.post("fund",2,token=legacy.token("new")).status_code,409)
        result = f.post("withdraw",2).json()
        self.assertEqual(result["balance"]["pending"],2)
        self.assertEqual(f.post("resume",3,client=f.login("other")).status_code,409)
        self.assertEqual(f.post("resume",3,client=f.login()).json()["token"],result["token"])
        self.assertEqual(f.post("ack",3).json()["balance"]["pending"],0)
        self.assertEqual(f.post("resume",4).status_code,409)

    def test_issued_quote_remains_visible(self):
        f = self.fixture(test_gateway.Gateway)
        with legacy.before_retirement():
            f.start()
        self.assertEqual(f.post("qr-create", amount=2).status_code,409)
        self.assertTrue(any(b.get("qr_pending") for b in f.client.get("/balances/data").json()))
        self.assertEqual(f.post("qr-status").json()["state"],"preparing")

    def test_disabling_metered_work_does_not_reopen_fixed_purchases(self):
        with patch.dict(os.environ, TASKWELL_METERED_ASSIGNMENTS="false"):
            f = self.fixture(test_assignments.Assignments)
        with legacy.before_retirement():
            f.fund()
        self.assertEqual(f.start().status_code,409)
        self.assertFalse(f.calls)

    def test_pending_purchase_keeps_original_retry(self):
        f = self.fixture(test_qwen.Qwen)
        self.assertEqual(f.start().status_code,409)
        self.assertFalse(f.paid)
        self.assertEqual(f.row()["available"],1000)
        with legacy.before_retirement():
            f.fault = "lost"
            self.assertEqual(f.start().status_code,200)
            f.wait("pending")
        f.fault = None
        self.assertEqual(f.retry().status_code,200)
        self.assertTrue(f.wait()["available"])
        self.assertEqual(f.paid[0],f.paid[1])
        self.assertEqual(f.start().status_code,409)
        self.assertEqual(len(f.paid),2)
