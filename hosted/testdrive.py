"""Browser-bound guest access. Never use Keycloak session cookies as guest IDs."""
from collections import OrderedDict
from contextlib import closing
from datetime import datetime, timezone
import re
import secrets
from threading import Lock
import time

from fastapi import HTTPException
from fastapi.responses import HTMLResponse, Response

from credits import CREDITS
from vault import Vault, Conflict

COOKIE = "__Host-taskwell-drive"
LIFETIME = 86400
ISSUER = "taskwell:testdrive:v1"


class DriveVault(Vault):
    """Same encrypted ledger and proof registry, isolated owner and one tender."""
    def before_deposit(self, db, owner):
        # Called inside the deposit journal's BEGIN IMMEDIATE, including across tabs.
        for c in CREDITS.values():
            _, state = self.read(db, owner, c)
            if any(state.get(k) for k in ("deposit", "tokens", "pending", "assignment", "reports", "returned", "closed")):
                raise Conflict

    def close_visit(self, owner):
        # Invalidate recovery even if another tab retained the original cookie.
        # Leave proof reuse protection intact. Never clear an uncertain payment.
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            rows = [self.read(db, owner, c) for c in CREDITS.values()]
            if any(state.get(k) for _, state in rows
                   for k in ("assignment", "deposit", "pending", "tokens", "funding")):
                raise HTTPException(409)
            completed = [(key, state) for key, state in rows
                         if state.get("reports") or state.get("returned")]
            if len(completed) != 1:
                raise HTTPException(409)
            key, state = completed[0]
            state.pop("reports", None)
            state.pop("returned", None)
            state["closed"] = True
            self.write(db, key, state)

    def write(self, db, key, state):
        # Only release after the assignment has reached a terminal state. An
        # intermediate draft or an uncertain swap must retain its checkpoint.
        if state.get("reports") and not state.get("assignment") and state["tokens"]:
            if state["pending"] or len(state["tokens"]) != 1:
                raise Conflict
            state["pending"] = state["tokens"].pop()
        if state.get("pending"):
            state["returned"] = True
        # Guest visits do not keep an account spending history.
        state.pop("monthly", None)
        state.pop("charges", None)
        super().write(db, key, state)

    @staticmethod
    def summary(credit, state):
        return dict(Vault.summary(credit, state), returned=bool(state.get("returned")))


class Drive:
    def __init__(self, template):
        self.vault = DriveVault()
        self.template = template
        self.buckets = OrderedDict()
        self.lock = Lock()

    def limit(self, request):
        # The Beelink proxy overwrites X-Forwarded-For. Bound anonymous traffic
        # without storing addresses in the wallet or competing with Redis logins.
        address = request.headers.get("x-forwarded-for", request.client.host if request.client else "")
        group = "write" if request.method == "POST" else "read"
        key = self.vault.tag("guest-rate", address, group, int(time.time() // 60))
        with self.lock:
            count = self.buckets[key] = self.buckets.get(key, 0) + 1
            if len(self.buckets) > 4096:
                self.buckets.popitem(last=False)
        if count > (30 if group == "write" else 120):
            raise HTTPException(429, "Please wait a minute and reload this test drive.")

    def user(self, request):
        value = request.cookies.get(COOKIE, "")
        if not re.fullmatch(r"[0-9a-f]{64}\.\d{10}\.[0-9a-f]{64}", value):
            return None
        seed, deadline, signature = value.split(".")
        if int(deadline) <= time.time() or not secrets.compare_digest(
                signature, self.vault.tag("drive-cookie", seed, deadline).hex()):
            return None
        return dict(iss=ISSUER, sub=seed, until=int(deadline),
                    csrf=self.vault.tag("drive-csrf", seed).hex())

    def page(self, request):
        self.limit(request)
        user = self.user(request)
        cookie = None
        if user:
            deadline, csrf = user["until"], user["csrf"]
        else:
            seed = secrets.token_hex(32)
            deadline = int(time.time()) + LIFETIME
            signature = self.vault.tag("drive-cookie", seed, str(deadline)).hex()
            cookie = f"{seed}.{deadline}.{signature}"
            csrf = self.vault.tag("drive-csrf", seed).hex()
        expiry = datetime.fromtimestamp(deadline, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        response = HTMLResponse(self.template.replace("{{csrf}}", csrf).replace("{{expiry}}", expiry)
                                .replace("{{deadline}}", str(deadline)))
        if cookie:
            response.set_cookie(COOKIE, cookie, max_age=LIFETIME, secure=True,
                                httponly=True, samesite="lax", path="/")
        return response

    def finish(self, request, site):
        self.limit(request)
        user = self.user(request)
        if not user or request.headers.get("origin") != site or not secrets.compare_digest(
                request.headers.get("x-taskwell-csrf", "").encode(), user["csrf"].encode()):
            raise HTTPException(403)
        self.vault.close_visit((ISSUER, user["sub"]))
        response = Response(status_code=204)
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="lax", path="/")
        return response


def guest_page(template):
    """Share the reviewed exchange, assignment and recovery controls with the workspace."""
    template = template.replace("<!--paid-script-->", '<script defer src="/assignments.js"></script>')
    template = template.replace("{{title}}", "Test Drive").replace(
        "<body>", '<body data-drive="{{deadline}}">')
    template = template.replace('id="rateDetails"', 'id="rateDetails" hidden')
    template = template.split('<nav class="workspace-nav">')[0] + """
  <nav><a href="/">Home</a><a href="/login">Sign in</a></nav>
</header>
<main class="library funds drive">
  <div class="intro">
    <small>Test Drive · No account required</small>
    <h1>Do a <span>Taskwell.</span></h1>
    <p>Bring one Credit Key. Choose a wizard, get your result and take the change.</p>
    <p class="drive-warning">Real credits · Only this browser can recover your result and change.
    Your 24-hour visit ends <strong class="drive-time">{{expiry}}</strong>.
    Keep cookies enabled and use a private device. Clearing browser data loses access.</p>
    <noscript>Enable JavaScript to use Test Drive.</noscript>
  </div>
  """ + template[template.index("<!--work-start-->"):]
    template = template.replace('<h2>Taskwell History</h2>', '<h2>Your Taskwell</h2>').replace(
        '<a href="#newWork">New Taskwell</a>', '<a href="#funds">Check credits</a>')
    template = template.replace('<h2>Available Credits</h2>', '<h2 id="driveHeading">Bring a Credit Key</h2>')
    template = template.replace('<label>Credit balance', '<label hidden>Credit balance')
    template = template.replace('<details><summary>Credit identity', '<details id="driveIdentity"><summary>Credit identity')
    template = template.replace('<p>New Credit Keys are exchanged before credits become available. Older deposits may still contain the original token.</p>', '')
    template = template.replace('<h3>Add Credits with a Credit Key</h3>', '')
    template = template.replace(
        '<button type="button" id="confirm-deposit"', '''<p class="drive-warning">Copy and redeem your change in this browser before
          <strong class="drive-time">{{expiry}}</strong>. There is no account recovery.</p>
          <button type="button" id="confirm-deposit"''')
    template = template.replace('Cash-out token<textarea', 'Your return token<textarea').replace(
        'Copy token</button>', 'Copy to clipboard</button>').replace(
        '<div id="handoff"', '''<p id="driveResult" role="status" hidden></p>
      <button id="driveFinish" hidden>Finish and start another Test Drive</button>
      <div id="handoff"''')
    return template
