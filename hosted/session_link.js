"use strict";
// Independent of the working balance, assignment picker and payment journal.
(() => {
  const field = el("sessionKey"), status = el("sessionStatus");
  let connected = "", pending;

  const path = "/balances/session/work", progress = el("sessionProgress");
  const history = {id:"session", name:"Inference Session", reports:[]};
  let view, rates, profiles = [], saving = false, timer, generation = 0;

  function describe(terms) {
    const price = terms.input_per_million === 0 && terms.output_per_million < 1000000 &&
      1000000 % terms.output_per_million === 0
      ? "Free input · 1 credit per " + (1000000 / terms.output_per_million).toLocaleString() +
        " output tokens, rounded up per answer" : window.assignments.pricing(terms);
    return terms.model + " · " + price +
      ". Up to " + terms.ceiling.toLocaleString() + " " + terms.name +
      " per request, limited by the shared balance when processed.";
  }
  const picker = el("sessionWizard");
  picker.onchange = () => {
    rates = profiles.find(w => w.id === picker.value)?.terms;
    el("sessionTerms").textContent = rates ? describe(rates) : "";
    controls();
  };

  const managedPath = "/balances/session/managed";
  const managedStatus = el("managedStatus");
  let review, collecting, snapshot;
  function controls() {
    const locked = saving || !view || view.running || !!view.job || !!pending;
    el("sessionResume").hidden = !view?.job || view.running || !connected;
    el("sessionResume").disabled = saving || !!pending;
    el("sessionForm").hidden = !rates || !profiles.length || !!view?.job;
    el("sessionRun").disabled = locked;
    el("sessionRefresh").disabled = !!pending || saving;
    el("sessionConnect").disabled = !!pending || saving;
    el("sessionForget").disabled = saving;
    el("managedPanel").disabled = locked;
    el("managedAck").disabled = locked;
    if (view?.managed) renderManaged(locked);
  }

  async function loadWork() {
    clearTimeout(timer);
    const current = ++generation;
    try {
      const response = await fetch(path, {cache:"no-store", redirect:"error"});
      if (!response.ok) throw Error();
      const state = await response.json();
      if (current !== generation) return;
      const changed = state.version !== view?.version;
      const finished = (view?.job || saving) && !state.job && changed && state.reports.length && state.reports[0].id !== history.reports[0]?.id;
      view = state;
      history.reports = state.reports;
      if (changed) window.assignments.render();
      if (state.running) {
        progress.textContent = "Using the selected Inference Session…";
        timer = setTimeout(loadWork, 2500);
      } else if (state.job) {
        progress.textContent = "Result unconfirmed. Reconnect the original Inference Session to resume “" +
          state.job.title + "” with the same request ID. Do not start a replacement.";
      } else if (state.failure) {
        progress.textContent = state.failure === "coding_output_limit"
          ? "The last answer reached its output limit. Try a smaller task."
          : "The last inference request stopped (" + state.failure.replaceAll("_"," ") + "). Check your balance.";
      } else if (finished) progress.textContent = "Completed. See Taskwell History.";
      if (changed && !state.job && connected && !saving) await check();
    } catch {
      if (current !== generation) return;
      view = null;
      progress.textContent = "Taskwell History unavailable. Reload before trying again.";
    } finally {
      controls();
    }
  }

  async function send(data, feedback) {
    if (saving || !view || view.running || pending) return false;
    saving = true;
    controls();
    ++generation;
    feedback.textContent = "Checking the inference request…";
    let accepted = false;
    try {
      const response = await fetch(path, {
        method:"POST", redirect:"error", cache:"no-store",
        headers:{"Content-Type":"application/json","X-Taskwell-CSRF":csrf},
        body:JSON.stringify({...data, version:view.version})
      });
      accepted = response.status === 202;
      feedback.textContent = accepted ? "" : response.status === 409
        ? "Check the Session API Key, available credits and rates before continuing."
        : "Request not confirmed. Check Taskwell History before retrying.";
    } catch {
      feedback.textContent = "Request not confirmed. Check Taskwell History before retrying.";
    } finally {
      await loadWork();
      saving = false;
      controls();
    }
    if (connected && data.op !== "delete" && !view?.running) await check();
    return accepted;
  }

  async function start(title, parent, feedback) {
    if (saving || pending || !view || view.running || view.job || !connected || !rates) {
      feedback.textContent = "Choose a funded Inference Session with a compatible model and finish any pending work.";
      return false;
    }
    if (!title || [...title].length > 2000 || /cashu[ab]|(?:sk|rk)-[a-f0-9]{64}/i.test(title)) {
      feedback.textContent = "Enter up to 2,000 characters without any keys.";
      return false;
    }
    let terms = rates;
    if (parent) {
      const prior = history.reports.find(r => r.id === parent);
      terms = profiles.find(w => w.model === prior?.model &&
        w.terms.name === (prior.name || "Inference Credits"))?.terms;
      if (!terms) {
        feedback.textContent = "Reconnect an Inference Session with the original credit and model to continue.";
        return false;
      }
    } else {
      const wizard = profiles.find(w => w.id === el("sessionWizard").value);
      if (!wizard) return false;
      terms = wizard.terms;
      title += " " + wizard.instruction;
    }
    if (!confirm(title + "\n\n" + describe(terms) +
        "\nSpend from this Inference Session?")) return false;
    return send({op:"start", key:connected, rate_version:terms.rate_version, title, parent}, feedback);
  }

  window.sessionWork = {history, start, remove:(id, feedback) => send({op:"delete", id}, feedback)};
  el("sessionResume").onclick = () => {
    if (connected && view?.job && confirm("Resume the original inference request? This can complete the purchase for up to " +
        view.job.ceiling.toLocaleString() + " " + view.job.name + "."))
      return send({op:"resume", key:connected, id:view.job.id}, progress);
  };
  el("sessionRun").onclick = async () => {
    const task = el("sessionTask");
    const original = task.value;
    if (await start(original.trim().replace(/\s+/g," "), undefined, progress) && task.value === original)
      task.value = "";
  };
  loadWork();

  function forget() {
    pending?.abort();
    pending = undefined;
    snapshot = undefined;
    connected = field.value = status.textContent = "";
    field.disabled = el("sessionConnect").disabled = el("sessionRefresh").disabled = false;
    el("sessionEntry").hidden = false;
    el("sessionDetails").hidden = el("sessionActions").hidden = true;
    el("sessionCredit").textContent = el("sessionAmounts").textContent = el("sessionIdentity").textContent = "";
    el("sessionModels").replaceChildren();
    profiles = [];
    rates = null;
    controls();
  }

  async function check() {
    if (pending) return;
    const key = connected || field.value.trim();
    field.value = "";
    const managed = connected && connected.startsWith("managed:");
    if (!managed && !/^sk-[a-f0-9]{64}$/.test(key)) {
      status.textContent = "Enter a Clear402 Session API Key beginning with sk-.";
      return;
    }
    snapshot = undefined;
    const controller = pending = new AbortController();
    field.disabled = el("sessionConnect").disabled = el("sessionRefresh").disabled = true;
    el("sessionDetails").hidden = true;
    profiles = [];
    rates = null;
    controls();
    status.textContent = "Checking balance and models…";
    try {
      const response = await fetch(managed ? managedPath : "/balances/session", {
        method:"POST", headers:{"Content-Type":managed ? "application/json" : "text/plain", "X-Taskwell-CSRF":csrf},
        body:managed ? JSON.stringify({op:"connect", handle:key, version:view.version}) : key, signal:controller.signal, redirect:"error", cache:"no-store"
      });
      const result = await response.json();
      if (controller.signal.aborted) return;
      if (!response.ok) {
        if (![400,401,403,409].includes(response.status)) throw new Error();
        forget();
        status.textContent = response.status === 403 || result.detail === "Sign in required"
          ? "Sign in again to connect." : response.status === 409
          ? "Finish funding your Inference Session in Clear402 first." : "Check your Session API Key and try again.";
        return;
      }
      snapshot = result;
      connected = key;
      el("sessionEntry").hidden = true;
      el("sessionDetails").hidden = el("sessionActions").hidden = false;
      el("sessionCredit").textContent = result.name + (managed ? " · Managed by Taskwell" : " · External key");
      el("sessionAmounts").textContent = result.available.toLocaleString() + " available · " +
        result.reserved.toLocaleString() + " reserved";
      el("sessionIdentity").textContent = result.unit + " · " + result.mint;
      const models = el("sessionModels");
      models.replaceChildren();
      for (const row of result.models) {
        const names = window.assignments.matchingWizards([row]);
        models.append(node("li", row.model + " · " + (names.join(", ") || "No matching wizard")));
      }
      if (!result.models.length) models.append(node("li", "No compatible models are available right now."));
      for (const terms of result.profiles || []) {
        if (!result.available || result.available > terms.tender || result.reserved) continue;
        const matches = result.models.filter(r => r.route === terms.route && r.model === terms.model);
        for (const wizard of window.assignments.sessionWizards(matches))
          profiles.push({...wizard, terms});
      }
      const prior = picker.value;
      picker.replaceChildren(...profiles.map(w => new Option(w.name, w.id)));
      picker.value = profiles.find(w => w.id === prior)?.id || profiles[0]?.id || "";
      picker.onchange();
      status.textContent = "Connected · " + result.state + " · checked " + new Date().toLocaleTimeString() +
        (rates ? "" : " · No wizard available for this balance.");
    } catch {
      if (!controller.signal.aborted) status.textContent = "Could not check the Inference Session. Try again.";
    } finally {
      if (pending === controller) {
        pending = undefined;
        controls();
        field.disabled = el("sessionConnect").disabled = el("sessionRefresh").disabled = false;
      }
    }
  }

  function renderManaged(locked) {
    const list = el("managedList");
    list.replaceChildren();
    function action(label, fn, disabled = locked) {
      const button = node("button", label);
      button.type = "button";
      button.disabled = disabled;
      button.onclick = fn;
      list.append(button);
    }
    for (const item of view.managed) {
      const handle = item.handle;
      list.append(node("strong", item.name));
      if (item.action) {
        action("Resume " + ({create:"funding",topup:"top-up",close:"closure"})[item.action],
          () => manage({op:"resume",handle}));
      } else if (item.refund) {
        action("Collect " + item.refund.toLocaleString() + " remaining credits",
          () => manage({op:"collect",handle}));
      } else {
        action(handle === connected ? "Refresh this Inference Session" : "Use this Inference Session", () => {
          forget();
          connected = handle;
          return check();
        }, saving || !!pending || view.running);
        if (connected === handle && snapshot && !snapshot.reserved) {
          action("Close Inference Session and collect change", () => {
            const amount = snapshot.available;
            if (confirm("Permanently close this Inference Session and return " + amount.toLocaleString() +
                " " + item.name + "? Your User Session and other Inference Sessions will stay open."))
              return manage({op:"close", handle, amount});
          });
        }
      }
    }
  }

  function clearReview() {
    review = undefined;
    el("managedToken").value = "";
    el("managedToken").disabled = el("managedReview").hidden = false;
    el("managedConfirm").hidden = true;
    el("managedSummary").textContent = "";
  }

  function clearRefund() {
    collecting = undefined;
    el("managedChange").value = "";
    el("managedRefund").hidden = true;
  }

  async function manage(data) {
    if (!view || view.running || view.job || saving || pending) return;
    saving = true;
    controls();
    const op = data.op;
    managedStatus.textContent = op === "review" ? "Checking credit identity…" :
      op === "fund" ? "Redeeming your Credit Key. Please wait…" : "Checking your Inference Session…";
    let activate;
    try {
      const response = await fetch(managedPath, {
        method:"POST", redirect:"error", cache:"no-store",
        headers:{"Content-Type":"application/json","X-Taskwell-CSRF":csrf},
        body:JSON.stringify({...data,version:view.version})
      });
      const result = await response.json();
      if (!response.ok) {
        managedStatus.textContent = response.status === 401 ? "Sign in again." :
          [400,409,503].includes(response.status) && typeof result.detail === "string"
          ? result.detail : "Could not confirm. Refresh and check pending operations.";
        return;
      }
      if (op === "review") {
        review = {op:"fund", token:data.token, review:result.review};
        const create = result.action === "create";
        el("managedSummary").textContent = (create ? "Create an Inference Session with " : "Top up the matching Inference Session with ") +
          result.amount.toLocaleString() + " " + result.name + " · " + result.mint + " · " +
          result.unit + ". Expected balance " + (result.before + result.amount).toLocaleString() +
          ". Confirming exchanges the entire Credit Key. Keep the original until funding is confirmed.";
        el("managedApprove").textContent = create ? "Create and fund Inference Session" : "Confirm top-up";
        el("managedConfirm").hidden = false;
        el("managedToken").disabled = el("managedReview").hidden = true;
        managedStatus.textContent = "";
      } else if (op === "collect") {
        collecting = data.handle;
        el("managedChange").value = result.token;
        el("managedRefund").hidden = false;
        managedStatus.textContent = "Returned " + result.amount.toLocaleString() + " " + result.name + ".";
      } else if (op === "ack") {
        clearRefund();
        managedStatus.textContent = "Collection confirmed.";
      } else if (result.closed) {
        managedStatus.textContent = result.refund ? "Inference Session closed. Select Collect to retrieve your Credit Key." :
          "Session closed with no remaining credits.";
      } else {
        activate = result.handle;
        managedStatus.textContent = "Funding confirmed. " + result.available.toLocaleString() +
          " " + result.name + " available.";
      }
    } catch {
      managedStatus.textContent = "Check pending operations before retrying. Keep your original Credit Key.";
    } finally {
      if (!["review","collect"].includes(op)) {
        clearReview();
        if (op !== "ack" && connected.startsWith("managed:")) forget();
        await loadWork();
      }
      saving = false;
      controls();
      if (activate && view) {
        forget();
        connected = activate;
        await check();
      }
    }
  }

  el("managedReview").onclick = () => manage({op:"review", token:el("managedToken").value.trim()});
  el("managedApprove").onclick = () => review && manage(review);
  el("managedCancel").onclick = clearReview;
  el("managedCopy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(el("managedChange").value);
      managedStatus.textContent = "Copied. Import once in your wallet.";
    } catch {
      el("managedChange").select();
      managedStatus.textContent = "Copy the selected Credit Key manually.";
    }
  };
  el("managedAck").onclick = () => {
    if (collecting && confirm("Have you saved or redeemed this Credit Key? Taskwell will remove its recovery copy."))
      return manage({op:"ack", handle:collecting});
  };
  window.addEventListener("pagehide", () => { clearReview(); clearRefund(); forget(); });
  el("sessionForget").onclick = forget;
  el("sessionConnect").onclick = el("sessionRefresh").onclick = check;
  field.onkeydown = event => { if (event.key === "Enter") check(); };
})();
