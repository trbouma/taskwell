import hashlib
import json
import os
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import call, patch

from taskwell import discovery, metered
from taskwell.__main__ import main
from taskwell.graph import POLICY
from taskwell.tui import Taskwell


def offer(**updates):
    row = dict(provider="openrouter", model="example", route_id="metered-example",
               mint=POLICY.mint, unit=POLICY.unit, keyset=POLICY.keyset,
               friendly_name="Inference Credits", pricing="metered-v1",
               input_per_million=500, output_per_million=2000, denominator=1000000,
               rounding="ceil_total", usage_fields=["prompt_tokens", "completion_tokens"],
               output_limit=16384, max_tender=100000, max_charge_limit=10000)
    row.update(updates)
    row["rate_version"] = hashlib.sha256(json.dumps([row], sort_keys=True).encode()).hexdigest()
    return row


TEXT = "/v1/models?operation=metered"
CODING = "/v1/models?operation=metered-coding"


def directory(**services):
    return dict(name="Clear402", discovery_version=1, services=services)


def doc(*rows):
    return dict(object="list", data=list(rows))


class Metered(unittest.TestCase):
    def test_cached_pricing_and_sample(self):
        fields = dict(pricing="metered-v2", input_per_million=1000000,
                      cached_input_per_million=100000, output_per_million=1000000,
                      usage_fields=["prompt_tokens", "completion_tokens", "prompt_tokens_details.cached_tokens"])
        good = offer(**fields)
        bad = [offer(**dict(fields, **change)) for change in (
            dict(input_per_million=True), dict(output_per_million=0), dict(output_per_million=10**9),
            dict(cached_input_per_million=-1), dict(cached_input_per_million=1000001),
            dict(cached_input_per_million=False), dict(cached_input_per_million=0.1),
            dict(usage_fields=["prompt_tokens", "completion_tokens"]), dict(pricing="metered-v1"))]
        result = metered.catalogue("https://example.test", {"Text": doc(good, *bad)})
        row, = result["rows"]
        self.assertIn("100,000 cached input", row["rate"])
        self.assertIn("1,250 credits", row["reason"])
        self.assertEqual(metered.charge(good, 6267, 300, 6208), 980)

    def test_mixed_catalogues(self):
        coding = offer(coding=dict(version=1, tools=True, max_tokens=16384),
                       input_per_million=1000000, output_per_million=1000000)
        bad = [offer(**change) for change in (
            dict(input_per_million=True), dict(output_per_million=-1), dict(unit="sat"),
            dict(max_charge_limit=200000), dict(rounding="floor"), dict(pricing="fixed"),
            dict(provider="unsafe\nlabel"), dict(denominator=1), dict(coding={}),
            dict(keyset=""), dict(model=""))]
        result = metered.catalogue("https://example.test", {
            "Text": doc(offer(), *bad, dict(offer(), max_tender=3), None),
            "Coding": doc(coding, offer())})
        text, code = result["rows"]
        self.assertEqual(text["operation"], "Text")
        self.assertIn("1 credit", text["reason"])
        self.assertIn("1,250 credits", code["reason"])
        self.assertIn("10,000", code["payment"])
        self.assertIn("100,000", code["payment"])
        self.assertIn("16,384", code["payment"])
        self.assertIn("Skipped", result["warning"])
        for r in result["rows"]:
            self.assertFalse(r["current"])
            self.assertTrue({"price", "enabled", "quote"}.isdisjoint(r))

    def test_unsafe_links_and_unknown_directories_are_never_followed(self):
        for path in ("//evil.test/models", "https://evil.test/v1/models", "/../models",
                     "/%2e%2e/models", "/v1/funding/claim", "/api/paid", CODING,
                     TEXT + "&other=1", TEXT + "#fragment", None):
            info = directory(metered={"catalogue": path})
            with patch.object(discovery, "public_get", return_value=info) as get:
                result = discovery.metered_catalogue(POLICY.gateway)
                get.assert_called_once_with(POLICY.gateway, "/info")
                self.assertIn("Text rates unavailable", result["warning"])
        for bad in (None, {}, dict(directory(), discovery_version=True),
                    dict(directory(), discovery_version=2), dict(directory(), services=[])):
            with patch.object(discovery, "public_get", return_value=bad) as get:
                with self.assertRaises(ValueError):
                    discovery.metered_catalogue(POLICY.gateway)
                get.assert_called_once_with(POLICY.gateway, "/info")

    def test_only_advertised_catalogue_read(self):
        path = "/custom/models?operation=metered"
        info = directory(metered={"catalogue": path, "post": "https://ignored.test"},
                         funding={"catalogue": "/fund"}, fixed={"catalogue": "/v1/models"})
        with patch.object(discovery, "public_get", side_effect=[info, doc(offer())]) as get:
            result = discovery.metered_catalogue(POLICY.gateway)
            self.assertEqual(len(result["rows"]), 1)
            self.assertEqual(get.call_args_list, [call(POLICY.gateway, "/info"), call(POLICY.gateway, path)])
            self.assertIn("No metered coding offers", result["warning"])

    def test_metered_command_isolated_across_services(self):
        info = directory(**{"metered": {"catalogue": TEXT}, "metered-coding": {"catalogue": CODING}})
        origins = ["https://a.test", "https://b.test"]
        with (
            patch.dict(os.environ, TASKWELL_DISCOVERY_ORIGINS=",".join(origins)),
            patch.object(discovery, "public_get", side_effect=[
                info, OSError(), doc(), info, doc(offer()), dict(object="wrong")]) as get,
            patch("taskwell.__main__.command") as run,
            patch("sys.argv", ["taskwell", "rates", "--metered"]),
            redirect_stdout(StringIO()) as out,
        ):
            main()
        self.assertEqual(get.call_args_list, [
            call(origin, path) for origin in origins for path in ("/info", TEXT, CODING)])
        self.assertIn("Text rates unavailable", out.getvalue())
        self.assertIn("No metered coding offers", out.getvalue())
        self.assertIn("Inference Credits", out.getvalue())
        self.assertNotIn("--offer", out.getvalue())
        run.assert_not_called()


class Terminal(unittest.IsolatedAsyncioTestCase):
    async def test_metered_preserves_task(self):
        app = Taskwell()
        with patch("taskwell.tui.report", side_effect=["Fixed", "Coding rates"]) as report:
            async with app.run_test(size=(80, 24)) as pilot:
                app.field("assignment").value = "Private task"
                await pilot.click("#rates")
                await app.workers.wait_for_complete()
                await pilot.pause()
                await pilot.click("#metered-rates")
                await app.workers.wait_for_complete()
                await pilot.pause()
                self.assertIn("Coding rates", str(app.screen.query_one("#rates-report").render()))
                await pilot.click("#close-rates")
                self.assertEqual(app.field("assignment").value, "Private task")
                self.assertEqual(report.call_args_list, [call(), call(usage_based=True)])
