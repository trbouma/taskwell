"""Synthetic ClearCare sessions and images. No live inference."""
import base64
import io
import json
import unittest
from unittest.mock import patch

import httpx
from PIL import Image

import qwen
import session_link as link
import test_session_link as keys
import test_session_work as work
from test_managed_sessions import CARE


def picture(fmt="PNG", side=160):
    out = io.BytesIO()
    Image.effect_noise((side, side), 20).save(out, format=fmt)
    return "data:image/" + fmt.lower() + ";base64," + base64.b64encode(out.getvalue()).decode()


def sized_png(size):
    # Valid private ancillary chunk to hit the byte boundary exactly.
    import zlib

    buf = io.BytesIO()
    Image.new("RGB", (32, 32), "green").save(buf, format="PNG")
    png = buf.getvalue()
    n = size - len(png) - 12
    payload = b"paDd" + bytes(n)
    chunk = n.to_bytes(4, "big") + payload + zlib.crc32(payload).to_bytes(4, "big")
    return "data:image/png;base64," + base64.b64encode(png[:-12] + chunk + png[-12:]).decode()


class HealthWizard(unittest.TestCase):
    post = work.SessionWork.post
    read = work.SessionWork.read
    mock = work.SessionWork.mock

    def setUp(self):
        work.SessionWork.setUp(self)
        self.enterContext(patch("session_link.discover_credit", return_value=(CARE, 1000)))
        self.f.balance.update(mint=CARE.mint, unit=CARE.unit, keyset_id=CARE.keyset)
        self.row = self.f.models["data"][0]
        self.row.update(id=link.HEALTH, architecture={"input_modalities": ["text", "image"]})
        offer, = self.row["clear402"]
        offer.pop("rate_version")
        offer.update(mint=CARE.mint, unit=CARE.unit, keyset=CARE.keyset, model=link.HEALTH,
                     route_id=link.HEALTH_ROUTE, max_charge_limit=21, output_limit=4096,
                     output_per_million=5000, max_tender=1000,
                     coding=dict(version=1, tools=True, max_tokens=4096, image_input=link.HEALTH_IMAGE))
        self.offer = offer.copy()
        offer["rate_version"] = qwen.digest(offer)
        self.data.update(title="Describe this sample chart", rate_version=offer["rate_version"])

    def test_vision_recovery_and_text_revision(self):
        profile, = self.f.check().json()["profiles"]
        self.assertEqual((profile["credit"], profile["ceiling"]), (CARE.id, 21))
        image = sized_png(2097152)
        self.assertGreater(len(image), 16384)
        real = self.mock
        def lost(request):
            real(request)
            raise httpx.ReadTimeout("lost response")
        with patch.object(self, "mock", lost):
            self.assertEqual(self.post(attachment=image).status_code, 202)
            pending = self.read()
        self.assertNotIn(image, json.dumps(pending))
        resume = dict(op="resume", version=pending["version"], id=pending["job"]["id"], key=keys.KEY)
        self.assertEqual(self.client.post(work.PATH, headers=self.headers, json=resume).status_code, 202)
        state = self.read()
        self.assertEqual(self.calls[0], self.calls[1])
        payload = self.calls[0][1]
        self.assertEqual(payload["messages"][-1]["content"][1]["image_url"]["url"], image)
        self.assertEqual(payload["messages"][0]["role"], "system")
        report, = state["reports"]
        self.assertEqual(report["wizard"], "Health and Wellness Wizard")
        self.assertEqual(report["answers"][0]["estimate"], 1)
        self.assertNotIn(image, json.dumps(state))
        self.assertEqual(self.post(parent=report["id"], version=state["version"], title="Shorter").status_code, 202)
        state = self.read()
        self.assertNotIn(image, json.dumps(self.calls[-1]))
        self.assertEqual(len(state["reports"]), 2)
        jpeg = picture("JPEG")
        self.assertEqual(self.post(parent=report["id"], version=state["version"], attachment=jpeg).status_code, 202)
        self.assertEqual(len(self.read()["reports"]), 3)
        self.assertIn(jpeg, json.dumps(self.calls[-1]))

    def test_unsafe_input_never_dispatched(self):
        for bad in (None, "https://example.org/image", "data:image/png;base64,!!!!",
                    picture().replace("png", "jpeg"), sized_png(2097153), picture("JPEG", 1025)):
            self.assertEqual(self.post(attachment=bad).status_code, 400)
        self.assertIsNone(self.read()["job"])
        self.assertFalse(self.calls)

    def test_offer_mismatch(self):
        for change in (dict(output_per_million=5001), dict(route_id="other"),
                       dict(coding=dict(version=1, tools=True, max_tokens=4096)),
                       dict(max_charge_limit=22), dict(provider="ollama")):
            offer = dict(self.offer, **change)
            offer["rate_version"] = qwen.digest(offer)
            self.row["clear402"] = [offer]
            self.assertEqual(self.f.check().json()["profiles"], [])
            self.assertEqual(self.post(rate_version=offer["rate_version"]).status_code, 409)
        wrong = dict(self.offer, **link.IDENTITY)
        wrong["rate_version"] = qwen.digest(wrong)
        self.assertIsNone(link.profile(wrong, qwen.CREDIT))
        self.assertFalse(self.calls)
