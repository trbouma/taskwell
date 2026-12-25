"""Hosted balance boundary. Identity is exclusively the current Taskwell session."""
import html
import json
from pathlib import Path
import secrets

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from credits import CREDITS, catalogue
from vault import Conflict, InvalidToken, Vault

ROOT = Path(__file__).parent


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


async def command(request, site, user):
    if (request.headers.get("origin") != site or request.headers.get("content-type") != "application/json"
            or not secrets.compare_digest(request.headers.get("x-taskwell-csrf","").encode(),
                                          user["csrf"].encode())):
        raise HTTPException(403)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 9000:
            raise HTTPException(413)
    try:
        data = json.loads(body.decode(), object_pairs_hook=unique)
        op = data["op"]
        fields = {"op","credit","version"}
        if op in ("fund","review"):
            fields.add("token")
        if (op not in ("review","fund","withdraw","resume","ack") or set(data) != fields
                or data["credit"] not in CREDITS or type(data["version"]) is not int):
            raise ValueError
        return data
    except (TypeError, KeyError, ValueError, RecursionError):
        raise HTTPException(400) from None


def install(app, site, session):
    vault = Vault()
    template = (ROOT / "balances.html").read_text()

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

    @app.get("/balances/rates")
    def rates(request: Request):
        if not session(request):
            raise HTTPException(401)
        try:
            return catalogue()
        except Exception:
            raise HTTPException(503, "Rates unavailable") from None

    @app.api_route("/balances/data", methods=["GET","POST"])
    async def data(request: Request):
        user = await run_in_threadpool(session, request)
        if not user:
            raise HTTPException(401)
        owner = (user["iss"], user["sub"])
        action = await command(request, site, user) if request.method == "POST" else None
        if await run_in_threadpool(session, request) != user:
            raise HTTPException(401)
        try:
            if action is None:
                result = await run_in_threadpool(vault.balances, owner)
            else:
                result = await run_in_threadpool(vault.apply, owner, action)
        except Conflict:
            raise HTTPException(409, "Check the latest balance before continuing.") from None
        except InvalidToken:
            raise HTTPException(400, "Unsupported token or credit mismatch.") from None
        except Exception:
            raise HTTPException(503, "Balance unavailable") from None
        if await run_in_threadpool(session, request) != user:
            raise HTTPException(401)
        return result
