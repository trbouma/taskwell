"""Single-user browser console for a local Taskwell installation."""
import argparse
import json
import os
import re
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from markdown_it import MarkdownIt

from clear402_agent import FundingRequired, PaymentPending, PolicyError, ReviewRequired, StoreError

from .__main__ import command
from .discovery import discover
from .offers import OFFERS
from .graph import Paused, validate_assignment

ASSETS = Path(__file__).with_name("static")
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/logo.svg": ("logo.svg", "image/svg+xml"),
}


def balances():
    base = Path.home() / ".taskwell"
    if not base.is_dir() or base.is_symlink():
        return []
    return sorted(p.name for p in base.iterdir()
                  if re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", p.name)
                  and not p.is_symlink() and (p / "run").is_file())


def render_report(source):
    """Render model text locally without active HTML, remote media or links."""
    parser = (MarkdownIt("commonmark", {"html": False, "maxNesting": 32})
              .enable(["table", "strikethrough"])
              .disable(["link", "image", "autolink", "reference"]))
    tokens = parser.parse(source)
    # The local app blocks inline styles. Preserve Markdown table alignment via CSS.
    for token in tokens:
        if token.type in ("th_open", "td_open"):
            style = token.attrs.pop("style", "")
            if style in ("text-align:right", "text-align:center"):
                token.attrSet("class", style.replace(":", "-"))
    return parser.renderer.render(tokens, parser.options, {})


def display(name, state):
    """Allowlist browser fields. Keep all SDK and clipboard data in Python."""
    report = ""
    if state.complete and state.output.is_file() and not state.output.is_symlink():
        report = state.output.read_text(encoding="utf-8")
    recovery = state.recovery
    runnable = (not state.closed and not state.can_fund and
                (not recovery or recovery.stage != "review") and
                (not state.complete or not state.output.exists()))
    return dict(name=name, offer=state.offer.public(), assignment=state.assignment, number=state.number,
                spent=state.spent, available=state.available, limit=state.top_up_limit,
                complete=state.complete, closed=state.closed, pending=state.pending,
                steps=state.steps, queue=state.queue, report=report, drafts=state.drafts,
                formatted=render_report(report or state.drafts),
                guidance=recovery.guidance if recovery else "",
                locked=recovery.locked if recovery else 0, run=runnable,
                release=state.can_release, revise=state.can_revise,
                revision=len(state.revisions), revising=state.revising,
                request=state.revisions[-1] if state.revising else "",
                next=state.can_continue)


class Workspace:
    """One active selection across tabs. Every action invalidates old confirmations."""

    def __init__(self):
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.version = 0
        self.name = ""
        self.status = self.view = None
        self.running = False
        self.note = ""
        self.progress = []
        self.worker = None

    def snapshot(self):
        return dict(version=self.version, balances=balances(), selected=self.view,
                    offers=[o.public() for o in OFFERS.values()],
                    busy=self.running, notice=self.note, progress=list(self.progress))

    def update(self, message):
        with self.lock:
            self.progress.append(message)

    def select(self, name):
        self.status = self.view = None
        self.name = name
        if name:
            state = command(argparse.Namespace(action="inspect", name=name))
            self.view = display(name, state)
            self.status = state

    def perform(self, args, previous):
        try:
            result = command(args, self.update if args.action in ("run", "revise") else lambda _: None,
                             self.stop, previous.run if previous else None, previous)
            if args.action in ("create", "next"):
                self.name = args.name
                self.view = display(args.name, result)
                self.status = result
            return {
                "revise": "Revision saved. The previous report is unchanged.",
                "run": "Assignment complete. Your report is saved locally.",
                "create": "Saved locally. Top up to start work.",
                "next": "Assignment saved. Review it before starting.",
                "top-up": "Credits loaded. Clear your Mac clipboard.",
                "release": "Change copied to your Mac clipboard. Import once in OakGate.",
            }[args.action]
        except Paused:
            return "Paused before the next call. Resume when ready."
        except FundingRequired:
            return "Allowance empty. Top up to continue."
        except PaymentPending:
            return "Automatic retries stopped. Keep the original balance."
        except BlockingIOError:
            return "Balance busy. Reopen it after the other operation finishes."
        except (PolicyError, ReviewRequired, StoreError):
            return "Review required. Preserve the original journal and key."
        except SystemExit as exc:
            return str(exc)
        except Exception:
            return "Operation interrupted. Check the saved balance before retrying."

    def refresh(self, name):
        try:
            self.select(name)
        except (Exception, SystemExit):
            self.note = "Cannot open this balance. Check for another active session or missing state."

    def run(self, args, previous):
        note = self.perform(args, previous)
        with self.lock:
            self.note = note
            self.running = False
            self.refresh(args.name)
            self.version += 1

    def handle(self, data):
        with self.lock:
            action = data.get("action")
            if "offer" in data and (action != "create" or not isinstance(data["offer"], str)
                                    or data["offer"] not in OFFERS):
                raise ValueError("invalid offer")
            if action == "state":
                return self.snapshot()
            if data.get("version") != self.version:
                raise ValueError("stale")
            if action == "pause" and self.running:
                self.stop.set()
                self.note = "Pausing after the current operation…"
                return self.snapshot()
            if self.running:
                raise ValueError("busy")
            previous = self.status
            name = data.get("name") if action in ("open", "create") else self.name
            if action != "new" and (not isinstance(name, str) or
                                    not re.fullmatch("[a-zA-Z0-9_-]{1,48}", name)):
                raise ValueError("name")
            args = argparse.Namespace(action=action, name=name, clipboard=True)
            if action == "create":
                args.offer = data.get("offer")
            if action == "create" and (previous or name.lower().startswith(("cashua", "cashub"))):
                raise ValueError("name")
            if action in ("next", "create", "revise"):
                args.assignment = data.get("assignment")
                if not isinstance(args.assignment, str):
                    raise ValueError("assignment")
                validate_assignment(args.assignment)
            if action not in ("open", "new", "create"):
                if not previous or name != data.get("name"):
                    raise ValueError("selection")
                if action == "top-up":
                    args.amount = data.get("amount")
                    if type(args.amount) is not int or not 1 <= args.amount <= previous.top_up_limit:
                        raise ValueError("amount")
                elif action not in ("next", "run", "release", "revise") or not self.view[action]:
                    raise ValueError("action")
                if action != "next" and data.get("confirmed") is not True:
                    raise ValueError("confirmation")
            self.version += 1
            self.note = ""
            self.progress = []
            if action in ("open", "new"):
                self.refresh(name if action == "open" else "")
            elif action in ("run", "revise"):
                self.running = True
                self.stop.clear()
                self.worker = threading.Thread(target=self.run, args=(args, previous), daemon=False)
                self.worker.start()
            else:
                self.note = self.perform(args, None if action == "create" else previous)
                if action != "create":
                    self.refresh(name)
            return self.snapshot()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, body=b"", kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; "
                         "base-uri 'none'; form-action 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host or self.path not in FILES:
            return self.send(404)
        filename, kind = FILES[self.path]
        self.send(200, (ASSETS / filename).read_bytes(), kind)

    def do_POST(self):
        key = self.headers.get("X-Taskwell", "")
        if (self.path != "/api" or self.headers.get("Host") != self.server.host
                or self.headers.get("Origin") != self.server.origin
                or self.headers.get("Content-Type") != "application/json"
                or not key.isascii() or not secrets.compare_digest(key, self.server.key)):
            return self.send(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096 or "Transfer-Encoding" in self.headers:
                return self.send(400)
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                return self.send(400)
            if data.get("action") in ("rates", "metered"):
                if set(data) != {"action"}:
                    return self.send(400)
                result = discover(usage_based=True) if data['action'] == 'metered' else discover()
            else:
                result = self.server.workspace.handle(data)
        except (ValueError, TypeError, RecursionError):
            return self.send(409)
        except (Exception, SystemExit):
            return self.send(500)
        self.send(200, json.dumps(result).encode())


class LocalServer(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        self.key = secrets.token_urlsafe(32)
        self.workspace = Workspace()


def main():
    parser = argparse.ArgumentParser(description="Run Taskwell in a browser on this Mac.")
    parser.add_argument("--no-browser", action="store_true", help="only print the private local link")
    args = parser.parse_args()
    os.umask(0o077)
    with LocalServer() as server:
        url = server.origin + "/#" + server.key
        print("Private Taskwell link. Keep this terminal open and do not share the link.", flush=True)
        print(url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            server.workspace.stop.set()
            if server.workspace.worker:
                server.workspace.worker.join()


if __name__ == "__main__":
    main()
