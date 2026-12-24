"""Local CLI for the one-assignment Taskwell pilot."""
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
from getpass import GetPassWarning, getpass
from pathlib import Path

from clear402_agent import (
    EncryptedStore, FundedClient, FundingRequired, PaymentPending,
    PolicyError, ReviewRequired, StoreError,
)
from cryptography.fernet import Fernet
from langgraph.checkpoint.sqlite import SqliteSaver

from .graph import LIMIT, POLICY, document, execute, workflow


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


def run_with_recovery(graph, config, run, client):
    for delay in (3, 8, None):
        try:
            return execute(graph, config, run, lambda msg: print(msg, flush=True))
        except PaymentPending:
            if delay is None or not client.pending_purchase_id:
                raise
            print(f"Payment pending. Resuming the same purchase in {delay}s.", flush=True)
            time.sleep(delay)


def command(args):
    home = Path.home()
    folder = home / ".taskwell" / args.name
    keys = home / ".config" / "taskwell"
    keyfile = keys / (args.name + ".key")
    budget = folder / "budget.sqlite3"
    tasks = folder / "tasks.sqlite3"
    marker = folder / "run"
    if args.action == "fund" and not folder.exists():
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
        marker.write_text(secrets.token_hex(16))
    if not all(p.is_file() for p in (budget, keyfile, marker, tasks)):
        raise SystemExit("Missing run, key or journal. Use fund for a new run. Never replace lost state.")
    private_dir(folder)
    private_dir(keys)
    with marker.open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run = lock.read()
        if not re.fullmatch("[0-9a-f]{32}", run):
            raise ReviewRequired()
        store = EncryptedStore(budget, keyfile.read_bytes())
        client = FundedClient(policy=POLICY, store=store)
        config = {"configurable": {"thread_id": run}, "recursion_limit": 32}
        with closing(sqlite3.connect(tasks.as_uri() + "?mode=rw", uri=True,
                                     check_same_thread=False)) as db:
            graph = workflow(client, SqliteSaver(db))
            snapshot = graph.get_state(config)
            values = snapshot.values
            spent = len(values.get("answers", []))
            pending = client.pending_purchase_id
            remaining = client.remaining_credits
            closed = folder / "closed"
            if args.action == "status":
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
                print("Run closed. Change copied to clipboard. Import once in OakGate.")
                return
            if closed.exists() or spent + remaining > LIMIT:
                raise ReviewRequired()
            if args.action == "fund":
                if pending or remaining or (values and snapshot.next and not (folder / "empty").exists()):
                    raise SystemExit("Resume the existing run before adding funds.")
                if (values and not snapshot.next) or not 1 <= args.amount <= LIMIT - spent:
                    raise SystemExit("Completed run or funding outside the ten-credit cap.")
                client.fund(read_token(args.clipboard), amount=args.amount)
                print(f"Loaded {client.remaining_credits} credits locally. Run separately to spend.")
                return
            if not values and not remaining:
                raise FundingRequired()
            empty = folder / "empty"
            empty.unlink(missing_ok=True)
            try:
                state = run_with_recovery(graph, config, run, client)
            except FundingRequired:
                empty.touch()
                raise
            remaining = client.remaining_credits
            report = document(state, remaining, "Mistral Small 3.2 via Clear402")
            output = folder / "barbecue.md"
            output.write_text(report, encoding="utf-8")
            print(f"Complete | {len(state['answers'])} spent | {remaining} left | {output}")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="Community barbecue for 50. Maximum 10 Inference Credits.")
    parser.add_argument("--name", default="barbecue", help="private local run name")
    commands = parser.add_subparsers(dest="action", required=True)
    load = commands.add_parser("fund", help="load an empty budget without spending")
    load.add_argument("--amount", type=int, default=LIMIT)
    load.add_argument("--clipboard", action="store_true", help="read one token from the Mac clipboard")
    commands.add_parser("run", help="start or resume the paid assignment")
    commands.add_parser("status", help="show local checkpoint and available credits")
    commands.add_parser("release", help="close this run and copy unused change to the Mac clipboard")
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", args.name):
        parser.error("Invalid run name")
    try:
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
