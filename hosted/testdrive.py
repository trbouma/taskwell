"""Browser-bound guest access. Never use Keycloak session cookies as guest IDs."""
from collections import OrderedDict
from contextlib import closing
from datetime import datetime, timezone
import json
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

    def clear_visit(self, owner, versions):
        # Compare every credit in the same transaction as the erasure. A second
        # tab might have deposited or received change since the warning appeared.
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            rows = {c.id: self.read(db, owner, c) for c in CREDITS.values()}
            if versions != {cid: state["version"] for cid, (_, state) in rows.items()}:
                raise HTTPException(409)
            if any(state.get(k) for _, state in rows.values()
                   for k in ("assignment", "deposit", "funding", "closed")):
                raise HTTPException(409)
            # Keep only a closed marker to block late deposits, even for an
            # empty visit. Never remove proof reuse protection from the vault.
            saved = [(key, state) for key, state in rows.values() if state["version"]]
            for key, state in saved or [next(iter(rows.values()))]:
                self.write(db, key, dict(version=state["version"], tokens=[], pending=None,
                                         spent=0, closed=True))

    def write(self, db, key, state):
        reports = state.get("reports", [])
        job = state.get("assignment")
        # Journal.start writes the reservation under BEGIN IMMEDIATE before
        # dispatch. Reject a second independent purchase in this same transaction.
        if reports and job and not job.get("parent"):
            raise Conflict
        if reports and not job and state["tokens"]:
            if state["pending"] or state.get("returned") or len(state["tokens"]) != 1:
                raise Conflict
            # Only completed metered work can be refined. A failed revision
            # leaves its earlier result available. Never reclaim pending change.
            if not any(r.get("mode") and r["status"] == "complete" for r in reports):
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

    def finish(self, request, site, *, clear=False):
        self.limit(request)
        user = self.user(request)
        if not user or request.headers.get("origin") != site or not secrets.compare_digest(
                request.headers.get("x-taskwell-csrf", "").encode(), user["csrf"].encode()):
            raise HTTPException(403)
        owner = (ISSUER, user["sub"])
        if clear:
            if request.headers.get("x-taskwell-confirm") != "discard-credit-keys":
                raise HTTPException(400)
            try:
                versions = json.loads(request.headers.get("x-taskwell-versions", ""))
            except (ValueError, RecursionError):
                raise HTTPException(400) from None
            if not isinstance(versions, dict) or any(type(v) is not int for v in versions.values()):
                raise HTTPException(400)
            self.vault.clear_visit(owner, versions)
        else:
            self.vault.close_visit(owner)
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
  <nav><a href="/">Home</a><a href="/model-disclaimer" target="_blank" rel="noopener noreferrer">Model disclaimer and privacy ↗</a><a href="/login">Sign in</a></nav>
</header>
<main class="library funds drive">
  <div class="intro">
    <small>Test Drive · No account required</small>
    <h1>Do a <span>Taskwell.</span></h1>
    <p>Bring one Credit Key. Choose a wizard, refine your result and collect the change.</p>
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
    return template.replace("</main>", """
  <section id="driveReset" hidden>
    <button type="button" id="driveClear" aria-controls="clearPanel" aria-expanded="false">Clear Test Drive history and settings</button>
    <div id="clearPanel" hidden>
      <h2>Clear everything in this Test Drive?</h2>
      <div class="drive-warning" role="alert">
        <strong>You will lose all Test Drive history, settings, results and Credit Keys, including uncollected change.</strong>
        <p id="clearAmount"></p>
        Save your result and redeem your credits in your wallet first. This cannot be undone.
      </div>
      <p>This affects only this Test Drive in this browser. Your signed-in account, downloads and clipboard are separate.</p>
      <label><input type="checkbox" id="clearConsent"> I understand that any remaining credits may be lost permanently.</label>
      <button type="button" id="keepDrive" class="secondary">Keep my Test Drive</button>
      <button type="button" id="discardDrive" disabled>Clear everything permanently</button>
    </div>
    <p id="clearStatus" role="status"></p>
  </section>
</main>""")
