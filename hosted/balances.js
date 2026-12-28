"use strict";
const el = id => document.getElementById(id);
const csrf = document.querySelector('meta[name="taskwell-csrf"]').content;
let balances = [], snapshot, busy = false;
const selected = () => balances.find(b => b.id === el("credit").value);
// Keep comparison offers out of snapshot, the assignment picker's only source.
let alternatives = [];
function comparisonRows() {
  const primary = (snapshot?.offers || []).map(r => ({...r, service:snapshot.service}));
  return primary.concat(alternatives);
}
const label = r => r.provider + " · " + r.model;
function node(tag, text) {
  const n = document.createElement(tag);
  n.textContent = text;
  return n;
}
function clearFields() {
  el("input").value = el("output").value = "";
  el("reveal").hidden = true;
}
window.addEventListener("pagehide", clearFields);
window.addEventListener("pageshow", e => { if (e.persisted) location.reload(); });

function compare() {
  window.assignments?.choices();
  const byModel = el("direction").value === "model";
  el("modelPicker").hidden = !byModel;
  const list = el("offers");
  list.replaceChildren();
  if (!selected() || (!snapshot && !alternatives.length)) return;
  const rows = comparisonRows().filter(r => byModel ?
    r.model === el("model").value : r.credit === selected().id);
  // Compare prices only within one credit identity.
  rows.sort((a,b) => a.credit.localeCompare(b.credit) ||
    (byModel ? 0 : a.model.localeCompare(b.model)) || a.price - b.price);
  list.append(node("strong", byModel ? el("model").value : selected().name));
  if (!rows.length) list.append(node("p", "No matching published rates."));
  for (const r of rows) {
    const b = balances.find(c => c.id === r.credit);
    const card = node("article", "");
    let calls = Math.floor(b.available / r.price);
    if (!r.external && r.enabled) {
      if (r.price === 2) calls = b.pairs;
      else if (r.price === 1) calls = r.max_tender ? (b.fixed_available ?? b.available) : b.singles;
    }
    const terms = r.max_tender ? "Returns change · maximum payment " + r.max_tender : "Exact payment";
    card.append(node("strong", byModel ? b.name + " · " + r.provider : label(r)),
      node("p", r.service + (r.external ? " · Comparison only" : "")),
      node("p", r.price + (r.price === 1 ? " credit" : " credits") + " per call · " + terms),
      node("p", b.available + " available · up to " + calls + " calls"));
    if (byModel) {
      const open = node("button", "View " + b.name);
      open.className = "secondary";
      open.disabled = busy;
      open.onclick = () => {
        if (busy) return;
        el("credit").value = b.id;
        render();
        el("credit").focus();
      };
      card.append(open);
    }
    if (!r.external && window.assignments) window.assignments.offer(card, b, r);
    list.append(card);
  }
}
function updateModels(previous) {
  const models = new Set(comparisonRows().map(r => r.model));
  el("model").replaceChildren(...Array.from(models, name => new Option(name, name)));
  if (models.has(previous)) el("model").value = previous;
  compare();
}

async function loadComparisons() {
  const status = el("comparisons");
  status.textContent = "Checking other gateways…";
  try {
    const response = await fetch("/balances/comparisons");
    if (!response.ok) throw Error();
    const {services, invalid} = await response.json();
    alternatives = services.flatMap(s => s.offers.map(r => ({...r, service:s.service, external:true})));
    status.replaceChildren();
    for (const s of services) {
      const info = s.unavailable ? "Unavailable" : s.offers.length ?
        s.checked + " · Comparison only" : "No matching Clear offers";
      status.append(node("p", s.service + " · " + info));
    }
    if (invalid) status.append(node("p", "Some gateway settings were skipped."));
  } catch {
    status.textContent = "Additional gateway rates unavailable.";
  }
}

async function refresh() {
  el("refresh").disabled = true;
  window.assignments?.loadMetered?.();
  const previous = el("model").value;
  el("snapshot").textContent = "Checking Clear402…";
  snapshot = null;
  alternatives = [];
  compare();
  const previousSelection = () => el("model").value || previous;
  const extra = el("comparisons").dataset?.enabled === "yes"
    ? loadComparisons().then(() => updateModels(previousSelection())) : null;
  try {
    const response = await fetch("/balances/rates");
    if (!response.ok) throw Error();
    snapshot = await response.json();
    el("snapshot").textContent = snapshot.service + " · " + snapshot.checked;
  } catch {
    el("snapshot").textContent = "Primary rates unavailable. You can still manage your credits.";
  }
  updateModels(previousSelection());
  await extra;
  el("refresh").disabled = false;
}
function render(id = el("credit").value, polling = false) {
  if (!polling) clearFields();
  el("wallet").hidden = false;
  el("credit").replaceChildren(...balances.map(b => new Option(
    b.name + " · " + b.available + (b.assignment ? " · Taskwell in progress" : b.pending ? " · cash-out pending" : ""), b.id)));
  if (id) el("credit").value = id;
  const b = selected();
  el("totals").replaceChildren(...["available","pending","spent"].map(k => {
    const item = node("div", k);
    item.prepend(node("b", b[k]));
    return item;
  }));
  el("identity").textContent = [b.mint,b.unit,b.keyset].join("\n");
  el("reserved").hidden = !b.assignment && !b.funding;
  if (b.funding) el("reserved").textContent = b.funding + " reserved while Clear402 combines your top-up.";
  if (b.assignment) el("reserved").textContent = b.assignment.reserved + " reserved for a Taskwell. " +
    (window.assignments ? "See Taskwell History above." : "Contact the operator to restore access to your Taskwells.");
  el("handoff").hidden = !b.pending;
  el("withdraw").hidden = !b.count || !!b.pending || !!b.assignment;
  el("withdraw").textContent = "Cash out " + b.next + " · token 1 of " + b.count;
  if (!polling) el("notice").textContent = b.pending ? "Finish the pending cash-out to top up this balance." : "";
  if (window.assignments) window.assignments.render();
  window.funding?.show(b);
  compare();
}
async function request(data) {
  const response = await fetch("/balances/data", data ? {
    method:"POST", headers:{"Content-Type":"application/json","X-Taskwell-CSRF":csrf},
    body:JSON.stringify(data)
  } : {});
  if (!response.ok) throw response.status;
  return response.json();
}
async function act(op) {
  if (busy) return;
  let b = selected();
  if (op === "withdraw" && !confirm("Move the next " + b.next + " credits to pending cash-out?")) return;
  if (op === "ack" && !confirm("Has your wallet accepted this token? Confirming removes your access to this copy.")) return;
  busy = true;
  const controls = document.querySelectorAll("#wallet button, #wallet select, #wallet textarea");
  controls.forEach(c => c.disabled = true);
  el("notice").textContent = "";
  try {
    if (!op) {
      balances = await request();
      render((balances.find(c => c.assignment || c.pending) || balances.find(c => c.available) || balances.find(c => c.reports?.length))?.id);
      return;
    }
    let data = {op, credit:b.id, version:b.version};
    if (op === "review") {
      const token = el("input").value.trim();
      const review = await request({op:"detect", token});
      if (token !== el("input").value.trim()) return;
      b = balances.find(row => row.id === review.credit);
      if (!b) throw 400;
      if (b.funding) {
        el("notice").textContent = "Finish the current QR top-up before adding more credits.";
        return;
      }
      if (b.pending || b.assignment) {
        el("notice").textContent = b.name + (b.pending ?
          " has a pending cash-out. Finish it before topping up." :
          " is reserved. Check Taskwell History to resume or verify cancellation before topping up.");
        return;
      }
      if (b.count >= 100) {
        el("notice").textContent = b.name + " already holds 100 tokens. Spend or withdraw a token before adding another.";
        return;
      }
      if (!confirm("Add " + review.amount + " to " + b.name + "?\nMint: " + b.mint +
                   "\nUnit: " + b.unit + "\nBalance: " + b.available + " → " + (b.available + review.amount))) {
        el("input").value = "";
        el("notice").textContent = "Cancelled. No token was stored.";
        return;
      }
      data = {op:"fund", token, credit:b.id, version:b.version};
    }
    const result = await request(data);
    balances[balances.indexOf(b)] = result.balance;
    render(b.id);
    if (result.token) {
      el("output").value = result.token;
      el("reveal").hidden = false;
    } else el("notice").textContent = op === "ack" ? "Cash-out closed." : "Token stored in " + b.name + ".";
  } catch (status) {
    if (status === 400) {
      el("notice").textContent = "Use a valid cashuB token for a supported credit. Maximum per token is 100,000 Inference Credits or 1,000 for other credits.";
    } else {
      clearFields();
      el("wallet").hidden = true;
      window.assignments?.stop();
      el("notice").textContent = status === 401 || status === 403 ? "Sign in again and reload." :
        status === 409 ? "Duplicate proof, changed balance or token count limit reached. Reload to check." :
        "Could not confirm the balance. Reload and check for pending cash-out before retrying.";
    }
  } finally {
    busy = false;
    controls.forEach(c => c.disabled = false);
    compare();
  }
}
el("input").oninput = event => {
  if (event.inputType === "insertFromPaste" && el("input").value.trim()) act("review");
};
el("credit").onchange = () => render();
el("direction").onchange = el("model").onchange = compare;
el("refresh").onclick = refresh;

// Metered results never populate the funded model picker or balance state.
el("metered").onclick = async () => {
  const button = el("metered");
  const results = el("metered-results");
  button.disabled = true;
  results.textContent = "Checking public text and coding rates…";
  try {
    const response = await fetch("/balances/metered", {cache:"no-store"});
    if (!response.ok) throw new Error();
    const data = await response.json();
    results.replaceChildren(node("small", data.checked), node("p", data.notice));
    for (const service of data.services) {
      results.append(node("h3", service.service));
      if (service.warning) results.append(node("p", service.warning));
      for (const row of service.rows) {
        const card = node("article", "");
        const details = node("details", "");
        details.append(node("summary", "Credit identity and rate version"), node("small", row.identity));
        card.append(node("strong", label(row)), node("p", row.rate),
                    node("b", row.reason), node("p", row.payment), details);
        results.append(card);
      }
    }
    button.textContent = "Refresh metered rates";
  } catch {
    results.textContent = "Metered rates unavailable. Please try again.";
  } finally {
    button.disabled = false;
  }
};
for (const op of ["review","withdraw","resume","ack"]) el(op).onclick = () => act(op);
el("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText(el("output").value);
    el("notice").textContent = "Copied. Clear the clipboard after redeeming.";
  } catch {
    el("output").select();
    el("notice").textContent = "Copy the selected token manually.";
  }
};
act();
refresh();
