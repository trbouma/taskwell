"use strict";
const el = id => document.getElementById(id);
const csrf = document.querySelector('meta[name="taskwell-csrf"]').content;
const driveDeadline = Number(document.body?.dataset?.drive || 0);
const workspaceApi = driveDeadline ? "/testdrive" : "/balances";
const recoveryOnly = document.body?.dataset?.recoveryOnly === "yes";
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
// Keep live feedback and recovery accessible while other actions are locked.
// Inert also covers dynamically rendered controls without overriding disabled flags.
function redemptionLock(active) {
  const pending = balances.find(row => row.deposit && !row.deposit.expired);
  const locked = active || !!pending;
  for (const panel of document.querySelectorAll(
    ".funds > section:not(#funds, #myCredits), #myCredits > :not(#workingTools), #wallet > :not(#deposit), #deposit-entry, #deposit-review"
  )) panel.inert = locked;
  el("redeeming").hidden = !active;
  el("deposit-recovery").inert = active;
  for (const nav of document.querySelectorAll("header nav")) nav.inert = active;
  if (active) {
    el("deposit-status").textContent = "";
    el("redeeming").focus({preventScroll:true});
    el("redeeming").scrollIntoView({block:"center"});
  }
}

// Bind a confirmation to the exact token and destination version reviewed.
let deposit = null;
function resetDeposit(message = "") {
  deposit = null;
  if (recoveryOnly) { el("deposit-status").textContent = message; return; }
  el("input").value = "";
  el("deposit-review").hidden = true;
  el("deposit-entry").hidden = false;
  el("deposit-status").textContent = message;
}
let handoff = null;
el("token-format").onchange = () => {
  if (!handoff) return;
  el("output").value = el("token-format").value === "bech32m" ? handoff.shared : handoff.original;
  el("notice").textContent = "";
};
function clearFields() {
  handoff = null;
  resetDeposit();
  el("output").value = "";
  el("reveal").hidden = true;
}
window.addEventListener("pagehide", clearFields);
window.addEventListener("pageshow", e => { if (e.persisted) location.reload(); });

function compare() {
  window.assignments?.choices();
  if (el("rateDetails").hidden) return;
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
    if (!r.external) window.assignments?.offer?.(card, b, r);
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
  if (recoveryOnly) return;
  el("refresh").disabled = true;
  if (window.assignments && el("funding")?.dataset?.metered === "yes") {
    el("snapshot").textContent = "Checking metered rates…";
    try {
      await window.assignments.loadMetered();
      el("snapshot").textContent = "Metered rates checked.";
    } finally {
      el("refresh").disabled = false;
    }
    return;
  }
  const previous = el("model").value;
  el("snapshot").textContent = "Checking Clear402…";
  snapshot = null;
  alternatives = [];
  compare();
  const previousSelection = () => el("model").value || previous;
  const extra = !el("rateDetails").hidden && el("comparisons").dataset?.enabled === "yes"
    ? loadComparisons().then(() => updateModels(previousSelection())) : null;
  try {
    const response = await fetch(workspaceApi + "/rates");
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
  if (driveDeadline) {
    const active = balances.find(row => row.deposit || row.assignment || row.available ||
      row.pending || row.returned || row.reports.length);
    if (active) id = active.id;
  }
  const recovering = balances.find(row => row.deposit && !row.deposit.expired);
  if (recovering) id = recovering.id;
  const old = b => b.available || b.deposit || b.pending || b.assignment || b.funding || b.qr_pending;
  const rows = recoveryOnly ? balances.filter(old) : balances;
  if (recoveryOnly) {
    const tools = el("workingTools");
    const hasHistory = balances.some(b => b.spent || b.charges?.length || Object.keys(b.monthly || {}).length);
    if (tools) {
      tools.hidden = !rows.length && !hasHistory;
      if (rows.some(b => b.deposit || b.pending || b.funding || b.qr_pending)) tools.open = true;
      el("funds").hidden = !rows.length;
    }
    if (!rows.some(b => b.id === id)) id = rows[0]?.id;
  }
  if (!polling) clearFields();
  else if (deposit && balances.find(row => row.id === deposit.credit)?.version !== deposit.version) {
    resetDeposit("Balance changed. Paste the token again to review the new balance.");
  }
  el("wallet").hidden = !rows.length;
  if (!rows.length) {
    redemptionLock(false);
    el("notice").textContent = "No previous credits to collect.";
    window.assignments?.render();
    return;
  }
  el("credit").replaceChildren(...rows.map(b => new Option(
    b.name + " · " + b.available + (b.deposit ? " · deposit pending" : b.assignment ? " · Taskwell in progress" : b.pending ? " · cash-out pending" : ""), b.id)));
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
    (window.assignments ? "See My Taskwells." : "Contact the operator to restore access to your Taskwells.");
  el("deposit-recovery").hidden = !b.deposit;
  if (!recoveryOnly && !deposit) el("deposit-entry").hidden = !!recovering;
  redemptionLock(false);
  if (b.deposit) {
    el("deposit-message").textContent = b.deposit.amount + " " + b.name + " pending. " +
      (b.deposit.expired ? "Recovery window expired. Contact the operator for review." :
        "Resume the saved exchange within 24 hours of confirmation. Do not spend or paste the original again.");
    el("resume-deposit").hidden = b.deposit.expired;
  }
  el("handoff").hidden = !b.pending;
  el("withdraw").hidden = !b.count || !!b.pending || !!b.assignment || !!b.funding || !!b.deposit;
  el("withdraw").textContent = "Cash out " + b.next + " · token 1 of " + b.count;
  if (!polling) el("notice").textContent = b.pending ? "Finish the pending cash-out before continuing." : "";
  if (window.assignments) window.assignments.render();
  if (driveDeadline) showDrive(b);
  window.funding?.show?.(b); // Without QR funding, #funding can be a named window property.
  compare();
}
async function request(data) {
  const response = await fetch(workspaceApi + "/data", data ? {
    method:"POST", headers:{"Content-Type":"application/json","X-Taskwell-CSRF":csrf},
    body:JSON.stringify(data)
  } : {});
  if (!response.ok) throw response.status;
  return response.json();
}
async function act(op) {
  if (busy || (recoveryOnly && ["fund","review"].includes(op))) return;
  let b = selected();
  if (op === "fund" && !deposit) return;
  if (op === "resume-deposit" && (!b?.deposit || b.deposit.expired)) return;
  const exchanging = op === "fund" || op === "resume-deposit";
  if (op === "withdraw" && !driveDeadline && !confirm("Move the next " + b.next + " credits to pending cash-out?")) return;
  if (op === "ack" && !confirm("Has your wallet accepted this token? Confirming removes your access to this copy.")) return;
  busy = true;
  const controls = document.querySelectorAll("#wallet button, #wallet select, #wallet textarea");
  controls.forEach(c => c.disabled = true);
  el("notice").textContent = "";
  try {
    if (!op) {
      balances = await request();
      render((balances.find(c => c.deposit || c.assignment || c.pending || c.funding || c.qr_pending) || balances.find(c => c.available) || balances.find(c => c.reports?.length))?.id);
      return;
    }
    let data = {op, credit:b.id, version:b.version};
    if (op === "review") {
      // Remove wrapping introduced by mail or messaging, never token punctuation.
      const raw = el("input").value;
      const token = raw.replace(/[\s\u200B\u00AD]/gu, "");
      if (token.length > (/^cashub1/i.test(token) ? 9838 : 8192)) throw 400;
      el("deposit-status").textContent = "Checking token…";
      let review;
      try {
        review = await request({op:"detect", token});
      } catch (status) {
        // A credit outside the working balance list may be session-only.
        // Never retry a deposit or route an ambiguous payment failure.
        if (status !== 400 || driveDeadline || !window.sessionWork?.reviewCredit ||
            !/^(cashuB|cashub1)/i.test(token) || raw !== el("input").value) throw status;
        el("deposit-status").textContent = "Checking Inference Session funding…";
        const message = await window.sessionWork.reviewCredit(token);
        if (message) el("deposit-status").textContent = message;
        else resetDeposit();
        return;
      }
      if (raw !== el("input").value) return;
      b = balances.find(row => row.id === review.credit);
      if (!b) throw 400;
      if (b.deposit) {
        resetDeposit("Select " + b.name + " to check the pending deposit before adding another.");
        return;
      }
      if (b.funding) {
        el("deposit-status").textContent = "Finish the current QR top-up before adding more credits.";
        return;
      }
      if (b.pending || b.assignment) {
        el("deposit-status").textContent = b.name + (b.pending ?
          " has a pending cash-out. Finish it before topping up." :
          " is reserved. Check Taskwell History to resume or verify cancellation before topping up.");
        return;
      }
      if (b.count >= 100) {
        el("deposit-status").textContent = b.name + " already holds 100 tokens. Spend or withdraw a token before adding another.";
        return;
      }
      deposit = {op:"fund", token, credit:b.id, version:b.version};
      el("input").value = "";
      el("deposit-status").textContent = "";
      el("deposit-entry").hidden = true;
      el("deposit-title").textContent = "Add " + review.amount.toLocaleString("en-US") + " to " + b.name + "?";
      el("deposit-mint").textContent = b.mint;
      el("deposit-unit").textContent = b.unit;
      el("deposit-total").textContent = b.available.toLocaleString("en-US") + " → " +
        (b.available + review.amount).toLocaleString("en-US");
      el("deposit-review").hidden = false;
      el("deposit-review").focus({preventScroll:true});
      el("deposit-review").scrollIntoView({block:"center"});
      return;
    }
    if (op === "fund") {
      data = deposit;
      deposit = null;
      b = balances.find(row => row.id === data.credit);
      if (!b || b.version !== data.version) {
        resetDeposit("Balance changed. Review the token again.");
        return;
      }
    }
    if (exchanging) redemptionLock(true);
    const result = await request(data);
    if (result.deposit_status === "unavailable" && !result.balance) {
      resetDeposit("Could not verify exchange terms. No token was sent to Clear402. Try again later.");
      el("deposit-status").focus();
      return;
    }
    balances[balances.indexOf(b)] = result.balance;
    render(b.id);
    if (result.token) {
      const shared = result.shared_token || result.token;
      const preferred = shared.startsWith("cashub1");
      handoff = {original:result.token, shared};
      el("format-label").hidden = !preferred;
      el("token-format").value = preferred ? "bech32m" : "cashuB";
      el("output").value = shared;
      el("reveal").hidden = false;
      if (driveDeadline) {
        el("resume").hidden = true;
        if (op === "resume") await el("copy").onclick();
      }
    } else if (exchanging) {
      const messages = {
        complete: "Token exchanged. " + b.name + " available: " + result.balance.available.toLocaleString("en-US") + ".",
        rejected: "The mint could not exchange this token. It may already be spent or invalid. No credits were added.",
        unavailable: "The mint is unavailable. No credits were added. Try again later.",
        pending: "Exchange unconfirmed. Your deposit is saved for recovery."
      };
      el("deposit-status").textContent = messages[result.deposit_status] || "Reload to check your balance.";
      el("deposit-status").focus();
    } else el("notice").textContent = "Cash-out closed.";
  } catch (status) {
    if (status === 400) {
      if (op === "fund") resetDeposit();
      el(op === "review" || op === "fund" ? "deposit-status" : "notice").textContent = "Use a valid Bech32m (cashub1) or cashuB token for a supported credit. Maximum per token is 100,000 Inference Credits or 1,000 for other credits.";
    } else {
      clearFields();
      el("wallet").hidden = true;
      window.assignments?.stop();
      el("notice").textContent = status === 401 || status === 403 ? (driveDeadline ? "Visit unavailable. Reload in the original browser with cookies enabled." : "Sign in again and reload.") :
        status === 429 ? "Please wait a minute and reload this page." :
        status === 409 ? "Duplicate proof, changed balance or token count limit reached. Reload to check." :
        exchanging ? "Deposit unconfirmed. Reload and check the destination balance before trying again." :
        "Could not confirm the balance. Reload and check for pending cash-out before retrying.";
      if (el("workingTools")) { el("workingTools").hidden = false; el("workingTools").open = true; el("funds").hidden = false; }
      el("notice").scrollIntoView({block:"center"});
    }
  } finally {
    busy = false;
    if (exchanging) redemptionLock(false);
    controls.forEach(c => c.disabled = false);
    compare();
  }
}
let reviewedVersions = null;
function resetClearPanel() {
  reviewedVersions = null;
  el("clearPanel").hidden = true;
  el("driveClear").hidden = false;
  el("driveClear").setAttribute("aria-expanded", "false");
  el("clearConsent").checked = false;
  el("discardDrive").disabled = true;
  el("clearStatus").textContent = "";
}

function showDrive(b) {
  resetClearPanel();
  el("driveReset").hidden = false;
  const done = b.reports.length > 0;
  const revisable = done && !!b.available && !b.assignment && !b.returned && !b.pending;
  const revisionsEnabled = el("funding").dataset?.metered === "yes";
  const closed = (done || b.returned || b.pending) && !b.assignment && !revisable;
  const ready = !!b.available && !b.assignment && !done && !closed;
  const empty = !closed && !b.available && !b.assignment && !b.deposit;
  el("driveHeading").textContent = b.pending ? b.pending.toLocaleString("en-US") + " " + b.name + " to collect" :
    closed ? "Test Drive complete" : empty ? "Bring a Credit Key" : b.name;
  el("work").hidden = !done && !b.assignment;
  el("newWork").hidden = !ready;
  el("rates").hidden = !ready && !(revisable && revisionsEnabled);
  el("totals").hidden = el("driveIdentity").hidden = empty;
  el("deposit").hidden = !empty && !b.deposit;
  el("withdraw").textContent = revisable ? "Collect change" : "Return my credits without starting";
  if (revisable) {
    el("notice").textContent = !revisionsEnabled ? "Collect your remaining credits below." :
      "Choose Continue Taskwell above to refine your result. Choosing Collect change ends revisions for this visit.";
  }
  el("resume").textContent = "Copy change";
  el("driveFinish").hidden = !closed || !!b.pending;
  el("driveResult").hidden = !closed || !!b.pending;
  el("driveResult").textContent = b.returned ? "Token handoff confirmed." : "All credits spent. No change is due.";
  if (b.pending) {
    el("notice").textContent = "Your token is ready. Copy it and redeem it in your wallet.";
    el("resume").hidden = !el("reveal").hidden;
  }
  if (b.assignment) {
    el("notice").textContent = "";
    el("reserved").textContent = b.assignment.reserved + " credits reserved. Your unused credits will be returned after settlement.";
  }
  if (b.deposit) el("deposit-message").textContent = "Exchange pending. Resume before your visit ends. Do not paste the original again.";
  if (Date.now()/1000 >= driveDeadline - 600 && !closed) {
    el("rates").hidden = el("newWork").hidden = el("deposit-entry").hidden = true;
    el("notice").textContent = "This visit ends soon. Recover pending work and collect any remaining credits now.";
  }
}

if (driveDeadline) {
  // Notify other open tabs for this visit only. No keys or results are sent.
  const visits = window.BroadcastChannel ? new BroadcastChannel("taskwell-drive-" + csrf) : null;
  function leaveDrive(destination) {
    busy = true;
    clearFields();
    el("task").value = "";
    window.assignments?.stop();
    balances = [];
    document.querySelector("main").hidden = true;
    location.replace(destination);
  }
  if (visits) visits.onmessage = () => leaveDrive("/");
  el("driveClear").onclick = () => {
    if (busy || !balances.length) return;
    if (balances.some(b => b.assignment || b.deposit || b.funding)) {
      el("clearStatus").textContent = "Finish or recover the pending payment or deposit before clearing this Test Drive.";
      return;
    }
    reviewedVersions = JSON.stringify(Object.fromEntries(balances.map(b => [b.id, b.version])));
    const held = balances.find(b => b.pending || b.available);
    el("clearAmount").textContent = held ?
      (held.pending || held.available).toLocaleString("en-US") + " " + held.name +
      (held.pending ? " awaiting collection. Use Copy change first." : held.reports.length ? " available. Choose “Collect change” first." : " available. Choose “Return my credits without starting” to collect them first.") : "";
    el("driveClear").hidden = true;
    el("driveClear").setAttribute("aria-expanded", "true");
    el("clearPanel").hidden = false;
    el("keepDrive").focus();
  };
  el("keepDrive").onclick = () => {
    if (busy) return;
    resetClearPanel();
    el("driveClear").focus();
  };
  el("clearConsent").onchange = () => {
    el("discardDrive").disabled = busy || !el("clearConsent").checked;
  };
  el("discardDrive").onclick = async () => {
    if (busy || !reviewedVersions || !el("clearConsent").checked) return;
    busy = true;
    el("discardDrive").disabled = el("clearConsent").disabled = true;
    el("clearStatus").textContent = "Clearing this Test Drive…";
    try {
      const response = await fetch("/testdrive/clear", {method:"POST", headers:{
        "X-Taskwell-CSRF":csrf, "X-Taskwell-Confirm":"discard-credit-keys", "X-Taskwell-Versions":reviewedVersions
      }});
      if (response.status !== 204) throw response.status;
      visits?.postMessage("closed");
      leaveDrive("/testdrive");
    } catch (status) {
      busy = false;
      el("clearConsent").disabled = false;
      resetClearPanel();
      el("clearStatus").textContent = status === 409 ?
        "The visit changed or a payment is pending. Nothing was cleared. Reload to check your credits." :
        "Could not confirm clearing. Reload to check this Test Drive before starting again.";
    }
  };
  const expiry = driveDeadline * 1000 - Date.now();
  if (expiry > 600000 && expiry <= 86400000) {
    setTimeout(() => {
      if (selected()?.available && !busy) render(selected().id, true);
    }, expiry - 600000 + 100);
  }
  if (expiry > 0 && expiry <= 86400000) {
    setTimeout(() => {
      clearFields();
      window.assignments?.stop();
      el("wallet").hidden = el("driveReset").hidden = true;
      el("notice").textContent = "This visit has ended. Reload for a new Test Drive.";
    }, expiry);
  }
  for (const date of document.querySelectorAll(".drive-time"))
    date.textContent = new Date(driveDeadline * 1000).toLocaleString();
  el("driveFinish").onclick = async () => {
    if (busy || !confirm("Save your result first. This closes access to the current Test Drive. Continue?")) return;
    busy = true;
    try {
      const r = await fetch("/testdrive/finish", {method:"POST", headers:{"X-Taskwell-CSRF":csrf}});
      if (!r.ok) throw Error();
      visits?.postMessage("closed");
      leaveDrive("/testdrive");
    } catch {
      busy = false;
      el("notice").textContent = "Reload to check your return token before starting again.";
    }
  };
}

if (!recoveryOnly) {
  el("confirm-deposit").onclick = () => act("fund");
  el("cancel-deposit").onclick = () => {
    if (busy) return;
    resetDeposit("Cancelled. No token was stored.");
    el("deposit-status").focus();
  };
  el("input").oninput = event => {
    if (deposit) resetDeposit();
    el("deposit-status").textContent = "";
    if (event.inputType === "insertFromPaste" && el("input").value.trim()) act("review");
  };
}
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
for (const op of ["review","resume-deposit","withdraw","resume","ack"]) if (el(op)) el(op).onclick = () => act(op);
function selectToken() {
  const output = el("output");
  output.focus();
  output.select();
}
el("output").onclick = el("output").ondblclick = selectToken;
el("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText(el("output").value);
    el("notice").textContent = "Copied. Clear the clipboard after redeeming.";
  } catch {
    selectToken();
    el("notice").textContent = "Copy the selected token manually.";
  }
};
act();
refresh();
