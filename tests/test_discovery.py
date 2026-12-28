import json
import os
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import call, patch

from taskwell import discovery
from taskwell.__main__ import main
from taskwell.graph import POLICY as P
from taskwell.tui import Taskwell


DIRECTORY = dict(name="Clear402", discovery_version=1, services={
    "fixed": {"catalogue": "/v1/models"},
    "chat": {"endpoints": [{"method": "GET", "path": "/api/terms"}]},
})


def offer(**values):
    row = dict(route_id=P.route, model=P.model, mint=P.mint, unit=P.unit,
               keyset=P.keyset, friendly_name="Inference Credits", price=1,
               paid_stub=False, provider="openrouter",
               change=dict(quote="a"*64, max_tender=1000))
    return {**row, **values}


def catalogue(*rows):
    return [DIRECTORY, dict(object="list", data=[dict(id=P.model, clear402=list(rows))]),
            dict(preview=False, routes=list(rows))]


class Discovery(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, TASKWELL_DISCOVERY_ORIGINS=P.gateway)
        env.start()
        self.addCleanup(env.stop)

    def test_cli_public_gets_only(self):
        with patch("taskwell.discovery.HTTPSConnection") as https, \
                patch("taskwell.__main__.command") as runner, \
                patch("sys.argv", ["taskwell", "rates"]), redirect_stdout(StringIO()) as out:
            conn = https.return_value
            response = conn.getresponse.return_value
            response.status, response.length = 200, None
            response.read.side_effect = [json.dumps(d).encode() for d in catalogue(offer())]
            main()
            self.assertIn("up to 10 calls", out.getvalue())
            runner.assert_not_called()
            headers = {"Accept": "application/json", "Cache-Control": "no-cache"}
            self.assertEqual(conn.request.call_args_list, [
                call("GET", "/info", headers=headers),
                call("GET", "/v1/models", headers=headers), call("GET", "/api/terms", headers=headers)])

    def test_identity_and_prices(self):
        for changes, reason in [
            ({"mint": "https://other.test"}, "Different mint"),
            ({"unit": "cmu-" + "0"*16}, "Different credit unit"),
            ({"keyset": P.keyset[:-1]+"0"}, "Different keyset"),
            ({"price": 2}, "up to 5 calls"),
            ({"unit": "sat", "change": dict(max_fee=1, quote="a"*64, max_tender=30)}, "unsupported"),
        ]:
            with self.subTest(changes=changes), patch.object(
                    discovery, "public_get", side_effect=catalogue(offer(**changes))):
                row = discovery.discover()["services"][0]["rows"][0]
                self.assertFalse(row["current"])
                self.assertIn(reason, row["reason"])

    def test_deepseek_inference_offer_has_change_only_at_primary(self):
        from taskwell.offers import INFERENCE_DEEPSEEK
        p = INFERENCE_DEEPSEEK.policy
        row = offer(model=p.model, route_id=p.route, provider="numes")
        for service in (P.gateway, "https://other.test"):
            result = discovery.describe(service, p.model, row, [row])
            self.assertIn("Change available", result["payment"])
            self.assertNotIn("exact 1-credit", result["reason"])
            self.assertIn("New balance" if service == P.gateway else "Comparison only",
                          result["reason"])

    def test_stale_quote_and_unsupported(self):
        directory, models, terms = catalogue(offer(), offer(price=True), offer(payment_method="card"),
                                  offer(paid_stub=True), offer(operation="decisions"))
        terms["routes"] = [offer(change=dict(quote="b"*64, max_tender=1000))]
        with patch.object(discovery, "public_get", side_effect=[directory, models, terms]):
            result = discovery.discover()["services"][0]
            self.assertIn("Skipped 4", result["warning"])
            self.assertIn("Stale", result["rows"][0]["reason"])
            self.assertFalse(result["rows"][0]["current"])

    def test_bad_origin_outage_and_alternative(self):
        os.environ["TASKWELL_DISCOVERY_ORIGINS"] = (
            "http://bad,https://user:secret@bad,https://bad/path,https://offline.test,https://alt.test")
        with patch.object(discovery, "public_get", side_effect=[TimeoutError(), *catalogue(offer())]) as get:
            result = discovery.discover()
            self.assertEqual(get.call_count, 4)
            self.assertNotIn("secret", str(result))
            self.assertTrue(all(s["warning"] for s in result["services"][:4]))
            self.assertFalse(result["services"][-1]["rows"][0]["current"])

    def test_redirect_not_followed(self):
        with patch("taskwell.discovery.HTTPSConnection") as https:
            conn = https.return_value
            conn.getresponse.return_value.status = 302
            self.assertIn("unavailable", discovery.report())
            conn.request.assert_called_once()


class Terminal(unittest.IsolatedAsyncioTestCase):
    async def test_rates_keep_draft(self):
        app = Taskwell()
        with patch("taskwell.tui.report", return_value="Example rates") as report, \
                patch("taskwell.tui.command") as command:
            async with app.run_test(size=(80, 24)) as pilot:
                app.field("assignment").value = "Private task"
                await pilot.click("#rates")
                await app.workers.wait_for_complete()
                await pilot.pause()
                self.assertIn("Example rates", str(app.screen.query_one("#rates-report").render()))
                await pilot.click("#close-rates")
                await pilot.pause()
                self.assertEqual(app.field("assignment").value, "Private task")
                report.assert_called_once_with()
                command.assert_not_called()
