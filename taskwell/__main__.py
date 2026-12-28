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
from dataclasses import dataclass, field
from getpass import GetPassWarning, getpass
from pathlib import Path

from clear402_agent import (
    EncryptedStore, FundedClient as SDKClient, FundingRequired, PaymentPending,
    PolicyError, ReviewRequired, StoreError,
)
from clear402_agent import protocol
from cryptography.fernet import Fernet
from langgraph.checkpoint.sqlite import SqliteSaver

from .token_sharing import shared, standard
from .change_refresh import GatewayChange, identity
from .offers import DEFAULT, OFFERS, Offer, bound_offer, select
from .topup import aligned, top_up
from .graph import (
    ASSIGNMENT, LIMIT, document, execute, prepare_revision,
    safe_draft, validate_assignment, workflow,
)


class FundedClient(GatewayChange, SDKClient):
    wire = protocol
    approved_credits = frozenset(identity(o.policy) for o in OFFERS.values())


def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise SystemExit("Use an owner-only Taskwell directory.")


def incoming_token(clipboard):
    try:
        value = read_token(clipboard)
        if value.startswith(("cashub1", "CASHUB1")):
            value = re.sub(r"[\s\u200B\u00AD]", "", value)
        return standard(value)
    except ValueError:
        raise PolicyError("Invalid credit token") from None


def read_token(clipboard):
    if clipboard:
        return subprocess.check_output(["/usr/bin/pbpaste"]).decode("utf-8").strip()
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        return getpass("Selected credit token (hidden): ").strip()


@dataclass(frozen=True)
class PendingInfo:
    stage: str
    locked: int
    step: str

    @property
    def guidance(self):
        return {
            "pay": "No confirmed answer. Resume the same request later. Do not reload.",
            "refresh": "Change refresh pending. Resume promptly before mint recovery expires.",
            "ticket": "Settlement pending. Resume the saved purchase. Do not reload.",
        }.get(self.stage, "Review required. Preserve the journal and key. Do not retry or reload.")


def pending_info(store, purchase, values):
    """Read only display metadata from the pinned SDK. Never infer spendability here."""
    if not purchase:
        return None
    with store.transaction() as data:
        job = data.get("pending") or {}
        stage = job.get("phase")
        if (purchase != values.get("purchase_id") or job.get("id") != purchase
                or stage not in ("pay", "refresh", "ticket")):
            stage = "review"
        return PendingInfo(stage, data["balance"], values.get("current", "Unknown step"))


def draft_preview(values, custom):
    parts = []
    for entry in values.get("answers", [])[1:]:
        text = "".join(c for c in entry["answer"] if c.isprintable() or c == "\n")
        parts.append(entry["step"] + "\n" + (text if custom else safe_draft(text)))
    return "\n\n".join(parts)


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
    recovery: PendingInfo | None = None
    drafts: str = field(default="", repr=False)
    synchronized: bool = True
    revisions: tuple[str, ...] = ()
    offer: Offer = DEFAULT

    @property
    def can_revise(self):
        return self.can_continue and self.available > 0 and self.spent < LIMIT

    @property
    def revising(self):
        return bool(self.revisions and not self.complete)

    @property
    def can_release(self):
        return (not self.pending and (not self.revising or self.synchronized)
                and bool(self.available or self.closed))

    @property
    def top_up_limit(self):
        if self.closed or self.pending or self.revising or not self.synchronized:
            return 0
        if not self.complete and not self.available and not self.can_fund:
            return 0
        # Completed tasks allow full replenishment. Revisions still count toward LIMIT.
        return max(0, min(self.offer.policy.max_tender - self.available,
                          LIMIT - self.available - (0 if self.complete else self.spent)))

    @property
    def can_continue(self):
        return (self.complete and self.synchronized and not self.pending
                and not self.closed and self.output.is_file())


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
        raise SystemExit("Finish the current Taskwell and save its report before starting another.")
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
                  not current.available, (), ("Plan",), output, number, offer=current.offer)


def console(message):
    print(message, flush=True)


def run_with_recovery(graph, config, run, client, report=console, stop=None):
    for attempt, delay in enumerate((3, 8, None), 1):
        try:
            return execute(graph, config, run, report)
        except PaymentPending:
            if delay is None or not client.pending_purchase_id:
                raise
            step = graph.get_state(config).values.get("current", "Saved request")
            report(f"{step} · Waiting for confirmation. Retry {attempt}/2 in {delay}s with the same ID.")
            if stop is None:
                time.sleep(delay)
            elif stop.wait(delay):
                raise


def revision_path(output, version):
    return output.with_name(f"{output.stem}-revision-{version}.md") if version else output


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
    choice = getattr(args, "offer", None)
    if choice is not None and args.action != "create":
        raise SystemExit("Select an offer only when creating a new balance.")
    if args.action == "create" and folder.exists():
        raise SystemExit("Name in use. Open that run or choose another name.")
    if args.action in ("create", "fund") and expected_run is None and not folder.exists():
        chosen = select(choice) if choice is not None else DEFAULT
        private_dir(folder.parent)
        private_dir(keys)
        folder.mkdir(mode=0o700)
        key = Fernet.generate_key()
        with keyfile.open("xb") as out:
            out.write(key)
            out.flush()
            os.fsync(out.fileno())
        new_store = EncryptedStore.create(budget, key)
        FundedClient(policy=chosen.policy, store=new_store)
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
        offer = bound_offer(store)
        client = FundedClient(policy=offer.policy, store=store)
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
            recovery = pending_info(store, pending, values)
            complete = bool(values and not snapshot.next)
            base_output = output
            revisions = tuple(values.get("revisions", ()))
            output = revision_path(base_output, len(revisions))
            if expected_status is not None or args.action in (
                "inspect", "create", "next", "top-up", "status", "revise", "release"
            ):
                with store.transaction() as ledger:
                    synchronized = aligned(ledger, run, spent) and (not values or values.get("run") == run)
                can_fund = not (closed.exists() or complete or pending or remaining or
                                spent >= LIMIT or (values and not (folder / "empty").exists()))
                current = Status(
                    run, assignment or ASSIGNMENT, spent, remaining, bool(pending),
                    closed.exists(), complete, can_fund,
                    tuple(a["step"] for a in values.get("answers", [])),
                    tuple(values.get("queue", ["Plan"])), output, number, recovery,
                    draft_preview(values, assignment is not None) if recovery else "", synchronized, revisions, offer,
                )
                if expected_status is not None and current != expected_status:
                    raise SystemExit("Run changed. Review the updated balance before continuing.")
                if args.action == "revise":
                    if not current.can_revise or expected_status is None:
                        raise SystemExit("Reopen a completed, funded Taskwell below the ten-credit cap.")
                    output = revision_path(base_output, len(revisions) + 1)
                    if output.exists() or output.is_symlink():
                        raise ReviewRequired()
                    update = prepare_revision(values, assignment, args.assignment)
                    # Same thread, same purchase node, one approved call. Persist before payment.
                    graph.update_state(config, update, as_node="prepare")
                if args.action == "top-up":
                    if not current.top_up_limit:
                        raise SystemExit("Top Up unavailable. Check the balance, cap and recovery status.")
                    if type(args.amount) is not int or not 1 <= args.amount <= current.top_up_limit:
                        raise SystemExit(f"Enter a token amount from 1 to {current.top_up_limit}.")
                    try:
                        token = incoming_token(args.clipboard)
                        if current.can_fund:
                            client.fund(token, amount=args.amount)
                            total = client.remaining_credits
                        else:
                            total = top_up(store, current, token, args.amount)
                    except PolicyError:
                        raise SystemExit("Token rejected. Check amount, mint, unit and duplicate proofs.") from None
                    report(f"Added {args.amount} credits locally. Working balance: {total}.")
                    return
                if args.action == "next":
                    if not synchronized or remaining > LIMIT:
                        raise ReviewRequired()
                    return advance(db, root, current, args.assignment)
                if args.action in ("inspect", "create"):
                    return current
            if args.action == "status":
                print(offer.terms)
                print(offer.public()["identity"])
                print(f"Taskwell {number} | Available credits: {remaining} | Top Up limit: {current.top_up_limit}")
                print(f"Checkpointed charges: {spent} | Available: {remaining} | Pending: {bool(pending)}")
                if recovery:
                    print(f"{recovery.step} | {recovery.locked} locked | {recovery.guidance}")
                    return
                print("Closed" if closed.exists() else
                      "Complete" if values and not snapshot.next else
                      "Next: " + next(iter(values.get("queue", [])), "Plan"))
                return
            if pending and pending != values.get("purchase_id"):
                raise ReviewRequired()
            if args.action == "release":
                if current.revising and not current.synchronized:
                    raise SystemExit("Resume the saved revision before closing the balance.")
                if pending or (not remaining and not closed.exists()):
                    raise SystemExit("No available change or payment pending.")
                # Closing is final. Repeating release recovers the same bearer token.
                closed.touch()
                token = store.release(run)
                if getattr(args, "format", "bech32m") == "bech32m":
                    token = shared(token)
                subprocess.run(["/usr/bin/pbcopy"], input=token.encode(), check=True)
                report("Run closed. Change copied to clipboard. Import once in OakGate.")
                return
            # A completed balance may have been replenished for the next assignment.
            # Each approved revision adds only one call, even on replay.
            if closed.exists() or remaining > LIMIT or (
                not complete and not revisions and spent + remaining > LIMIT
            ):
                raise ReviewRequired()
            if args.action == "fund":
                if pending or remaining or (values and snapshot.next and not (folder / "empty").exists()):
                    raise SystemExit("Resume the existing run before adding funds.")
                if (values and not snapshot.next) or not 1 <= args.amount <= min(offer.policy.max_tender, LIMIT - spent):
                    raise SystemExit(f"Completed run or amount above the task or token limit. {offer.terms}")
                client.fund(incoming_token(args.clipboard), amount=args.amount)
                report(f"Loaded {client.remaining_credits} credits locally. Run separately to spend.")
                return
            if args.action not in ("run", "revise"):
                raise ValueError("Unknown action")
            if not values and not remaining:
                raise FundingRequired()
            empty = folder / "empty"
            empty.unlink(missing_ok=True)
            try:
                state = run_with_recovery(graph, config, run, client, report, stop)
            except PaymentPending:
                saved = graph.get_state(config).values
                info = pending_info(store, client.pending_purchase_id, saved)
                if info:
                    report(f"{info.step} | {info.locked} locked | {info.guidance}")
                raise
            except FundingRequired:
                empty.touch()
                raise
            remaining = client.remaining_credits
            label = "Mistral Small 3.2" if offer == DEFAULT else offer.title
            rendered = document(state, remaining, label + " via Clear402", assignment)
            output.write_text(rendered, encoding="utf-8")
            report(f"Complete | {len(state['answers'])} spent | {remaining} left | {output}")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description="Taskwell working balance. Maximum 10 credits per Taskwell.")
    parser.add_argument("--name", default="barbecue", help="private local run name")
    commands = parser.add_subparsers(dest="action", required=True)
    create = commands.add_parser("create", help="save a new Taskwell and bind its offer before funding")
    create.add_argument("--offer", choices=tuple(OFFERS), required=True)
    load = commands.add_parser("fund", help="load an empty budget without spending")
    load.add_argument("--amount", type=int, default=LIMIT)
    load.add_argument("--clipboard", action="store_true", help="read one token from the Mac clipboard")
    add = commands.add_parser("top-up", help="add a compatible token to an existing working balance")
    add.add_argument("--amount", required=True, type=int, help="exact number of credits to add")
    add.add_argument("--clipboard", action="store_true", help="read one token from the Mac clipboard")
    commands.add_parser("revise", help="request a one-credit revision of the latest completed task")
    commands.add_parser("next", help="save another Taskwell against this completed balance")
    commands.add_parser("run", help="start or resume a paid Taskwell")
    commands.add_parser("status", help="show local checkpoint and available credits")
    release = commands.add_parser("release", help="close this run and copy unused change to the Mac clipboard")
    release.add_argument("--format", choices=["bech32m", "cashuB"], default="bech32m")
    rates = commands.add_parser("rates", help="compare public Clear402 rates without opening a balance")
    rates.add_argument("--metered", action="store_true", help="compare metered text and coding rates only")
    args = parser.parse_args()
    if args.action == "rates":
        from .discovery import report
        if args.metered:
            print(report(usage_based=True))
            return
        print(report())
        for offer in OFFERS.values():
            print(f"\n--offer {offer.policy.route}\n{offer.terms}")
        return
    if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", args.name):
        parser.error("Invalid run name")
    try:
        if args.action == "create":
            selected = OFFERS[args.offer]
            print(selected.terms)
            print(selected.public()["identity"])
            args.assignment = input("Taskwell (no tokens): ").strip()
            if input("Bind this offer to the new balance? [y/N] ").lower() == "y":
                command(args)
                print("Saved. Top up separately.")
            return
        if args.action in ("next", "revise"):
            previous = command(argparse.Namespace(action="inspect", name=args.name))
            if not previous.can_continue:
                parser.error("Open a completed Taskwell with an available report and an open balance.")
            revising = args.action == "revise"
            if revising and not previous.can_revise:
                parser.error("Revisions require a credit and count toward the ten-credit Taskwell budget.")
            args.assignment = input("Requested change: " if revising else "New Taskwell (no tokens): ").strip()
            try:
                validate_assignment(args.assignment)
            except ValueError as exc:
                parser.error(str(exc))
            if revising:
                print(previous.offer.terms)
                print(f"Taskwell {previous.number} · {previous.assignment}")
                if input("Send this task, prior work and request to the model for 1 credit? [y/N] ").lower() != "y":
                    return
                return command(args, expected_run=previous.run, expected_status=previous)
            saved = command(args, expected_run=previous.run, expected_status=previous)
            print(f"Taskwell {saved.number} saved. {saved.available} credits available. Run separately to spend.")
        else:
            command(args)
    except FundingRequired:
        sys.exit("Allowance empty. Fund the remaining steps within the cap, then run again.")
    except PaymentPending:
        sys.exit("Automatic retries stopped. Keep the original balance and check status. Do not reload.")
    except (ReviewRequired, StoreError, PolicyError):
        sys.exit("Stopped for review. Check funding, terms and the original journals before continuing.")
    except BlockingIOError:
        sys.exit("This run is already open.")
    except (OSError, ValueError, GetPassWarning, sqlite3.Error, subprocess.SubprocessError):
        sys.exit("Local operation failed. Keep the original run and key. Check status before retrying.")


if __name__ == "__main__":
    main()
