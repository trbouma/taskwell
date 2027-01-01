"""Taskwell's hosted simulation. No access to the local harness or payment journal."""
import asyncio
from contextlib import asynccontextmanager
import base64
import hashlib
import html
import json
import os
from pathlib import Path
import re
import secrets
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
import httpx
import jwt
from redis import Redis, RedisError

SITE = "https://taskwell.safebox.dev"
ISSUER = "https://keycloak.safebox.dev/realms/oakgate"
OIDC = ISSUER + "/protocol/openid-connect"
CLIENT = "taskwell-web"
CALLBACK = SITE + "/auth/callback"
SESSION = "__Host-taskwell"
FLOW = "__Host-taskwell-login"
TTL = 1800
ROOT = Path(__file__).parent
COOKIE = dict(secure=True, httponly=True, samesite="lax", path="/")
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
                               "form-action 'self'; object-src 'none'",
}


def random_id():
    return secrets.token_urlsafe(32)


def key(prefix, value):
    return prefix + ":" + hashlib.sha256(value.encode()).hexdigest()


def cookie(request, name):
    value = request.cookies.get(name, "")
    return value if re.fullmatch(r"[A-Za-z0-9_-]{43}", value) else None


def matches(a, b):
    return isinstance(a, str) and a.isascii() and secrets.compare_digest(a, b)


def exchange(code, verifier, nonce, secret):
    with httpx.Client(timeout=8, trust_env=False) as client:
        result = client.post(OIDC + "/token", auth=(CLIENT, secret), data={
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": CALLBACK, "code_verifier": verifier,
        }).raise_for_status().json()
        token = result["id_token"]
        header = jwt.get_unverified_header(token)
        keys = client.get(OIDC + "/certs").raise_for_status().json()["keys"]
        signing, = [k for k in keys if k["kid"] == header["kid"] and k.get("use") == "sig"
                    and k.get("alg") == "RS256" and k["kty"] == "RSA"]
        claims = jwt.decode(token, jwt.PyJWK.from_dict(signing).key, algorithms=["RS256"],
                            audience=CLIENT, issuer=ISSUER,
                            options={"require": ["exp", "iat", "sub", "nonce", "aud", "iss"]})
        if (not matches(claims["nonce"], nonce) or not claims["sub"]
                or claims.get("azp", CLIENT) != CLIENT
                or claims["aud"] not in (CLIENT, [CLIENT])):
            raise ValueError
        return {"iss": ISSUER, "sub": claims["sub"],
                "username": str(claims.get("preferred_username") or claims.get("name") or "")[:128],
                "name": str(claims.get("given_name") or claims.get("preferred_username") or "there")[:80]}


def create_app(cache=None, secret=None):
    secret = secret or os.environ.get("TASKWELL_CLIENT_SECRET")
    if not secret or not secret.strip():
        raise RuntimeError("Taskwell client secret required")
    if cache is None:
        cache = Redis(host="sessions", socket_timeout=2, socket_connect_timeout=2)
    @asynccontextmanager
    async def lifespan(app):
        funding = getattr(app.state, "funding", None)
        worker = asyncio.create_task(funding.run()) if funding else None
        try:
            yield
        finally:
            if worker:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    template = (ROOT / "index.html").read_text()

    @app.middleware("http")
    async def secure(request: Request, call_next):
        if request.headers.get("host") not in ("taskwell.safebox.dev", "127.0.0.1:8000"):
            return JSONResponse({"detail": "Invalid host"}, 400, headers=HEADERS)
        try:
            response = await call_next(request)
        except RedisError:
            return JSONResponse({"detail": "Sessions unavailable"}, 503, headers=HEADERS)
        response.headers.update(HEADERS)
        if (response.headers.get("content-type") == "image/svg+xml"
                and (request.url.path.startswith("/balances/session/images/") or request.url.path == "/share/result")):
            response.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; frame-ancestors 'none'"
            response.headers["Content-Disposition"] = "attachment; filename=taskwell.svg"
        if request.url.path == "/share" and response.status_code == 200:
            # Only the public viewer creates a blob URL from a verified image response.
            response.headers["Content-Security-Policy"] += "; img-src 'self' blob:"
        if request.url.path == "/html-preview" and response.status_code == 200:
            # The opaque sandbox passes this policy to its nested srcdoc document.
            response.headers["Content-Security-Policy"] = (
                "sandbox allow-scripts; default-src 'none'; frame-ancestors 'self'; "
                "base-uri 'none'; form-action 'none'; frame-src 'none'; connect-src 'none'; "
                "script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:"
            )
            response.headers["Permissions-Policy"] = (
                "camera=(), microphone=(), geolocation=(), payment=(), "
                "clipboard-read=(), clipboard-write=(), fullscreen=(), display-capture=()"
            )
            response.headers["X-DNS-Prefetch-Control"] = "off"
        if request.method == "GET" and request.url.path in ("/", "/account", "/balances"):
            # no-referrer can make browsers send Origin: null on the logout POST.
            # Keep callback URLs private and send no referrer to other origins.
            response.headers["Referrer-Policy"] = "same-origin"
        return response

    @app.get("/health")
    def health():
        cache.ping()
        return {"service": "taskwell", "status": "ok", "preview": True}

    @app.get("/login")
    def login():
        flow, state, nonce, verifier = (random_id() for _ in range(4))
        cache.setex(key("flow", flow), 300, json.dumps([state, nonce, verifier]))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        query = urlencode(dict(client_id=CLIENT, redirect_uri=CALLBACK, response_type="code",
                               scope="openid profile", state=state, nonce=nonce,
                               code_challenge=challenge, code_challenge_method="S256"))
        response = RedirectResponse(OIDC + "/auth?" + query, 303)
        response.set_cookie(FLOW, flow, max_age=300, **COOKIE)
        return response

    @app.get("/auth/callback")
    def callback(request: Request):
        params = request.query_params
        failure = RedirectResponse("/sign-in-failed", 303)
        flow = cookie(request, FLOW)
        if (not flow or len(params.getlist("state")) != 1 or len(params.getlist("iss")) > 1
                or params.get("iss", ISSUER) != ISSUER):
            return failure
        saved = cache.get(key("flow", flow))
        if not saved:
            return failure
        state, nonce, verifier = json.loads(saved)
        if not matches(params["state"], state) or cache.getdel(key("flow", flow)) != saved:
            return failure
        failure.delete_cookie(FLOW, **COOKIE)
        if "error" in params or len(params.getlist("code")) != 1 or not params["code"]:
            return failure
        try:
            identity = exchange(params["code"], verifier, nonce, secret)
        except (httpx.HTTPError, jwt.PyJWTError, ValueError, KeyError, TypeError, AttributeError):
            return failure
        old = cookie(request, SESSION)
        if old:
            cache.delete(key("session", old))
        sid = random_id()
        cache.setex(key("session", sid), TTL, json.dumps(dict(identity, csrf=random_id())))
        response = RedirectResponse("/account", 303)
        response.delete_cookie(FLOW, **COOKIE)
        response.set_cookie(SESSION, sid, max_age=TTL, **COOKIE)
        return response

    def session(request):
        sid = cookie(request, SESSION)
        saved = cache.get(key("session", sid)) if sid else None
        return json.loads(saved) if saved else None

    balances_enabled = os.getenv("TASKWELL_BALANCES", "").lower() == "true"
    if balances_enabled:
        from balances import install as install_balances
        install_balances(app, SITE, session)

    @app.get("/sign-in-failed")
    def failed():
        return HTMLResponse('<p>Sign-in was cancelled or expired. <a href="/login">Try again</a>'
                            ' or <a href="/">return to Taskwell</a>.</p>', 400)

    @app.get("/")
    @app.get("/account")
    def home(request: Request):
        user = session(request)
        if not user and request.url.path == "/account":
            return RedirectResponse("/", 303)
        control = '<a class="signin" href="/login">Sign in</a>'
        if user:
            account = user.get("username") or user["name"]
            if account == "there":
                account = "Account " + user["sub"][:8]
            control = ('<div class="identity">User Session · Signed in as'
                       f'<bdi>{html.escape(account)}</bdi></div>'
                       '<form method="post" action="/logout">'
                       f'<input type="hidden" name="csrf" value="{user["csrf"]}">'
                       '<button type="submit">Sign out of Taskwell</button></form>')
            if balances_enabled:
                title = "My Taskwells" if os.getenv("TASKWELL_ASSIGNMENTS", "").lower() == "true" else "Available Credits"
                control = f'<a href="/balances">{title}</a>' + control
        if getattr(app.state, "testdrive", None):
            control = '<a href="/testdrive">Test Drive</a>' + control
        page = template.replace("<!--account-->", control)
        if user:
            page = page.replace("<!--welcome-->", f'<p>Welcome, {html.escape(user["name"])}.</p>')
        return HTMLResponse(page)

    @app.post("/logout")
    async def logout(request: Request):
        if request.headers.get("origin") != SITE or request.headers.get("content-type") != "application/x-www-form-urlencoded":
            return JSONResponse({"detail": "Invalid request"}, 403)
        body = await request.body()
        from starlette.concurrency import run_in_threadpool
        user = await run_in_threadpool(session, request)
        if not user or not secrets.compare_digest(body, ("csrf=" + user["csrf"]).encode()):
            return JSONResponse({"detail": "Invalid request"}, 403)
        await run_in_threadpool(cache.delete, key("session", cookie(request, SESSION)))
        response = RedirectResponse("/", 303)
        response.delete_cookie(SESSION, **COOKIE)
        return response

    @app.get("/model-disclaimer")
    def model_disclaimer():
        return FileResponse(ROOT / "model-disclaimer.html", media_type="text/html")

    @app.get("/flower-shop.jpg")
    def flower_shop():
        return FileResponse(ROOT / "flower-shop.jpg", media_type="image/jpeg")

    @app.get("/preview.css")
    def style():
        return FileResponse(ROOT / "preview.css")

    @app.get("/taskwell-logo.svg")
    def logo():
        return FileResponse(ROOT / "taskwell-logo.svg")

    @app.get("/allowance.js")
    def demo():
        return FileResponse(ROOT / "allowance.js")

    return app
