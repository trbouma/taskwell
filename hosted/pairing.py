"""Taskwell's optional, account-bound OakGate client. No wallet or payment access."""
from datetime import datetime, timezone
import hashlib
import hmac
import html
import json
import os
from pathlib import Path
import re
import secrets
from urllib.parse import parse_qs

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

GATEWAY = "https://oakgate.safebox.dev"
ENDPOINT = GATEWAY + "/api/acorn-connect/v1/taskwell"
PREFIX = "acorn-connect:1:" + GATEWAY + ":"
PATH = "/connect-acorn"
LABELS = {
    "preferences.read": "Read preferences",
    "preferences.create": "Create preferences",
    "preferences.update": "Update preferences",
    "report.list": "List report metadata",
    "report.read": "Read reports",
    "report.create": "Save new reports",
}


def reference(key, purpose, *values):
    raw = json.dumps([purpose, *values], separators=(",", ":")).encode()
    return hmac.new(key, raw, hashlib.sha256).hexdigest()


def invitation(value):
    if not value.startswith(PREFIX) or not re.fullmatch("[a-f0-9]{64}", value[len(PREFIX):]):
        raise HTTPException(400, "Use a fresh OakGate invitation.")
    return value[len(PREFIX):]


def page(content):
    note = ('<a href="/library">Open My Acorn</a>' if os.getenv("TASKWELL_ACORN_RECORDS", "").lower() == "true"
            else "This pilot pairs accounts only. It does not save or read records yet.")
    return HTMLResponse(f"""<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Connect Acorn · Taskwell</title><link rel="stylesheet" href="/preview.css">
<script defer src="/jsQR.js"></script><script defer src="/pairing.js"></script></head><body>
<header><strong><img src="/taskwell-logo.svg" alt="" width="42" height="42">Taskwell</strong>
<a href="/account">Back to Taskwell</a></header>
<main><div><small>Acorn Connect</small><h1>Connect your<br><span>Acorn.</span></h1>
<p>Choose which preferences and reports Taskwell can access. Your funds stay in OakGate.</p>
<p class="note">{note}</p></div>
<section class="allowance pairing">{content}</section></main></body></html>""")


def render(user, account, data):
    state = data["state"]
    csrf = html.escape(user["csrf"])
    form = f'<form method="post" action="{PATH}"><input type="hidden" name="csrf" value="{csrf}">'
    if state == "Disconnected":
        return page(f"""<h2>Pair with OakGate</h2>
<p>In OakGate, open Preferences → Connected apps → Pair with Taskwell.</p>
<button type="button" id="camera">Scan QR code</button>
<video id="preview" hidden muted playsinline></video><p role="status" id="notice"></p>
{form}<label>Private invitation<textarea name="invitation" required rows="3" maxlength="160"
autocomplete="off" spellcheck="false" autocapitalize="off"></textarea></label>
<label>Request access for <select name="days"><option value="1">1 day</option>
<option value="7">7 days</option><option value="30">30 days</option></select></label>
<p>OakGate will ask which permissions to grant. Scanning alone gives no access.</p>
<button name="action" value="scan">Request access</button></form>""")
    handle = data["id"]
    if not re.fullmatch("[a-f0-9]{32}", handle) or state not in ("Pending", "Approved", "Active"):
        raise ValueError
    form += f'<input type="hidden" name="id" value="{handle}">'
    content = f'<h2>{"Connected" if state == "Active" else "Check both screens"}</h2>'
    if state != "Active":
        code = data["code"]
        if not re.fullmatch("[0-9]{6}", code):
            raise ValueError
        content += f'<strong class="comparison">{code}</strong><p>Account reference<br><code>{account}</code></p>'
    if state == "Pending":
        content += """<p>Select Review request in OakGate. Check the code and account reference,
choose permissions and approve within five minutes.</p><a href="/connect-acorn">Check approval</a>"""
    else:
        until = datetime.fromtimestamp(data["expires"], timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        content += "<ul>" + "".join(f"<li>{LABELS[p]}</li>" for p in data["allowed"]) + "</ul>"
        if state == "Approved":
            content += f'<p>Finish by {until}.</p>{form}<button name="action" value="finish">Finish pairing</button></form>'
        else:
            content += f"<p>Access expires {until}. Signing out leaves this connection in place.</p>"
    label = "Disconnect Acorn" if state == "Active" else "Cancel pairing"
    return page(content + form + f'<button name="action" value="disconnect">{label}</button></form>')


def install(app, site, session):
    credential = os.getenv("TASKWELL_ACORN_SECRET", "")
    binding = os.getenv("TASKWELL_ACORN_BINDING_KEY", "")
    if (not all(re.fullmatch("[a-f0-9]{64}", v) for v in (credential, binding))
            or binding == credential):
        return False
    key = bytes.fromhex(binding)
    if os.getenv("TASKWELL_ACORN_RECORDS", "").lower() == "true":
        from library import install as install_library
        install_library(app, site, session, credential, key)

    @app.get("/jsQR.js")
    def decoder():
        root = Path(__file__).parent
        vendor = root / "vendor"
        return FileResponse(vendor / "jsQR.js", media_type="text/javascript")

    @app.get("/pairing.js")
    def script():
        return FileResponse(Path(__file__).with_name("pairing.js"), media_type="text/javascript")

    @app.api_route(PATH, methods=["GET", "POST"])
    async def connect(request: Request):
        user = await run_in_threadpool(session, request)
        if not user:
            return RedirectResponse("/", 303)
        account = reference(key, "account-v1", user["iss"], user["sub"])
        payload = dict(action="status", account=account,
                       session=reference(key, "session-v1", account, user["csrf"]))
        if request.method == "POST":
            if (request.headers.get("origin") != site or
                    request.headers.get("content-type") != "application/x-www-form-urlencoded"):
                raise HTTPException(403)
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 1024:
                    raise HTTPException(413)
            try:
                fields = parse_qs(body.decode("ascii"), strict_parsing=True, keep_blank_values=True,
                                  max_num_fields=4)
            except ValueError:
                raise HTTPException(400) from None
            if any(len(v) != 1 for v in fields.values()):
                raise HTTPException(400)
            form = {k: v[0] for k, v in fields.items()}
            if not secrets.compare_digest(form.pop("csrf", "").encode(), user["csrf"].encode()):
                raise HTTPException(403)
            action = form.pop("action", "")
            if action == "scan" and set(form) == {"invitation", "days"} and form["days"] in ("1","7","30"):
                payload.update(action=action, token=invitation(form["invitation"].strip()), days=int(form["days"]))
            elif (action in ("finish", "disconnect") and set(form) == {"id"}
                  and re.fullmatch("[a-f0-9]{32}", form["id"])):
                payload.update(action=action, id=form["id"])
            else:
                raise HTTPException(400)
        if await run_in_threadpool(session, request) != user:
            return RedirectResponse("/", 303)
        try:
            async with httpx.AsyncClient(timeout=6, trust_env=False, follow_redirects=False) as client:
                response = await client.post(ENDPOINT, json=payload,
                    headers={"Authorization": "Bearer " + credential, "Origin": site})
            if response.status_code == 403:
                return page("""<h2>Pairing unavailable</h2><p>Use the original session or check Connected apps
in OakGate. If an invitation expired, request a fresh one.</p><a href="/connect-acorn">Check again</a>""")
            if response.status_code != 200:
                raise ValueError
            if await run_in_threadpool(session, request) != user:
                return RedirectResponse("/", 303)
            if request.method == "POST":
                return RedirectResponse(PATH, 303)
            return render(user, account, response.json())
        except (httpx.HTTPError, ValueError, KeyError, TypeError, OverflowError):
            return page("""<h2>Connection unconfirmed</h2><p>Check the current status before trying again.
You can revoke access in OakGate.</p><a href="/connect-acorn">Check status</a>""")

    return True
