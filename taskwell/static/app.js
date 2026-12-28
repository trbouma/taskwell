"use strict";
const $ = selector => document.querySelector(selector);
const text = (selector, value) => { $(selector).textContent = value; };
const show = (selector, visible) => { $(selector).hidden = !visible; };
const dialog = $("dialog");
const key = location.hash.slice(1) || sessionStorage.getItem("taskwell");
history.replaceState(null, "", "/");
if (key) sessionStorage.setItem("taskwell", key);

let state, editingNext = false, sending = false, timer, confirmation;
function count() {
  const value = $("#task").value.trim();
  const size = [...value].length;
  text("#count", size + " / 320");
  $("#task").setCustomValidity(!size || size > 320 || /[\r\n]|cashu[ab]/i.test(value)
    ? "Use one line of 1–320 characters. Keep tokens out of your instructions." : "");
}
function showOffer() {
  const offer = state.offers.find(o => o.route === $("#offer").value);
  text("#active-offer", offer.title);
  text("#terms", offer.terms + " Saving locks this offer to the balance.");
  text("#identity", offer.identity);
}
$("#offer").onchange = showOffer;
function edit(next) {
  editingNext = next;
  show("#editor", true);
  show("#work", false);
  show("#naming", !next);
  show("#cancel-next", next);
  $("#name").disabled = next;
  text("#reuse", next ? state.selected.name + " · " + state.selected.available + " credits" : "");
  $("#compose").reset();
  if (!next) show("#bound", false);
  show("#offer-picker", !next);
  if (!next) {
    $("#offer").replaceChildren(...state.offers.map(o => new Option(o.title, o.route)));
    showOffer();
  }
  $("#name").setCustomValidity("");
  count();
}
function render() {
  const s = state.selected;
  $("#new").disabled = state.busy;
  const nav = $("nav");
  nav.replaceChildren();
  for (const name of state.balances) {
    const button = document.createElement("button");
    button.textContent = name;
    if (s && name === s.name) button.setAttribute("aria-current", "true");
    button.disabled = state.busy;
    button.onclick = () => send("open", {name});
    nav.append(button);
  }
  if (!nav.childElementCount) {
    const empty = document.createElement("p");
    empty.textContent = "Your saved balances will appear here.";
    nav.append(empty);
  }
  text("#notice", state.notice);
  show("#bound", !!s);
  if (s) {
    text("#active-offer", s.offer.title);
    text("#bound-details", s.offer.terms + " " + s.offer.identity);
  }
  if (!s) {
    if ($("#editor").hidden || editingNext) edit(false);
    return;
  }
  editingNext = false;
  show("#editor", false);
  show("#work", true);
  const status = state.busy ? "Running" : s.closed ? "Closed" : s.pending ? "Pending" :
    s.complete ? "Complete" : s.spent ? "Paused" : "Saved";
  text("#heading", s.name + "  /  Taskwell " + s.number + "  /  " + status);
  text("#assignment", s.assignment);
  for (const k of ["available", "spent", "locked"])
    text("#" + k, state.busy ? "…" : s[k]);
  for (const k of ["run", "release", "next", "revise"]) show("#" + k, !state.busy && s[k]);
  show("#revision", false);
  show("#top", !state.busy && s.limit);
  show("#pause", state.busy);
  show("#refresh", !state.busy);
  text("#run", s.complete ? "Rebuild report" : s.pending || s.spent ? "Resume" : "Do a Taskwell");
  text("#release", s.closed ? "Re-copy change" : "Cash out");
  text("#guide", state.busy ? "Leave the server running. Pause stops before the next purchase." :
    s.guidance || (s.closed ? "This balance is closed. Re-copy retrieves the same token." :
    "Taskwell Budget · 10 credits maximum. " + (s.limit ? "You can add up to " + s.limit + " credits. " : "") +
    (s.revising ? "Resume the saved revision." :
      s.complete && s.spent >= 10 ? "Revision limit reached. Choose New Taskwell to start again." :
      s.complete && !s.available ? "Top up to refine this Taskwell." :
      s.complete ? "Refine this report or start a new Taskwell." : "You’ll confirm before spending credits.")));
  const list = $("#steps");
  list.replaceChildren();
  const entries = state.busy ? ["Working on your Taskwell…", ...state.progress] :
    [...s.steps.map(x => "✓  " + x), ...s.queue.map(x => "○  " + x)];
  if (s.revising) entries.push("Requested change · " + s.request);
  for (const line of entries) {
    const li = document.createElement("li");
    li.textContent = line;
    list.append(li);
  }
  show("#track", !s.complete || state.busy);
  show("#export-report", !!(s.complete && s.report && !state.busy));
  show("article", !state.busy && (s.report || s.drafts));
  text("#report-title", s.report ? (s.revision ? "Saved report · Revision " + s.revision : "Saved report") : "Partial work · unreviewed drafts");
  displayReport(false);
}
function displayReport(raw) {
  const s = state.selected;
  const report = $("#report");
  report.classList.toggle("raw", raw);
  $("#source").setAttribute("aria-pressed", String(raw));
  text("#source", raw ? "Show formatted" : "Show Markdown");
  // Only the restricted server renderer produces markup. Source is always text.
  if (raw) report.textContent = s.report || s.drafts;
  else report.innerHTML = s.formatted;
}
$("#export-report").onclick = () => {
  const s = state.selected;
  if (!s?.complete || !s.report || state.busy) return;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([s.report], {type:"text/markdown"}));
  a.download = "taskwell-report.md";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
$("#source").onclick = () => displayReport(!$("#report").classList.contains("raw"));

async function send(action, fields = {}) {
  if (sending) return;
  sending = true;
  clearTimeout(timer);
  try {
    const res = await fetch("/api", {
      method:"POST", cache:"no-store", credentials:"omit",
      headers:{"Content-Type":"application/json", "X-Taskwell":key || ""},
      body:JSON.stringify({action, version:state?.version, name:state?.selected?.name, ...fields})
    });
    if (res.status === 403) {
      text("#notice", "Open the private link from your Taskwell terminal.");
      return;
    }
    if (!res.ok) throw new Error();
    state = await res.json();
    if (action === "new") edit(false);
    render();
    if (state.busy) timer = setTimeout(() => send("state"), 1000);
  } catch {
    text("#notice", "Could not confirm the action. Reload this page to check progress before retrying.");
  } finally {
    sending = false;
  }
}
$("#task").oninput = count;
$("#name").oninput = () => $("#name").setCustomValidity(/^cashu[ab]/i.test($("#name").value)
  ? "Use a balance name. Keep tokens out of this field." : "");
for (const example of document.querySelectorAll("[data-example]")) {
  example.onclick = () => {
    $("#task").value = example.dataset.example;
    count();
    $("#task").focus();
  };
}
$("#compose").onsubmit = event => {
  event.preventDefault();
  const assignment = $("#task").value.trim();
  if (editingNext) send("next", {assignment});
  else send("create", {name:$("#name").value, assignment, offer:$("#offer").value});
};
$("#new").onclick = () => send("new");
$("#refresh").onclick = () => send("open");
function countChange() {
  const value = $("#change").value.trim();
  const size = [...value].length;
  text("#change-count", size + " / 320");
  $("#change").setCustomValidity(!size || size > 320 || /[\r\n]|cashu[ab]/i.test(value)
    ? "Use one line of 1–320 characters without tokens." : "");
}
$("#change").oninput = countChange;
$("#revise").onclick = () => {
  $("#revision").reset();
  show("#revision", true);
  countChange();
  $("#change").focus();
};
$("#discard").onclick = () => show("#revision", false);
$("#revision").onsubmit = event => {
  event.preventDefault();
  const s = state.selected;
  ask("revise", "Revision " + (s.revision + 1) + " · 1 credit",
    "“" + $("#change").value.trim() + "” Send this request and context from your Taskwell to Clear402 and the model provider? Your balance will go from " +
    s.available + " to " + (s.available - 1) + ". The previous report stays saved.", "Spend 1 credit");
};
$("#next").onclick = () => edit(true);
$("#cancel-next").onclick = render;
$("#pause").onclick = () => send("pause");
function total() {
  text("#total", "Balance after top-up: " + (state.selected.available + Number($("#amount").value)));
}
$("#amount").oninput = total;
function ask(action, title, message, label) {
  confirmation = action;
  text("#dialog-title", title);
  text("#explain", state.selected.offer.terms + " " + message);
  text("#accept", label);
  show("#adding", action === "top-up");
  $("#amount").disabled = action !== "top-up";
  $("#amount").required = action === "top-up";
  $("#amount").max = $("#amount").value = state.selected.limit;
  total();
  dialog.showModal();
  $("#cancel").focus();
}
$("#top").onclick = () => ask("top-up", "Top up " + state.selected.name,
  "Copy a fresh " + state.selected.offer.credits + " token from OakGate to this Mac’s clipboard. Enter the exact amount. Spendability is checked at payment time.", "Load from clipboard");
$("#run").onclick = () => {
  const s = state.selected;
  if (s.complete) return send("run", {confirmed:true});
  ask("run", $("#run").textContent + " · " + s.name,
    (s.pending ? "Resume the original purchase with the same ID. " : "") +
    "Clear402 and the model provider receive your instructions and drafts. Each call costs one credit. Taskwell can spend the remaining allowance within the 10-credit Taskwell budget. It retries a pending call up to twice.", $("#run").textContent);
};
$("#release").onclick = () => ask("release", $("#release").textContent + " · " + state.selected.name,
  (state.selected.closed ? "Copy the same token again? " :
   "Permanently close this balance and copy " + state.selected.available + " credits to the Mac clipboard? ") +
  "Anyone holding the token can spend it. Import it only once in OakGate.", "Copy change");
$("#cancel").onclick = () => dialog.close();
$("#confirm").onsubmit = event => {
  event.preventDefault();
  dialog.close();
  const fields = {confirmed:true};
  if (confirmation === "revise") fields.assignment = $("#change").value.trim();
  if (confirmation === "top-up") fields.amount = Number($("#amount").value);
  send(confirmation, fields);
};
send("state");

// Keep public discovery independent of assignment polling and balance actions.
$("#close-sheet").onclick = () => $("#sheet").close();
$("#rates").onclick = $("#fixed-rates").onclick = () => showRates("rates");
$("#metered-rates").onclick = () => showRates("metered");
async function showRates(action) {
  const offers = $("#offers");
  offers.textContent = "Checking public rates…";
  const buttons = [$("#rates"), $("#fixed-rates"), $("#metered-rates")];
  buttons.forEach(button => button.disabled = true);
  if (!$("#sheet").open) $("#sheet").showModal();
  $("#sheet").scrollTop = 0;
  function add(parent, tag, content) {
    const el = document.createElement(tag);
    el.textContent = content;
    parent.append(el);
    return el;
  }
  try {
    const response = await fetch("/api", {
      method: "POST", cache: "no-store", credentials: "omit",
      headers: {"Content-Type": "application/json", "X-Taskwell": key || ""},
      body: JSON.stringify({action})
    });
    if (!response.ok) throw new Error();
    const snapshot = await response.json();
    offers.replaceChildren();
    add(offers, "small", snapshot.checked);
    add(offers, "p", snapshot.notice);
    for (const service of snapshot.services) {
      add(offers, "h3", service.service);
      if (service.warning) add(offers, "p", service.warning);
      for (const row of service.rows) {
        const card = add(offers, "div", "");
        card.className = row.current ? "rate current" : "rate";
        add(card, "strong", row.rate);
        add(card, "div", row.model + " via " + row.provider);
        add(card, "b", row.reason);
        const details = add(card, "details", "");
        add(details, "summary", "Payment and mint details");
        add(details, "div", row.payment);
        add(details, "small", row.identity);
      }
    }
  } catch {
    offers.textContent = "Rates unavailable. Check your discovery configuration and try again.";
  } finally {
    buttons.forEach(button => button.disabled = false);
  }
}
