"""Run the real guest handlers and SDK against disposable payment fixtures."""
import os
import re
import time
import unittest
from unittest.mock import patch

import assignments
import server
import test_assignments as jobs
from test_balances import A, B


class Guest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, TASKWELL_TESTDRIVE="true"))
        self.fixture = jobs.Assignments()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.choose(assignments.RESEARCH)
        self.enterContext(patch("balances.discover_fixed", side_effect=lambda:dict(
            offers=[self.fixture.row.copy()], service="example", checked="today")))
        self.f = self.fixture.f
        self.client = self.f.login(None)
        self.page = self.client.get("/testdrive")
        self.csrf = re.search('name="taskwell-csrf" content="(.*?)"', self.page.text)[1]
        self.headers = {"origin":server.SITE, "x-taskwell-csrf":self.csrf}

    def row(self):
        return next(r for r in self.client.get("/testdrive/data").json() if r["id"] == A.id)

    def do(self, op, **fields):
        return self.client.post("/testdrive/data", headers=self.headers,
                                json=dict(op=op,credit=A.id,version=self.row()["version"],**fields))

    def finish(self):
        return self.client.post("/testdrive/finish", headers=self.headers)

    def wait(self, pending=False):
        for _ in range(100):
            b = self.row()
            if not b["assignment"] or (pending and b["assignment"]["status"] == "pending"):
                return b
            time.sleep(.01)
        self.fail("guest worker did not finish")

    def purchase(self, amount=10):
        value=jobs.envelope(amount, "guest")
        self.assertEqual(self.client.post("/testdrive/data",headers=self.headers,
                         json=dict(op="detect",token=value)).json()["amount"],amount)
        self.assertEqual(self.do("fund", token=value).json()["deposit_status"],"complete")
        self.assertEqual(self.do("assign", title="Research", route=assignments.RESEARCH,
                                 price=1,max_tender=100000,cap=1).status_code,200)

    def test_access(self):
        self.assertIn('href="/testdrive"',self.client.get("/").text)
        self.assertNotIn('qr-create', self.page.text)
        self.assertIn("24-hour",self.page.text)
        for part in ("Max-Age=86400","Secure","HttpOnly","SameSite=lax"):
            self.assertIn(part,self.page.headers["set-cookie"])
        self.assertEqual(self.client.get("/balances/data").status_code,401)
        self.assertEqual(self.f.client.get("/testdrive/data").status_code,401)
        self.assertEqual(self.client.post("/testdrive/data",json={}).status_code,403)
        self.assertEqual(self.do("qr-create",amount=10).status_code,400)
        self.assertEqual(self.client.get("/testdrive/rates").status_code,200)
        with patch("testdrive.time.time",return_value=time.time()+86402):
            self.assertEqual(self.client.get("/testdrive/data").status_code,401)
        with patch.dict(os.environ,TASKWELL_TESTDRIVE="false"):
            app=server.create_app(self.f.cache,"test")
            self.assertFalse(any(r.path.startswith("/testdrive") for r in app.routes))

    def test_change_and_same_browser_recovery(self):
        self.purchase()
        b = self.wait()
        self.assertEqual((b["spent"],b["available"],b["pending"]),(1,0,9))
        self.assertEqual(self.do("delete-report", id=b["reports"][0]["id"]).status_code, 403)
        self.assertEqual(self.finish().status_code,409)
        other=self.f.login(None)
        other.get("/testdrive")
        self.assertFalse(any(r["pending"] or r["reports"] for r in other.get("/testdrive/data").json()))
        self.assertFalse(any(r["spent"] for r in self.f.client.get("/balances/data").json()))
        path=f'/testdrive/reports/{A.id}/{b["reports"][0]["id"]}/pdf'
        self.assertEqual(other.get(path).status_code,404)
        self.assertEqual(self.client.get(path).status_code,200)
        from token_sharing import standard
        result = self.do("resume").json()
        token = result["token"]
        self.assertEqual(standard(result["shared_token"]), token)
        self.assertIn('id="token-format"', self.page.text)
        self.assertEqual(jobs.inspect_token(token,A)[0],9)
        self.assertNotIn(token,self.client.get("/testdrive/data").text)
        self.f.app=server.create_app(self.f.cache,"test")
        new=self.f.login(None)
        new.cookies.update(self.client.cookies)
        self.client=new
        self.assertIn(self.csrf,new.get("/testdrive").text)
        self.assertEqual(self.do("resume").json()["token"],token)
        self.assertEqual(self.do("ack").status_code,200)
        self.assertEqual(self.do("fund",token=jobs.envelope(5,"other")).status_code,409)
        previous=self.f.login(None)
        previous.cookies.update(self.client.cookies)
        self.assertEqual(self.finish().status_code,204)
        self.assertEqual(previous.get(path).status_code,404)
        self.assertEqual(self.client.get("/testdrive/data").status_code,401)
        self.assertEqual(len(self.fixture.calls),1)

    def test_pending_then_resume(self):
        self.fixture.fault="pay"
        self.purchase()
        b=self.wait(True)
        self.assertEqual(b["pending"],0)
        self.assertEqual(self.do("withdraw").status_code,409)
        self.assertEqual(self.finish().status_code,409)
        self.fixture.fault=None
        self.assertEqual(self.do("continue",id=b["assignment"]["id"]).status_code,200)
        self.assertEqual(self.wait()["pending"],9)
        self.assertEqual(self.fixture.calls[0],self.fixture.calls[1])

    def test_exit_without_spending_or_second_credit(self):
        self.assertEqual(self.do("fund",token=jobs.envelope(10,"unused")).status_code,200)
        self.assertEqual(self.client.post("/testdrive/data",headers=self.headers,
            json=dict(op="fund",version=0,credit=B.id,token=jobs.envelope(3,"extra",B))).status_code,409)
        self.assertEqual(self.finish().status_code,409)
        value=self.do("withdraw").json()["token"]
        self.assertEqual(jobs.inspect_token(value,A)[0],10)
        self.assertEqual(self.do("ack").status_code,200)
        self.assertEqual(self.finish().status_code,204)
        self.assertFalse(self.fixture.calls)

    def test_exact_payment(self):
        self.purchase(1)
        b=self.wait()
        self.assertEqual((b["spent"],b["pending"],b["count"]),(1,0,0))
        self.assertEqual(self.finish().status_code,204)

    def test_metered_change_stays_separate_from_signed_in_funds(self):
        self.check_guest_meter("qwen", 160)

    def test_recipe_returns_guest_change(self):
        self.check_guest_meter("mistral", 70)

    def check_guest_meter(self, model, charge):
        import test_qwen
        q = test_qwen.Qwen()
        q.setUp()
        self.addCleanup(q.doCleanups)
        self.f=q.f
        self.client=self.f.login(None)
        page=self.client.get("/testdrive")
        self.headers["x-taskwell-csrf"]=re.search('name="taskwell-csrf" content="(.*?)"',page.text)[1]
        value=jobs.envelope(1000,"guest-meter")
        q.tender=test_qwen.fixtures.swapped(value)
        self.assertEqual(self.do("fund",token=value).status_code,200)
        if model == "mistral":
            q.recipe()
        offer=self.client.get("/testdrive/"+model, headers={"X-Taskwell-Pricing":"metered-v2"}).json()
        self.assertEqual(self.do("meter",title="A short plan",mode="standard",cap=800,
                                 rate_version=offer["rate_version"],route=offer["route"]).status_code,200)
        b=self.wait()
        self.assertEqual((b["spent"],b["pending"],b["available"]),(charge,1000-charge,0))
        self.assertEqual(self.do("meter",title="Another",mode="standard",cap=800,parent=b["reports"][0]["id"],
                                 rate_version=offer["rate_version"],route=offer["route"]).status_code,403)
        self.assertNotIn("Credit Key History", page.text)
        self.assertEqual(b["charges"], [])
        self.assertEqual(jobs.inspect_token(self.do("resume").json()["token"],A)[0],1000-charge)
        self.assertEqual(q.row()["available"],1000)
