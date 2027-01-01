"""Hosted balance boundary. Identity is exclusively the current Taskwell session."""
import asyncio
from contextlib import closing
import html
import json
import os
import re
from pathlib import Path
import secrets

from fastapi import HTTPException, Request
from fastapi.responses import Response, FileResponse, HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from token_sharing import MAX_SHARED, shared, standard
from credits import SERVICE, discover_fixed, metered_catalogue
from metered import snapshot as metered_snapshot
from credits import CREDITS, token_limit, catalogue, comparison, comparison_origins, detect_token
from vault import Conflict, InvalidToken, Vault

ROOT = Path(__file__).parent

# Only saved work can continue using the old account journal. Test Drive
# has its own cookie, vault and settlement lifecycle.
ACCOUNT_ACTIONS = frozenset({
    "withdraw", "resume", "ack", "resume-deposit", "qr-status",
    "continue", "cancel", "delete-report",
})


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def wizard_workspace(template):
    """Reuse the wallet and history controls only in the signed-in metered layout."""
    head, tools = template.split("<!--wallet-start-->")
    wallet, end = tools.split("<!--wallet-end-->")
    head, spending = head.split("<!--account-history-->")
    charges, tail = spending.split("<!--account-history-end-->")
    head, work = head.split("<!--work-start-->")
    _, history = work.split("<!--history-start-->")
    page = head.replace("<!--wallet-tools-->", wallet + charges) + history + tail + end
    return (page.replace("<!--workspace-links-->", """
        <nav class="workspace-links" aria-label="Workspace">
          <a href="#myCredits">My Credits</a>
          <a href="#clearSession">My Wizards</a>
          <a href="#work">My Taskwells</a>
        </nav>""")
        .replace("User Session · Signed in as", "Signed in as")
        .replace("<small>Hosted pilot</small>", "")
        .replace("<h1>My Taskwells</h1>", "<h1>Do a Taskwell</h1>")
        .replace("<h2>Taskwell History</h2>", "<h2>My Taskwells</h2>")
        .replace('href="#newWork"', 'href="#clearSession"')
        .replace("<h2>Available Credits</h2>", "<h3>Previous credits</h3>"))


async def command(request, site, user, paid=False, funding=False, metered=False):
    if (request.headers.get("origin") != site or request.headers.get("content-type") != "application/json"
            or not secrets.compare_digest(request.headers.get("x-taskwell-csrf","").encode(),
                                          user["csrf"].encode())):
        raise HTTPException(403)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_SHARED + 512:
            raise HTTPException(413)
    try:
        data = json.loads(body.decode(), object_pairs_hook=unique)
        op = data["op"]
        if len(body) > 9000 and not (
            op in ("detect", "review", "fund") and isinstance(data.get("token"), str)
            and data["token"].startswith(("cashub1", "CASHUB1"))
        ):
            raise HTTPException(413)
        if op in ("detect", "review", "fund"):
            data["token"] = standard(data["token"])
        if op == "detect" and set(data) == {"op", "token"}:
            return data
        fields = {"op","credit","version"}
        if op in ("fund","review"):
            fields.add("token")
        allowed = {"review","fund","resume-deposit","withdraw","resume","ack"}
        if funding and op in ("qr-create", "qr-status"):
            allowed.add(op)
            if op == "qr-create":
                fields.add("amount")
                if type(data["amount"]) is not int or not 1 <= data["amount"] <= token_limit(CREDITS[data["credit"]]):
                    raise ValueError
        if paid and metered and op == "meter":
            import qwen
            fields.update(("title", "cap", "route", "mode", "rate_version"))
            if "parent" in data:
                fields.add("parent")
                if "parent_store" in data:
                    fields.update(("parent_store", "wizard", "instruction"))
                    if not isinstance(data["parent_store"], str):
                        raise ValueError
                    qwen.validate_wizard(data)
            qwen.validate(data)
            allowed.add(op)
        elif paid and not metered and op == "assign":
            from assignments import RESEARCH, INFERENCE_LIMIT, validate
            fields.update(("title","cap","route"))
            if "price" in data:
                fields.add("price")
            if "max_tender" in data:
                fields.add("max_tender")
                expected = INFERENCE_LIMIT if data["route"] == RESEARCH else 1000
                if type(data["max_tender"]) is not int or data["max_tender"] != expected:
                    raise ValueError
            validate(data)
            allowed.add(op)
        elif paid and op == "delete-report":
            fields.add("id")
            if not re.fullmatch("[a-f0-9]{32}", data["id"]):
                raise ValueError
            allowed.add(op)
        elif paid and op in ("continue", "cancel"):
            fields.add("id")
            if not isinstance(data["id"], str):
                raise ValueError
            allowed.add(op)
        if (op not in allowed or set(data) != fields
                or data["credit"] not in CREDITS or type(data["version"]) is not int):
            raise ValueError
        return data
    except (TypeError, KeyError, ValueError, RecursionError):
        raise HTTPException(400) from None


def install(app, site, session):
    vault = Vault()
    drive = None

    def is_guest(request):
        return drive is not None and request.scope["route"].path.startswith("/testdrive/")

    def access(request):
        return drive.user(request) if is_guest(request) else session(request)

    template = (ROOT / "balances.html").read_text()

    from identity import Identity
    identity = Identity(vault)
    if identity.npub:
        @app.get("/info")
        def info():
            return {"service_identity": identity.public()}

    mode = os.getenv("TASKWELL_FUNDING_GATEWAY", "false").lower()
    if mode not in ("true", "false"):
        raise RuntimeError("Unsupported Taskwell gateway setting")
    qr_enabled = mode == "true"
    guest_template = template.split("<!--qr-start-->")[0] + template.split("<!--qr-end-->")[1]
    if qr_enabled:
        from funding import Funding, gateway
        funding = app.state.funding = Funding(vault)
        template = template.replace("<!--qr-script-->", '<script defer src="/funding.js"></script>')

        @app.get("/funding.js")
        def funding_script():
            return FileResponse(ROOT / "funding.js", media_type="text/javascript")
    else:
        template = template.split("<!--qr-start-->")[0] + template.split("<!--qr-end-->")[1]

    origins, invalid = comparison_origins(os.getenv("TASKWELL_DISCOVERY_ORIGINS", ""))
    template = template.replace("{{compare}}", "yes" if origins or invalid else "no")

    paid = os.getenv("TASKWELL_ASSIGNMENTS", "").lower() == "true"
    template = template.replace("{{title}}", "My Taskwells" if paid else "Available Credits")
    metered = paid and os.getenv("TASKWELL_METERED_ASSIGNMENTS", "false").lower() == "true"
    guest_template = guest_template.split("<!--session-start-->")[0] + guest_template.split("<!--session-end-->")[1]
    if not metered:
        template = template.split("<!--session-start-->")[0] + template.split("<!--session-end-->")[1]
    if metered:
        from session_link import install as install_session_link
        import session_work
        import managed_sessions
        managed_sessions.install(app, site, session, vault)
        install_session_link(app, site, session, vault)
        session_work.install(app, site, session, vault)
        template = template.replace("<!--session-script-->", '<script defer src="/session-link.js"></script>')

        @app.get("/pdf-review.mjs")
        def pdf_review():
            return FileResponse(ROOT / "pdf-review.mjs", media_type="text/javascript")

        @app.get("/vendor/pdfjs/{module}")
        def pdf_module(module: str):
            if module not in ("pdf.min.mjs", "pdf.worker.min.mjs"):
                raise HTTPException(404)
            return FileResponse(ROOT / "vendor" / "pdfjs" / module, media_type="text/javascript")

        @app.get("/session-link.js")
        def session_script():
            return FileResponse(ROOT / "session_link.js", media_type="text/javascript")

        notice = '<p>New Taskwells use Clear Brazil Inference Credits. Review the maximum charge and pay for actual usage.</p>'
        guest_template = guest_template.replace('<h2>New Taskwell</h2>', '<h2>New Taskwell</h2>' + notice)
    template = template.replace("{{metered}}", "yes" if metered else "no")
    if os.getenv("TASKWELL_TESTDRIVE", "false").lower() == "true":
        if not paid:
            raise RuntimeError("Test Drive requires hosted assignments")
        from testdrive import Drive, guest_page
        guest_template = guest_template.replace("{{compare}}","no").replace("{{metered}}","yes" if metered else "no")
        guest_template = guest_template.split("<!--account-history-->")[0] + guest_template.split("<!--account-history-end-->")[1]
        drive = Drive(guest_page(guest_template))
        app.state.testdrive = drive

        @app.get("/testdrive")
        def test_drive(request: Request):
            return drive.page(request)

        @app.post("/testdrive/finish")
        def finish_drive(request: Request):
            return drive.finish(request, site)

        @app.post("/testdrive/clear")
        def clear_drive(request: Request):
            return drive.finish(request, site, clear=True)

    if metered:
        import qwen

        def meter_rate(request, route, name):
            if not access(request):
                raise HTTPException(401)
            try:
                offer = qwen.discover(route)
            except Exception:
                raise HTTPException(503, f"{name} rate unavailable") from None
            # Older tabs label every offer as 1:1. Do not show them a different price.
            if offer["pricing"] == "metered-v2" and request.headers.get("X-Taskwell-Pricing") != "metered-v2":
                raise HTTPException(409, f"Reload Taskwell to see current {name} pricing.")
            return offer

        @app.get("/balances/qwen")
        def qwen_rate(request: Request):
            return meter_rate(request, qwen.ROUTE, "Qwen")

        @app.get("/balances/local")
        def local_rate(request: Request):
            return meter_rate(request, qwen.LOCAL_ROUTE, "Local Wizard")

        @app.get("/balances/mistral")
        def mistral_rate(request: Request):
            return meter_rate(request, qwen.MISTRAL_ROUTE, "Mistral")

    if not paid:
        template = template.split("<!--work-start-->")[0] + template.split("<!--work-end-->")[1]
    if paid:
        from assignments import approved, recoverable, submit
        if metered:
            template = wizard_workspace(template)
        else:
            template = template.replace("<!--workspace-links-->", """
          <nav aria-label="My Taskwells" class="workspace-links">
            <a href="#newWork">New Taskwell</a><a href="#work">Taskwell History</a>
            <a href="#spending">Credit Key History</a><a href="#funds">Available Credits</a>
          </nav>""")
        template = template.replace('id="rateDetails"', 'id="rateDetails" hidden')
        template = template.replace("<!--paid-script-->", '<script defer src="/assignments.js"></script>')
        template = template.replace("Keep credits here for future Taskwells. The hosted demo still uses simulated funds. No paid requests run from this page.",
                                    "Choose a wizard and describe what you need. Review the cost before you confirm.")

        import reports
        import shares
        shares.install(app, site, session, vault, metered)
        from qwen import RevisionTooLong
        from assignments import SONAR

        @app.get("/balances/reports/{credit}/{report_id}/{kind}")
        def saved_report(request: Request, credit: str, report_id: str, kind: str):
            user = access(request)
            if not user:
                raise HTTPException(401)
            if kind not in ("formatted", "pdf"):
                raise HTTPException(404)
            if credit == "session" and metered and not is_guest(request):
                state = session_work.History(vault, user).read()
            elif credit in CREDITS:
                owner = (user["iss"], user["sub"])
                with closing(vault.connect()) as db:
                    _, state = vault.read(db, owner, CREDITS[credit])
            else:
                raise HTTPException(404)
            report = next((r for r in state.get("reports", [])
                           if r["id"] == report_id and r["status"] == "complete"), None)
            if not report:
                raise HTTPException(404)
            answer = next((a["answer"] for a in report["answers"] if a["step"] == "Final"), None)
            picture = None
            if credit == "session" and kind == "pdf" and ("attachment" in report or "image" in report):
                picture, mime = session_work.History(vault, user).image(report_id)
                if mime != "image/png":
                    raise HTTPException(404)
            if not answer and not picture:
                raise HTTPException(404)
            items = reports.document(answer, report["model"] == SONAR) if answer else []
            result = items if kind == "formatted" else Response(
                reports.pdf(items, picture), media_type="application/pdf",
                headers={"Content-Disposition": 'attachment; filename="taskwell-report.pdf"'})
            if access(request) != user:
                raise HTTPException(401)
            return result

        @app.get("/html-preview")
        def html_preview():
            # This fixed shell contains no user content, credentials or template data.
            return FileResponse(ROOT / "html-preview.html", media_type="text/html")

        @app.get("/assignments.js")
        def assignment_script():
            return FileResponse(ROOT / "assignments.js", media_type="text/javascript")

    # The guest page was built separately above. Mark only account pages
    # and remove new-deposit controls even for deployments with Wizards off.
    template = (template.replace("<body>", '<body data-recovery-only="yes">')
                .replace('<section id="rates">', '<section id="rates" hidden>')
                .replace('<h3>Add Credits with a Credit Key</h3>', '')
                .replace('<h3>Top up with OakGate</h3>', '<h3>Previous QR payment</h3>')
                .replace('<p>New Credit Keys are exchanged before credits become available. Older deposits may still contain the original token.</p>',
                         '<p>Cash out one token at a time. Redeem each in your wallet before confirming.</p>'))
    for start, end in (("<!--deposit-start-->", "<!--deposit-end-->"),
                       ("<!--request-start-->", "<!--request-end-->")):
        if start in template:
            template = template.split(start)[0] + template.split(end)[1]
    if not metered:
        template = template.replace('href="#newWork">New Taskwell', 'href="#funds">Previous credits').replace(
            "Choose a wizard and describe what you need. Review the cost before you confirm.",
            "New Taskwells require Inference Sessions. You can recover previous work and cash out here.")
        template = template.replace("Keep credits here for future Taskwells. The hosted demo still uses simulated funds. No paid requests run from this page.",
                                    "Recover previous credits or cash out here.")

    def snapshot(owner, ledger):
        rows = ledger.balances(owner)
        if qr_enabled and ledger is vault:
            # An outstanding quote may exist before any credits are reserved.
            with closing(vault.connect()) as db:
                for row in rows:
                    index = vault.tag("balance", *owner, row["id"])
                    latest = db.execute("SELECT state FROM qr_funding WHERE balance=? ORDER BY rowid DESC LIMIT 1",
                                        (index,)).fetchone()
                    if latest and latest[0] not in ("complete", "expired"):
                        row["qr_pending"] = True
        for row in rows:
            job = row["assignment"]
            if job and job["status"] == "running" and paid and recoverable(vault, owner, row["id"]):
                job["status"] = "interrupted"
        return rows

    def rates_snapshot(*, authorize=False):
        result = catalogue() if authorize else discover_fixed()
        if paid:
            for row in result["offers"]:
                row["enabled"] = not metered and approved(row)
        return result

    @app.get("/balances.js")
    def script():
        return FileResponse(ROOT / "balances.js", media_type="text/javascript")

    @app.get("/balances")
    def page(request: Request):
        user = session(request)
        if not user:
            return RedirectResponse("/", 303)
        account = user.get("username") or user["name"]
        return HTMLResponse(template.replace("{{csrf}}", html.escape(user["csrf"]))
                            .replace("{{account}}", html.escape(account)))

    @app.get("/balances/comparisons")
    async def comparisons(request: Request):
        if not await run_in_threadpool(session, request):
            raise HTTPException(401)
        services = await asyncio.gather(*(comparison(origin) for origin in origins))
        return dict(services=services, invalid=invalid)

    @app.get("/balances/metered")
    async def metered_rates(request: Request):
        if not await run_in_threadpool(session, request):
            raise HTTPException(401)
        services = await asyncio.gather(*(metered_catalogue(origin) for origin in [SERVICE, *origins]))
        if invalid:
            services.append(dict(service="Invalid gateway configuration", rows=[], warning="Check discovery origins."))
        return metered_snapshot(services)

    @app.get("/balances/rates")
    def rates(request: Request):
        if not access(request):
            raise HTTPException(401)
        try:
            return rates_snapshot()
        except Exception:
            raise HTTPException(503, "Rates unavailable") from None

    @app.api_route("/balances/data", methods=["GET","POST"])
    async def data(request: Request):
        user = await run_in_threadpool(access, request)
        if not user:
            raise HTTPException(401)
        guest = is_guest(request)
        ledger = drive.vault if guest else vault
        owner = (user["iss"], user["sub"])
        action = await command(request, site, user, paid, qr_enabled and not guest, metered) if request.method == "POST" else None
        if await run_in_threadpool(access, request) != user:
            raise HTTPException(401)
        if not guest and action and action["op"] not in ACCOUNT_ACTIONS:
            raise HTTPException(409, "Previous balances are for recovery and cash-out only. Use an Inference Session.")
        if guest and action and "parent_store" in action and action["parent_store"] != action["credit"]:
            raise HTTPException(403)
        if guest and action and action["op"] == "delete-report":
            # Test Drive uses its report to protect the outstanding change handoff.
            raise HTTPException(403)
        if guest and action and action["op"] in ("fund","assign","meter"):
            import time
            if user["until"] - time.time() < 600:
                raise HTTPException(409, "Only recovery and cash-out are available near expiry.")
        try:
            if action is None:
                result = await run_in_threadpool(snapshot, owner, ledger)
            elif qr_enabled and action["op"] in ("qr-status", "qr-create"):
                credit = CREDITS[action["credit"]]
                if action["op"] == "qr-create":
                    await gateway.preflight(credit, action["amount"])
                    if await run_in_threadpool(access, request) != user:
                        raise HTTPException(401)
                result = await run_in_threadpool(funding.status, owner, credit,
                                                 action["version"], action.get("amount"))
            elif action["op"] in ("fund", "resume-deposit"):
                from funding import accept_deposit
                result = await accept_deposit(ledger, owner, action, before_deposit=ledger.before_deposit if guest else None)
            elif action["op"] == "detect":
                try:
                    result = await run_in_threadpool(detect_token, action["token"])
                except Exception:
                    raise InvalidToken from None
            elif paid and action["op"] in ("assign","meter","continue","cancel"):
                if action["op"] == "meter":
                    offer = await run_in_threadpool(qwen.discover, action["route"])
                    action["output_limit"] = offer["output_limit"]
                    if action["rate_version"] != offer["rate_version"] or action["cap"] > offer["max_charge"]:
                        raise Conflict
                    if await run_in_threadpool(access, request) != user:
                        raise HTTPException(401)
                if action["op"] == "assign":
                    rates = await run_in_threadpool(rates_snapshot, authorize=True)
                    matches = [r for r in rates["offers"] if r["enabled"]
                               and r["route"] == action["route"] and r["credit"] == action["credit"]]
                    if len(matches) != 1 or ("max_tender" in action and
                                             action["max_tender"] != matches[0]["max_tender"]):
                        raise Conflict
                    if await run_in_threadpool(access, request) != user:
                        raise HTTPException(401)
                try:
                    result = await run_in_threadpool(submit, ledger, owner, action)
                except RevisionTooLong:
                    raise HTTPException(422, "Result too long for a revision.") from None
            else:
                result = await run_in_threadpool(ledger.apply, owner, action)
        except HTTPException:
            raise
        except Conflict:
            raise HTTPException(409, "Check the latest balance before continuing.") from None
        except InvalidToken:
            raise HTTPException(400, "Unsupported token or credit mismatch.") from None
        except Exception:
            raise HTTPException(503, "Balance unavailable") from None
        if await run_in_threadpool(access, request) != user:
            raise HTTPException(401)
        if action and action["op"] in ("withdraw", "resume") and result.get("token"):
            # The legacy API field and encrypted pending withdrawal remain unchanged.
            result["shared_token"] = shared(result["token"])
        return result

    if drive:
        from fastapi import Depends

        def throttle(request: Request):
            drive.limit(request)

        def expose(path, handler, methods=("GET",)):
            app.add_api_route("/testdrive/" + path, handler, methods=list(methods),
                              dependencies=[Depends(throttle)])

        expose("data", data, ("GET","POST"))
        expose("rates", rates)
        expose("reports/{credit}/{report_id}/{kind}", saved_report)
        if metered:
            expose("qwen", qwen_rate)
            expose("mistral", mistral_rate)
            expose("local", local_rate)
