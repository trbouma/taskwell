"""Read-only links to individual completed results. No copied reports or payment state."""
from contextlib import closing
import base64
import json
from pathlib import Path
import re
import secrets
import time

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, Response
from starlette.concurrency import run_in_threadpool

from assignments import SONAR
from credits import CREDITS
import reports
import session_images
import session_link
import session_work

ROOT = Path(__file__).parent
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
ROBOTS = {"X-Robots-Tag": "noindex, nofollow, noarchive"}


def result(db, vault, index, rid):
    state = vault.read_key(db, index)
    report = next((r for r in state.get("reports", [])
                   if r["id"] == rid and r["status"] == "complete"), None)
    if not report:
        raise HTTPException(404)
    if "image" in report:
        expiry = report["image"]["expires_at"]
        if expiry <= time.time() or not db.execute(
            "SELECT 1 FROM taskwell_images WHERE owner=? AND report=? AND expires>?",
            (index, rid, time.time())
        ).fetchone():
            raise HTTPException(410)
        return None, False, expiry, False
    answer = next((a["answer"] for a in report["answers"] if a["step"] == "Final"), None)
    if not answer:
        raise HTTPException(404)
    return answer, report["model"] == SONAR, None, "attachment" in report


def install(app, site, session, vault, metered):
    with closing(vault.connect()) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS taskwell_shares (
            target BLOB PRIMARY KEY, lookup BLOB UNIQUE NOT NULL, sealed BLOB NOT NULL)""")

    def manage(user, store, rid, op):
        if store == "session" and metered:
            index = session_work.History(vault, user).index
        elif store in CREDITS:
            index = vault.tag("balance", user["iss"], user["sub"], store)
        else:
            raise HTTPException(404)
        target = vault.tag("share-target-v1", index.hex(), rid)
        with closing(vault.connect()) as db, db:
            db.execute("BEGIN" if op == "status" else "BEGIN IMMEDIATE")
            _, _, expires, attached = result(db, vault, index, rid)
            if op in ("create", "create-with-image") and attached != (op == "create-with-image"):
                raise HTTPException(409, "Review the attached image before creating the link")
            if op == "revoke":
                db.execute("DELETE FROM taskwell_shares WHERE target=?", (target,))
                return {"url": None}
            row = db.execute("SELECT lookup,sealed FROM taskwell_shares WHERE target=?", (target,)).fetchone()
            token = None
            if row:
                lookup, sealed = row
                token, _, _ = json.loads(vault.cipher.decrypt(sealed[:12], sealed[12:], target + lookup))
            elif op in ("create", "create-with-image"):
                token = secrets.token_urlsafe(32)
                lookup = vault.tag("share-link-v1", token)
                nonce = secrets.token_bytes(12)
                data = json.dumps([token, index.hex(), rid]).encode()
                sealed = nonce + vault.cipher.encrypt(nonce, data, target + lookup)
                db.execute("INSERT INTO taskwell_shares VALUES (?,?,?)", (target, lookup, sealed))
            return {"url": site + "/share#" + token if token else None, "expires": expires}

    @app.post("/balances/shares/{store}/{rid}/{op}")
    async def owner(request: Request, store: str, rid: str, op: str):
        user = await session_link.authorize(request, session, site, "application/json")
        if op not in ("create", "create-with-image", "status", "revoke") or not re.fullmatch("[0-9a-f]{32}", rid):
            raise HTTPException(404)
        if await session_link.body(request, 2) != b"{}":
            raise HTTPException(400)
        if await run_in_threadpool(session, request) != user:
            raise HTTPException(401)
        return await run_in_threadpool(manage, user, store, rid, op)

    @app.get("/share")
    def page():
        return FileResponse(ROOT / "share.html", headers=ROBOTS)

    @app.get("/share.js")
    def script():
        return FileResponse(ROOT / "share.js", media_type="text/javascript")

    def view(token):
        lookup = vault.tag("share-link-v1", token)
        with closing(vault.connect()) as db:
            db.execute("BEGIN")
            row = db.execute("SELECT target,sealed FROM taskwell_shares WHERE lookup=?", (lookup,)).fetchone()
            if not row:
                raise HTTPException(404)
            target, sealed = row
            saved, key, rid = json.loads(vault.cipher.decrypt(sealed[:12], sealed[12:], target + lookup))
            if not secrets.compare_digest(saved, token):
                raise HTTPException(404)
            index = bytes.fromhex(key)
            answer, research, expires, attached = result(db, vault, index, rid)
            if expires:
                raw, media = session_images.retrieve(db, vault, index, rid)
                return Response(raw, media_type=media, headers=ROBOTS)
            public = {"answer": answer, "research": research}
            if attached:
                raw, _ = session_images.retrieve(db, vault, index, rid)
                public["attachment"] = base64.b64encode(raw).decode("ascii")
        public["parts"] = reports.document(answer, research)
        return public

    @app.post("/share/result")
    async def shared_result(request: Request):
        # Fragments stay out of HTTP URLs, referrers, server access logs and link previews.
        if (request.headers.get("origin") != site or request.url.query
                or request.headers.get("content-type") != "application/json"):
            raise HTTPException(403)
        try:
            token = json.loads(await session_link.body(request, 64))
        except (ValueError, UnicodeError):
            raise HTTPException(404) from None
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise HTTPException(404)
        return await run_in_threadpool(view, token)
