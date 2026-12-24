"""Taskwell CLI and shared working balance operations."""
import argparse
import fcntl
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import time
import warnings
from contextlib import closing
from dataclasses import dataclass
from getpass import GetPassWarning, getpass
from pathlib import Path

from clear402_agent import (
    EncryptedStore, FundedClient, FundingRequired, PaymentPending,
    PolicyError, ReviewRequired, StoreError,
)
from cryptography.fernet import Fernet
from langgraph.checkpoint.sqlite import SqliteSaver

from .graph import ASSIGNMENT, LIMIT, POLICY, document, execute, validate_assignment, workflow


def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise SystemExit("Use an owner-only Taskwell directory.")


def read_token(clipboard):
    if clipboard:
        return subprocess.check_output(["/usr/bin/pbpaste"]).decode("utf-8").strip()
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        return getpass("Clear Brazil Inference Credit token (hidden): ").strip()


@dataclass(frozen=True)
class Status:
    run: str
    assignment: str
    spent: int
    available: int
    pending: bool
    closed: bool
    complete: bool
    can_fund: bool
    steps: tuple[str, ...]
    queue: tuple[str, ...]
    output: Path
    number: int

    @property
    def can_continue(self):
        return self.complete and not self.pending and not self.closed and self.output.is_file()


def active_assignment(db, root, original):
    # Old workspaces have no index. Reading them doesn't create one.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='taskwell_assignments'").fetchone():
        return 1, root, original
    row = db.execute(
        "SELECT number, root, run, assignment FROM taskwell_assignments ORDER BY number DESC LIMIT 1"
    ).fetchone()
    if not row or row[1] != root or row[0] < 2 or row[2] == root or not re.fullmatch("[0-9a-f]{32}", row[2]):
        raise ReviewRequired()
    validate_assignment(row[3])
    return row[0], row[2], row[3]


def advance(db, root, current, assignment):
    """Publish one fresh checkpoint thread without moving or releasing the bearer token."""
    if not current.can_continue:
        raise SystemExit("Finish the current assignment and save its report before starting another.")
    validate_assignment(assignment)
    run = secrets.token_hex(16)
    number = current.number + 1
    output = current.output.parent / f"result-{number}.md"
    if output.exists() or run == root:
        raise ReviewRequired()
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS taskwell_assignments (
            number INTEGER PRIMARY KEY, root TEXT NOT NULL, run TEXT NOT NULL UNIQUE,
            assignment TEXT NOT NULL)""")
        db.execute("INSERT INTO taskwell_assignments VALUES (?, ?, ?, ?)",
                   (number, root, run, assignment))
    return Status(run, assignment, 0, current.available, False, False, False,
                  not current.available, (), ("Plan",), output, number)


def console(message):
    print(message, flush=True)


def run_with_recovery(graph, config, run, client, report=console):
    for delay in (3, 8, None):
        try:
            return execute(graph, config, run, report)
        except PaymentPending:
            if delay is None or not client.pending_purchase_id:
                raise
            report(f"Payment pending. Resuming the same purchase in {delay}s.")
            time.sleep(delay)


def command(args, report=console, stop=None, expected_run=None, expected_status=None):
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", args.name):
        raise SystemExit("Use 1–48 letters, numbers, underscores or hyphens for the run name.")
    if args.action == "create":
        validate_assignment(args.assignment)
    home = Path.home()
    folder = home / ".taskwell" / args.name
    keys = home / ".config" / "taskwell"
    keyfile = keys / (args.name + ".key")
    budget = folder / "budget.sqlite3"
    tasks = folder / "tasks.sqlite3"
    marker = folder / "run"
    if args.action == "create" and folder.exists():
        raise SystemExit("Name in use. Open that run or choose another name.")
    if args.action in ("create", "fund") and expected_run is None and not folder.exists():
        private_dir(folder.parent)
        private_dir(keys)
        folder.mkdir(mode=0o700)
        key = Fernet.generate_key()
        with keyfile.open("xb") as out:
            out.write(key)
            out.flush()
            os.fsync(out.fileno())
        EncryptedStore.create(budget, key)
        tasks.touch(exist_ok=False)
        identity = secrets.token_hex(16)
        # Original markers contain only the run ID. Custom runs bind the task at creation.
        if args.action == "create":
            identity = "custom:" + identity + "\n" + args.assignment
        marker.write_text(identity, encoding="utf-8")
    if not all(p.is_file() for p in (budget, keyfile, marker, tasks)):
        raise SystemExit("Missing run, key or journal. Use fund for a new run. Never replace lost state.")
    private_dir(folder)
    private_dir(keys)
    with marker.open(encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run = lock.read()
        assignment = None
        if run.startswith("custom:"):
            run, _, assignment = run[7:].partition("\n")
            validate_assignment(assignment)
        if not re.fullmatch("[0-9a-f]{32}", run):
            raise ReviewRequired()
        store = EncryptedStore(budget, keyfile.read_bytes())
        client = FundedClient(policy=POLICY, store=store)
        with closing(sqlite3.connect(tasks.as_uri() + "?mode=rw", uri=True,
                                     check_same_thread=False)) as db:
            root = run
            number, run, assignment = active_assignment(db, root, assignment)
            if expected_run is not None and run != expected_run:
                raise ReviewRequired()
            config = {"configurable": {"thread_id": run}, "recursion_limit": 32}
            graph = workflow(client, SqliteSaver(db), assignment, stop)
            snapshot = graph.get_state(config)
            values = snapshot.values
            spent = len(values.get("answers", []))
            pending = client.pending_purchase_id
            remaining = client.remaining_credits
            closed = folder / "closed"
            output = folder / ("result.md" if assignment else "barbecue.md")
            if number > 1:
                output = folder / f"result-{number}.md"
            if args.action in ("inspect", "create", "next") or expected_status is not None:
                complete = bool(values and not snapshot.next)
                can_fund = not (closed.exists() or complete or pending or remaining or
                                spent >= LIMIT or (values and not (folder / "empty").exists()))
                current = Status(
                    run, assignment or ASSIGNMENT, spent, remaining, bool(pending),
                    closed.exists(), complete, can_fund,
                    tuple(a["step"] for a in values.get("answers", [])),
                    tuple(values.get("queue", ["Plan"])), output, number,
                )
                if expected_status is not None and current != expected_status:
                    raise SystemExit("Run changed. Review the updated balance before continuing.")
                if args.action == "next":
                    if (values and values.get("run") != run) or spent + remaining > LIMIT:
                        raise ReviewRequired()
                    return advance(db, root, current, args.assignment)
                if args.action in ("inspect", "create"):
                    return current
            if args.action == "status":
                print(f"Assignment {number} | Working balance: {remaining}")
                print(f"Checkpointed charges: {spent} | Available: {remaining} | Pending: {bool(pending)}")
                print("Closed" if closed.exists() else
                      "Complete" if values and not snapshot.next else
                      "Next: " + next(iter(values.get("queue", [])), "Plan"))
                return
            if pending and pending != values.get("purchase_id"):
                raise ReviewRequired()
            if args.action == "release":
                if pending or (not remaining and not closed.exists()):
                    raise SystemExit("No available change or payment pending.")
                # Closing is final. Repeating release recovers the same bearer token.
                closed.touch()
                token = store.release(run)
                subprocess.run(["/usr/bin/pbcopy"], input=token.encode(), check=True)
                report("Run closed. Change copied to clipboard. Import once in OakGate.")
                return
            if closed.exists() or spent + remaining > LIMIT:
                raise ReviewRequired()
            if args.action == "fund":
                if pending or remaining or (values and snapshot.next and not (folder / "empty").exists()):
                    raise SystemExit("Resume the existing run before adding funds.")
                if (values and not snapshot.next) or not 1 <= args.amount <= LIMIT - spent:
                    raise SystemExit("Completed run or funding outside the ten-credit cap.")
                client.fund(read_token(args.clipboard), amount=args.amount)
                report(f"Loaded {client.remaining_credits} credits locally. Run separately to spend.")
                return
            if args.action != "run":
                raise ValueError("Unknown action")
            if not values and not remaining:
                raise FundingRequired()
            empty = folder / "empty"
            empty.unlink(missing_ok=True)
            try:
                state = run_with_recovery(graph, config, run, client, report)
            except FundingRequired:
                empty.touch()
                raise
            remaining = client.remaining_credits
            rendered = document(state, remaining, "Mistral Small 3.2 via Clear402", assignment)
            output.write_text(rendered, encoding="utf-8")
            report(f"Complete | {len(state['answers'])} spent | {remaining} left | {output}")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="Taskwell working balance. Maximum 10 Inference Credits per assignment.")
    parser.add_argument("--name", default="barbecue", help="private local run name")
    commands = parser.add_subparsers(dest="action", required=True)
    load = commands.add_parser("fund", help="load an empty budget without spending")
    load.add_argument("--amount", type=int, default=LIMIT)
    load.add_argument("--clipboard", action="store_true", help="read one token from the Mac clipboard")
    commands.add_parser("next", help="save another assignment against this completed balance")
    commands.add_parser("run", help="start or resume the paid assignment")
    commands.add_parser("status", help="show local checkpoint and available credits")
    commands.add_parser("release", help="close this run and copy unused change to the Mac clipboard")
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", args.name):
        parser.error("Invalid run name")
    try:
        if args.action == "next":
            previous = command(argparse.Namespace(action="inspect", name=args.name))
            if not previous.can_continue:
                parser.error("Open a completed assignment with an available report and an open balance.")
            args.assignment = input("Next assignment (no tokens): ").strip()
            try:
                validate_assignment(args.assignment)
            except ValueError as exc:
                parser.error(str(exc))
            saved = command(args, expected_run=previous.run, expected_status=previous)
            print(f"Assignment {saved.number} saved. {saved.available} credits available. Run separately to spend.")
        else:
            command(args)
    except FundingRequired:
        sys.exit("Allowance empty. Fund the remaining steps within the cap, then run again.")
    except PaymentPending:
        sys.exit("Purchase pending. Wait, then run again with the same name. Do not reload.")
    except (ReviewRequired, StoreError, PolicyError):
        sys.exit("Stopped for review. Check funding, terms and the original journals before continuing.")
    except BlockingIOError:
        sys.exit("This run is already open.")
    except (OSError, ValueError, GetPassWarning, sqlite3.Error, subprocess.SubprocessError):
        sys.exit("Local operation failed. Keep the original run and key. Check status before retrying.")


if __name__ == "__main__":
    main()
