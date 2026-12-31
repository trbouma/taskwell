"""Session inspection with synthetic keys and an in-process Clear402 transport."""
import os
import unittest
from unittest.mock import patch

import httpx

import qwen
import session_link
import test_balances

KEY = "sk-" + "a" * 64
PATH = "/balances/session"


def model():
    offer = dict(session_link.IDENTITY, model=qwen.MODEL, route_id=qwen.ROUTE, pricing="metered-v2")
    return dict(id=qwen.MODEL, session={"delivery": "after_settlement"}, clear402=[offer])


class SessionLink(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, TASKWELL_ASSIGNMENTS="true",
                                     TASKWELL_METERED_ASSIGNMENTS="true", TASKWELL_TESTDRIVE="true"))
        fixture = test_balances.Balances()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.login, self.client = fixture.login, fixture.client
        self.headers, self.cache = fixture.headers, fixture.cache
        self.exchange = fixture.exchange
        self.headers["Content-Type"] = "text/plain"
        self.balance = dict(mint=qwen.MINT, unit=qwen.UNIT, keyset_id=qwen.KEYSET,
                            state="active", available=30, reserved=0, private=KEY)
        self.models = dict(object="list", data=[model(), {"id": "discovery-only"}])
        self.calls = []
        self.status = 200
        real = httpx.AsyncClient

        def client(**kwargs):
            self.assertFalse(kwargs["trust_env"])
            self.assertFalse(kwargs["follow_redirects"])
            return real(transport=httpx.MockTransport(self.gateway), **kwargs)

        self.enterContext(patch("session_link.httpx.AsyncClient", side_effect=client))

    def gateway(self, request):
        self.assertEqual(request.headers["Authorization"], "Bearer " + KEY)
        self.assertEqual(request.method, "GET")
        if str(request.url) == "https://compute.safebox.dev/v1/images/models?format=svg":
            return httpx.Response(200, json={"object":"list", "data":[]})
        self.assertEqual(str(request.url), "https://compute.safebox.dev" + request.url.path)
        self.calls.append(request.url.path)
        return httpx.Response(self.status, headers={"Location": "https://example.invalid"},
                              json=self.balance if request.url.path.endswith("/balance") else self.models)

    def check(self, key=KEY):
        response = self.client.post(PATH, headers=self.headers, content=key)
        self.assertNotIn(key, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response

    def test_inspection_only(self):
        self.assertIn('id="clearSession"', self.client.get("/balances").text)
        self.assertNotIn("session-link.js", self.client.get("/testdrive").text)
        self.assertEqual(self.client.post("/testdrive/session").status_code, 404)
        before = self.cache.copy()
        result = self.check().json()
        self.assertEqual(result["available"], 30)
        self.assertEqual(result["models"], [dict(model=qwen.MODEL, route=qwen.ROUTE)])
        self.assertEqual(self.calls, ["/v1/session/balance", "/v1/models"])
        self.assertEqual(self.cache, before)
        self.exchange.assert_not_called()
        self.balance.update(available=0, reserved=30)
        self.assertEqual(self.check().json()["reserved"], 30)
        self.balance.update(state="depleted", reserved=0)
        self.models["data"] = []
        self.assertEqual(self.check().json()["models"], [])

    def test_local_rejection(self):
        self.assertEqual(self.login(None).post(PATH, headers=self.headers, content=KEY).status_code, 401)
        for value in ("rk-" + "a"*64, "cashuBabc", KEY+"a", "sk-abc"):
            self.assertEqual(self.check(value).status_code, 400)
        for header in self.headers:
            with patch.dict(self.headers, {header: "invalid"}):
                self.assertEqual(self.check().status_code, 403)
        self.assertFalse(self.calls)

    def test_fail_closed(self):
        for status in (401, 302, 500):
            self.status = status
            self.assertEqual(self.check().status_code, 401 if status == 401 else 503)
        self.status = 200
        for changes in (dict(unit="sat"), dict(available=True), dict(reserved=-1)):
            with patch.dict(self.balance, changes):
                self.assertEqual(self.check().status_code, 503)
        self.assertNotIn("/v1/models", self.calls)
        self.models["data"][0]["clear402"][0]["mint"] = "wrong"
        self.assertEqual(self.check().status_code, 503)
