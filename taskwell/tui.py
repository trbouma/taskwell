"""Interactive, local Taskwell console. Only the shared runner handles money."""
import os
import threading
from argparse import Namespace

from clear402_agent import FundingRequired, PaymentPending, PolicyError, ReviewRequired, StoreError
from textual import on, work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static

from .__main__ import Status, command
from .discovery import report
from .offers import DEFAULT, OFFERS
from .graph import LIMIT, MAX_ASSIGNMENT, Paused, validate_assignment


class Rates(ModalScreen):
    BINDINGS = [("escape", "close", "Close")]
    CSS = """
    Rates { padding: 1 2; }
    Rates VerticalScroll { border: round #69e0c1; padding: 0 1; }
    """

    def compose(self):
        with Horizontal():
            yield Button("Close rates", id="close-rates")
            yield Button("Fixed per call", id="fixed-rates")
            yield Button("Metered rates", id="metered-rates")
        with VerticalScroll():
            yield Static("Checking public rates…", markup=False, id="rates-report")

    def on_mount(self):
        self.start_rates(False)

    def start_rates(self, metered):
        self.query_one("#fixed-rates", Button).disabled = True
        self.query_one("#metered-rates", Button).disabled = True
        self.query_one("#rates-report", Static).update("Checking public rates…")
        self.load_rates(metered)

    @work(thread=True)
    def load_rates(self, metered):
        result = report(usage_based=True) if metered else report()
        if self.is_mounted:
            self.app.call_from_thread(self.show_rates, result)

    def show_rates(self, result):
        if self.is_mounted:
            self.query_one("#rates-report", Static).update(result)
            self.query_one("#fixed-rates", Button).disabled = False
            self.query_one("#metered-rates", Button).disabled = False
            self.query_one(VerticalScroll).scroll_home(animate=False)

    @on(Button.Pressed)
    def rates_button(self, event):
        event.stop()
        if event.button.id == "close-rates":
            self.action_close()
        else:
            self.start_rates(event.button.id == "metered-rates")

    def action_close(self):
        self.dismiss()


class ChooseOffer(ModalScreen):
    BINDINGS = [("escape", "cancel", "Cancel")]
    CSS = """
    ChooseOffer { padding: 1 2; }
    ChooseOffer VerticalScroll { border: round #69e0c1; padding: 0 1; }
    ChooseOffer Button { margin-left: 0; }
    """

    def compose(self):
        yield Static("Choose a Clear402 offer for this new balance. Save locks the selection.")
        with VerticalScroll():
            for offer in OFFERS.values():
                yield Button(offer.title, id=offer.policy.route)
                yield Static(offer.terms + "\n" + offer.public()["identity"], markup=False)
            yield Button("Cancel", id="cancel-offer")

    def action_cancel(self):
        self.dismiss(None)

    @on(Button.Pressed)
    def choose(self, event):
        event.stop()
        self.dismiss(OFFERS.get(event.button.id))


class Confirm(ModalScreen[bool]):
    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, message, label):
        super().__init__()
        self.message, self.label = message, label

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(self.message, markup=False)
            with Horizontal():
                yield Button("Cancel", id="cancel")
                yield Button(self.label, id="confirm", variant="success")

    def action_cancel(self):
        self.dismiss(False)

    @on(Button.Pressed)
    def choose(self, event):
        self.dismiss(event.button.id == "confirm")


class NextTask(ModalScreen[str]):
    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, status, revision=False):
        super().__init__()
        self.revision = revision
        self.previous = status

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            title = (f"Refine Taskwell {self.previous.number}" if self.revision else
                     f"Taskwell {self.previous.number + 1}")
            yield Static(f"{title}   ·   {self.previous.available} credits available")
            prompt = "What should change?" if self.revision else "New Taskwell"
            yield Input(placeholder=f"{prompt} (up to {MAX_ASSIGNMENT} characters)", id="task")
            yield Static("Review before spending 1 credit." if self.revision else
                         "Saving is free. Confirm separately to spend.", id="feedback")
            with Horizontal():
                yield Button("Cancel", id="cancel")
                yield Button("Review" if self.revision else "Save", id="save-task", variant="success")

    def action_cancel(self):
        self.dismiss("")

    @on(Input.Submitted)
    @on(Button.Pressed, "#save-task")
    def save(self):
        task = self.query_one("#task", Input).value.strip()
        try:
            validate_assignment(task)
        except ValueError as exc:
            self.query_one("#feedback", Static).update(str(exc))
            return
        self.dismiss(task)

    @on(Button.Pressed, "#cancel")
    def cancel(self):
        self.action_cancel()


class Taskwell(App):
    TITLE = "Taskwell"
    BINDINGS = [("ctrl+q", "quit", "Quit"), ("ctrl+c", "quit", "Quit")]
    CSS = """
    Screen { background: #0b1826; color: #deebf4; }
    #brand { background: #153247; color: #69e0c1; text-style: bold; padding: 0 1; }
    #body { padding: 0 1; }
    Horizontal { height: 3; }
    Button { min-width: 8; margin-left: 1; background: #234159; }
    Button:focus { text-style: bold underline; }
    Input { width: 1fr; background: #14293c; border: tall #34546b; }
    Input:focus { border: tall #69e0c1; }
    #amount { width: 9; }
    #balance { color: #ffc86a; text-style: bold; }
    #status { color: #69e0c1; }
    #log { height: 1fr; min-height: 4; border: round #34546b; padding: 0 1; }
    #hint { color: #b6ccda; }
    #dialog { background: #14293c; width: 66; max-width: 96%; height: auto;
              padding: 1 2; border: round #69e0c1; }
    #dialog Horizontal { margin-top: 1; align-horizontal: right; }
    Confirm, NextTask { align: center middle; background: #000000 60%; }
    """
    state: Status | None = None
    busy = False
    leaving = False

    def compose(self) -> ComposeResult:
        yield Static(id="brand", markup=False)
        with VerticalScroll(id="body"):
            with Horizontal():
                yield Input(placeholder="Balance name  ·  e.g. picnic", id="name", max_length=48)
                yield Button("Open", id="inspect")
                yield Button("New Taskwell", id="next", variant="success")
                yield Button("New", id="new", tooltip="Start a separate balance")
                yield Button("Offer", id="offer")
                yield Button("Rates", id="rates")
                yield Button("Quit", id="quit")
            yield Static(f"Taskwell  ·  up to {MAX_ASSIGNMENT} characters  ·  text only", id="hint")
            with Horizontal():
                yield Input(placeholder="What would you like done?", id="assignment")
                yield Button("Save", id="create", variant="success")
                yield Button("Refine Taskwell · 1 credit", id="revise", variant="success")
            yield Static(id="balance")
            with Horizontal():
                yield Input("10", type="integer", id="amount", tooltip="Exact token value in the selected credits")
                yield Button("Top Up", id="fund")
                yield Button("Do a Taskwell", id="run", variant="success")
                yield Button("Pause", id="pause")
                yield Button("View", id="view")
                yield Button("Cash out", id="release")
            yield Static(id="status", markup=False)
            with VerticalScroll(id="log"):
                yield Static(id="text", markup=False)
        yield Static(" Tab  Move   ·   Enter  Select   ·   PgUp/PgDn  Scroll report   ·   Ctrl+Q  Quit")

    def on_mount(self):
        self.stop = threading.Event()
        self.reset_draft()

    def field(self, key):
        return self.query_one("#" + key, Input)

    def say(self, message):
        self.query_one("#status", Static).update(message)

    def show_text(self, message):
        self.query_one("#text", Static).update(message)
        self.query_one("#log").scroll_home(animate=False)

    def choose_offer(self, offer):
        if offer and not self.state:
            self.draft_offer = offer
            self.controls()
            self.show_text(offer.terms + "\n" + offer.public()["identity"])

    def reset_draft(self):
        self.draft_offer = DEFAULT
        self.state = None
        self.field("name").value = self.field("assignment").value = ""
        self.controls()
        self.field("name").focus()
        self.say("Open a named balance or save a Taskwell under a new name.")
        self.show_text("Use Offer to select a model and credits before saving. Default is Mistral with Inference Credits.\n\n"
                       "Choose Do a Taskwell to buy a plan, 1–4 drafts and a final answer. New Taskwell reuses your change. "
                       "Taskwell produces text only. Keep tokens and private information out of your instructions.")

    def controls(self):
        s = self.state
        idle = not self.busy
        offer = s.offer if s else self.draft_offer
        self.query_one("#brand", Static).update("My Taskwells  /  " + offer.title + "  /  1 per call")
        self.query_one("#offer", Button).display = not s
        self.field("name").disabled = self.field("assignment").disabled = bool(s) or self.busy
        self.field("amount").disabled = not (idle and s and s.top_up_limit)
        self.query_one("#create", Button).display = not s
        self.query_one("#revise", Button).display = bool(s and s.complete)
        enabled = {
            "revise": idle and s and s.can_revise,
            "next": idle and s and s.can_continue,
            "offer": idle and not s, "rates": idle, "new": idle, "inspect": idle, "create": idle and not s,
            "fund": idle and s and s.top_up_limit,
            "run": idle and s and not s.closed and not s.can_fund and
                   (not s.recovery or s.recovery.stage != "review") and
                   (not s.complete or not s.output.exists()),
            "pause": self.busy and self.operation in ("run", "revise") and not self.stop.is_set(),
            "view": idle and s and (s.drafts or (s.complete and s.output.is_file())),
            "release": idle and s and s.can_release,
        }
        for key, active in enabled.items():
            self.query_one("#" + key, Button).disabled = not active
        self.query_one("#run", Button).label = ("Rebuild" if s and s.complete else
                                                "Resume" if s and (s.spent or s.pending) else "Do a Taskwell")
        self.query_one("#view", Button).label = "Drafts" if s and s.drafts else "View"
        self.query_one("#release", Button).label = "Re-copy" if s and s.closed else "Cash out"
        balance = "Available Credits  ·  Taskwell Budget up to 10 credits"
        if s:
            flag = "Closed" if s.closed else "Pending" if s.pending else "Complete" if s.complete else "Open"
            balance = f"Balance {s.available} credits  /  Taskwell {s.number}  ·  {flag}  /  {s.spent} of {LIMIT} spent"
            if s.top_up_limit:
                balance += f"  /  Add up to {s.top_up_limit}"
            if s.recovery:
                balance = (f"Taskwell {s.number}  /  {s.spent} saved steps  /  "
                           f"{s.recovery.locked} locked  /  {s.available} available")
        if self.busy and self.operation in ("run", "revise"):
            balance = "Running   /   1 credit per call   /   10 credit cap"
        self.query_one("#balance", Static).update(balance)

    def action_quit(self):
        if self.busy:
            self.leaving = True
            self.pause()
        else:
            self.exit()

    def pause(self):
        self.stop.set()
        self.controls()
        self.say("Waiting for the current operation to finish safely…")

    @on(Button.Pressed)
    def choose(self, event):
        action = event.button.id
        if action == "quit":
            return self.action_quit()
        if action == "pause":
            return self.pause()
        if self.busy:
            return
        if action == "offer" and not self.state:
            return self.push_screen(ChooseOffer(), self.choose_offer)
        if action == "rates":
            return self.push_screen(Rates())
        if action == "new":
            return self.reset_draft()
        name = self.field("name").value.strip()
        if name.lower().startswith(("cashua", "cashub")) and not self.state:
            return self.say("Use a balance name here. Only Top Up reads the clipboard.")
        args = Namespace(action=action, name=name, clipboard=True)
        s = self.state
        if action == "revise":
            def review(request):
                if not request:
                    return
                args.assignment = request
                message = (f"“{request}”\n\nSend this change and Taskwell context to Clear402 and "
                           f"the model provider? Spend 1 credit and keep {s.available - 1}. "
                           "Your previous report stays saved.")
                self.push_screen(Confirm(s.offer.terms + "\n" + message, "Spend 1 credit"),
                                 lambda ok: self.start_operation(args) if ok else None)
            return self.push_screen(NextTask(s, revision=True), review)
        if action == "next":
            def save_next(task):
                if task:
                    args.assignment = task
                    self.start_operation(args)
            return self.push_screen(NextTask(s), save_next)
        if action == "create":
            args.offer = self.draft_offer.policy.route
            args.assignment = self.field("assignment").value.strip()
            try:
                validate_assignment(args.assignment)
            except ValueError as exc:
                return self.say(str(exc))
        if action == "view":
            return self.view()
        if action == "fund":
            args.action = "top-up"
            value = self.field("amount").value
            if (not value.isascii() or not value.isdigit() or len(value) > 2
                    or not 1 <= int(value) <= s.top_up_limit):
                return self.say(f"Enter the exact token amount from 1 to {s.top_up_limit}.")
            args.amount = int(value)
            message = (f"Add {args.amount} {s.offer.credits} from the Mac clipboard to {name}? "
                       f"Balance goes from {s.available} to {s.available + args.amount}. "
                       "Use a fresh token. Spendability is checked at payment. Clear the clipboard afterwards.")
            label = "Top Up"
        elif action == "run" and s.recovery:
            message = (f"Resume {s.recovery.step} with the same purchase ID and saved request? "
                       f"{s.recovery.locked} credits are locked. Taskwell will retry up to twice "
                       "and continue any remaining steps within the Taskwell budget.")
            label = "Resume"
        elif action == "run" and not s.complete:
            message = (f"Start or resume Taskwell {s.number} in {name}? Taskwell sends your instructions and drafts to Clear402 "
                       "and the model provider. Each call costs 1 credit. "
                       f"The run may use all remaining funds within the {LIMIT}-credit cap. "
                       "Any pending payment resumes first.")
            label = "Proceed"
        elif action == "release":
            message = ("Copy the same released token again? Import it only once." if s.closed else
                       f"Permanently close balance {name} and copy {s.available} credits to the Mac clipboard? "
                       "Anyone with this token can spend it. Import once in OakGate.")
            label = "Copy token"
        else:
            return self.start_operation(args)
        self.push_screen(Confirm(s.offer.terms + "\n" + message, label), lambda ok: self.start_operation(args) if ok else None)

    def view(self):
        if self.state.drafts:
            self.show_text("Partial work · unreviewed drafts\n\n" + self.state.drafts)
            self.query_one("#log").focus()
            self.say(self.state.recovery.guidance)
            return
        try:
            self.show_text(self.state.output.read_text(encoding="utf-8"))
            self.query_one("#log").focus()
            if self.state.can_continue and self.state.spent >= LIMIT:
                self.say("Ten-credit budget reached. Choose New Taskwell to start again.")
            elif self.state.can_continue and not self.state.available:
                self.say("Top up to refine this report or start another Taskwell.")
            else:
                self.say(str(self.state.output))
        except (OSError, UnicodeError):
            self.say("Report unavailable. Open the run again to check its state.")

    def start_operation(self, args):
        self.busy = True
        self.operation = args.action
        self.stop.clear()
        self.controls()
        self.say("Working…")
        if args.action in ("run", "revise"):
            self.lines = [self.state.assignment, ""]
            self.lines.extend(f"✓  {step}" for step in self.state.steps)
            self.show_text("\n".join(self.lines))
        self.transact(args, self.state)

    def progress(self, message):
        self.say(message)
        if self.operation in ("run", "revise"):
            self.lines.append(message)
            self.show_text("\n".join(self.lines))
            self.query_one("#log").scroll_end(animate=False)

    @work(thread=True, exit_on_error=False)
    def transact(self, args, previous):
        status = None
        notice = ""
        try:
            status = command(args, lambda msg: self.call_from_thread(self.progress, msg),
                             self.stop, previous.run if previous else None, previous)
        except Paused:
            notice = "Paused before the next call. Resume with this run."
        except FundingRequired:
            notice = "Allowance empty. Use Top Up to fund the remaining steps."
        except PaymentPending:
            notice = "Automatic retries stopped."
        except BlockingIOError:
            notice = "Run busy. Wait and open it again."
        except (ReviewRequired, StoreError, PolicyError):
            notice = "Review required. Check the original journals, funding and offer terms."
        except SystemExit as exc:
            notice = str(exc)
        except Exception:
            notice = "Operation failed. Keep the original run and key. Open to check status."
        if status is None and previous:
            try:
                status = command(Namespace(name=args.name, action="inspect"), expected_run=previous.run)
            except (Exception, SystemExit):
                notice += " Reopen the run to check its state."
        self.call_from_thread(self.finished_operation, args, status, notice)

    def finished_operation(self, args, status, notice):
        self.busy = False
        if self.leaving:
            return self.exit()
        self.state = status
        self.controls()
        if not status:
            return self.say(notice)
        self.field("name").value = args.name
        self.field("assignment").value = status.assignment
        self.field("amount").value = str(status.top_up_limit) if status.top_up_limit else ""
        self.lines = [status.assignment, "", status.offer.terms, status.offer.public()["identity"], ""]
        self.lines.extend(f"✓  {step}" for step in status.steps)
        self.lines.extend(f"·  {step}" for step in status.queue)
        if status.revising:
            self.lines.append("Requested change · " + status.revisions[-1])
        self.show_text("\n".join(self.lines))
        if status.recovery:
            info = status.recovery
            self.lines.extend(["", f"Waiting on step {status.spent + 1} · {info.step}",
                               info.guidance])
            if info.stage == "pay":
                self.lines.append("A missing response does not tell us whether payment went through.")
            if status.drafts:
                self.lines.append("Drafts shows completed work without making another request.")
            self.show_text("\n".join(self.lines))
            return self.say((notice + " " + info.guidance).strip())
        if notice:
            return self.say(notice)
        if args.action == "release":
            self.say("Closed. Change copied to clipboard. Import once in OakGate.")
        elif args.action == "top-up":
            self.say(f"Added {args.amount}. Balance {status.available}. Clear your clipboard. "
                     + ("Choose New Taskwell." if status.complete else "Choose Do a Taskwell when ready."))
        elif status.complete and status.output.is_file():
            self.view()
        elif status.closed:
            self.say("Closed. Re-copy retrieves the same change token.")
        elif args.action == "next" and status.available:
            self.say("Taskwell saved. Choose Do a Taskwell to use your available credits.")
        elif status.can_fund:
            self.say("Enter token value, copy the token in OakGate, then choose Top Up.")
        else:
            self.say("Ready. Clear your clipboard. Choose Do a Taskwell or Resume when ready.")


def main():
    os.umask(0o077)
    Taskwell().run()


if __name__ == "__main__":
    main()
