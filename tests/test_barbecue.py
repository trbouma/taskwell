import base64
import json
import secrets
import tempfile
import unittest
from argparse import Namespace
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import cbor2
from clear402_agent import FundingRequired, PaymentPending, PolicyError, ReviewRequired

from taskwell.__main__ import command
from taskwell.graph import LIMIT, POLICY, TOPICS, parse_plan, safe_draft

P = POLICY


def encode(data):
    return base64.urlsafe_b64encode(cbor2.dumps(data)).decode().rstrip("=")


def token(n, unit=P.unit):
    proofs = [{"a": 1, "s": secrets.token_hex(16), "c": b"\x02" + bytes(32)}
              for _ in range(n)]
    return "cashuB" + encode({"m": P.mint, "u": unit,
                               "t": [{"i": bytes.fromhex(P.keyset), "p": proofs}]})


class SimulatedGateway:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.folder = self.home / ".taskwell" / "barbecue"
        self.calls = {}
        self.price = 1
        self.fail = False
        self.plan = json.dumps([[t] for t in TOPICS])
        self.asset = dict(mint=P.mint, unit=P.unit)
        self.challenge = "creqA" + encode({"a": 1, "u": P.unit, "m": [P.mint]})
        for mock in (patch.object(Path, "home", return_value=self.home),
                     patch("clear402_agent.protocol.request", self.request)):
            mock.start()
            self.addCleanup(mock.stop)

    def request(self, origin, path, *, body=None, headers=None, status=200):
        if path.startswith("/api/terms"):
            return dict(self.asset, keyset=P.keyset, route_id=P.route, model=P.model,
                        paid_stub=False, preview=False, price=self.price, early_reply=False,
                        change=dict(quote="a"*64, max_tender=1000), challenge=self.challenge)
        self.assertEqual(origin, P.gateway)
        if path == "/info":
            return dict(funding=dict(self.asset, keyset_id=P.keyset, max_amount=1000,
                                     refresh="/v1/funding/refresh", fee=0, recovery_seconds=86400))
        if path == "/v1/funding/refresh":
            self.assertEqual(set(body), {"token"})
            self.assertEqual(set(headers), {"Idempotency-Key"})
            return dict(self.asset, keyset_id=P.keyset, amount=self.left, token=token(self.left))
        self.assertEqual(path, "/v1/chat/completions?route=inference-mistral")
        self.assertNotIn("cashuB", json.dumps(body))
        self.assertLessEqual(len(body["messages"]), 9)
        if status == 402:
            return self.challenge
        pid = headers["Idempotency-Key"]
        if pid not in self.calls:
            self.left -= 1
            index = len(self.calls)
            text = self.plan if index == 0 else "Draft " + str(index) + "x"*1050
            response = dict(model=P.model, object="chat.completion", settlement="settled",
                            id="chatcmpl-" + secrets.token_hex(16),
                            choices=[dict(message=dict(role="assistant", content=text))])
            if self.left:
                response["payment"] = dict(self.asset, keyset=P.keyset, received=self.left+1,
                                           charged=1, change=self.left, change_token=token(self.left))
            self.calls[pid] = response
        if self.fail:
            self.fail = False
            raise TimeoutError()
        return self.calls[pid]

    def cli(self, action, amount=10, value=None):
        with patch("taskwell.__main__.read_token", return_value=value or token(amount)), redirect_stdout(StringIO()) as out:
            command(Namespace(action=action, name="barbecue", clipboard=False, amount=amount))
            return out.getvalue()

    def fund(self, amount=10):
        self.left = amount
        self.cli("fund", amount)


class Barbecue(SimulatedGateway, unittest.TestCase):
    def test_replay_and_release(self):
        self.fund()
        self.assertIn("8 spent | 2 left", self.cli("run"))
        self.cli("run")
        self.assertEqual(len(self.calls), 8)
        self.assertIn("Final Review", (self.folder / "barbecue.md").read_text())
        self.assertNotIn(b"cashuB", (self.folder / "tasks.sqlite3").read_bytes())
        with patch("taskwell.__main__.subprocess.run") as copy:
            self.cli("release")
            self.cli("release")
            self.assertEqual(copy.call_args_list[0], copy.call_args_list[1])
            from taskwell.token_sharing import standard
            value = copy.call_args.kwargs["input"].decode()
            self.assertTrue(value.startswith("cashub1"))
            P.proofs(standard(value), 2)
            command(Namespace(action="release", name="barbecue", format="cashuB"))
            self.assertEqual(copy.call_args.kwargs["input"].decode(), standard(value))
        with self.assertRaises(ReviewRequired):
            self.cli("run")

    def test_resume_pending(self):
        self.fund()
        self.fail = True
        with patch("taskwell.__main__.time.sleep", side_effect=PaymentPending), self.assertRaises(PaymentPending):
            self.cli("run")
        with self.assertRaises(SystemExit):
            self.cli("fund")
        self.assertIn("Pending: True", self.cli("status"))
        self.cli("run")
        self.assertEqual(len(self.calls), 8)

    def test_interruption_after_settlement(self):
        self.fund(1)
        from clear402_agent import FundedClient
        original = FundedClient._run

        def crash(*args):
            original(*args)
            raise RuntimeError("interrupted")

        with patch.object(FundedClient, "_run", crash), self.assertRaises(RuntimeError):
            self.cli("run")
        with self.assertRaises(FundingRequired):
            self.cli("run")
        self.assertIn("Checkpointed charges: 1", self.cli("status"))
        self.assertEqual(len(self.calls), 1)
        with self.assertRaises(SystemExit):
            self.cli("fund", 10)
        self.fund(7)
        self.assertIn("8 spent | 0 left", self.cli("run"))
        self.assertEqual(len(self.calls), 8)

    def test_wrong_asset_and_price(self):
        with self.assertRaises(PolicyError):
            self.cli("fund", value=token(10, "sat"))
        self.fund()
        self.price = 2
        with self.assertRaises(PolicyError):
            self.cli("run")
        self.assertFalse(self.calls)

    def test_automatic_pending_retry(self):
        self.fund()
        self.fail = True
        with patch("taskwell.__main__.time.sleep") as sleep:
            self.assertIn("8 spent | 2 left", self.cli("run"))
            sleep.assert_called_once_with(3)
        self.assertEqual(len(self.calls), 8)

    def test_indoor_grilling_screen(self):
        text = safe_draft("Weather plan\n- Move grills inside or cancel grilling, opt for pre-cooked food.")
        self.assertNotIn("Move grills inside", text)
        self.assertIn("outdoors only", text)

    def test_untrusted_plan(self):
        for proposal in ("buy anything", '[["menu"]]', json.dumps([[t] for t in TOPICS]*4)):
            self.assertEqual(parse_plan(proposal), (list(TOPICS), True))
        self.plan = '[["schedule","volunteers"],["menu","shopping"],["expenses","weather"]]'
        self.fund()
        self.assertIn("5 spent | 5 left", self.cli("run"))
        self.assertLessEqual(len(self.calls), LIMIT)
