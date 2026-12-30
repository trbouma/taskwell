"use strict";
// Independent of the working balance, assignment picker and payment journal.
(() => {
  const field = el("sessionKey"), status = el("sessionStatus");
  let connected = "", pending;

  const path = "/balances/session/work", progress = el("sessionProgress");
  const history = {id:"session", name:"Inference Session", reports:[]};
  let view, selected, profiles = [], saving = false, timer, generation = 0;

  function describe(terms) {
    if (terms.image) return "GPT Image 2 via OpenRouter · 1 PNG · 1,024 × 1,024 · low quality setting. " +
      window.assignments.pricing(terms) + ". Download within 24 hours. Describe the image in up to 1,500 characters.";
    const price = terms.input_per_million === 0 && terms.output_per_million < 1000000 &&
      1000000 % terms.output_per_million === 0
      ? "Free input · 1 credit per " + (1000000 / terms.output_per_million).toLocaleString() +
        " output tokens, rounded up per answer" : window.assignments.pricing(terms);
    return terms.model + (terms.provider ? " · " + terms.provider : "") + " · " + price +
      (terms.output ? " · " + terms.output.toLocaleString() + " output tokens maximum" : "") +
      ". Up to " + terms.ceiling.toLocaleString() + " " + terms.name +
      " per request, limited by the shared balance when processed." +
      (terms.provider === "gemini" ? " Google may use free-tier prompts to improve its products. Avoid sensitive data." : "");
  }
  const picker = el("sessionWizard"), payment = el("sessionPay");
  const discovery = el("sessionDiscovery");
  const sources = new Map();
  const managedKey = key => key.startsWith("managed:");
  function label(option) {
    return option.terms.name + " · " + option.available.toLocaleString() + " available · " +
      (managedKey(option.key) ? "Managed by Taskwell" : "External key");
  }
  function chosen() {
    return profiles.find(w => w.id === picker.value && w.slot === payment.value);
  }
  payment.onchange = () => {
    selected = chosen();
    el("sessionTerms").textContent = selected ? label(selected) + " · " + describe(selected.terms) :
      "Choose the balance to spend from. Credit values can differ.";
    controls();
  };
  picker.onchange = () => {
    const choices = profiles.filter(w => w.id === picker.value);
    const options = choices.map(w => new Option(label(w), w.slot));
    const comparison = el("sessionChoices");
    comparison.hidden = choices.length < 2;
    comparison.replaceChildren(...choices.map(w =>
      node("li", label(w) + " · " + window.assignments.pricing(w.terms))));
    if (choices.length > 1) options.unshift(new Option("Choose a balance", ""));
    payment.replaceChildren(...options);
    payment.value = choices.length === 1 ? choices[0].slot : "";
    el("sessionPayLabel").hidden = choices.length < 2;
    payment.onchange();
  };

  let catalogueVersion = 0;
  function populate() {
    catalogueVersion++;
    profiles = [];
    const names = new Map();
    let hasImages = false;
    for (const [key, result] of sources) {
      if (result.state !== "active" || !result.available || result.reserved) continue;
      const image = result.image;
      if (image && result.available >= (image.price ?? image.max_charge) && result.available <= image.max_tender) {
        hasImages = true;
        profiles.push({id:"image", name:"Image Wizard", model:image.model, instruction:"",
          key, available:result.available, slot:String(profiles.length),
          terms:{...image, image:true, name:result.name}});
      }
      for (const terms of result.profiles || []) {
        if (result.available > terms.tender) continue;
        const matches = result.models.filter(r => r.route === terms.route && r.model === terms.model);
        for (const wizard of window.assignments.sessionWizards(matches, true)) {
          names.set(wizard.id, wizard.name);
          // Use local option numbers. Neither credentials nor handles belong in the DOM.
          profiles.push({...wizard, terms, key, available:result.available, slot:String(profiles.length)});
        }
      }
    }
    // Preserve the default chat selection when an image offer becomes available.
    if (hasImages) names.set("image", "Image Wizard");
    const prior = picker.value;
    picker.replaceChildren(...Array.from(names, ([id,name]) => new Option(name,id)));
    picker.value = names.has(prior) ? prior : names.keys().next().value || "";
    picker.onchange();
  }

  const managedPath = "/balances/session/managed";
  const managedStatus = el("managedStatus");
  let review, collecting, snapshot;
  function resumeKey() {
    const source = view?.job?.source;
    if (source === "external") return managedKey(connected) ? "" : connected;
    return source || connected;
  }
  function controls() {
    const locked = saving || !view || view.running || !!view.job || !!pending;
    el("sessionResume").hidden = !view?.job || view.running || !resumeKey();
    el("sessionResume").disabled = saving || !!pending;
    el("sessionForm").hidden = !profiles.length || !!view?.job;
    el("sessionRun").disabled = locked || !selected;
    picker.disabled = payment.disabled = locked;
    el("sessionDiscover").disabled = saving || !!pending || !view || view.running;
    el("sessionRefresh").disabled = !!pending || saving || !!view?.running;
    el("sessionConnect").disabled = !!pending || saving || !!view?.running;
    el("sessionForget").disabled = saving;
    el("managedPanel").disabled = locked;
    el("managedAck").disabled = locked;
    el("sessionBalances").hidden = !view?.managed?.length;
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
        progress.textContent = (resumeKey() ? "Result unconfirmed. Resume “" :
          "Result unconfirmed. Reconnect the original Inference Session to resume “") +
          state.job.title + "” with the same request ID. Do not start a replacement.";
      } else if (state.failure) {
        progress.textContent = state.failure === "image_invalid_usage"
          ? "Image usage could not be verified. No credits were charged."
          : state.failure === "coding_output_limit"
          ? "The last answer reached its output limit. Try a smaller task."
          : "The last inference request stopped (" + state.failure.replaceAll("_"," ") + "). Check your balance.";
      } else if (finished) progress.textContent = "Completed. See Taskwell History.";
      if (changed && !state.job && !saving && (connected || state.managed?.length)) await check();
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
    if ((connected || view?.managed?.length) && data.op !== "delete" && !view?.running) await check();
    return accepted;
  }

  function revisionPicker(container, saved, store = "session") {
    const version = catalogueVersion;
    const eligible = profiles.filter(w => !!w.terms.image === !!saved.image);
    const options = eligible.map(w => ({
      id:w.id, name:w.name, instruction:w.instruction, model:w.model, terms:w.terms,
      funding:label(w), details:describe(w.terms),
      original:store === "session" &&
        (saved.image || (saved.credit ? saved.credit === w.terms.credit : w.terms.name === (saved.name || "Inference Credits"))) &&
        (!saved.source || saved.source === (managedKey(w.key) ? w.key : "external")),
      current:() => version === catalogueVersion
    }));
    const selectedRevision = window.assignments.revisionPicker(container, saved, store, options);
    return () => {
      const choice = selectedRevision();
      if (!choice || choice.working) return choice;
      return eligible.find(w => w.terms === choice.terms);
    };
  }

  async function start(title, parent, feedback, revisionChoice, parent_store) {
    if (saving || pending || !view || view.running || view.job || !profiles.length) {
      feedback.textContent = "Choose a funded Inference Session with a compatible model and finish any pending work.";
      return false;
    }
    if (!title || [...title].length > 2000 || /cashu[ab]|(?:sk|rk)-[a-f0-9]{64}/i.test(title)) {
      feedback.textContent = "Enter up to 2,000 characters without any keys.";
      return false;
    }
    const option = parent ? revisionChoice?.() : chosen();
    if (!option) {
      feedback.textContent = "Select a funded Wizard and balance. If offers changed, reopen Continue Taskwell.";
      return false;
    }
    const {key, terms} = option;
    if (terms.image) {
      if ([...title].length > terms.max_prompt_chars) {
        feedback.textContent = "Use up to 1,500 characters for an image.";
        return false;
      }
      if (!confirm(title + "\n\n" + label(option) + "\n" + describe(terms) +
          "\nSpend " + (terms.price ? "" : "up to ") + (terms.price ?? terms.max_charge).toLocaleString("en-US") +
          " Inference Credits to generate one new image?")) return false;
      return send({op:"image", key, rate_version:terms.rate_version, title, parent}, feedback);
    }
    let target;
    if (parent) {
      target = {model:terms.model, provider:terms.provider, credit:terms.credit, route:terms.route,
        wizard:option.name, instruction:option.instruction};
    } else title += " " + option.instruction;
    const disclosure = parent ? "\n\nSend the original instructions (if saved) and this version to " +
      option.name + " using " + terms.model + " via " + terms.provider + "?\n" : "";
    if (!confirm(title + disclosure + "\n\n" + label(option) + "\n" + describe(terms) +
        "\nSpend from this Inference Session?")) return false;
    return send({op:"start", key, rate_version:terms.rate_version, title, parent, parent_store, target}, feedback);
  }

  window.sessionWork = {history, start, revisionPicker, reviewCredit, remove:(id, feedback) => send({op:"delete", id}, feedback)};
  el("sessionResume").onclick = () => {
    if (resumeKey() && view?.job && confirm("Resume the original inference request? This can complete the purchase for up to " +
        view.job.ceiling.toLocaleString() + " " + view.job.name + "."))
      return send({op:"resume", key:resumeKey(), id:view.job.id}, progress);
  };
  el("sessionRun").onclick = async () => {
    const task = el("sessionTask");
    const original = task.value;
    if (await start(original.trim().replace(/\s+/g," "), undefined, progress) && task.value === original)
      task.value = "";
  };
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
    sources.clear();
    discovery.textContent = "";
    populate();
  }

  async function inspect(key, signal) {
    const managed = managedKey(key);
    const response = await fetch(managed ? managedPath : "/balances/session", {
      method:"POST", headers:{"Content-Type":managed ? "application/json" : "text/plain", "X-Taskwell-CSRF":csrf},
      body:managed ? JSON.stringify({op:"connect", handle:key, version:view.version}) : key,
      signal, redirect:"error", cache:"no-store"
    });
    const result = await response.json();
    if (!response.ok) throw new Error(response.status === 403 || result.detail === "Sign in required"
      ? "Sign in again to connect." : response.status === 409
      ? "Finish funding your Inference Session in Clear402 first." : "Could not verify this session. Check the key or refresh.");
    return result;
  }

  function details(key, result) {
    snapshot = result;
    connected = key;
    el("sessionEntry").hidden = true;
    el("sessionDetails").hidden = el("sessionActions").hidden = false;
    el("sessionCredit").textContent = result.name + (managedKey(key) ? " · Managed by Taskwell" : " · External key");
    el("sessionAmounts").textContent = result.available.toLocaleString() + " available · " +
      result.reserved.toLocaleString() + " reserved";
    el("sessionIdentity").textContent = result.unit + " · " + result.mint;
    const models = el("sessionModels");
    models.replaceChildren();
    for (const row of result.models) {
      const verified = result.profiles?.some(p => p.route === row.route && p.model === row.model);
      const names = window.assignments.sessionWizards([row], verified).map(w => w.name);
      models.append(node("li", row.model + " · " + (names.join(", ") || "No matching wizard")));
    }
    if (result.image) models.append(node("li", "GPT Image 2 · Image Wizard · " + window.assignments.pricing({...result.image, image:true})));
    if (!result.image && !result.models.length) models.append(node("li", "No compatible models are available right now."));
    status.textContent = "Connected · " + result.state + " · checked " + new Date().toLocaleTimeString();
  }

  async function check(key = connected) {
    if (pending || saving || view?.running) return;
    const controller = pending = new AbortController();
    const handles = (view?.managed || []).filter(item => !item.action && !item.refund).map(item => item.handle);
    const keys = new Set(key ? [key, ...handles] : handles);
    snapshot = undefined;
    el("sessionDetails").hidden = true;
    sources.clear();
    profiles = [];
    selected = undefined;
    controls();
    field.disabled = true;
    discovery.textContent = "Checking balances and models…";
    let failed = 0;
    // Managed reads use the owner's existing exclusive lock. Inspect in sequence.
    for (const source of keys) {
      try {
        const result = await inspect(source, controller.signal);
        if (controller.signal.aborted) return;
        sources.set(source, result);
        if (source === key) details(source, result);
      } catch (error) {
        if (controller.signal.aborted) return;
        failed++;
        if (source === key) {
          status.textContent = error.message;
          connected = "";
          el("sessionEntry").hidden = false;
          el("sessionActions").hidden = true;
        }
      }
    }
    pending = undefined;
    field.disabled = false;
    populate();
    const held = Array.from(sources.values()).some(s => s.available && !s.models.length);
    discovery.textContent = (profiles.length ? "" : held ?
      "No funded Wizard available. Your balance is held. Refresh later to check for compatible models. " :
      "No funded Wizard available. Check your balances or add a Credit Key. ") +
      (failed ? "Some sessions could not be checked. Refresh to retry." : "");
  }

  function connect() {
    const key = field.value.trim();
    field.value = "";
    if (!/^sk-[a-f0-9]{64}$/.test(key)) {
      status.textContent = "Enter a Clear402 Session API Key beginning with sk-.";
      return;
    }
    return check(key);
  }

  function renderManaged(locked) {
    const list = el("managedList");
    const rows = el("sessionBalanceRows");
    rows.replaceChildren();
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
      const result = sources.get(handle);
      const summary = result ? result.available.toLocaleString() + " available" +
        (result.reserved ? " · " + result.reserved.toLocaleString() + " reserved" : "") +
        (result.state === "models unavailable" ? " · models unavailable" :
         !result.available && !result.reserved ? " · top up with a Credit Key" :
         !result.reserved && !result.models.length ? " · no compatible models yet" :
         !result.reserved && !profiles.some(w => w.key === handle) ? " · no eligible Wizard" : "")
        : pending || item.action || item.refund || view.job ? "" : "unverified";
      // Mirror verified managed balances without adding them to the working
      // balance selector or exposing a session handle in the DOM.
      const balance = item.action ? "operation pending" :
        item.refund ? item.refund.toLocaleString() + " awaiting collection" :
        view.running || view.job ? "check after the pending request" :
        saving || pending ? "checking balance…" :
        result ? summary : "balance unavailable";
      rows.append(node("li", item.name + " · " + balance));
      list.append(node("strong", item.name + (summary ? " · " + summary : "")));
      if (item.action) {
        action("Resume " + ({create:"funding",topup:"top-up",close:"closure"})[item.action],
          () => manage({op:"resume",handle}));
      } else if (item.refund) {
        action("Collect " + item.refund.toLocaleString() + " remaining credits",
          () => manage({op:"collect",handle}));
      } else {
        action(handle === connected ? "Refresh details" : "View Inference Session", () => {
          if (connected && !managedKey(connected) &&
              !confirm("Disconnect this tab’s external key to view the managed Inference Session?")) return;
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
          (result.independent_limit ? ". Session limit " + result.independent_limit.toLocaleString() +
            ". You can hold these credits even if no model accepts them yet. Close the session to collect your balance" : "") +
          ". Confirming exchanges the entire Credit Key. Keep the original until funding is confirmed.";
        el("managedApprove").textContent = create ? "Create and fund Inference Session" : "Confirm top-up";
        el("managedConfirm").hidden = false;
        el("managedToken").value = "";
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
      if (view && !["review","collect"].includes(op)) {
        if (activate && (!connected || managedKey(connected))) connected = activate;
        await check();
      }
    }
  }

  async function reviewCredit(token) {
    if (review || el("managedToken").value.trim() || collecting)
      return "Finish the current Inference Session review or collection first.";
    if (!view || view.running || view.job || saving || pending)
      return "Inference Sessions are busy. Check for pending work and try Review token again.";
    await manage({op:"review", token});
    if (!review) return managedStatus.textContent || "Could not verify session funding.";
    const panel = el("managedConfirm");
    panel.focus({preventScroll:true});
    panel.scrollIntoView({block:"center"});
    return "";
  }

  el("managedReview").onclick = () => manage({op:"review",
    token:el("managedToken").value.replace(/[\s\u200B\u00AD]/gu, "")});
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
  el("sessionForget").onclick = () => {
    forget();
    if (view?.managed?.length) return check();
  };
  el("sessionConnect").onclick = connect;
  el("sessionRefresh").onclick = el("sessionDiscover").onclick = () => check();
  field.onkeydown = event => { if (event.key === "Enter") connect(); };
  loadWork();
})();
