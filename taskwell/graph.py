"""Plan and complete text assignments. Only trusted code touches funds."""
import json
import re
from typing import TypedDict

from clear402_agent import Policy, ReviewRequired
from langgraph.graph import END, START, StateGraph

LIMIT = 10
POLICY = Policy(
    gateway="https://compute.safebox.dev",
    route="inference-mistral",
    model="openrouter://mistralai/mistral-small-3.2-24b-instruct",
    mint="https://brazil-mint.safebox.dev",
    unit="cmu-008057f10479383f",
    keyset="01cce3f368fe30d2557424c024ad6f6d5320f7934129c7d6b914fd9e2e5e3354e7",
    price=1, max_tender=LIMIT, change="mint",
)
ASSIGNMENT = (
    "Plan a community barbecue for 50 people with a $1,000 event budget. "
    "Include a menu, shopping list, expenses, activity schedule, volunteer "
    "assignments and a bad-weather backup. Estimates only. Do not buy anything. Grill outdoors only."
)
TOPICS = ("menu", "shopping", "expenses", "schedule", "volunteers", "weather")
PLAN = (
    "Choose the work order. Return ONLY a JSON array of groups, each an array "
    "of 1 or 2 topic names. Use each exactly once: " + ", ".join(TOPICS) +
    ". Keep menu before shopping before expenses. No commentary."
)
AUDIT = "Final review"
GUIDANCE = {
    "menu": "include a vegetarian option",
    "shopping": "give quantities for 50",
    "expenses": "show line items, reserve, total and headroom",
    "schedule": "give times and activities",
    "volunteers": "assign shifts and headcounts",
    "weather": "give a trigger and indoor venue with ready-to-eat food only",
}


class State(TypedDict, total=False):
    run: str
    queue: list[str]
    current: str
    purchase_id: str
    messages: list[dict[str, str]]
    answers: list[dict[str, str]]
    fallback: bool
    revisions: list[str]


def parse_plan(text):
    """The model can order and group work, never add tools or raise the cap."""
    try:
        groups = json.loads(re.sub(r"^~~~json|~~~$|^\x60{3}(?:json)?|\x60{3}$", "", text.strip()))
        if isinstance(groups, list) and all(
            isinstance(g, list) and 1 <= len(g) <= 2 for g in groups
        ):
            flat = [topic for group in groups for topic in group]
            if (all(isinstance(t, str) for t in flat)
                    and sorted(flat) == sorted(TOPICS)
                    and flat.index("menu") < flat.index("shopping") < flat.index("expenses")):
                return [" + ".join(g) for g in groups], False
    except (ValueError, RecursionError):
        pass
    return list(TOPICS), True


def prepare(state):
    number = len(state["answers"]) + 1
    if number > LIMIT:
        raise ReviewRequired("Run limit reached")
    step = state["queue"][0]
    messages = []
    if step == "Plan":
        instruction = PLAN
    else:
        # Keep a bounded summary of every section within Clear402's history limits.
        sections = state["answers"][1:]
        if sections:
            context = "\n".join(a["step"] + "\n" + a["answer"][:840] for a in sections)
            messages = [{"role": "user", "content": ASSIGNMENT},
                        {"role": "assistant", "content": context}]
        if step == AUDIT:
            instruction = (
                "Audit the drafts above. Check quantities, costs and volunteer coverage. "
                "Check arithmetic, avoid double counting drinks, and list corrections. "
                "Do not repeat the whole plan. Under 140 words."
            )
        else:
            details = ", ".join(GUIDANCE[key] for key in step.split(" + "))
            instruction = f"Write ONLY {step}: {details}. Match prior drafts. Use concise plain text, under 110 words."
    messages.append({"role": "user", "content": ASSIGNMENT + "\n" + instruction})
    return {"current": step, "purchase_id": f"{state['run']}.{number}", "messages": messages}


MAX_ASSIGNMENT = 320
FINAL = "Final answer"


class Paused(Exception):
    """A stop requested before the next paid call."""


def validate_assignment(text):
    if not 1 <= len(text) <= MAX_ASSIGNMENT or not text.isprintable() or not text.strip():
        raise ValueError("Describe your Taskwell in one short line.")
    if re.search("cashu[AB]", text, re.I):
        raise ValueError("Keep tokens out of your instructions.")


def custom_plan(text):
    try:
        steps = json.loads(text.strip().removeprefix('```json').removesuffix('```'))
        if (isinstance(steps, list) and 1 <= len(steps) <= 4
                and all(isinstance(t, str) and 1 <= len(t) <= 72 and t.isprintable()
                        and t.strip() == t and t.casefold() not in ("plan", FINAL.casefold())
                        and not re.search("cashu[AB]", t, re.I) for t in steps)
                and len(set(steps)) == len(steps)):
            return steps, False
    except (ValueError, RecursionError):
        pass
    return ["Outline the response", "Develop the key details"], True


def prepare_custom(state, assignment):
    number = len(state["answers"]) + 1
    if number > LIMIT:
        raise ReviewRequired("Run limit reached")
    step = state["queue"][0]
    if step == "Plan":
        instruction = ("Plan the writing task. Return only a JSON array of 1 to 4 distinct "
                       "short step titles (72 characters each at most). Final synthesis is separate.")
    elif step == FINAL:
        # The hosted route discards replies that run into its output ceiling.
        # Only newly prepared calls use this instruction. Replays use saved messages.
        instruction = ("Synthesize the drafts in at most 100 words of plain text. Prioritize "
                       "key facts, check consistency and flag estimates. No tables or external actions.")
    else:
        instruction = f"Draft only this part in under 120 words: {step}. Text only. No external actions."
    messages = []
    sections = state["answers"][1:]
    if sections:
        context = "\n".join(a["step"] + "\n" + a["answer"][:1200] for a in sections)
        messages = [{"role": "user", "content": assignment},
                    {"role": "assistant", "content": context}]
    messages.append({"role": "user", "content": assignment + "\n" + instruction})
    return {"current": step, "purchase_id": f"{state['run']}.{number}", "messages": messages}


def prepare_revision(state, assignment, request):
    """Checkpoint one follow-up using trusted saved answers, never an edited report."""
    validate_assignment(request)
    answers = state["answers"]
    previous = state.get("revisions", [])
    number = len(answers) + 1
    if number > LIMIT or not answers or state["queue"]:
        raise ReviewRequired()
    title = f"Revision {len(previous) + 1}"
    original = assignment or ASSIGNMENT
    # Clear402 allows 6,000 history characters and a 500-character user message.
    # Give the latest answer priority. Include earlier constraints and draft excerpts.
    notes = "\n".join(previous)
    context = ("Earlier requests:\n" + notes[-1200:] + "\n") if notes else ""
    context += "Latest answer:\n"
    room = 6000 - len(original)
    latest = answers[-1]["answer"]
    if len(latest) > room - len(context):
        latest = latest[:room - len(context) - 14] + "\n[excerpt]"
    context += latest
    sections = answers[1:-1]
    if sections and room - len(context) > 120:
        size = (room - len(context)) // len(sections)
        for entry in sections:
            context += ("\n" + entry["step"] + ":\n" + entry["answer"])[:size]
    instruction = ("Revise the deliverable per the request below. Return the complete updated "
                   "answer in under 220 words. Preserve applicable constraints. No external actions.\n")
    return {
        "current": title, "queue": [title], "purchase_id": f"{state['run']}.{number}",
        "revisions": [*previous, request],
        "messages": [{"role": "user", "content": original},
                     {"role": "assistant", "content": context},
                     {"role": "user", "content": instruction + request}],
    }


def workflow(client, saver, assignment=None, stop=None):
    if assignment is not None:
        validate_assignment(assignment)

    def purchase(state):
        if stop is not None and stop.is_set():
            raise Paused()
        pid = state["purchase_id"]
        if client.pending_purchase_id not in (None, pid):
            raise ReviewRequired("Mismatched purchase")
        # create replays cached results or advances this exact pending purchase.
        # Always try the saved ID, even if a prior settlement left zero available.
        result = client.chat.completions.create(
            purchase_id=pid, model=client.policy.model, messages=state["messages"]
        )
        if result.model != client.policy.model or result.charged != 1 or result.fee != 0:
            raise ReviewRequired("Unexpected settlement")
        text = result.choices[0].message.content
        answer = {"step": state["current"], "answer": text}
        return {"answers": state["answers"] + [answer], "queue": state["queue"][1:]}

    def schedule(state):
        if assignment is not None:
            groups, fallback = custom_plan(state["answers"][0]["answer"])
            return {"queue": groups + [FINAL], "fallback": fallback}
        groups, fallback = parse_plan(state["answers"][0]["answer"])
        return {"queue": groups + [AUDIT], "fallback": fallback}

    def route(state):
        if state["current"] == "Plan":
            return "schedule"
        return "prepare" if state["queue"] else END

    graph = StateGraph(State)
    graph.add_node("prepare", prepare if assignment is None else
                   lambda state: prepare_custom(state, assignment))
    graph.add_node("purchase", purchase)
    graph.add_node("schedule", schedule)
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "purchase")
    graph.add_conditional_edges("purchase", route, ["schedule", "prepare", END])
    graph.add_edge("schedule", "prepare")
    return graph.compile(checkpointer=saver)


def execute(graph, config, run, report=print):
    snapshot = graph.get_state(config)
    if snapshot.values and snapshot.values["run"] != run:
        raise ReviewRequired("Run mismatch")
    if not snapshot.values or snapshot.next:
        initial = None if snapshot.values else {"run": run, "queue": ["Plan"], "answers": []}
        for update in graph.stream(initial, config, stream_mode="updates", durability="sync"):
            if "purchase" in update:
                answers = update["purchase"]["answers"]
                report(f"{len(answers)} credit(s) spent  |  {answers[-1]['step']}")
            if "schedule" in update:
                plan = update["schedule"]
                report(("Default plan" if plan["fallback"] else "Model plan")
                       + "  |  " + ", ".join(plan["queue"]))
    return graph.get_state(config).values


OUTDOOR_RULE = (
    "Use barbecue grills outdoors only. If the event moves indoors, "
    "cancel grilling and arrange ready-to-eat food."
)


def safe_draft(text):
    # Conservative screen for unsafe relocation suggestions, not a safety review.
    parts = text.splitlines()
    for i, part in enumerate(parts):
        if (re.search(r"\b(grill\w*|barbecue\w*|bbq)\b", part, re.I)
                and re.search(r"\b(inside|indoors?|into the (hall|building|garage))\b", part, re.I)):
            parts[i] = "- " + OUTDOOR_RULE
    return "\n".join(parts).strip()


def document(state, remaining, label, assignment=None):
    requests = state.get("revisions", [])
    if requests:
        lines = ["# " + (assignment or "Community barbecue"),
                 f"{label} · {len(state['answers'])} credits spent · {remaining} left"]
        if assignment is None:
            lines.extend([ASSIGNMENT, OUTDOOR_RULE])
        versions = state["answers"][-len(requests):]
        for request, entry in reversed(list(zip(requests, versions, strict=True))):
            text = "".join(c for c in entry["answer"] if c.isprintable() or c == "\n")
            lines.extend(["## " + entry["step"], "Requested change\n\n" + request,
                          text if assignment else safe_draft(text)])
        original = state["answers"][:-len(requests)]
        lines.append("## Original answer")
        for entry in (original[-1:] if assignment else original[1:]):
            text = "".join(c for c in entry["answer"] if c.isprintable() or c == "\n")
            lines.append(text if assignment else safe_draft(text))
        return "\n\n".join(lines) + "\n"
    if assignment is not None:
        lines = ["# " + assignment, f"{label} · {len(state['answers'])} credits spent · {remaining} left"]
        if state.get("fallback"):
            lines.append("Used the default outline because the model plan was invalid.")
        for entry in reversed(state["answers"][1:]):
            text = "".join(c for c in entry["answer"] if c.isprintable() or c == "\n")
            lines.extend(["## " + entry["step"], text])
        return "\n\n".join(lines) + "\n"
    lines = ["# Community barbecue", ASSIGNMENT, f"{label} · {len(state['answers'])} credits spent · {remaining} left"]
    lines.append("**Model draft.** Verify all estimates, quantities and assignments. " + OUTDOOR_RULE)
    if state.get("fallback"):
        lines.append("Taskwell used the default topic order because the planner returned an invalid grouping.")
    for entry in state["answers"][1:]:
        text = "".join(c for c in entry["answer"] if c.isprintable() or c == "\n")
        lines.extend(["## " + entry["step"].title(), safe_draft(text)])
    return "\n\n".join(lines) + "\n"
