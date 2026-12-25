"""Private Taskwell library. Browser requests carry neither a wallet nor an account selector."""
import html
import json
from pathlib import Path
import re
import secrets

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from pairing import ENDPOINT, LABELS, reference

ROOT = Path(__file__).parent
PATH = "/library"


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


async def command(request, user, site):
    headers = request.headers
    if (headers.getlist("origin") != [site] or headers.getlist("content-type") != ["application/json"]
            or len(headers.getlist("x-taskwell-csrf")) != 1
            or not secrets.compare_digest(headers["x-taskwell-csrf"].encode(), user["csrf"].encode())):
        raise HTTPException(403)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 20480:
            raise HTTPException(413)
    try:
        data = json.loads(body, object_pairs_hook=unique)
        if (not isinstance(data, dict) or data.get("op") not in LABELS
                or not isinstance(data.get("id"), str) or not re.fullmatch("[a-f0-9]{32}", data["id"])
                or set(data) - {"op","id","record","title","markdown","order","size","version"}):
            raise ValueError
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError):
        raise HTTPException(400) from None
    return data


def install(app, site, session, credential, key):
    template = (ROOT / "library.html").read_text()

    @app.get("/library.js")
    def script():
        return FileResponse(ROOT / "library.js", media_type="text/javascript")

    @app.get(PATH)
    def library(request: Request):
        user = session(request)
        if not user:
            return RedirectResponse("/", 303)
        return HTMLResponse(template.replace("{{csrf}}", html.escape(user["csrf"])))

    @app.api_route("/library/data", methods=["GET", "POST"])
    async def records(request: Request):
        user = await run_in_threadpool(session, request)
        if not user:
            raise HTTPException(401)
        account = reference(key, "account-v1", user["iss"], user["sub"])
        status = dict(action="status", account=account,
                      session=reference(key, "session-v1", account, user["csrf"]))
        data = await command(request, user, site) if request.method == "POST" else None
        headers = {"Origin":site, "Authorization":"Bearer " + credential}
        try:
            async with httpx.AsyncClient(timeout=26, trust_env=False, follow_redirects=False) as client:
                response = await client.post(ENDPOINT, json=status, headers=headers)
                if response.status_code != 200:
                    raise HTTPException(429 if response.status_code == 429 else 503)
                link = response.json()
                if link["state"] != "Active":
                    raise HTTPException(403)
                if await run_in_threadpool(session, request) != user:
                    raise HTTPException(401)
                if data is None:
                    return {"id": link["id"], "allowed": link["allowed"]}
                if data["id"] != link["id"] or data["op"] not in link["allowed"]:
                    raise HTTPException(403)
                response = await client.post(ENDPOINT + "/records", json=dict(data, account=account),
                                             headers=headers)
                if await run_in_threadpool(session, request) != user:
                    raise HTTPException(401)
                if response.status_code in (400,403,409,413,429):
                    raise HTTPException(response.status_code)
                if response.status_code not in (200,202):
                    raise HTTPException(503)
                return JSONResponse(response.json(), status_code=response.status_code)
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            raise HTTPException(503) from None
