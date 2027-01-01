"""Synthetic Clear402 image purchases against the hosted ASGI application."""
import base64
import hashlib
import io
import json
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from PIL import Image

import qwen
import session_images as images
import test_session_link as link
import test_session_work as work


class ImageWizard(unittest.TestCase):
    post = work.SessionWork.post
    read = work.SessionWork.read

    def setUp(self):
        work.SessionWork.setUp(self)
        self.offer = dict(mint=qwen.MINT, unit=qwen.UNIT, keyset_id=qwen.KEYSET,
            model=images.MODEL, provider="openrouter", price=5000, max_tender=100000,
            download_seconds=86400, max_prompt_chars=1500, size="1024x1024", quality="low",
            n=1, output_format="png", response_format="b64_json")
        version = hashlib.sha256(json.dumps(["session-image-v1", self.offer], sort_keys=True).encode()).hexdigest()
        self.offer["rate_version"] = version
        self.f.balance["available"] = 12000
        self.data.update(op="image", title="A summer picnic", rate_version=version)
        original = self.f.gateway

        def gateway(request):
            if request.url.path == "/v1/images/models":
                self.assertEqual(request.headers["Authorization"], "Bearer " + link.KEY)
                return httpx.Response(200, json=dict(object="list", data=[self.offer]))
            return original(request)
        self.f.gateway = gateway
        output = io.BytesIO()
        Image.new("RGB", (1024, 1024)).save(output, format="PNG")
        self.png = output.getvalue()
        self.mode = "ok"

    def mock(self, request):
        self.assertEqual(str(request.url), "https://compute.safebox.dev/v1/images/generations")
        self.assertEqual(request.headers["Authorization"], "Bearer " + link.KEY)
        retry = request.headers["Idempotency-Key"]
        payload = json.loads(request.content)
        self.calls.append((retry, payload))
        if self.mode == "timeout":
            return httpx.Response(504, json=dict(error=dict(code="image_timeout")))
        if retry not in self.results:
            charge = 4900 if "max_charge" in self.offer else 5000
            self.f.balance["available"] -= charge
            now = int(time.time()) - (86401 if self.mode == "expired" else 0)
            self.results[retry] = dict(id=retry, created=now, expires_at=now+86400, terms=self.offer.copy(),
                charged=charge, remaining=self.f.balance["available"], sha256=hashlib.sha256(self.png).hexdigest())
            if "max_charge" in self.offer:
                self.results[retry]["usage"] = dict(prompt_tokens=99, completion_tokens=196, total_tokens=295)
        receipt = self.results[retry].copy()
        if self.mode == "overcharge":
            receipt["charged"] = 5000
        if self.mode == "expired":
            return httpx.Response(410, json=dict(error=dict(code="image_expired"), receipt=receipt))
        if self.mode == "broken":
            receipt["sha256"] = "0"*64
        return httpx.Response(200, json=dict(created=receipt["created"], receipt=receipt,
            data=[dict(media_type="image/png", b64_json=base64.b64encode(self.png).decode())]))

    def meter(self, rate=25000000):
        self.offer.pop("rate_version")
        self.offer.pop("price", None)
        self.offer.update(max_charge=5000, pricing="metered-v2", input_per_million=0,
                          cached_input_per_million=0, output_per_million=rate,
                          denominator=1000000, rounding="ceil_total")
        version = hashlib.sha256(json.dumps(["session-image-v1", self.offer], sort_keys=True).encode()).hexdigest()
        self.offer["rate_version"] = version
        self.data["rate_version"] = version

    def test_metered_receipt_and_rate_change(self):
        self.meter()
        self.assertEqual(self.f.check().json()["image"], self.offer)
        self.mode = "overcharge"
        self.assertEqual(self.post().status_code, 202)
        state = self.read()
        self.assertFalse(state["reports"])
        self.assertEqual(state["job"]["ceiling"], 5000)
        self.assertEqual(state["job"]["model"], images.MODEL)
        self.assertEqual(state["job"]["wizard"], "Image Wizard")
        self.assertFalse(state["job"]["revision"])
        self.assertNotIn("payload", state["job"])
        self.assertNotIn("binding", state["job"])
        self.mode = "ok"
        self.meter(20000000)
        self.assertEqual(self.client.post(work.PATH, headers=self.headers, json=dict(
            op="resume", version=state["version"], id=state["job"]["id"], key=link.KEY)).status_code, 202)
        receipt = self.read()["reports"][0]["image"]
        self.assertEqual(receipt["usage"]["completion_tokens"], 196)
        self.assertEqual(receipt["charged"], 4900)
        self.assertEqual(receipt["remaining"], 7100)
        self.assertEqual(self.calls, [self.calls[0]] * 2)

    def test_metered_rates_and_cap(self):
        self.meter()
        version = self.data["rate_version"]
        self.meter(30000000)
        self.assertEqual(self.post(rate_version=version).status_code, 409)
        self.assertFalse(self.calls)
        terms = images.verify(self.offer)
        usage = dict(prompt_tokens=99, completion_tokens=196, total_tokens=295)
        self.assertEqual(images.expected_charge(terms, dict(usage=usage)), 5000)
        with self.assertRaises(ValueError):
            images.expected_charge(terms, dict(usage=dict(usage, total_tokens=1)))
        self.meter(0)
        self.assertIsNone(self.f.check().json()["image"])

    def test_managed_session_binding(self):
        import server
        import session_work
        from vault import Vault
        history = session_work.History(Vault(), dict(iss=server.ISSUER, sub="private-test-user"))
        handle = "managed:" + "b"*32
        state = history.read()
        state["managed"] = {qwen.CREDIT.id: dict(handle=handle, spend=link.KEY, session_id="bound")}
        history.save(state)
        self.f.balance["session_id"] = "different"
        self.assertEqual(self.post(key=handle, version=state["version"]).status_code, 503)
        self.assertFalse(self.calls)
        self.f.balance["session_id"] = "bound"
        self.assertEqual(self.post(key=handle, version=state["version"]).status_code, 202)
        report, = self.read()["reports"]
        self.assertEqual(report["source"], handle)
        self.assertEqual(report["image"]["charged"], 5000)
        self.assertEqual(history.read()["managed"], state["managed"])

    def test_large_session_balance_and_image_receipt(self):
        self.f.balance["available"] = 145611
        self.assertEqual(self.f.check().json()["image"], self.offer)
        self.assertEqual(self.post().status_code, 202)
        report, = self.read()["reports"]
        self.assertEqual(report["image"]["charged"], 5000)
        self.assertEqual(self.f.balance["available"], 140611)

    def test_eligibility_and_price(self):
        self.assertEqual(self.f.check().json()["image"], self.offer)
        self.assertEqual(self.post(rate_version="0"*64).status_code, 409)
        self.assertEqual(self.post(title="x"*1501).status_code, 400)
        self.assertEqual(self.post(op="start").status_code, 409)
        for amount in (4999, 2**31):
            self.f.balance["available"] = amount
            self.assertEqual(self.post().status_code, 409)
        self.f.balance["available"] = 12000
        self.offer["price"] = 5001
        self.assertEqual(self.post().status_code, 409)
        self.assertTrue(self.f.check().json()["profiles"])
        self.assertFalse(self.calls)

    def test_generated_image_pdf_respects_expiry(self):
        self.assertEqual(self.post().status_code, 202)
        report, = self.read()["reports"]
        path = "/balances/reports/session/" + report["id"] + "/pdf"
        self.assertIn(b"/Subtype /Image", self.client.get(path).content)
        with patch("session_images.time.time", return_value=report["image"]["expires_at"] + 1):
            self.assertEqual(self.client.get(path).status_code, 410)
        self.assertEqual(len(self.calls), 1)

    def test_private_download_revisions_and_delete(self):
        self.assertEqual(self.post().status_code, 202)
        state = self.read()
        report, = state["reports"]
        self.assertEqual(self.calls[0][1], dict(model=images.MODEL, rate_version=self.data["rate_version"],
                                               prompt=self.data["title"]))
        self.assertNotIn(base64.b64encode(self.png).decode(), str(state))
        self.assertEqual(report["image"]["remaining"], 7000)
        path = "/balances/session/images/" + report["id"]
        download = self.client.get(path)
        self.assertEqual(download.content, self.png)
        self.assertEqual(download.headers["cache-control"], "no-store")
        self.assertEqual(self.f.login("other").get(path).status_code, 404)
        self.assertEqual(self.post(version=state["version"], parent=report["id"], title="A winter picnic").status_code, 202)
        state = self.read()
        revision, prior = state["reports"]
        self.assertEqual(revision["parent"], prior["id"])
        self.assertEqual(revision["image"]["remaining"], 2000)
        self.assertEqual(self.client.post(work.PATH, headers=self.headers,
            json=dict(op="delete", version=state["version"], id=report["id"])).status_code, 202)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get("/balances/data").json(), self.before)
        self.assertEqual(len(self.calls), 2)

    def test_ambiguous_response_replays_after_depletion(self):
        self.f.balance["available"] = 5000
        self.mode = "broken"
        self.assertEqual(self.post().status_code, 202)
        state = self.read()
        self.mode = "ok"
        self.assertEqual(self.client.post(work.PATH, headers=self.headers, json=dict(
            op="resume", version=state["version"], id=state["job"]["id"], key=link.KEY)).status_code, 202)
        self.assertEqual(self.read()["reports"][0]["image"]["remaining"], 0)
        self.assertEqual(self.calls, [self.calls[0]] * 2)

    def test_expired_receipt(self):
        self.mode = "expired"
        self.assertEqual(self.post().status_code, 202)
        report, = self.read()["reports"]
        self.assertEqual(report["image"]["charged"], 5000)
        self.assertEqual(self.client.get("/balances/session/images/" + report["id"]).status_code, 410)

    def test_terminal_timeout(self):
        self.mode = "timeout"
        self.assertEqual(self.post().status_code, 202)
        state = self.read()
        self.assertIsNone(state["job"])
        self.assertEqual(state["failure"], "image_timeout")
        self.assertFalse(state["reports"])


class GraphicDesignWizard(unittest.TestCase):
    post = work.SessionWork.post
    read = work.SessionWork.read

    def setUp(self):
        ImageWizard.setUp(self)
        self.vector = dict(mint=qwen.MINT, unit=qwen.UNIT, keyset_id=qwen.KEYSET,
            provider="cheaperinference", model="cheaperinference://recraft-v4", n=1,
            style="vector_illustration", output_format="svg", response_format="b64_json",
            pricing="metered-svg-v1", max_charge=1000, output_per_million=100000,
            denominator=1000000, rounding="ceil_total", max_tender=100000, tokenizer="qwen3",
            tokenizer_sha256=images.TOKENIZER_SHA256, token_basis="delivered_svg_utf8",
            add_special_tokens=False, max_bytes=524288, download_seconds=86400,
            max_prompt_chars=1500)
        self.price()
        self.data["rate_version"] = self.vector["rate_version"]
        original = self.f.gateway

        def gateway(request):
            if str(request.url) == "https://compute.safebox.dev/v1/images/models?format=svg":
                self.assertEqual(request.headers["Authorization"], "Bearer " + link.KEY)
                return httpx.Response(200, json=dict(object="list", data=[self.vector]))
            return original(request)
        self.f.gateway = gateway
        self.svg = (b'<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" '
                    b'viewBox="0 0 1024 1024"><path d="M0 0L9 9L5 0Z"/></svg>')

    def price(self):
        self.vector.pop("rate_version", None)
        self.vector["rate_version"] = hashlib.sha256(
            json.dumps(["session-image-v1", self.vector], sort_keys=True).encode()).hexdigest()

    def mock(self, request):
        self.assertEqual(str(request.url), "https://compute.safebox.dev/v1/images/generations")
        self.assertEqual(request.headers["Authorization"], "Bearer " + link.KEY)
        retry = request.headers["Idempotency-Key"]
        payload = json.loads(request.content)
        self.calls.append((retry, payload))
        if retry not in self.results:
            now = int(time.time())
            self.f.balance["available"] -= 573
            self.results[retry] = dict(id=retry, created=now, expires_at=now+86400,
                terms=self.vector.copy(), charged=573, remaining=self.f.balance["available"],
                sha256=hashlib.sha256(self.svg).hexdigest(), usage=dict(svg_tokens=5721))
        receipt = self.results[retry].copy()
        if self.mode == "overcharge":
            receipt["charged"] = 574
        return httpx.Response(200, json=dict(receipt=receipt,
            data=[dict(media_type="image/svg+xml", b64_json=base64.b64encode(self.svg).decode())]))

    def test_discovery_and_authorization(self):
        data = self.f.check().json()
        self.assertEqual(data["image"], self.offer)
        self.assertEqual(data["vector"], self.vector)
        self.f.balance["available"] = 999
        self.assertIsNone(self.f.check().json()["vector"])
        self.assertEqual(self.post().status_code, 409)
        self.f.balance["available"] = 1000
        self.assertIsNone(self.f.check().json()["image"])
        self.assertEqual(self.f.check().json()["vector"], self.vector)
        self.vector["output_per_million"] = 200000
        self.price()
        self.assertEqual(self.post().status_code, 409)
        self.vector["tokenizer_sha256"] = "0"*64
        self.price()
        self.assertIsNone(self.f.check().json()["vector"])
        self.assertFalse(self.calls)

    def test_replay_after_rate_change_and_download(self):
        self.f.balance["available"] = 1000
        self.mode = "overcharge"
        self.assertEqual(self.post().status_code, 202)
        state = self.read()
        self.assertEqual(state["job"]["wizard"], "Graphic Design Wizard")
        self.assertEqual(state["job"]["ceiling"], 1000)
        self.assertFalse(state["reports"])
        self.mode = "ok"
        self.vector["output_per_million"] = 200000
        self.price()
        self.assertEqual(self.client.post(work.PATH, headers=self.headers, json=dict(
            op="resume", version=state["version"], id=state["job"]["id"], key=link.KEY)).status_code, 202)
        report, = self.read()["reports"]
        self.assertEqual(self.calls[0], self.calls[1])
        self.assertEqual(self.calls[0][1], dict(model=images.VECTOR_MODEL, prompt=self.data["title"],
                                                rate_version=self.data["rate_version"]))
        self.assertEqual(report["image"]["charged"], 573)
        self.assertEqual(report["image"]["remaining"], 427)
        self.assertEqual(report["image"]["usage"], {"svg_tokens":5721})
        path = "/balances/session/images/" + report["id"]
        response = self.client.get(path)
        self.assertEqual(response.content, self.svg)
        self.assertEqual(response.headers["content-type"], "image/svg+xml")
        self.assertIn("sandbox", response.headers["content-security-policy"])
        # The container copies the logo from assets into the server root.
        with patch("server.ROOT", Path(__file__).resolve().parents[1] / "assets"):
            logo = self.client.get("/taskwell-logo.svg")
            self.assertEqual(logo.status_code, 200)
            self.assertNotIn("content-disposition", logo.headers)
        self.assertEqual(self.f.login("other").get(path).status_code, 404)

    def test_charge_and_active_content(self):
        for n, cost in [(1,1), (10,1), (11,2), (5721,573), (16000,1000)]:
            self.assertEqual(images.expected_charge(self.vector, dict(usage=dict(svg_tokens=n))), cost)
        for n in [0, True, 1.2, 524289]:
            with self.assertRaises(ValueError):
                images.expected_charge(self.vector, dict(usage=dict(svg_tokens=n)))
        for unsafe in [b'<!DOCTYPE svg>'+self.svg, self.png,
                       self.svg.replace(b'<path', b'<path onload="alert(1)"'),
                       self.svg.replace(b'<path', b'<path fill="url(https://example.com)"'),
                       self.svg.replace(b'</svg>', b'<script>alert(1)</script></svg>')]:
            with self.assertRaises(ValueError):
                images.validate_svg(unsafe)
        self.svg = unsafe
        self.assertEqual(self.post().status_code, 202)
        state = self.read()
        self.assertFalse(state["reports"])
        self.assertIn("job", state)
