import json
import threading
import unittest
from argparse import Namespace
from http.client import HTTPConnection
from unittest.mock import patch

from taskwell.__main__ import command
from taskwell.web import LocalServer, render_report
from test_barbecue import SimulatedGateway, token


class Browser(SimulatedGateway, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.server = LocalServer()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.version = 0

    def post(self, action, *, expect=200, headers=None, **fields):
        conn = HTTPConnection(self.server.host, timeout=5)
        self.addCleanup(conn.close)
        data = {"action": action, "version": self.version, "name": "fair", **fields}
        auth = {"Origin": self.server.origin, "Content-Type": "application/json",
                "X-Taskwell": self.server.key, **(headers or {})}
        conn.request("POST", "/api", json.dumps(data), auth)
        response = conn.getresponse()
        self.assertEqual(response.status, expect)
        raw = response.read()
        self.assertNotIn(b"cashuB", raw)
        self.assertNotIn(self.server.key.encode(), raw)
        if raw:
            state = json.loads(raw)
            self.version = state["version"]
            return state

    def test_workspace_terminology(self):
        conn = HTTPConnection(self.server.host, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/")
        page = conn.getresponse().read().decode()
        self.assertIn("My Taskwells", page)
        self.assertIn('id="run" class="primary">Do a Taskwell</button>', page)
        self.assertIn('id="next">New Taskwell</button>', page)

    def test_rates_isolated_from_workspace(self):
        headers = {"Origin": self.server.origin, "Content-Type": "application/json",
                   "X-Taskwell": self.server.key}
        with patch("taskwell.web.discover", return_value={"services": []}) as discover, \
                patch.object(self.server.workspace, "handle") as handle:
            for extra, status in [({}, 200), ({"origin": "https://other.test"}, 400)]:
                conn = HTTPConnection(self.server.host, timeout=5)
                self.addCleanup(conn.close)
                conn.request("POST", "/api", json.dumps({"action": "rates", **extra}), headers)
                self.assertEqual(conn.getresponse().status, status)
            discover.assert_called_once_with()
            handle.assert_not_called()

    def test_metered_isolated_from_workspace(self):
        headers = {"Origin": self.server.origin, "Content-Type": "application/json",
                   "X-Taskwell": self.server.key}
        with patch("taskwell.web.discover", return_value={"services": []}) as discover, patch.object(
            self.server.workspace, "handle"
        ) as handle:
            for extra, status in [({}, 200), ({"token": "private"}, 400)]:
                conn = HTTPConnection(self.server.host, timeout=5)
                self.addCleanup(conn.close)
                conn.request("POST", "/api", json.dumps({"action": "metered", **extra}), headers)
                self.assertEqual(conn.getresponse().status, status)
            discover.assert_called_once_with(usage_based=True)
            handle.assert_not_called()

    def test_offer_bound_before_top_up(self):
        from taskwell.offers import GEMMA
        from test_offers import terms

        route = GEMMA.policy.route
        initial = self.post("state")
        self.assertIn(GEMMA.public(), initial["offers"])
        self.post("create", offer="unknown", assignment="Write an invitation.", expect=409)
        with patch("taskwell.discovery.public_get", return_value=terms(GEMMA)):
            result = self.post("create", offer=route, assignment="Write an invitation.")
        self.assertEqual(result["selected"]["offer"], GEMMA.public())
        self.assertEqual(result["selected"]["limit"], 1)
        with patch("taskwell.__main__.read_token") as read:
            self.post("top-up", amount=2, confirmed=True, expect=409)
            self.post("top-up", amount=1, offer="inference-mistral", confirmed=True, expect=409)
            read.assert_not_called()
        self.post("new")
        self.assertEqual(self.post("open")["selected"]["offer"], GEMMA.public())

    def test_private_origin_and_explicit_confirmation(self):
        for headers in [{"Origin": "https://example.org"}, {"Host": "localhost"},
                        {"X-Taskwell": "invalid"}, {"Content-Type": "text/plain"}]:
            self.post("state", headers=headers, expect=403)
        self.post("create", assignment=token(1), expect=409)
        self.post("create", assignment="Plan a fair.")
        with patch("taskwell.__main__.read_token") as read:
            self.post("top-up", amount=1, expect=409)
            self.post("top-up", amount=11, confirmed=True, expect=409)
            self.post("top-up", amount=1, version=0, confirmed=True, expect=409)
            read.assert_not_called()
        self.assertFalse(self.calls)

    def test_render_inactive_markdown(self):
        source = ("# Coffee shop\n\n1. **Rent**\n\n|Item|Monthly|\n|---|---:|\n|Rent|$3,500|\n\n"
                  "<script>alert(1)</script>\n\n![photo](https://example.org/photo)\n"
                  "[link](https://example.org)\n\n<https://example.org>")
        html = render_report(source)
        for part in ("<h1>Coffee shop</h1>", "<ol>", "<strong>Rent</strong>",
                     "<table>", 'class="text-align-right">$3,500', "&lt;script&gt;"):
            self.assertIn(part, html)
        for part in ("<script", "<img", "<a ", "style="):
            self.assertNotIn(part, html)

    def test_shared_working_balance(self):
        self.left = 6
        self.plan = '["Menu","Costs"]'
        self.post("create", assignment="Plan a fair.")
        with patch("taskwell.__main__.read_token", return_value=token(6)):
            result = self.post("top-up", amount=6, confirmed=True)
        self.assertEqual(result["selected"]["available"], 6)
        self.post("run", expect=409)
        old = self.version
        self.post("run", confirmed=True)
        self.post("run", confirmed=True, version=old, expect=409)
        self.server.workspace.worker.join(5)
        result = self.post("state")["selected"]
        self.assertTrue(result["complete"])
        self.assertIn("Final answer", result["report"])
        self.assertIn("<h2>Final answer</h2>", result["formatted"])
        self.assertIn("## Final answer", result["report"])
        self.assertEqual(result["available"], 2)
        self.assertEqual(len(self.calls), 4)
        self.post("next", assignment="Write an invitation.")
        state = command(Namespace(action="inspect", name="fair"))
        self.assertEqual((state.number, state.available), (2, 2))
        with patch("taskwell.__main__.subprocess.run") as copy:
            self.post("release", expect=409)
            self.assertTrue(self.post("release", confirmed=True)["selected"]["closed"])
            self.post("release", confirmed=True)
            self.assertEqual(copy.call_count, 2)
            self.assertEqual(*copy.call_args_list)

    def test_changed_by_terminal(self):
        self.post("create", assignment="Plan a fair.")
        with patch("taskwell.__main__.read_token", return_value=token(3)):
            command(Namespace(action="fund", name="fair", clipboard=True, amount=3),
                    report=lambda _: None)
        with patch("taskwell.__main__.read_token") as read:
            result = self.post("top-up", amount=3, confirmed=True)
            read.assert_not_called()
        self.assertEqual(result["selected"]["available"], 3)
        self.assertIn("changed", result["notice"])

    def test_pause_and_resume(self):
        self.left = 6
        self.post("create", assignment="Plan a fair.")
        with patch("taskwell.__main__.read_token", return_value=token(6)):
            self.post("top-up", amount=6, confirmed=True)
        entered, resume = threading.Event(), threading.Event()

        def delayed(*args, **kwargs):
            entered.set()
            resume.wait(5)
            return self.request(*args, **kwargs)

        with patch("clear402_agent.protocol.request", delayed):
            self.post("run", confirmed=True)
            self.assertTrue(entered.wait(5))
            self.post("new", expect=409)
            self.post("pause")
            resume.set()
            self.server.workspace.worker.join(5)
        result = self.post("state")["selected"]
        self.assertEqual((result["spent"], result["available"]), (1, 5))
        self.post("run", confirmed=True)
        self.server.workspace.worker.join(5)
        self.assertEqual(len(self.calls), 4)
        self.assertTrue(self.post("state")["selected"]["complete"])

    def test_revision_confirmation_and_stale_tab(self):
        self.left = 6
        self.post("create", assignment="Plan a fair.")
        with patch("taskwell.__main__.read_token", return_value=token(6)):
            self.post("top-up", amount=6, confirmed=True)
        self.post("run", confirmed=True)
        self.server.workspace.worker.join(5)
        self.assertTrue(self.post("state")["selected"]["revise"])
        old = self.version
        self.post("revise", assignment="Shorter", expect=409)
        self.post("revise", assignment=token(1), confirmed=True, expect=409)
        self.post("revise", assignment="Shorter", confirmed=True)
        self.server.workspace.worker.join(5)
        self.post("revise", assignment="Shorter", confirmed=True, version=old, expect=409)
        result = self.post("state")["selected"]
        self.assertIn("Shorter", result["report"])
        self.assertEqual((result["revision"], result["available"], len(self.calls)), (1, 1, 5))
