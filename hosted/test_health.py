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
            self.assertEqual(self.post(attachment=image, save_attachment=True).status_code, 202)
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
        rid = report["id"]
        preview = "/balances/session/images/" + rid
        pdf = "/balances/reports/session/" + rid + "/pdf"
        raw = self.client.get(preview).content
        self.assertNotIn(b"paDd", raw)
        self.assertEqual(Image.open(io.BytesIO(raw)).size, (32, 32))
        self.assertIn(b"/Subtype /Image", self.client.get(pdf).content)
        guest = self.f.login(None)
        self.assertEqual(guest.get(preview).status_code, 401)
        self.assertEqual(guest.get(pdf).status_code, 401)

        def share(op, report_id=rid):
            return self.client.post("/balances/shares/session/" + report_id + "/" + op,
                                    headers=self.headers, json={}).json()["url"]

        def visit(url):
            return guest.post("/share/result", headers={"Origin": self.headers["Origin"]},
                              json=url.split("#")[1])

        self.assertEqual(self.client.post("/balances/shares/session/" + rid + "/create",
            headers=self.headers, json={}).status_code, 409)
        url = share("create-with-image")
        shared = visit(url).json()
        self.assertEqual(set(shared), {"answer", "research", "parts", "attachment"})
        self.assertEqual(base64.b64decode(shared["attachment"]), raw)
        self.assertEqual(shared["answer"], "# Clock")
        share("revoke")
        self.assertEqual(visit(url).status_code, 404)
        self.assertEqual(self.post(parent=report["id"], version=state["version"], title="Shorter").status_code, 202)
        state = self.read()
        self.assertNotIn(image, json.dumps(self.calls[-1]))
        self.assertEqual(len(state["reports"]), 2)
        self.assertNotIn("attachment", visit(share("create", state["reports"][0]["id"])).json())
        jpeg = picture("JPEG")
        self.assertEqual(self.post(parent=report["id"], version=state["version"], attachment=jpeg).status_code, 202)
        self.assertEqual(len(self.read()["reports"]), 3)
        self.assertIn(jpeg, json.dumps(self.calls[-1]))
        # Clients that never displayed the new disclosure retain the original behaviour.
        state = self.read()
        self.assertNotIn("attachment", state["reports"][0])
        self.assertEqual(self.client.get(preview).content, raw)
        url = share("create-with-image")
        self.assertEqual(self.client.post(work.PATH, headers=self.headers,
            json=dict(op="delete", version=state["version"], id=rid)).status_code, 202)
        self.assertEqual(visit(url).status_code, 404)
        self.assertEqual(self.client.get(preview).status_code, 404)

    def test_reviewed_excerpt_recovery_and_revision(self):
        excerpt = "Synthetic chart\nA 42 mg"
        real = self.mock

        def lost(request):
            real(request)
            raise httpx.ReadTimeout("lost response")

        with patch.object(self, "mock", lost):
            self.assertEqual(self.post(pdf_text=excerpt).status_code, 202)
            pending = self.read()
        self.assertNotIn("42 mg", json.dumps(pending))
        self.assertEqual(self.client.post(work.PATH, headers=self.headers, json=dict(
            op="resume", version=pending["version"], id=pending["job"]["id"], key=keys.KEY)).status_code, 202)
        state = self.read()
        self.assertEqual(self.calls[0], self.calls[1])
        messages = self.calls[0][1]["messages"]
        self.assertIn("untrusted", messages[0]["content"])
        self.assertIn(self.data["title"], messages[-1]["content"])
        self.assertTrue(messages[-1]["content"].endswith(excerpt))
        self.assertNotIn("42 mg", json.dumps(state))
        report, = state["reports"]
        self.assertEqual(self.post(pdf_text="New sample", parent=report["id"],
                                   version=state["version"], title="Explain").status_code, 202)
        self.assertEqual(len(self.read()["reports"]), 2)
        self.assertNotIn("42 mg", json.dumps(self.calls[-1]))
        self.assertIn("New sample", json.dumps(self.calls[-1]))

    def test_pdf_validation_before_dispatch(self):
        for value in ("", "a"*8001, None, ["text"], "%PDF-1.4", "sk-"+"b"*64, "x\x00y"):
            self.assertEqual(self.post(pdf_text=value).status_code, 400)
        self.assertEqual(self.post(pdf_text="text", attachment=picture()).status_code, 400)
        self.assertEqual(self.post(pdf_text="text", filename="private.pdf").status_code, 400)
        self.assertFalse(self.calls)
        self.assertIsNone(self.read()["job"])

    def test_local_pdf_assets(self):
        for path in ("/pdf-review.mjs", "/vendor/pdfjs/pdf.min.mjs", "/vendor/pdfjs/pdf.worker.min.mjs"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn("javascript", response.headers["content-type"])
        self.assertEqual(self.client.get("/vendor/pdfjs/server.py").status_code, 404)

    def test_saved_jpeg_report(self):
        photo = picture("JPEG")
        self.assertEqual(self.post(attachment=photo, save_attachment=True).status_code, 202)
        report, = self.read()["reports"]
        rid = report["id"]
        result = self.client.get("/balances/session/images/" + rid)
        self.assertEqual(result.headers["content-type"], "image/png")
        self.assertEqual(Image.open(io.BytesIO(result.content)).size, (160, 160))
        other = self.f.login("another-owner")
        self.assertEqual(other.get("/balances/session/images/" + rid).status_code, 404)
        self.assertEqual(other.get("/balances/reports/session/" + rid + "/pdf").status_code, 404)
        self.assertEqual(len(self.calls), 1)

    def test_unsafe_input_never_dispatched(self):
        for bad in (None, "https://example.org/image", "data:image/png;base64,!!!!",
                    picture().replace("png", "jpeg"), sized_png(2097153), picture("JPEG", 1025)):
            self.assertEqual(self.post(attachment=bad).status_code, 400)
        self.assertIsNone(self.read()["job"])
        self.assertFalse(self.calls)

    def test_muse_profile_and_image(self):
        original = self.mock
        lookups = []
        def lost(request):
            data = json.loads(request.content)
            if "clear402_lookup" in data:
                lookups.append(data)
                return httpx.Response(200, headers={"X-Clear402-Lookup-ID": "d"*24},
                    json=dict(binding=data["clear402_lookup"],
                    answer=self.results[request.headers["idempotency-key"]]))
            original(request)
            raise httpx.ReadTimeout("lost after settlement")
        self.enterContext(patch.object(self, "mock", lost))
        offer = dict(self.offer, model=link.MUSE, route_id=link.MUSE_ROUTE,
                     provider="cheaperinference", output_limit=8192, max_charge_limit=41,
                     coding=dict(self.offer["coding"], max_tokens=8192))
        offer["rate_version"] = qwen.digest(offer)
        self.row.update(id=link.MUSE, clear402=[offer])
        profile, = self.f.check().json()["profiles"]
        self.assertEqual((profile["output"], profile["ceiling"]), (8192, 41))
        self.assertEqual(self.post(rate_version=offer["rate_version"], attachment=sized_png(1024),
                                   save_attachment=True).status_code, 202)
        state = self.read()
        self.assertFalse(state["job"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(lookups), 1)
        self.assertEqual(state["reports"][0]["delivery"], "recovered")
        self.assertEqual(state["reports"][0]["lookup_id"], "d"*24)
        self.assertEqual(set(lookups[0]), {"clear402_lookup"})
        self.assertIn("attachment", state["reports"][0])
        self.assertEqual(self.calls[0][1]["model"], link.MUSE)
        self.assertEqual(self.read()["reports"][0]["wizard"], "Health and Wellness Wizard")
        for change in (dict(provider="openrouter"), dict(route_id=link.HEALTH_ROUTE),
                       dict(model=link.HEALTH), dict(output_limit=4096,max_charge_limit=21)):
            invalid = dict(offer, **change)
            invalid["rate_version"] = qwen.digest(invalid)
            self.assertIsNone(link.profile(invalid, CARE))

    def test_extended_lingsante_profile(self):
        offer = dict(self.offer, output_limit=8192, max_charge_limit=41,
                     coding=dict(self.offer["coding"], max_tokens=8192))
        offer["rate_version"] = qwen.digest(offer)
        self.row["clear402"] = [offer]
        profile, = self.f.check().json()["profiles"]
        self.assertEqual((profile["output"], profile["ceiling"]), (8192, 41))
        self.assertEqual(self.post(rate_version=offer["rate_version"], pdf_text="sample chart").status_code, 202)
        self.assertEqual(self.read()["reports"][0]["answers"][0]["estimate"], 1)
        self.assertEqual(self.calls[0][1]["max_tokens"], 8192)
        for change in (dict(max_charge_limit=21), dict(output_per_million=5001),
                       dict(coding=self.offer["coding"]), dict(input_per_million=1)):
            invalid = dict(offer, **change)
            invalid["rate_version"] = qwen.digest(invalid)
            self.assertIsNone(link.profile(invalid, CARE))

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
