"use strict";
// Independent of the working balance, assignment picker and payment journal.
(() => {
  const field = el("sessionKey"), status = el("sessionStatus");
  let connected = "", pending;

  const path = "/balances/session/work", progress = el("sessionProgress");
  const history = {id:"session", name:"Clear402 session", reports:[]};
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

  function controls() {
    const locked = saving || !view || view.running || !!view.job || !!pending;
    el("sessionResume").hidden = !view?.job || view.running || !connected;
    el("sessionResume").disabled = saving || !!pending;
    el("sessionForm").hidden = !rates || !profiles.length || !!view?.job;
    el("sessionRun").disabled = locked;
    el("sessionRefresh").disabled = !!pending || saving;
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
        progress.textContent = "Working with your shared session…";
        timer = setTimeout(loadWork, 2500);
      } else if (state.job) {
        progress.textContent = "Result unconfirmed. Reconnect the original key to resume “" +
          state.job.title + "” with the same request ID. Do not start a replacement.";
      } else if (state.failure) {
        progress.textContent = state.failure === "coding_output_limit"
          ? "The last answer reached its output limit. Try a smaller task."
          : "The last session request stopped (" + state.failure.replaceAll("_"," ") + "). Check your balance.";
      } else if (finished) progress.textContent = "Completed. See Taskwell History.";
      if (changed && !state.job && connected && !saving) await check();
    } catch {
      if (current !== generation) return;
      view = null;
      progress.textContent = "Session history unavailable. Reload before trying again.";
    } finally {
      controls();
    }
  }

  async function send(data, feedback) {
    if (saving || !view || view.running || pending) return false;
    saving = true;
    controls();
    ++generation;
    feedback.textContent = "Checking session work…";
    let accepted = false;
    try {
      const response = await fetch(path, {
        method:"POST", redirect:"error", cache:"no-store",
        headers:{"Content-Type":"application/json","X-Taskwell-CSRF":csrf},
        body:JSON.stringify({...data, version:view.version})
      });
      accepted = response.status === 202;
      feedback.textContent = accepted ? "" : response.status === 409
        ? "Check the session key, available credits and rates before continuing."
        : "Request not confirmed. Check session history before retrying.";
    } catch {
      feedback.textContent = "Request not confirmed. Check session history before retrying.";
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
      feedback.textContent = "Connect a funded session with a compatible model and finish any pending session work.";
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
        feedback.textContent = "Reconnect a session with the original credit and model to continue.";
        return false;
      }
    } else {
      const wizard = profiles.find(w => w.id === el("sessionWizard").value);
      if (!wizard) return false;
      terms = wizard.terms;
      title += " " + wizard.instruction;
    }
    if (!confirm(title + "\n\n" + describe(terms) +
        "\nSpend from this shared Clear402 session?")) return false;
    return send({op:"start", key:connected, rate_version:terms.rate_version, title, parent}, feedback);
  }

  window.sessionWork = {history, start, remove:(id, feedback) => send({op:"delete", id}, feedback)};
  el("sessionResume").onclick = () => {
    if (connected && view?.job && confirm("Resume the original session request? This can complete the purchase for up to " +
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
    if (!/^sk-[a-f0-9]{64}$/.test(key)) {
      status.textContent = "Enter a Clear402 Session API Key beginning with sk-.";
      return;
    }
    const controller = pending = new AbortController();
    field.disabled = el("sessionConnect").disabled = el("sessionRefresh").disabled = true;
    el("sessionDetails").hidden = true;
    profiles = [];
    rates = null;
    controls();
    status.textContent = "Checking balance and models…";
    try {
      const response = await fetch("/balances/session", {
        method:"POST", headers:{"Content-Type":"text/plain", "X-Taskwell-CSRF":csrf},
        body:key, signal:controller.signal, redirect:"error", cache:"no-store"
      });
      const result = await response.json();
      if (controller.signal.aborted) return;
      if (!response.ok) {
        if (![400,401,403,409].includes(response.status)) throw new Error();
        forget();
        status.textContent = response.status === 403 || result.detail === "Sign in required"
          ? "Sign in again to connect." : response.status === 409
          ? "Finish funding your session in Clear402 first." : "Check your Session API Key and try again.";
        return;
      }
      connected = key;
      el("sessionEntry").hidden = true;
      el("sessionDetails").hidden = el("sessionActions").hidden = false;
      el("sessionCredit").textContent = result.name;
      el("sessionAmounts").textContent = result.available.toLocaleString() + " available · " +
        result.reserved.toLocaleString() + " reserved";
      el("sessionIdentity").textContent = result.unit + " · " + result.mint;
      const models = el("sessionModels");
      models.replaceChildren();
      for (const row of result.models) {
        const names = window.assignments.matchingWizards([row]);
        models.append(node("li", row.model + " · " + (names.join(", ") || "No matching wizard")));
      }
      if (!result.models.length) models.append(node("li", "No session models available right now."));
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
        (rates ? "" : " · No funded session wizard available.");
    } catch {
      if (!controller.signal.aborted) status.textContent = "Could not check the session. Try again.";
    } finally {
      if (pending === controller) {
        pending = undefined;
        controls();
        field.disabled = el("sessionConnect").disabled = el("sessionRefresh").disabled = false;
      }
    }
  }

  window.addEventListener("pagehide", forget);
  el("sessionForget").onclick = forget;
  el("sessionConnect").onclick = el("sessionRefresh").onclick = check;
  field.onkeydown = event => { if (event.key === "Enter") check(); };
})();
