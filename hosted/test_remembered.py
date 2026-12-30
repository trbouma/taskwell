"""External Session API Keys. Synthetic credentials and mocked Clear402 only."""
import unittest
from unittest.mock import patch

import httpx

import test_session_images as images
import test_session_work as work
from test_session_link import KEY, PATH
from vault import Vault


class Remembered(unittest.TestCase):
    def fixture(self, case=work.SessionWork):
        f = self.f = case()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.f.balance["session_id"] = "c"*32
        return f

    def request(self, op="remember", version=0, client=None, **fields):
        response = (client or self.f.client).post(PATH + "/remembered", headers=self.f.headers,
            json=dict(op=op, version=version, **(fields or dict(key=KEY))))
        self.assertNotIn(KEY, response.text)
        self.assertNotIn("c"*32, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response

    def remember(self):
        r = self.request()
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["handle"]

    def test_account_binding_and_offline_forget(self):
        f = self.fixture()
        self.assertEqual(f.f.check().status_code, 200)
        self.assertFalse(f.read()["remembered"])
        handle = self.remember()
        self.assertEqual(self.request(version=1).json(), dict(handle=handle))
        self.assertNotIn(KEY.encode(), Vault().path.read_bytes())
        other = f.f.login("other")
        self.assertFalse(other.get(work.PATH).json()["remembered"])
        for op in ("connect", "forget"):
            self.assertEqual(self.request(op, client=other, handle=handle).status_code, 409)
        f.client = f.f.login()
        saved, = f.read()["remembered"]
        tab = f.f.check().json()
        self.assertEqual(saved, dict(handle=handle, name="Inference Credits", number=1,
                                     credit=tab["credit"], reference=tab["reference"]))
        other_tab = other.post(PATH, headers=f.f.headers, content=KEY).json()
        self.assertNotEqual(other_tab["reference"], tab["reference"])
        self.assertEqual(other_tab["credit"], tab["credit"])
        self.assertEqual(self.request("connect", 1, handle=handle).json()["available"], 30)
        self.assertFalse(f.calls)
        f.f.balance["session_id"] = "d"*32
        self.assertEqual(self.request("connect", 1, handle=handle).status_code, 503)
        self.assertEqual(f.post(version=1, key=handle).status_code, 503)
        f.f.status = 503
        count = len(f.f.calls)
        self.assertEqual(self.request("forget", handle=handle).status_code, 409)
        self.assertEqual(self.request("forget", 1, handle=handle).status_code, 200)
        self.assertEqual(len(f.f.calls), count)
        self.assertFalse(f.read()["remembered"])
        self.assertEqual(f.post(version=2, key=handle).status_code, 409)
        f.f.exchange.assert_not_called()

    def test_authorization_and_invalid_keys(self):
        f = self.fixture()
        self.assertEqual(self.request(client=f.f.login(None)).status_code, 401)
        with patch.dict(f.headers, {"X-Taskwell-CSRF":"invalid"}):
            self.assertEqual(self.request().status_code, 403)
        self.assertEqual(self.request(key="rk-"+"a"*64).status_code, 400)
        f.f.status = 401
        self.assertFalse(self.request().is_success)
        self.assertFalse(f.read()["remembered"])

    def test_recover_after_sign_in(self):
        f = self.fixture()
        handle = self.remember()
        original = f.mock

        def lost(request):
            original(request)
            raise httpx.ReadTimeout("lost")

        with patch.object(f, "mock", lost):
            self.assertEqual(f.post(version=1, key=handle).status_code, 202)
            pending = f.read()
        self.assertEqual(pending["job"]["source"], handle)
        version = pending["version"]
        self.assertEqual(self.request("forget", version, handle=handle).status_code, 409)
        f.client = f.f.login()
        f.data = dict(op="resume", id=pending["job"]["id"], version=version, key=handle)
        self.assertEqual(f.post().status_code, 202)
        state = f.read()
        self.assertEqual(f.calls[0], f.calls[1])
        self.assertEqual(len(f.results), 1)
        self.assertEqual(state["reports"][0]["source"], handle)
        self.assertTrue(self.request("forget", state["version"], handle=handle).is_success)
        self.assertEqual(f.read()["reports"], state["reports"])

    def test_image(self):
        f = self.fixture(images.ImageWizard)
        handle = self.remember()
        self.assertEqual(self.request("connect", 1, handle=handle).json()["image"], f.offer)
        self.assertEqual(f.post(version=1, key=handle).status_code, 202)
        self.assertEqual(f.read()["reports"][0]["source"], handle)
