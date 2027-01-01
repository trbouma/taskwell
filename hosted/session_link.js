"use strict";
// One Wizard picker. Each payment source retains its own submission and recovery path.
(() => {
  const field = el("sessionKey"), status = el("sessionStatus");
  let connected = "", pending;
  let failed = 0;
  const unified = el("funding")?.dataset?.unified === "yes";

  const path = "/balances/session/work", progress = el("sessionProgress");
  const history = {id:"session", name:"Inference Session", reports:[]};
  let view, selected, profiles = [], saving = false, timer, generation = 0;

  function describe(terms) {
    if (terms.output_format === "svg") return "Recraft V4 via Cheaper Inference · 1 SVG · " +
      window.assignments.pricing(terms) + ". Qwen3 counts the entire SVG, including metadata. Download within 24 hours.";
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
  const rememberedPath = "/balances/session/remembered";
  const savedKeys = () => view?.remembered || [];
  const rememberedKey = key => key.startsWith("remembered:");
  const storedKey = key => managedKey(key) || rememberedKey(key);
  const savedLabel = key => "Saved key " + savedKeys().find(item => item.handle === key)?.number;
  function label(option) {
    return option.terms.name + " · " + option.available.toLocaleString() + " available · " +
      (managedKey(option.key) ? "Managed by Taskwell" : rememberedKey(option.key) ? savedLabel(option.key) : "Shared balance");
  }
  function chosen() {
    return profiles.find(w => w.group === picker.value && w.slot === payment.value);
  }
  payment.onchange = () => {
    selected = chosen();
    el("sessionTerms").textContent = selected ? label(selected) + " · " + describe(selected.terms) :
      "Choose the balance to spend from. Credit values can differ.";
    if (unified) {
      const input = el("sessionTask");
      el("wizardDetails").hidden = !selected;
      if (selected) {
        const t = selected.terms;
        const cost = t.image ? window.assignments.pricing(t) + " · Download within 24 hours" :
          "Up to " + Math.min(t.ceiling, selected.available).toLocaleString() + " " + t.name;
        el("wizardCost").textContent = label(selected) + " · " + cost;
      } else {
        el("wizardCost").textContent = "Choose the balance to spend from.";
      }
      const attachment = el("healthAttachment");
      attachment.hidden = selected?.id !== "health";
      attachment.replaceChildren();
      if (!attachment.hidden) selected.upload = window.assignments.healthUpload(attachment, selected.model);
      input.placeholder = selected?.example || (selected?.terms.image ?
        "Describe the picture you want, including its style and colours." : "Describe the result you want.");
      input.oninput = () => window.assignments.countText(input, el("wizardLimit"),
        selected?.limit || selected?.terms.max_prompt_chars || 2000);
      input.oninput();
    }
    controls();
  };
  picker.onchange = () => {
    const choices = profiles.filter(w => w.group === picker.value);
    const options = choices.map(w => new Option(label(w), w.slot));
    const comparison = el("sessionChoices");
    comparison.hidden = choices.length < 2;
    comparison.replaceChildren(...choices.map(w =>
      node("li", label(w) + " · " + window.assignments.pricing(w.terms))));
    el("sessionPayLabel").open = false;
    payment.replaceChildren(...options);
    payment.value = window.assignments.preferred(choices)?.slot ?? "";
    el("sessionPayLabel").hidden = choices.length < 2;
    payment.onchange();
  };

  let catalogueVersion = 0;
  function populate() {
    catalogueVersion++;
    profiles = [];
    const names = new Map();

    for (const [key, result] of sources) {
      if (duplicate(key, result)) continue;
      if (result.state !== "active" || !result.available || result.reserved) continue;
      for (const [image, id, name, example] of [
        [result.image, "image", "Image Wizard"],
        [result.vector, "vector", "Graphic Design Wizard", "Describe a vector design, such as a red canoe emblem with a golden sun and flat colours."]
      ]) {
        if (!image || result.available < (image.price ?? image.max_charge)) continue;
        profiles.push({id, name, example, model:image.model, instruction:"",
          key, available:result.available, slot:String(profiles.length),
          terms:{...image, image:true, name:result.name}});
      }
      for (const terms of result.profiles || []) {
        if (result.available > (terms.balance_limit ?? terms.tender)) continue;
        const matches = result.models.filter(r => r.route === terms.route && r.model === terms.model);
        for (const wizard of window.assignments.sessionWizards(matches, true)) {
          // Use local option numbers. Neither credentials nor handles belong in the DOM.
          profiles.push({...wizard, terms, key, available:result.available, slot:String(profiles.length)});
        }
      }
    }
    // Keep account order stable even after inspecting a different balance.
    // A successful choice is remembered from history, never from a raw API key.
    const order = new Map([...(view?.managed || []), ...savedKeys()].map((item,i) => [item.handle,i]));
    for (const w of profiles) {
      w.identity = sources.get(w.key).credit;
      w.managed = managedKey(w.key);
      w.group = window.assignments.wizardGroup(w);
      const last = history.reports.find(r => r.source && storedKey(r.source) && r.model === w.model &&
        r.provider === w.terms.provider && (r.wizard ? r.wizard === w.name :
          w.terms.image || r.title?.endsWith(" " + w.instruction)));
      w.preferred = storedKey(w.key) && last?.source === w.key;
    }
    profiles.sort((a,b) => Number(!!a.terms.image) - Number(!!b.terms.image) ||
      (order.get(a.key) ?? order.size) - (order.get(b.key) ?? order.size));
    for (const w of profiles) names.set(w.group, window.assignments.wizardLabelFor(w));
    const prior = picker.value;
    picker.replaceChildren(...Array.from(names, ([id,name]) => new Option(name,id)));
    picker.value = names.has(prior) ? prior : names.keys().next().value || "";
    picker.onchange();
    if (!pending) explainChoices();
  }

  function explainChoices() {
    const results = [...sources.values()];
    const held = results.some(s => s.available && !s.models.length && !s.image && !s.vector);
    const unavailable = failed || results.some(s => s.state === "models unavailable");
    const insufficient = results.some(s => s.name === "Inference Credits" && s.available < 5000 && !s.reserved);
    const hint = unavailable ? "Some balances or models could not be checked. Refresh to retry." :
      results.some(s => s.reserved) ? "Reserved credits are unavailable until the pending request finishes." :
      held ? "Your credits are saved. No Wizard accepts this balance yet. Add Inference Credits or connect a shared balance." :
      "Add a Credit Key or connect a shared balance to unlock Wizards.";
    discovery.textContent = view?.job ? "" : (!profiles.length || unavailable) ? hint :
      insufficient && !profiles.some(w => w.terms.image) ? "Graphic Design Wizard needs 1,000 available Inference Credits and Image Wizard needs 5,000 in a single balance." : "";
    if (unified) el("fundWizard").hidden = !!profiles.length || !!view?.job;
  }

  const managedPath = "/balances/session/managed";
  const managedStatus = el("managedStatus");
  let review, collecting, snapshot;
  function resumeKey() {
    const source = view?.job?.source;
    if (source === "external") return storedKey(connected) ? "" : connected;
    return source || connected;
  }
  function duplicate(key, result) {
    return !storedKey(key) && result.reference &&
      [...(view?.managed || []), ...savedKeys()].some(item => item.reference === result.reference);
  }

  // Totals are display-only. Never construct a payment option from a group.
  const expandedBalances = new Set();
  const expandedModels = new Set();
  function creditPane(identity, expanded, title) {
    const details = node("details", "");
    details.open = expanded.has(identity);
    details.ontoggle = () => {
      if (details.isConnected) {
        if (details.open) expanded.add(identity);
        else expanded.delete(identity);
      }
    };
    details.append(node("summary", title));
    return details;
  }

  function renderCashouts(locked) {
    const refunds = (view?.managed || []).filter(item => item.refund);
    if (collecting && !refunds.some(item => item.handle === collecting)) clearRefund();
    const rows = el("cashoutRows");
    rows.replaceChildren();
    el("cashouts").hidden = !refunds.length;
    for (const item of refunds) {
      const label = item.name + " · " + item.refund.toLocaleString() + " awaiting collection";
      if (item.handle === collecting) {
        el("refundLabel").textContent = label;
        continue;
      }
      const row = node("div", "");
      const button = node("button", "Collect Credit Key");
      button.type = "button";
      button.disabled = locked || !!collecting || !!review;
      button.onclick = () => manage({op:"collect", handle:item.handle});
      row.append(node("strong", label), button);
      rows.append(row);
    }
    el("refundSaved").disabled = el("refundHide").disabled = el("managedCopy").disabled = locked;
    el("managedAck").disabled = locked || !collecting || !el("refundSaved").checked;
  }

  function renderTotals() {
    const groups = new Map();
    function add(id, name, label, balance, note = "") {
      // Never merge by display name. Missing identities stay isolated.
      const identity = id || {};
      if (!groups.has(identity)) groups.set(identity, {name, available:0n, reserved:0n, lines:[], models:new Set(), modelsChecked:false, verified:0});
      const group = groups.get(identity);
      if (balance) {
        group.available += BigInt(balance.available);
        group.reserved += BigInt(balance.reserved || 0);
        group.verified++;
        group.asset = balance;
        if (balance.state !== "models unavailable") {
          group.modelsChecked = true;
          for (const row of balance.models) group.models.add(row.model);
          if (balance.image) group.models.add("GPT Image 2");
          if (balance.vector) group.models.add("Recraft V4");
        }
        label += " · " + balance.available.toLocaleString() + " available" +
          (balance.reserved ? " · " + balance.reserved.toLocaleString() + " reserved" : "");
      }
      group.note = note;
      group.lines.push(label + (note ? " · " + note : ""));
    }
    const checking = !!pending || saving;
    function sessionRow(key, item, label) {
      const result = sources.get(key);
      if (result && duplicate(key, result)) return;
      const wait = item.action ? "operation pending" :
        view?.job || view?.running ? "check after the pending request" :
        checking ? "checking balance…" : !result ? "balance unavailable" : "";
      const note = wait || (result.state === "models unavailable" ? "models unavailable" :
        !result.models.length && !result.image && !result.vector ? "" :
        result.available && !profiles.some(w => w.key === key) ? "no eligible Wizard" : "");
      add(item.credit || result?.credit, item.name, label, wait ? null : result, note);
    }
    for (const item of view?.managed || []) if (!item.refund) sessionRow(item.handle, item, "Managed by Taskwell");
    for (const item of savedKeys()) sessionRow(item.handle, item, savedLabel(item.handle));
    if (connected && !storedKey(connected) && sources.has(connected))
      sessionRow(connected, sources.get(connected), "Shared balance");
    const rows = el("sessionBalanceRows");
    rows.replaceChildren();
    let multiple = false;
    for (const [identity, g] of groups) {
      const partial = g.verified < g.lines.length;
      const total = g.verified ? g.available.toLocaleString() + " available" +
        (g.reserved ? " · " + g.reserved.toLocaleString() + " reserved" : "") +
        (partial ? " · partial total" : g.lines.length === 1 && g.note ? " · " + g.note : "") :
        g.lines.length === 1 ? g.note : checking ? "checking…" : "balance unconfirmed";
      const row = node("li", g.name + " · " + total);
      multiple ||= g.lines.length > 1;
      const details = creditPane(identity, expandedBalances, "Balance details (" + g.lines.length + ")");
      for (const line of g.lines) details.append(node("p", line));
      if (g.asset?.unit) details.append(node("p", g.asset.unit + " · " + g.asset.mint + (typeof identity === "string" ? " · ID " + identity.slice(0, 12) : "")));
      row.append(details);
      const count = g.modelsChecked ? g.models.size : checking ? "checking…" : "unavailable";
      const models = creditPane(identity, expandedModels, "Compatible Models (" + count + ")");
      if (g.models.size) {
        const list = node("ul", "");
        list.className = "credit-models";
        for (const name of g.models) list.append(node("li", name));
        models.append(list);
      } else {
        models.append(node("p", g.modelsChecked ? "No compatible models yet." :
          checking ? "Checking compatible models…" : "Could not check compatible models. Refresh to try again."));
      }
      row.append(models);
      rows.append(row);
    }
    el("balanceExplanation").hidden = !multiple;
    el("sessionBalances").hidden = !groups.size;
    el("creditHint").textContent = !view ? "Check saved balances before spending." :
      groups.size || !el("cashouts").hidden ? "" : "Add a Credit Key or connect an existing Session API Key.";
  }

  function controls() {
    const locked = saving || !!pending || !view || view.running || !!view.job;
    el("sessionResume").hidden = !view?.job || view.running || !resumeKey();
    el("sessionResume").disabled = saving || !!pending;
    el("sessionForm").hidden = !profiles.length || !!view?.job;
    el("sessionRun").disabled = locked || !selected;
    if (unified) {
      el("sessionTask").disabled = locked;
      el("manageCredits").hidden = !view?.managed?.some(item => !item.refund);
      if (view?.managed?.some(item => item.action)) el("manageCredits").open = true;
    }
    picker.disabled = payment.disabled = locked;
    el("sessionDiscover").disabled = saving || !!pending || !view || view.running;
    el("sessionRefresh").disabled = !!pending || saving || !!view?.running;
    el("sessionConnect").disabled = !!pending || saving || !!view?.running;
    el("sessionForget").disabled = saving;
    renderCashouts(locked);
    el("managedPanel").disabled = locked || !!collecting;
    renderTotals();
    el("sessionRemember").disabled = locked;
    renderRemembered(locked);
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
      if (unified && state.job?.source === "external" && !resumeKey()) el("sharedCredits").open = true;
      if (state.running) {
        const message = window.assignments.sessionProgress(state.job);
        if (progress.textContent !== message) progress.textContent = message;
        timer = setTimeout(loadWork, 2500);
      } else if (state.job) {
        progress.textContent = (resumeKey() ? "Result unconfirmed. Resume “" :
          "Result unconfirmed. Reconnect the original shared balance to resume “") +
          state.job.title + "” with the same request ID. Do not start a replacement.";
      } else if (state.failure) {
        progress.textContent = state.failure === "image_invalid_usage"
          ? "Image usage could not be verified. No credits were charged."
          : state.failure === "call_limit_exceeded"
          ? "The request exceeds the model’s spending limit. Shorten the task or start a fresh Taskwell."
          : state.failure === "coding_output_limit"
          ? "The last answer reached its output limit. Try a smaller task."
          : "The last inference request stopped (" + state.failure.replaceAll("_"," ") + "). Check your balance.";
      } else if (finished) progress.textContent = "Completed. See My Taskwells.";
      if (changed && !state.job && !saving && (connected || savedKeys().length || state.managed?.length)) await check();
      else if (unified && !pending) explainChoices();
    } catch {
      if (current !== generation) return;
      view = null;
      progress.textContent = "My Taskwells unavailable. Reload before trying again.";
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
        ? "Check your connection, available credits and rates before continuing."
        : "Request not confirmed. Check My Taskwells before retrying.";
    } catch {
      feedback.textContent = "Request not confirmed. Check My Taskwells before retrying.";
    } finally {
      await loadWork();
      saving = false;
      controls();
    }
    if ((connected || savedKeys().length || view?.managed?.length) && data.op !== "delete" && !view?.running) await check();
    return accepted;
  }

  function revisionPicker(container, saved, store = "session") {
    const version = catalogueVersion;
    const eligible = profiles.filter(w => !!w.terms.image === !!saved.image);
    const options = eligible.map(w => ({
      id:w.id, name:w.name, instruction:w.instruction, model:w.model, terms:w.terms,
      identity:w.identity, available:w.available, funding:label(w), details:describe(w.terms), managed:w.managed, preferred:w.preferred,
      original:store === "session" &&
        (saved.image || (saved.credit ? saved.credit === w.terms.credit : w.terms.name === (saved.name || "Inference Credits"))) &&
        (!saved.source || saved.source === (storedKey(w.key) ? w.key : "external")),
      current:() => version === catalogueVersion
    }));
    const selectedRevision = window.assignments.revisionPicker(container, saved, store, options);
    return () => {
      const choice = selectedRevision();
      if (!choice) return;
      const original = eligible.find(w => w.id === choice.id && w.terms === choice.terms);
      return original && {...original, upload:choice.upload};
    };
  }

  const maxImageBytes = 2 * 1024 * 1024;
  let preparingImage = false;

  async function fitAttachment(file, bitmap) {
    const longest = Math.max(bitmap.width, bitmap.height);
    if (longest <= 1024 && file.size <= maxImageBytes) return file;

    const canvas = document.createElement("canvas");
    const encode = (type, quality) => new Promise(resolve => canvas.toBlob(resolve, type, quality));
    // Draw from the original each time. Keep charts lossless when possible.
    for (let side = Math.min(1024, longest); side >= 1; side = Math.floor(side * 0.8)) {
      canvas.width = Math.max(1, Math.round(bitmap.width * side / longest));
      canvas.height = Math.max(1, Math.round(bitmap.height * side / longest));
      const ctx = canvas.getContext("2d");
      if (!ctx) break;
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      if (file.type === "image/png") {
        const png = await encode("image/png");
        if (png?.size && png.size <= maxImageBytes) return png;
        // JPEG has no alpha channel. Keep dark labels readable on transparent charts.
        ctx.globalCompositeOperation = "destination-over";
        ctx.fillStyle = "white";
        ctx.fillRect(0, 0, canvas.width, canvas.height);
      }
      for (const quality of [0.9, 0.78, 0.65]) {
        const jpeg = await encode("image/jpeg", quality);
        if (!jpeg) throw Error("Cannot convert this image. Try a different PNG or JPEG.");
        if (jpeg.size && jpeg.size <= maxImageBytes) return jpeg;
      }
    }
    throw Error("Cannot resize this image. Try a different PNG or JPEG.");
  }

  async function readAttachment(file) {
    if (!["image/png", "image/jpeg"].includes(file.type) || !file.size)
      throw Error("Choose a PNG or JPEG image.");
    const bitmap = await createImageBitmap(file);
    let prepared;
    try {
      prepared = await fitAttachment(file, bitmap);
    } finally { bitmap.close(); }
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = reader.onabort = () => reject(Error("Cannot open this file."));
      reader.readAsDataURL(prepared);
    });
  }

  async function start(title, parent, feedback, revisionChoice, parent_store) {
    if (preparingImage || saving || pending || !view || view.running || view.job || !profiles.length) {
      feedback.textContent = "Choose an available Wizard and finish any pending work.";
      return false;
    }
    if (!title || [...title].length > 2000 || /cashu[ab]|(?:sk|rk)-[a-f0-9]{64}/i.test(title)) {
      feedback.textContent = "Enter up to 2,000 characters without any keys.";
      return false;
    }
    const option = parent ? revisionChoice?.() : chosen();
    if (!option) {
      feedback.textContent = "Select a funded Wizard. If offers changed, reopen Continue Taskwell.";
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
    const file = option.id === "health" && option.upload?.files?.[0];
    const pdf = file && option.upload.isPdf(file);
    const reviewed = pdf ? option.upload.reviewed?.() : null;
    if (pdf && !reviewed) {
      feedback.textContent = "Review your PDF selection and check the confirmation box, or remove the file.";
      return false;
    }
    const withImage = pdf ? !!reviewed.attachment : !!file;
    const notice = option.id === "health" ?
      "\n\nEducational use only. Send " + (reviewed?.pdf_text ? "the reviewed PDF text and question" :
        withImage ? "the attached image and text" : "text only") +
      (option.model === "cheaperinference://muse-spark-1.3" ? " to Muse Spark 1.3 via Cheaper Inference?" : " to LingSante via OpenRouter?") + " Use synthetic data only." +
      (withImage ? " Taskwell saves the image for PDF downloads and sharing. Anyone with a share link can see it. Deleting this version deletes the stored image." : "") : "";
    if (!confirm(title + notice + disclosure + "\n\n" + label(option) + "\n" + describe(terms) +
        "\nSpend from this balance?")) return false;
    let attachment = reviewed?.attachment;
    if (file && !pdf) {
      preparingImage = true;
      feedback.textContent = "Preparing your image on this device…";
      try {
        attachment = await readAttachment(file);
      } catch (error) {
        feedback.textContent = error instanceof DOMException ? "Cannot read this image." : error.message;
        return false;
      } finally {
        preparingImage = false;
      }
      const current = parent ? revisionChoice?.() : chosen();
      if (current?.upload !== option.upload || current.upload.files[0] !== file) {
        feedback.textContent = "Selection changed. Review the request again.";
        return false;
      }
    }
    const accepted = await send({op:"start", key, rate_version:terms.rate_version, title, parent, parent_store, target,
      pdf_text:reviewed?.pdf_text, attachment, save_attachment:attachment ? true : undefined}, feedback);
    if (accepted && file) {
      option.upload.value = "";
      option.upload.onchange();
    }
    return accepted;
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
    task.oninput?.();
  };
  function forget() {
    pending?.abort();
    pending = undefined;
    snapshot = undefined;
    el("sessionRemember").checked = false;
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
    const stored = storedKey(key);
    const response = await fetch(rememberedKey(key) ? rememberedPath : stored ? managedPath : "/balances/session", {
      method:"POST", headers:{"Content-Type":stored ? "application/json" : "text/plain", "X-Taskwell-CSRF":csrf},
      body:stored ? JSON.stringify({op:"connect", handle:key, version:view.version}) : key,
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
    el("sessionEntry").hidden = !storedKey(key);
    el("sessionForget").textContent = storedKey(key) ? "Hide details" : "Disconnect";
    if (unified) {
      const section = el(managedKey(key) ? "manageCredits" : "sharedCredits");
      section.append(status, el("sessionDetails"), el("sessionActions"));
    }
    el("sessionDetails").hidden = el("sessionActions").hidden = false;
    el("sessionCredit").textContent = result.name + (managedKey(key) ? " · Managed by Taskwell" : rememberedKey(key) ? " · " + savedLabel(key) : " · External key");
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
    if (result.vector) models.append(node("li", "Recraft V4 · Graphic Design Wizard · " + window.assignments.pricing({...result.vector, image:true})));
    if (result.image) models.append(node("li", "GPT Image 2 · Image Wizard · " + window.assignments.pricing({...result.image, image:true})));
    if (!result.image && !result.vector && !result.models.length) models.append(node("li", "No compatible models are available right now."));
    status.textContent = "Connected · " + result.state + " · checked " + new Date().toLocaleTimeString();
  }

  async function check(key = connected) {
    if (pending || saving || view?.running) return;
    const controller = pending = new AbortController();
    const handles = (view?.managed || []).filter(item => !item.action && !item.refund).map(item => item.handle);
    handles.push(...savedKeys().map(item => item.handle));
    const keys = new Set(key ? [key, ...handles] : handles);
    snapshot = undefined;
    el("sessionDetails").hidden = true;
    sources.clear();
    profiles = [];
    selected = undefined;
    controls();
    field.disabled = true;
    discovery.textContent = "Checking balances and models…";
    failed = 0;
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
  }

  function connect() {
    const key = field.value.trim();
    field.value = "";
    if (unified) el("sharedCredits").append(status);
    if (!/^sk-[a-f0-9]{64}$/.test(key)) {
      status.textContent = "Enter a Clear402 Session API Key beginning with sk-.";
      return;
    }
    if (el("sessionRemember").checked) {
      el("sessionRemember").checked = false;
      return changeRemembered({op:"remember", key});
    }
    return check(key);
  }

  function renderRemembered(locked) {
    const list = el("rememberedList");
    list.replaceChildren();
    for (const {handle, name} of savedKeys()) {
      const info = sources.get(handle);
      const summary = savedLabel(handle) + " · " + name + " · " + (info ?
        info.available.toLocaleString() + " available" +
        (info.reserved ? " · " + info.reserved.toLocaleString() + " reserved" : "") :
        pending ? "Checking…" : "Balance unavailable");

      const show = node("button", "View details"), remove = node("button", "Forget key");
      show.type = remove.type = "button";
      show.disabled = remove.disabled = locked;
      show.onclick = () => {
        if (connected && !storedKey(connected) && !confirm("Disconnect the temporary key in this tab?")) return;
        return check(handle);
      };
      remove.onclick = () => {
        if (confirm("Forget " + savedLabel(handle) + " in this account? Keep your own copy. The Clear402 session stays open."))
          return changeRemembered({op:"forget", handle});
      };
      const note = info?.state === "models unavailable" ? " · models unavailable" :
        info && !info.models.length && !info.image && !info.vector ? " · no compatible models yet" : "";
      list.append(node("p", summary + note), show, remove);
    }
  }

  async function changeRemembered(data) {
    if (!view || view.job || view.running || pending || saving) return;
    const message = el("rememberedStatus");
    saving = true;
    controls();
    message.textContent = data.op === "remember" ? "Checking and saving key…" : "Forgetting key…";
    let next = connected;
    try {
      const response = await fetch(rememberedPath, {
        method:"POST", headers:{"Content-Type":"application/json", "X-Taskwell-CSRF":csrf},
        body:JSON.stringify({...data, version:view.version}), redirect:"error", cache:"no-store"
      });
      if (!response.ok) throw Error();
      const result = await response.json();
      if (result.forgotten) {
        if (connected === data.handle) { forget(); next = ""; }
        message.textContent = "Key forgotten. Your Clear402 session remains open.";
      } else {
        next = result.handle;
        message.textContent = "Key saved to your account.";
      }
    } catch {
      message.textContent = "Could not confirm the change. Check saved keys before retrying.";
    } finally {
      await loadWork();
      saving = false;
      controls();
      if (view && !view.job) await check(next);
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
      if (item.refund) continue;
      const handle = item.handle;
      const result = sources.get(handle);
      const summary = result ? result.available.toLocaleString() + " available" +
        (result.reserved ? " · " + result.reserved.toLocaleString() + " reserved" : "") +
        (result.state === "models unavailable" ? " · models unavailable" :
         !result.available && !result.reserved ? " · top up with a Credit Key" :
         !result.reserved && !result.models.length && !result.image && !result.vector ? " · no compatible models yet" :
         !result.reserved && !profiles.some(w => w.key === handle) ? " · no eligible Wizard" : "")
        : pending || item.action || view.job ? "" : "unverified";
      list.append(node("strong", item.name + (summary ? " · " + summary : "")));
      if (item.action) {
        action("Resume " + ({create:"funding",topup:"top-up",close:"closure"})[item.action],
          () => manage({op:"resume",handle}));
      } else {
        action(handle === connected ? "Refresh details" : "View balance", () => {
          if (connected && !storedKey(connected) &&
              !confirm("Disconnect this tab’s shared balance to view the managed balance?")) return;
          forget();
          connected = handle;
          return check();
        }, saving || !!pending || view.running);
        if (connected === handle && snapshot && !snapshot.reserved) {
          action("Close balance and collect change", () => {
            const amount = snapshot.available;
            if (confirm("Permanently close this balance and return " + amount.toLocaleString() +
                " " + item.name + "? You will stay signed in and your other balances will stay open."))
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
    el("refundSaved").checked = false;
    el("cashoutStatus").textContent = "";
    el("managedChange").value = "";
    el("managedRefund").hidden = true;
  }

  async function manage(data) {
    if (!view || view.running || view.job || saving || pending) return;
    saving = true;
    controls();
    const op = data.op;
    const feedback = ["collect","ack"].includes(op) ? el("cashoutStatus") : managedStatus;
    if (op === "collect") managedStatus.textContent = "";
    feedback.textContent = op === "collect" ? "Retrieving your Credit Key…" :
      op === "ack" ? "Confirming collection…" : op === "review" ? "Checking credit identity…" :
      op === "fund" ? "Redeeming your Credit Key. Please wait…" : "Checking your balance…";
    let activate;
    try {
      const response = await fetch(managedPath, {
        method:"POST", redirect:"error", cache:"no-store",
        headers:{"Content-Type":"application/json","X-Taskwell-CSRF":csrf},
        body:JSON.stringify({...data,version:view.version})
      });
      const result = await response.json();
      if (!response.ok) {
        feedback.textContent = response.status === 401 ? "Sign in again." :
          [400,409,503].includes(response.status) && typeof result.detail === "string"
          ? result.detail : "Could not confirm. Refresh and check pending operations.";
        return;
      }
      if (op === "review") {
        review = {op:"fund", token:data.token, review:result.review};
        const create = result.action === "create";
        el("managedSummary").textContent = (create ? "Create a managed balance with " : "Top up your managed balance with ") +
          result.amount.toLocaleString() + " " + result.name + " · " + result.mint + " · " +
          result.unit + ". Expected balance " + (result.before + result.amount).toLocaleString() +
          (result.independent_limit ? ". Session limit " + result.independent_limit.toLocaleString() +
            ". You can hold these credits even if no model accepts them yet. Close the balance to collect your credits" : "") +
          ". Confirming exchanges the entire Credit Key. Keep the original until funding is confirmed.";
        el("managedApprove").textContent = create ? "Create and fund balance" : "Confirm top-up";
        if (unified) el("addCredits").open = true;
        el("managedConfirm").hidden = false;
        el("managedToken").value = "";
        el("managedToken").disabled = el("managedReview").hidden = true;
        managedStatus.textContent = "";
      } else if (op === "collect") {
        el("refundSaved").checked = false;
        collecting = data.handle;
        el("managedChange").value = result.token;
        el("managedRefund").hidden = false;
        feedback.textContent = "Credit Key ready. Copy it before confirming.";
      } else if (op === "ack") {
        clearRefund();
        managedStatus.textContent = "Collection confirmed. Taskwell removed its recovery copy.";
        managedStatus.scrollIntoView({block:"nearest"});
      } else if (result.closed) {
        managedStatus.textContent = result.refund ? "Balance closed. Select Collect Credit Key in My Credits." :
          "Balance closed with no remaining credits.";
      } else {
        activate = result.handle;
        managedStatus.textContent = "Funding confirmed. " + result.available.toLocaleString() +
          " " + result.name + " available.";
      }
    } catch {
      feedback.textContent = op === "collect" ? "Could not retrieve the key. Try collecting again." :
        "Check pending operations before retrying. Keep your original Credit Key.";
    } finally {
      if (!["review","collect"].includes(op)) {
        clearReview();
        if (op !== "ack" && connected.startsWith("managed:")) forget();
        await loadWork();
      }
      saving = false;
      controls();
      if (op === "collect" && collecting) el("managedChange").focus();
      if (view && !["review","collect"].includes(op)) {
        if (activate && (!connected || storedKey(connected))) connected = activate;
        await check();
        if (["close","resume"].includes(op) && view?.managed?.some(item => item.handle === data.handle && item.refund))
          el("cashouts").scrollIntoView({block:"center"});
      }
    }
  }

  async function reviewCredit(token) {
    if (review || el("managedToken").value.trim() || collecting)
      return "Finish the current credit review or collection first.";
    if (!view || view.running || view.job || saving || pending)
      return "A credit operation is in progress. Check for pending work and try Review token again.";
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
  el("managedCancel").onclick = () => { clearReview(); controls(); };
  el("refundHide").onclick = () => { clearRefund(); controls(); };
  el("refundSaved").onchange = () => {
    el("managedAck").disabled = !collecting || !el("refundSaved").checked || el("refundSaved").disabled;
  };
  el("managedCopy").onclick = async () => {
    const handle = collecting;
    if (!handle) return;
    try {
      await navigator.clipboard.writeText(el("managedChange").value);
      if (collecting !== handle) return;
      el("cashoutStatus").textContent = "Copied. Import once in your wallet.";
    } catch {
      if (collecting !== handle) return;
      el("managedChange").select();
      el("cashoutStatus").textContent = "Copy the selected Credit Key manually.";
    }
  };
  el("managedAck").onclick = () => {
    if (collecting && el("refundSaved").checked && !review)
      return manage({op:"ack", handle:collecting});
  };
  window.addEventListener("pagehide", () => { clearReview(); clearRefund(); forget(); });
  el("sessionForget").onclick = () => {
    forget();
    if (savedKeys().length || view?.managed?.length) return check();
  };
  el("sessionConnect").onclick = connect;
  el("sessionRefresh").onclick = el("sessionDiscover").onclick = () => unified ? Promise.all([check(), refresh()]) : check();
  field.onkeydown = event => { if (event.key === "Enter") connect(); };
  loadWork();
})();
