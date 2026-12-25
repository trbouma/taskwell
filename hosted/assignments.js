"use strict";
// Loaded only by the opted-in balances page. No token passes through these controls.
window.assignments = (() => {
  let timer, choice;
  function offer(card, b, row) {
    if (!row.enabled) {
      card.append(node("p", "Comparison only"));
      return;
    }
    const capacity = row.max_tender ? b.available : b.singles;
    if (!capacity || b.pending || b.assignment) {
      card.append(node("p", b.pending || b.assignment ? "Balance in use" :
        !row.max_tender && b.available ? "Requires separate one-credit tokens" : "Fund this balance to start"));
      return;
    }
    const button = node("button", "Assign work · " + b.name);
    button.disabled = busy;
    button.onclick = () => {
      if (busy) return;
      el("credit").value = b.id;
      render(b.id);
      choice = row;
      el("work").hidden = el("draft").hidden = false;
      el("workTitle").textContent = label(row) + " · " + b.name;
      const cap = Math.min(capacity, 6);
      el("cap").replaceChildren(...Array.from({length:cap}, (_, i) =>
        new Option((i+1) + " · " + ["Direct answer","Draft and answer","Plan, draft and answer"][Math.min(i,2)], i+1)));
      el("cap").value = Math.min(cap, 3);
      el("risk").textContent = "One credit per call. The model receives your assignment and drafts. " +
        (row.max_tender ? "Clear402 receives whole tokens of up to " + b.largest +
          " credits and returns change. Taskwell refreshes change at the mint." : "Each call uses one exact token.") +
        " Work continues after you close the page. Keep secrets out of assignments.";
      el("task").focus();
    };
    card.append(button);
  }
  function show(b) {
    clearTimeout(timer);
    choice = null;
    el("draft").hidden = true;
    el("task").value = "";
    const job = b.assignment;
    el("work").hidden = !job && !b.reports.length;
    el("workTitle").textContent = job ? job.title : "Recent assignments · " + b.name;
    el("progressPaid").textContent = "";
    el("continue").hidden = true;
    if (job) {
      const status = {running:"Working…", interrupted:"Interrupted. Resume the saved step.",
        pending:"Payment pending. Resume the same purchase.",review:"Payment needs review. Contact the operator before retrying."};
      el("progressPaid").textContent = label(job) + " · " + job.charged + " of " + job.cap +
        " credits spent · " + status[job.status];
      el("continue").hidden = !["pending","interrupted"].includes(job.status);
      if (job.status === "running") timer = setTimeout(() => update(b.id), 3000);
    }
    const list = el("reports");
    list.replaceChildren();
    for (const r of b.reports) {
      const article = node("article","");
      article.append(node("h3",r.title),node("p",label(r) + " · " + r.charged + " credits spent"));
      if (r.status === "stopped") article.append(node("p","Stopped before the next payment. Check rates and remaining credits."));
      for (const a of [...r.answers].reverse()) {
        const details = node("details","");
        details.open = a.step === "Final";
        details.append(node("summary",a.step),node("pre",a.answer));
        article.append(details);
      }
      list.append(article);
    }
  }
  async function update(id) {
    try {
      const rows = await request();
      if (selected()?.id !== id) return;
      if (busy) {
        // Reviewing a token for another balance must not stop progress polling.
        timer = setTimeout(() => update(id), 3000);
        return;
      }
      balances = rows;
      render(id);
    } catch {
      el("progressPaid").textContent = "Sign in again or reload to check the saved assignment.";
    }
  }
  async function submitPaid(op) {
    const b = selected();
    if (busy || !b) return;
    const data = {op,credit:b.id,version:b.version};
    if (op === "assign") {
      if (!choice || choice.credit !== b.id) return;
      data.title = el("task").value.trim();
      data.cap = Number(el("cap").value);
      data.route = choice.route;
      if (choice.max_tender) data.max_tender = choice.max_tender;
      if (!data.title || /cashu[AB]/i.test(data.title)) {
        el("progressPaid").textContent = "Enter an assignment without a token.";
        return;
      }
      if (!confirm(data.title + "\n\n" + label(choice) + " · " + b.name +
        "\nSpend up to " + data.cap + " credits?\n" + el("risk").textContent)) return;
    } else {
      if (!b.assignment || !confirm("Resume the saved assignment within its original spending limit?")) return;
      data.id = b.assignment.id;
    }
    busy = true;
    el("credit").disabled = el("run").disabled = el("continue").disabled = true;
    el("progressPaid").textContent = "Checking saved balance…";
    try {
      await request(data);
      balances = await request();
      render(b.id);
    } catch {
      el("draft").hidden = el("continue").hidden = true;
      el("progressPaid").textContent = "Could not confirm this request. Reload and check saved work before retrying.";
    } finally {
      busy = false;
      el("credit").disabled = el("run").disabled = el("continue").disabled = false;
      compare();
    }
  }
  document.getElementById("run").onclick = () => submitPaid("assign");
  document.getElementById("continue").onclick = () => submitPaid("continue");
  return {offer,render:show};
})();
