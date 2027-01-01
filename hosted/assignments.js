"use strict";
// The workspace reads summaries only. Each action stays bound to one balance.
window.assignments = (() => {
  const api = document.body?.dataset?.drive ? "/testdrive" : "/balances";
  let timer, generation = 0, stopped = false, previousOptions, previousReports;
  const sonar = "openrouter://perplexity/sonar-pro";
  const research = row => row.route === "inference-sonar-pro" && row.model === sonar;
  const museModel = "cheaperinference://muse-spark-1.3";
  const healthModel = "openrouter://inclusionai/lingsante-3.1-air-vl";
  const modelNames = new Map([
    [museModel, "Muse Spark 1.3"],
    [healthModel, "LingSante 3.1 Air VL"],
    ["openrouter://anthropic/claude-sonnet-4.6", "Claude Sonnet 4.6"],
    ["openrouter://google/gemini-2.5-flash-lite", "Gemini 2.5 Flash-Lite"],
    ["openrouter://openai/gpt-4.1-nano", "GPT-4.1 Nano"],
    ["openrouter://qwen/qwen3-coder", "Qwen3 Coder"],
    ["cheaperinference://recraft-v4", "Recraft V4"],
    ["openrouter://openai/gpt-image-2", "GPT Image 2"],
    [sonar, "Perplexity Sonar Pro"],
    ["qwen3:8b", "Qwen3 8B · Boumster"],
    ["gemini://gemini-3.1-flash-lite", "Gemini 3.1 Flash-Lite"],
    ["qwen2.5-coder:7b", "Qwen2.5 Coder 7B · Boumster"],
    ["gemma3:1b", "Gemma 3 1B"],
    ["openrouter://mistralai/mistral-small-3.2-24b-instruct", "Mistral Small 3.2"],
    ["numes-btc://mistralai/mistral-small-24b-instruct-2501", "Mistral Small 24B (2501)"],
    ["numes-btc://meta-llama/llama-3.1-8b-instruct", "Llama 3.1 8B Instruct"],
    ["numes://deepseek/deepseek-v4.1-flash:free", "DeepSeek V4.1 Flash"]
  ]);
  const modelName = r => modelNames.get(r.model) || r.model;
  const providerName = r => ({cheaperinference:"Cheaper Inference", ollama:"Ollama", openrouter:"OpenRouter", numes:"Numes", "numes-btc":"Numes (BTC)"})[r.provider] || r.provider;
  const balanceFor = row => balances.find(b => b.id === row.credit);
  const capacity = (b, row) => !b || b.pending || b.assignment || !row.enabled ? 0 :
    research(row) ? Number(row.price === 1 && row.max_tender === 100000 && b.largest > 0 && b.largest <= row.max_tender) :
    row.metered ? (b.funding || b.largest > row.max_tender ? 0 : Math.min(b.largest, row.max_charge, 10000)) :
    row.price === 2 ? Math.min(3, b.pairs || 0) :
      Math.min(6, row.max_tender ? (b.fixed_available ?? b.available) : b.singles);
  function pricing(row) {
    const format = n => n.toLocaleString("en-US", {maximumFractionDigits:6});
    if (row.image) {
      if (row.output_format === "svg") {
        const rate = row.output_per_million === 100000 ? "1 Inference Credit per 10 SVG tokens" :
          format(row.output_per_million) + " Inference Credits per million SVG tokens";
        return rate + " · Rounded up · Free input · Up to " + format(row.max_charge) + " Inference Credits per design";
      }
      if (row.price) return format(row.price) + " Inference Credits per image";
      return format(row.output_per_million / row.denominator) +
        " Inference Credits per output token · Free input · Up to " + format(row.max_charge) + " Inference Credits per image";
    }
    if (row.pricing === "metered-v1") return "1 credit per input or output token";
    const input = row.input_per_million, output = row.output_per_million;
    if (row.model === "qwen2.5-coder:7b" && input === 0 && output === 500000)
      return "Free input · 1 credit per 2 output tokens, rounded up per answer";
    if (input === 0) return "Free input · " + format(output / 1000000) + (output === 1000000 ? " credit" : " credits") + " per output token";
    return format(input) + " uncached input / " + format(row.cached_input_per_million) +
      " cached input / " + format(output) + " output credits per million tokens";
  }
  const mistralRoute = "metered-openrouter-mistral-small";
  let meteredOffers = [], rateRequest = 0;
  async function loadMetered() {
    if (unified() || el("funding").dataset?.metered !== "yes") return;
    const current = ++rateRequest;
    const names = ["qwen", "mistral", "local"];
    const offers = await Promise.allSettled(names.map(async name => {
      const response = await fetch(api + "/" + name, {cache:"no-store", headers:{"X-Taskwell-Pricing":"metered-v2"}});
      if (!response.ok) throw Error();
      return response.json();
    }));
    if (current !== rateRequest || stopped) return;
    meteredOffers = offers.filter(o => o.status === "fulfilled").map(o => o.value);
    const missing = ["Qwen", "Mistral", "Local Wizard"].filter((_, i) => offers[i].status === "rejected");
    el("meterStatus").textContent = missing.length ? missing.join(" and ") + " rates unavailable. Refresh rates to check again." : "";
    choices();
  }
  const unified = () => el("funding").dataset?.unified === "yes";
  const meteredOnly = () => el("funding").dataset?.metered === "yes";
  const eligible = () => (meteredOnly() ? meteredOffers : snapshot?.offers || [])
    .filter(r => capacity(balanceFor(r), r));
  // Presentation presets only. Routes, credit identities and prices stay server-verified.
  const wizards = [
    {id:"web", name:"Web App Wizard", model:"openrouter://qwen/qwen3-coder",
      routes:["metered-openrouter-qwen3-coder"],
      instruction:"Build a responsive web app. Return one complete, self-contained HTML file with inline CSS and JavaScript.",
      example:"Create a savings calculator with a monthly contribution slider."},
    {id:"game", name:"Game Wizard", model:"openrouter://qwen/qwen3-coder",
      routes:["metered-openrouter-qwen3-coder"],
      instruction:"Build a playable game with clear controls and a restart button. Return one self-contained HTML file with inline CSS and JavaScript.",
      example:"Make a colourful matching game with a timer and a score."},
    {id:"local", name:"Local Wizard", model:"qwen2.5-coder:7b",
      routes:["metered-boumster-qwen25-coder-7b"],
      instruction:"Give a complete, practical answer. For a web page, return one self-contained HTML file with inline CSS and JavaScript and no external dependencies.",
      example:"Explain how to remove duplicates from a list in Python."},
    {id:"recipe", name:"Recipe Wizard", model:"openrouter://mistralai/mistral-small-3.2-24b-instruct",
      routes:[mistralRoute],
      instruction:"Make a Markdown recipe card with servings, prep and cook times, measured ingredients, numbered steps and substitutions. Respect dietary restrictions.",
      example:"I have rice, mushrooms and spinach. Make a vegetarian dinner for two in 30 minutes."},
    {id:"research", name:"Market Research Wizard", model:sonar,
      routes:["inference-sonar-pro"],
      instruction:"Compare competitors, pricing, customers and opportunities. Cite sources and flag gaps.",
      example:"Who sells prepaid AI tools to Canadian schools and what do they charge?"},
    {id:"writing", name:"Writing Wizard", model:"openrouter://openai/gpt-4.1-nano",
      routes:["cmu-00edb0f368474cc2"], instruction:"Write clearly for the intended audience.",
      example:"Draft a newsletter for the school fundraiser."},
    {id:"compare", name:"Comparison Wizard", model:"openrouter://google/gemini-2.5-flash-lite",
      routes:["imagineif-gemini"], instruction:"Compare the options, trade-offs and assumptions.",
      example:"Compare a weekly and monthly newsletter."},
    {id:"outline", name:"Outline Wizard", model:"numes-btc://mistralai/mistral-small-24b-instruct-2501",
      routes:["inference-numes-mistral-24b"], instruction:"Give a clear outline with headings and supporting points.",
      example:"Outline a presentation about community gardens."},
    {id:"checklist", name:"Checklist Wizard", model:"numes-btc://meta-llama/llama-3.1-8b-instruct",
      routes:["inference-numes-llama-8b"], instruction:"Make a concise, ordered checklist.",
      example:"Help me prepare for a weekend camping trip."},
    {id:"plan", name:"Planning Wizard", model:"openrouter://mistralai/mistral-small-3.2-24b-instruct",
      routes:[mistralRoute,"inference-mistral","cmu-0021d2d6267eec95"],
      instruction:"Create a practical plan with a timeline, responsibilities and a checklist. State any assumptions.",
      example:"Plan a community barbecue for 50 people."},
    {id:"ideas", name:"Ideas Wizard", model:"gemma3:1b",
      routes:["imagineif-gemma","cmu-00e2540cd47e5c91","cmu-000051c14ceac8ee","cmu-0026af866936b7f9"],
      instruction:"Suggest three distinct ideas and a practical first step for each.",
      example:"How could a neighbourhood library attract more visitors?"}
  ];
  function sessionWizards(rows, verified = false) {
    const options = presets(rows).map(p => p.wizard);
    for (const row of rows) {
      if (verified && ((row.model === museModel && row.route === "metered-cheaperinference-muse-spark-1-3") ||
          (row.model === healthModel && row.route === "metered-openrouter-lingsante-3-1-air-vl")))
        options.push({id:"health", name:"Health and Wellness Wizard", model:row.model,
          instruction:"Explain general wellness in plain language. Use educational examples only. Do not diagnose or prescribe.",
          example:"Compare the daily step counts in this sample chart and suggest a simple way to build a walking habit."});
      if (row.model === "qwen3:8b" && ["metered-boumster-qwen3-8b-coding",
          "metered-boumster-qwen3-8b-secondary"].includes(row.route))
        options.push({...wizards.find(w => w.id === "local"), model:row.model});
      if (row.model === "openrouter://anthropic/claude-sonnet-4.6" &&
          row.route === "metered-openrouter-claude-sonnet-4-6")
        options.push({id:"strategy", name:"Strategy Wizard", model:row.model,
          instruction:"Give a clear assessment, explain the trade-offs and recommend practical next steps.",
          example:"Review my pilot proposal and identify the most important risks."});
      if (row.model === "gemini://gemini-3.1-flash-lite" && row.route === "metered-gemini-3-1-flash-lite")
        options.push({id:"gemini", name:"Gemini Wizard", model:row.model,
          instruction:"Give a complete, practical answer. For a web page, return one self-contained HTML file."});
    }
    if (verified && rows.length === 1 && !options.length) {
      const {model} = rows[0];
      options.push({id:"general/" + model, name:"General Wizard · " + model, model,
        instruction:"Give a clear, practical answer to the request."});
    }
    return options;
  }
  function sessionProgress(job) {
    if (!job) return "Checking your saved work…";
    let title = job.title || "";
    const vector = job.model === "cheaperinference://recraft-v4";
    const image = vector || job.model === "openrouter://openai/gpt-image-2";
    // New text requests include Wizard guidance. Revisions store their Wizard separately.
    const preset = !image && !job.revision && job.model && job.route &&
      sessionWizards([job], true).find(w => title.endsWith(" " + w.instruction));
    if (preset) title = title.slice(0, -preset.instruction.length - 1);
    const name = job.wizard || preset?.name || (vector ? "Graphic Design Wizard" : image ? "Image Wizard" : "");
    const model = modelName(job);
    const label = [name, model && !name.includes(model) && model].filter(Boolean).join(" · ");
    const action = job.revision ? "Revising" : image ? "Creating your image" : "Working on";
    const chars = Array.from(title.trim());
    const excerpt = chars.length > 100 ? chars.slice(0, 99).join("").trimEnd() + "…" : chars.join("");
    return (label ? label + " — " : "") + (excerpt ? action + " “" + excerpt + "”" : "Working…");
  }

  function presets(rows) {
    return wizards.flatMap(w => rows.filter(r => w.model === r.model && w.routes.includes(r.route))
      .map(row => ({row, wizard:w, value:["wizard",w.id,row.route,row.credit].join("/")})));
  }
  function selection() {
    const rows = eligible(), value = el("funding").value;
    return presets(rows).find(p => p.value === value) || {};
  }
  const instructionLimit = model => model === "qwen2.5-coder:7b" ? 1000 : 2000;
  const taskLimit = (row, wizard) => row?.metered || !row ? instructionLimit(row?.model) : 320 - guidance(wizard).length;
  const cleanText = value => value.trim().replace(/\s+/g, " ");
  function countText(input, label, limit) {
    const count = [...cleanText(input.value || "")].length;
    label.textContent = count > limit ? "Shorten by " + (count - limit) + " characters to continue." :
      count + " of " + limit.toLocaleString("en-US") + " characters used";
  }
  const guidance = wizard => wizard ? " " + wizard.instruction : "";

  function wizardTerms(b, row) {
    let cap = capacity(b, row);
    // With free input, even the longest possible reply has a known maximum price.
    if (row.pricing === "metered-v2" && row.input_per_million === 0) {
      cap = Math.min(cap, Math.ceil(row.output_limit * row.output_per_million / 1000000));
    }
    return {cap, mode: "standard"};
  }

  function workingRisk(b, row, wizard) {
    return pricing(row) + ". Clear402 receives your " +
      b.largest.toLocaleString("en-US") + "-credit token and returns unused credits as change. " +
      "Keep secrets out of your instructions." + (wizard.id === "recipe" ? " Check ingredients for allergens." : "");
  }

  function budget(reset) {
    const {row, wizard} = selection();
    const task = el("task");
    task.placeholder = wizard?.example || "Describe the result you want.";
    const guide = el("wizardGuide");
    guide.hidden = !wizard;
    guide.replaceChildren();
    if (wizard) {
      const b = balanceFor(row);
      guide.append(node("strong", wizard.name),
        ...(wizard.id === "local" ? [node("p", "Runs on Boumster via Clear402. Best for focused questions and small coding tasks.")] : []),
        node("p", b.name + " · " + b.available.toLocaleString("en-US") + " available"),
        node("p", row.metered ? "Up to " + wizardTerms(b, row).cap.toLocaleString("en-US") + " credits for this Taskwell" :
          "Fixed price · " + (research(row) ? "1 Inference Credit per sourced report" :
            row.price + (row.price === 1 ? " credit per call" : " credits per call"))),
        node("p", "Included in your request — " + wizard.instruction));
    }
    const limit = taskLimit(row, wizard);
    task.oninput = () => countText(task, el("taskLimit"), limit);
    task.oninput();
    el("budget").hidden = !row;
    el("run").disabled = busy || !row || stopped;
    if (!row) return;
    const b = balanceFor(row);
    const cap = capacity(b, row);
    el("fixedCap").hidden = !!row.metered;
    if (row.metered) {
      el("risk").textContent = workingRisk(b, row, wizard);
      return;
    }
    if (research(row)) {
      el("fixedCap").hidden = true;
      el("risk").textContent = "One web search report through Perplexity via OpenRouter. Clear402 receives one token worth up to " +
        b.largest.toLocaleString("en-US") + " credits and returns change. Only 1 credit is charged. Keep private details out of searches.";
      return;
    }
    const price = row.price;
    const prior = Number(el("cap").value) / price;
    el("cap").replaceChildren(...Array.from({length:cap}, (_, i) =>
      new Option((i+1)*price + " · " + ["Direct answer","Draft and answer","Plan, draft and answer"][Math.min(i,2)], (i+1)*price)));
    el("cap").value = price * Math.min(cap, reset || !prior ? 3 : prior);
    el("risk").textContent = b.available + " available · " + (price === 1 ? "1 credit" : price + " credits") + " per call via " + providerName(row) +
      ". The model receives your instructions and drafts. " +
      (row.max_tender ? "Clear402 receives whole tokens of up to " + (b.fixed_largest ?? b.largest) +
        " credits and returns change. Taskwell refreshes change through Clear402." : "Each call uses one exact token.") +
      " Work continues after you close the page. Keep secrets out of your instructions.";
  }

  function choices() {
    if (unified() || document.body?.dataset?.recoveryOnly) return;
    const rows = eligible();
    const key = JSON.stringify([rows.map(r => [r, balanceFor(r).version]), !!snapshot]);
    const picker = el("funding");
    const profiles = presets(rows);
    picker.disabled = busy || !profiles.length;
    el("run").disabled = busy || stopped || !selection().row;
    if (key === previousOptions) return;
    previousOptions = key;
    const prior = picker.value;
    picker.replaceChildren(new Option(profiles.length ? "Choose a wizard" :
      meteredOnly() || snapshot ? "No funded wizards available" : "Rates unavailable", ""),
      ...profiles.map(({row, wizard, value}) => new Option(wizard.name + " · " + balanceFor(row).name, value)));
    picker.value = profiles.some(p => p.value === prior) ? prior : "";
    budget(false);
  }

  function reportText(report, answer) {
    if (report.model !== sonar) return node("pre", answer);
    const split = answer.lastIndexOf("\n\nSources\n");
    if (split < 0) return node("pre", answer);
    const content = node("div", "");
    content.append(node("pre", answer.slice(0, split)), node("strong", "Sources"));
    for (const line of answer.slice(split + 10).split("\n")) {
      const match = line.match(/^\[(\d+)\] (https:\/\/[^\s\\]+)$/);
      if (!match) continue;
      let url;
      try { url = new URL(match[2]); } catch { continue; }
      if (url.username || url.password || url.port || url.protocol !== "https:") continue;
      const link = node("a", "[" + match[1] + "] " + url.hostname + url.pathname);
      link.href = url.href;
      link.rel = "noopener noreferrer";
      link.target = "_blank";
      const item = node("p", "");
      item.append(link);
      content.append(item);
    }
    return content;
  }

  // Construct a restricted document with text nodes, never model-supplied HTML.
  const reportTags = new Set("p h1 h2 h3 h4 h5 h6 strong em s code pre blockquote ul ol li hr br table thead tbody tr th td a".split(" "));
  function formattedPart(item) {
    if (typeof item === "string") return document.createTextNode(item);
    if (!reportTags.has(item.tag)) throw Error();
    const part = node(item.tag, "");
    if (item.tag === "a") {
      const url = new URL(item.href);
      if (url.protocol !== "https:" || url.username || url.password || url.port) throw Error();
      part.href = url.href;
      part.target = "_blank";
      part.rel = "noopener noreferrer";
    }
    for (const child of item.children) part.append(formattedPart(child));
    return part;
  }

  // Never compare numeric balances across different credit identities.
  // The order of asynchronous discovery must not determine who pays.
  function preferred(options) {
    const first = options.find(w => w.original) || options.find(w => w.preferred) ||
      options.find(w => w.managed) || options.find(w => w.working) || options[0];
    if (!first?.identity || first.working) return first;
    // Preserve the preferred credit and source when it can cover the full
    // allowance. Otherwise maximize usable headroom within that credit only.
    const capacity = w => Math.min(w.available, w.terms.ceiling ?? w.terms.price ?? w.terms.max_charge);
    return options.reduce((best, w) => !w.working && w.identity === first.identity &&
      capacity(w) > capacity(best) ? w : best, first);
  }

  const wizardGroup = w => JSON.stringify([w.id, w.model, w.terms.provider]);
  function wizardLabelFor(w) {
    return w.name + (w.name.includes(w.model) ? "" : " · " + modelName(w));
  }

  // Keep the new-task picker independent. Saved DOM controls contain only local
  // option numbers and display labels, never API keys or managed handles.
  function healthUpload(container, model, revision = false) {
    const muse = model === museModel;
    const input = node("input", "");
    input.type = "file";
    input.accept = "image/png,image/jpeg,application/pdf,.pdf";
    const label = node("label", "Attach one sample · PDF, PNG or JPEG (optional)");
    label.append(input);
    const remove = node("button", "Remove file");
    const review = node("div", "");
    review.className = "pdf-review";
    let controller;
    input.isPdf = file => file?.type === "application/pdf" || /\.pdf$/i.test(file?.name || "");
    remove.type = "button";
    remove.className = "secondary";
    remove.hidden = true;
    input.onchange = async () => {
      controller?.abort();
      input.reviewed = null;
      const file = input.files?.[0];
      remove.hidden = !file;
      review.hidden = !input.isPdf(file);
      review.replaceChildren();
      if (review.hidden) return;
      if (!file.size || file.size > 10 * 1024 * 1024) {
        review.textContent = "Choose a nonempty PDF up to 10 MiB.";
        return;
      }
      controller = new AbortController();
      const {signal} = controller;
      const panel = node("div", "Reading PDF on this device…");
      review.append(panel);
      try {
        const pdf = await import("/pdf-review.mjs");
        if (signal.aborted) return;
        const selection = await pdf.review(file, panel, signal);
        if (!signal.aborted && selection) input.reviewed = () => input.files[0] === file && selection();
      } catch {
        if (!signal.aborted) panel.textContent = "Cannot open this PDF locally. Try a current browser or remove the file.";
      }
    };
    review.hidden = true;
    remove.onclick = () => { input.value = ""; input.onchange(); };
    const guidance = node("a", (muse ? "Muse Spark" : "LingSante") + " uses, limits and privacy ↗");
    guidance.href = "/model-disclaimer#" + (muse ? "muse" : "lingsante");
    guidance.target = "_blank";
    guidance.rel = "noopener noreferrer";
    container.append(node("p", "For general education only. Use synthetic examples. " + (muse ? "Cheaper Inference" : "OpenRouter") + " and its provider receive the text and any image, including metadata. Leave out personal health information."), label, remove,
      node("small", "PDFs up to 10 MiB and 12 pages open locally. Review the text or one page image before sending. Images fit within 1,024 pixels per side and 2 MiB."), review,
      node("small", (revision ? "Attach the image again if needed. " : "") +
        "When you send an image, Taskwell stores it for sharing and PDF downloads. Deleting this version also deletes its stored image."), guidance);
    return input;
  }

  function revisionPicker(container, saved, store, sessions = []) {
    const working = unified() || saved.image ? [] : presets(meteredOffers.filter(row => capacity(balanceFor(row), row) && !balanceFor(row).deposit))
      .map(({wizard, row}) => {
        const b = balanceFor(row);
        return {...wizard, terms:row, working:true, original:store === b.id,
          funding:b.name + " · " + b.available.toLocaleString() + (api === "/testdrive" ? " · Test Drive" : " · Working balance"),
          details:pricing(row) + ". Up to " + wizardTerms(b, row).cap.toLocaleString() + " " + b.name + ".",
          current:() => meteredOffers.some(o => o.credit === row.credit && o.route === row.route &&
            o.model === row.model && o.rate_version === row.rate_version && o.enabled)};
      });
    // Local indices only. Session choices never carry the API key into report controls.
    const profiles = [...sessions, ...working].map((w, i) => ({...w, slot:String(i)}));
    const wizard = node("select", ""), balance = node("select", ""), details = node("p", "");
    const wizardLabel = node("label", "Wizard and model");
    const balanceLabel = node("details", "");
    const pay = node("label", "Pay with");
    pay.append(balance);
    wizardLabel.append(wizard);
    balanceLabel.append(node("summary", "Change credits"), pay);
    const attachment = node("div", "");
    container.replaceChildren(wizardLabel, balanceLabel, details, attachment);
    const group = wizardGroup;
    const groups = [...new Set(profiles.map(group))];
    const options = groups.map((key, index) => {
      const w = profiles.find(p => group(p) === key);
      return new Option(wizardLabelFor(w) + " · " + w.terms.provider, String(index));
    });
    wizard.replaceChildren(new Option("Choose a Wizard and model", ""), ...options);
    const prior = profiles.filter(w => w.original && w.model === saved.model &&
      (!saved.provider || saved.provider === w.terms.provider));
    const original = prior.find(w => saved.wizard ? saved.wizard === w.name :
      saved.title.endsWith(" " + w.instruction)) || (prior.length === 1 ? prior[0] : null);
    wizard.value = original ? String(groups.indexOf(group(original))) : "";
    const choices = () => profiles.filter(w => group(w) === groups[wizard.value]);
    const selection = () => choices().find(w => w.slot === balance.value && w.current());
    balance.onchange = () => {
      const w = selection();
      attachment.replaceChildren();
      if (w?.id === "health") w.upload = healthUpload(attachment, w.model, true);
      details.textContent = w ? w.funding + " · " + w.details + " " + w.instruction :
        !groups.length ? "No funded Wizards available. Check your balance and refresh rates." :
        "Choose a funded Wizard and model.";
    };
    wizard.onchange = () => {
      const eligible = choices().filter(w => w.current());
      balanceLabel.hidden = eligible.length < 2;
      balanceLabel.open = false;
      balance.replaceChildren(...eligible.map(w => new Option(w.funding, w.slot)));
      balance.value = preferred(eligible)?.slot ?? "";
      balance.disabled = !eligible.length;
      balance.onchange();
    };
    wizard.onchange();
    return selection;
  }

  function revisionAction(report, credit, saved) {
    const box = node("div", "");
    box.className = "revision";
    const start = node("button", "Continue Taskwell");
    const panel = node("div", "");
    const label = node("label", saved.image ? "Edit the full image description" : "What would you like to change?");
    const input = node("textarea", "");
    input.rows = 3;
    const options = node("div", "");
    let revisionChoice;
    let limit = 2000;
    input.placeholder = "Describe your changes.";
    const count = node("small", "");
    input.oninput = () => countText(input, count, limit);
    input.oninput();
    label.append(input, count);
    const send = node("button", "Review changes");
    const cancel = node("button", "Cancel");
    cancel.className = "secondary";
    const feedback = node("p", "");
    feedback.role = "status";
    panel.hidden = true;
    panel.append(options);
    panel.append(label, node("p", saved.image ?
      "This generates a new image using only your revised description. The composition may change. The earlier version stays in history." :
      "The model will receive this version and the original instructions if still saved. The new version will be saved separately."), send, cancel);
    box.append(start, panel, feedback);
    report.append(box);
    start.onclick = () => {
      if (busy || stopped) return;
      const picker = window.sessionWork?.revisionPicker || revisionPicker;
      if (saved.image) input.value = saved.title;
      revisionChoice = picker(options, saved, credit);
      options.onchange = () => {
        const option = revisionChoice();
        limit = saved.image ? 1500 : option?.working ? instructionLimit(option.model) : 2000;
        input.oninput();
      };
      options.onchange();
      start.hidden = true;
      panel.hidden = false;
      options.querySelector?.("select")?.focus();
    };
    cancel.onclick = () => {
      panel.hidden = true;
      input.value = feedback.textContent = "";
      input.oninput();
      start.hidden = false;
      start.focus();
    };
    send.onclick = async () => {
      if (busy || stopped) return;
      const option = revisionChoice();
      if (!option) {
        feedback.textContent = "Choose a funded Wizard. If rates changed, reopen Continue Taskwell.";
        return;
      }
      const title = input.value.trim().replace(/\s+/g, " ");
      if (!title || [...title].length > limit || /cashu[ab]|(?:sk|rk)-[a-f0-9]{64}/i.test(title)) {
        feedback.textContent = "Describe your change without including a Credit Key.";
        return;
      }
      if (!option.working) {
        if (await window.sessionWork.start(title, saved.id, feedback, revisionChoice, credit)) {
          panel.hidden = true;
          start.hidden = false;
          input.value = "";
        }
        return;
      }
      const row = option.terms, b = balanceFor(row);
      if (!b || b.deposit || !capacity(b, row)) {
        feedback.textContent = "Finish pending activity or add credits before continuing.";
        return;
      }
      const data = {op:"meter", credit:b.id, version:b.version, route:row.route, parent:saved.id,
        parent_store:credit, wizard:option.name, instruction:option.instruction,
        title, rate_version:row.rate_version, ...wizardTerms(b, row)};
      const terms = "Send this version and the original instructions (if saved) to " + option.name +
        " using " + modelName(row) + " via " + providerName(row) + "?\n" + pricing(row) +
        "\nClear402 receives your " +
        b.largest.toLocaleString("en-US") + "-credit token and returns change.";
      if (!confirm("Continue “" + shortTitle(saved) + "”\n" + title + "\n\n" + terms +
          "\nSpend up to " + data.cap.toLocaleString("en-US") + " " + b.name + " on this revision?")) return;
      feedback.textContent = "Submitting revision…";
      send.disabled = cancel.disabled = input.disabled = true;
      try {
        await submitPurchase(data, b, feedback);
        if (!stopped && !feedback.textContent) {
          panel.hidden = true;
          input.value = "";
          start.hidden = false;
        }
      } finally {
        send.disabled = cancel.disabled = input.disabled = false;
      }
    };
  }

  function shareAction(report, credit, saved) {
    if (saved.image && Date.now() >= saved.image.expires_at * 1000) return;
    const box = node("details", "");
    box.className = "share-control";
    const title = node("summary", "Share Taskwell");
    const note = node("p", "Anyone with this link can view and copy this version’s final result without signing in. Check it for private information first. Your instructions, other versions and account details stay private.");
    const field = node("label", "Share link");
    const url = node("input", "");
    url.readOnly = true;
    url.type = "text";
    url.onclick = () => url.select();
    field.append(url);
    const actions = node("div", "");
    actions.className = "report-actions";
    if (saved.attachment) note.textContent = "Anyone with this link can view and copy the attached image and answer. Check both for private details, including faces and labels. Revoking the link cannot remove saved copies.";
    const create = node("button", saved.attachment ? "Share image and answer" : "Create share link");
    const copy = node("button", "Copy link");
    const revoke = node("button", "Revoke share");
    revoke.className = "secondary";
    for (const button of [create, copy, revoke]) button.type = "button";
    const feedback = node("p", "");
    feedback.role = "status";
    actions.append(create, copy, revoke);
    box.append(title, note, field, actions, feedback);
    report.append(box);
    let waiting = false;
    function display(link, ready) {
      url.value = link || "";
      field.hidden = copy.hidden = revoke.hidden = !link;
      create.hidden = !ready || !!link;
      title.textContent = link ? "Share Taskwell · Link active" : "Share Taskwell";
    }
    display(null, false);
    async function manage(op) {
      if (waiting || stopped) return;
      waiting = true;
      for (const button of [create, copy, revoke]) button.disabled = true;
      feedback.textContent = op === "status" ? "Checking link…" : "Updating link…";
      try {
        const response = await fetch("/balances/shares/" + encodeURIComponent(credit) + "/" +
          encodeURIComponent(saved.id) + "/" + op, {
          method:"POST", redirect:"error", cache:"no-store",
          headers:{"Content-Type":"application/json","X-Taskwell-CSRF":csrf}, body:"{}"
        });
        if (!response.ok) throw Error();
        const data = await response.json();
        display(data.url, true);
        feedback.textContent = op === "revoke" ? "Link revoked. Copies already saved by recipients remain available to them." :
          data.expires ? "Image access ends " + new Date(data.expires * 1000).toLocaleString() + "." :
          "Access ends when you revoke the link or this version leaves your saved history.";
      } catch {
        display(null, false);
        feedback.textContent = "Link status unconfirmed. Close and reopen Share Taskwell to check.";
      } finally {
        waiting = false;
        for (const button of [create, copy, revoke]) button.disabled = false;
      }
    }
    box.ontoggle = () => { if (box.open) manage("status"); };
    create.onclick = () => manage(saved.attachment ? "create-with-image" : "create");
    revoke.onclick = () => manage("revoke");
    copy.onclick = async () => {
      const link = url.value;
      if (!link || waiting) return;
      try {
        await navigator.clipboard.writeText(link);
        if (url.value === link) feedback.textContent = "Link copied.";
      } catch {
        if (url.value !== link) return;
        url.focus();
        url.select();
        feedback.textContent = "Copy the selected link to share this version.";
      }
    };
  }

  function deleteAction(report, credit, id) {
    const box = node("div", "");
    box.className = "delete-taskwell";
    const start = node("button", "Delete Taskwell");
    const panel = node("div", "");
    const cancel = node("button", "Keep Taskwell");
    const remove = node("button", "Delete permanently");
    const feedback = node("p", "");
    for (const button of [start, cancel, remove]) button.type = "button";
    cancel.className = "secondary";
    panel.hidden = true;
    panel.append(node("p", "Delete this Taskwell, including its instructions, drafts and result? Other saved versions and credit charges will remain. This cannot be undone."), cancel, remove);
    box.append(start, panel, feedback);
    report.append(box);
    start.onclick = () => {
      if (busy || stopped) return;
      start.hidden = true;
      panel.hidden = false;
      cancel.focus();
    };
    cancel.onclick = () => {
      panel.hidden = true;
      feedback.textContent = "";
      start.hidden = false;
      start.focus();
    };
    remove.onclick = async () => {
      if (busy || stopped || panel.hidden) return;
      if (credit === "session") return window.sessionWork.remove(id, feedback);
      const b = balances.find(row => row.id === credit);
      if (!b?.reports.some(r => r.id === id && r.status === "complete")) return;
      if (b.assignment || b.funding || b.pending || b.deposit) {
        feedback.textContent = "Finish the pending activity for this balance before deleting.";
        return;
      }
      busy = cancel.disabled = remove.disabled = true;
      feedback.textContent = "Deleting…";
      try {
        const result = await request({op:"delete-report", credit, version:b.version, id});
        if (result.balance.id !== credit || result.balance.reports.some(r => r.id === id)) throw Error();
        balances = balances.map(row => row.id === credit ? result.balance : row);
        busy = false;
        render(el("credit").value, true);
        el("workStatus").textContent = "Taskwell deleted. Spending history retained.";
      } catch {
        feedback.textContent = "Deletion could not be confirmed. Reload to check your saved Taskwells.";
      } finally {
        busy = cancel.disabled = remove.disabled = false;
      }
    };
  }

  function pdfLink(credit, id) {
    const download = node("a", "Download PDF");
    download.href = api + "/reports/" + encodeURIComponent(credit) + "/" + encodeURIComponent(id) + "/pdf";
    download.download = "taskwell-report.pdf";
    return download;
  }

  function reportActions(report, credit, id, details, original) {
    const path = api + "/reports/" + encodeURIComponent(credit) + "/" + encodeURIComponent(id) + "/";
    const buttons = node("div", "");
    buttons.className = "report-actions";
    const download = pdfLink(credit, id);
    const toggle = node("button", "Show Markdown");
    toggle.type = "button";
    toggle.className = "secondary";
    toggle.hidden = true;
    buttons.append(download, toggle);
    report.append(buttons);
    const view = node("div", "");
    view.className = "formatted-answer";
    view.hidden = true;
    details.append(view);
    let loaded = false;
    report.ontoggle = async () => {
      if (!report.open || loaded) return;
      loaded = true;
      try {
        const response = await fetch(path + "formatted", {cache:"no-store"});
        if (!response.ok) throw Error();
        const parts = await response.json();
        if (!parts.length) throw Error();
        for (const item of parts) view.append(formattedPart(item));
        original.hidden = true;
        view.hidden = toggle.hidden = false;
        toggle.onclick = () => {
          view.hidden = !view.hidden;
          original.hidden = !view.hidden;
          toggle.textContent = view.hidden ? "Show formatted" : "Show Markdown";
          details.open = true;
        };
      } catch {
        loaded = false;
        toggle.hidden = true;
        view.replaceChildren();
        original.hidden = false;
      }
    };
  }

  const number = value => value.toLocaleString("en-US");
  const timestamp = ms => new Date(ms).toLocaleString(undefined, {
    dateStyle:"medium", timeStyle:"short", timeZone:"UTC"
  }) + " UTC";

  function shortTitle(job) {
    const preset = wizards.find(w => w.model === job.model && job.title.endsWith(guidance(w)));
    return preset ? job.title.slice(0, -guidance(preset).length) : job.title;
  }

  function spendingHistory() {
    const section = el("spending");
    if (!section || api === "/testdrive" || !balances.length) return;
    const picker = el("historyCredit");
    const current = balances.find(b => b.id === picker.value) ||
      balances.find(b => b.charges?.length) || balances.find(b => b.spent) || balances.find(b => b.available) || balances[0];
    const key = JSON.stringify([current.id, balances.map(b => [b.id, b.version])]);
    if (section.dataset?.historyKey === key) return;
    if (section.dataset) section.dataset.historyKey = key;
    picker.replaceChildren(...balances.map(b => {
      const option = node("option", b.name + " · " + number(b.spent || 0) + " spent");
      option.value = b.id;
      return option;
    }));
    picker.value = current.id;
    picker.onchange = spendingHistory;
    section.hidden = false;
    const monthly = current.monthly || {};
    const month = new Date().toISOString().slice(0, 7);
    const prior = (current.spent || 0) - Object.values(monthly).reduce((a,b) => a+b, 0);
    function total(label, amount) {
      const item = node("div", label);
      item.append(node("strong", number(amount)));
      return item;
    }
    el("historyTotals").replaceChildren(total("This month · UTC", monthly[month] || 0),
      total("All time", current.spent || 0));
    const months = el("months");
    months.replaceChildren();
    const entries = Object.entries(monthly).sort(([a],[b]) => b.localeCompare(a));
    for (const [date, amount] of entries) {
      const label = new Date(date + "-01T00:00:00Z").toLocaleString(undefined,
        {month:"long", year:"numeric", timeZone:"UTC"});
      months.append(total(label, amount));
    }
    if (prior > 0) months.append(total("Earlier spending · dates unavailable", prior));
    el("monthHistory").hidden = !current.spent;
    const list = el("charges");
    list.replaceChildren();
    const reports = new Map((current.reports || []).map(r => [r.id, r]));
    if (current.assignment) reports.set(current.assignment.id, current.assignment);
    function line(task, amount, date) {
      const item = node("div", "");
      const title = task.title ? shortTitle(task) : modelName(task);
      item.append(node("b", title), node("strong", number(amount) + (amount === 1 ? " credit" : " credits")),
        node("div", date + (task.title ? " · " + modelName(task) : "")));
      list.append(item);
    }
    for (const charge of current.charges || []) {
      line(reports.get(charge.task) || charge, charge.amount, timestamp(charge.at));
    }
    if (prior > 0) {
      list.append(node("p", number(prior) + " spent before dated history. Older saved results show totals per Taskwell."));
      for (const report of current.reports || []) {
        if (!report.finished_at && report.charged) line(report, report.charged, "Date unavailable");
      }
    }
    if (!current.spent) list.append(node("p", "No confirmed charges for this credit type."));
  }

  function describe(job, b) {
    const info = node("span", (job.finished_at ? timestamp(job.finished_at) + " · " : "") + modelName(job) + " · " + providerName(job) + " · " + (job.mode === "session" ? (job.name || "Inference Credits") : b.name) +
      (job.mode === "session" ? "" : job.mode && job.phase === "pay" ? " · Charge unconfirmed" :
        " · " + job.charged + " of " + job.cap + (job.cap === 1 ? " credit spent" : " credits spent")));
    info.className = "meta";
    return info;
  }

  // Only offer a runnable document for a completed final answer. Never parse
  // generated markup in the signed-in page, even for format detection.
  function htmlDocument(answer) {
    const source = answer.trim();
    const complete = text => /^(?:<!doctype\s+html\s*>\s*)?<html(?:\s|>)/i.test(text)
      && /<\/html\s*>$/i.test(text);
    if (complete(source)) return source;
    const blocks = [...source.matchAll(/^\x60{3}(?:html)?[ \t]*\r?\n([\s\S]*?)^\x60{3}[ \t]*\r?$/gim)]
      .map(match => match[1].trim()).filter(complete);
    return blocks.length === 1 ? blocks[0] : null;
  }

  let preview;
  function openPreview(source) {
    preview?.close();
    const dialog = node("dialog", "");
    preview = dialog;
    dialog.className = "html-preview";
    dialog.setAttribute("aria-label", "HTML preview");
    const bar = node("div", "");
    const close = node("button", "Close preview");
    close.type = "button";
    close.onclick = () => dialog.close();
    bar.append(node("strong", "Generated HTML · Preview"), close);
    const frame = node("iframe", "");
    frame.title = "Sandboxed HTML preview";
    frame.setAttribute("sandbox", "allow-scripts");
    frame.referrerPolicy = "no-referrer";
    frame.addEventListener("load", () => {
      // Opaque frames require "*". Address only this newly created frame.
      frame.contentWindow?.postMessage(source, "*");
    }, {once:true});
    frame.src = "/html-preview";
    dialog.append(bar, node("p", "External resources are blocked. Do not enter passwords or payment details."), frame);
    dialog.addEventListener("close", () => {
      dialog.remove();
      if (preview === dialog) preview = null;
    }, {once:true});
    document.body.append(dialog);
    dialog.showModal();
  }

  function htmlActions(report, source) {
    const buttons = node("div", "");
    buttons.className = "html-actions";
    const message = node("small", "");
    message.setAttribute("role", "status");
    function action(label, handler) {
      const button = node("button", label);
      button.type = "button";
      if (buttons.children.length) button.className = "secondary";
      button.onclick = handler;
      buttons.append(button);
    }
    action("Preview", () => openPreview(source));
    action("Download HTML", () => {
      const url = URL.createObjectURL(new Blob([source], {type:"text/html;charset=utf-8"}));
      const link = document.createElement("a");
      link.href = url;
      link.download = "index.html";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    });
    action("Copy Code", async () => {
      try {
        await navigator.clipboard.writeText(source);
        message.textContent = "HTML copied.";
      } catch {
        message.textContent = "Open HTML source and copy the code manually.";
      }
    });
    report.append(buttons, message,
      node("p", "Downloaded HTML runs outside the preview sandbox. Review the code before opening it."));
  }

  function imageResult(report, saved) {
    const receipt = saved.image;
    const vector = receipt.terms?.output_format === "svg";
    report.append(node("p", saved.title), node("p", number(receipt.charged) +
      " Inference Credits charged · " + number(receipt.remaining) + " remaining at purchase"));
    if (receipt.usage) {
      const usage = receipt.usage, terms = receipt.terms;
      const tokens = vector ? usage.svg_tokens : usage.completion_tokens;
      const capped = tokens * terms.output_per_million > terms.max_charge * terms.denominator;
      const counts = vector ? number(tokens) + " SVG tokens" :
        number(usage.prompt_tokens) + " input tokens · " + number(tokens) + " output tokens";
      report.append(node("p", counts + " · " + pricing({...terms, image:true}) +
        (capped ? " · Charge capped" : "")));
    }
    const note = node("p", "");
    report.append(note);
    if (Date.now() >= receipt.expires_at * 1000) {
      note.textContent = "The download expired. Generating another image requires a new purchase.";
      return;
    }
    note.textContent = "Download by " + new Date(receipt.expires_at * 1000).toLocaleString();
    const preview = node("img", "");
    preview.alt = saved.title;
    preview.loading = "lazy";
    preview.className = "generated-image";
    preview.src = "/balances/session/images/" + saved.id;
    const download = node("a", vector ? "Download SVG" : "Download PNG");
    download.href = preview.src;
    download.download = "taskwell-" + saved.id + (vector ? ".svg" : ".png");
    const pdf = vector ? node("button", "Print / Save as PDF") : pdfLink("session", saved.id);
    if (vector) pdf.onclick = async () => {
      const sheet = node("div", "");
      sheet.className = "vector-print";
      const copy = preview.cloneNode();
      copy.alt = "Taskwell graphic";
      copy.loading = "eager";
      sheet.append(node("h1", "Taskwell"), copy);
      pdf.disabled = true;
      try {
        await copy.decode();
        if (!preview.isConnected) return;
        document.body.append(sheet);
        document.body.classList.add("printing-vector");
        window.print();
      } catch {
        note.textContent = "Cannot print this image. Check that the download is still available.";
      } finally {
        sheet.remove();
        document.body.classList.remove("printing-vector");
        pdf.disabled = false;
      }
    };
    preview.onerror = () => {
      preview.hidden = download.hidden = pdf.hidden = true;
      note.textContent = "Image unavailable or expired. Refresh history to check. Your receipt is saved.";
    };
    const actions = node("div", "");
    actions.className = "report-actions";
    actions.append(download, pdf);
    report.append(preview, actions);
  }

  function show() {
    if (stopped) return;
    clearTimeout(timer);
    const current = ++generation;
    el("work").hidden = false;
    if (!unified() && !document.body?.dataset?.recoveryOnly) el("newWork").hidden = false;
    const active = el("active");
    active.replaceChildren();
    const status = {running:"In progress", interrupted:"Interrupted", pending:"Payment pending",
      review:"Payment needs review", complete:"Completed", stopped:"Stopped", cancelled:"Cancelled"};
    for (const b of balances.filter(b => b.assignment)) {
      const job = b.assignment;
      const article = node("article", "");
      const badge = node("span", status[job.status] || job.status);
      badge.className = "state";
      article.append(badge, node("h3", shortTitle(job)), describe(job,b),
        node("p", job.mode && job.phase === "pay" ?
          job.reserved.toLocaleString("en-US") + "-credit token reserved · maximum charge " +
          job.cap.toLocaleString("en-US") + " credits" :
          job.reserved + (job.phase === "refresh" ? " credits in change awaiting refresh." : " reserved for this step.")));
      if (job.mode && job.failure && job.phase === "pay") {
        const messages = {
          coding_output_limit: "The model reached its output limit before finishing. Cancel and verify release before requesting a shorter answer.",
          coding_timeout: "Clear402 timed out waiting for Qwen. Resume the saved purchase or verify cancellation.",
          request_timeout: "Taskwell timed out waiting for Clear402. Resume the saved purchase or verify cancellation.",
          coding_invalid_response: "Clear402 could not validate the model response. Resume the saved purchase or verify cancellation.",
          gateway_error: "The gateway returned an error. Resume the saved purchase or verify cancellation.",
          unconfirmed: "Taskwell could not verify the payment result. Resume the saved purchase or verify cancellation."
        };
        if (messages[job.failure]) article.append(node("p", messages[job.failure]));
        const counts = ["limit", "input", "output"].filter(k => Number.isInteger(job.counts?.[k]));
        if (counts.length) article.append(node("p", "Tokens · " +
          counts.map(k => k + " " + job.counts[k].toLocaleString("en-US")).join(" · ")));
      }
      if (job.phase === "refresh" && job.status === "pending")
        article.append(node("p","Answer paid. Resume to refresh the change without buying another answer."));
      if (job.failure === "provider_unavailable")
        article.append(node("p", job.can_cancel ?
          "Provider temporarily unavailable. Resume later or cancel and verify release to use this balance with another model." :
          "Provider temporarily unavailable. Retry later within the original spending limit."));
      if (job.failure === "purchase_cancelled")
        article.append(node("p","The gateway cancelled this purchase. Verify cancellation to release the credits."));
      if (job.can_cancel) {
        const cancel = node("button","Cancel and verify release");
        cancel.className = "secondary";
        cancel.onclick = () => submitPaid("cancel", b);
        article.append(cancel);
      }
      if (["pending","interrupted"].includes(job.status) && job.failure !== "purchase_cancelled") {
        const resume = node("button", job.phase === "refresh" ? "Resume change refresh" : "Resume saved purchase");
        resume.onclick = () => submitPaid("continue", b);
        article.append(resume);
      }
      if (job.status === "review") article.append(node("p","Contact the operator before retrying."));
      active.append(article);
    }
    if (balances.some(b => b.assignment?.status === "running"))
      timer = setTimeout(() => update(current), 3000);

    spendingHistory();
    // Stable sort leaves undated legacy reports in their saved order.
    const history = window.sessionWork ? balances.concat(window.sessionWork.history) : balances;
    const reports = history.flatMap(b => b.reports.map(r => [b, r]))
      .sort(([,a],[,b]) => (b.finished_at || 0) - (a.finished_at || 0));
    const guest = api === "/testdrive";
    const canRevise = b => !guest || (b.available > 0 && !b.assignment && !b.pending && !b.returned &&
      Date.now()/1000 < Number(document.body.dataset.drive) - 600);
    const versions = new Map(reports.map(([b,r]) => [b.id + "/" + r.id, r]));
    const key = JSON.stringify(reports.map(([b,r]) => [b.id,r.id,canRevise(b)]));
    if (key === previousReports) return;
    previousReports = key;
    const list = el("reports");
    list.scrollTop = 0;
    const existing = new Map(Array.from(list.children, d => [d.dataset.id, d]));
    list.replaceChildren();
    if (!reports.length) list.append(node("p","Completed Taskwells will appear here."));
    for (const [b, r] of reports) {
      const id = b.id + "/" + r.id;
      const parentId = (r.parent_store || b.id) + "/" + r.parent;
      const prior = versions.get(parentId);
      if (!guest && existing.has(id) && (!r.parent || existing.has(parentId) === !!prior)) {
        list.append(existing.get(id));
        continue;
      }
      const report = node("details", "");
      report.className = "report";
      report.dataset.id = id;
      const title = node("summary", (r.parent ? "Revision · " : "") + shortTitle(r) + " ");
      const delivery = r.mode === "session" && r.status === "complete" && !r.image ? r.delivery : null;
      const badge = node("span", delivery === "recovered" ? "Automatically recovered" :
        delivery === "resume_recovered" ? "Automatically recovered after resume" :
        delivery === "resumed" ? "Completed after resume" :
        delivery === "normal" ? "Completed normally" : status[r.status] || r.status);
      badge.className = r.status === "complete" ? "state complete" : "state";
      title.append(badge, describe(r,b));
      report.append(title, node("p", (r.wizard ? r.wizard + " · " : "") + "Model ID · " + r.model));
      if (delivery === "recovered" || delivery === "resume_recovered")
        report.append(node("p", "Taskwell retrieved the saved answer from Clear402 after a connection problem. The lookup was free."));
      if (r.parent) {
        if (prior) {
          const earlier = node("button", "View previous version · " + shortTitle(prior));
          earlier.className = "secondary";
          earlier.onclick = () => {
            const target = Array.from(list.children).find(d => d.dataset.id === parentId);
            if (!target) return;
            target.open = true;
            target.children[0].focus();
            target.scrollIntoView({block:"start"});
          };
          report.append(earlier);
        } else report.append(node("p", "Previous version deleted."));
      }
      if (r.status === "cancelled") report.append(node("p", guest ?
        "Unused credits released. Completed steps remain charged." :
        "Unused credits released. Completed steps remain charged. Choose a wizard to start a new Taskwell."));
      if (r.status === "stopped") report.append(node("p", r.mode ?
        "No payment submitted. Check your available credits and try a shorter request." :
        "Stopped before the next payment. Check rates and remaining credits."));
      if (r.image) imageResult(report, r);
      if (r.attachment) {
        const picture = node("img", "");
        picture.className = "generated-image";
        picture.loading = "lazy";
        picture.alt = "Image attached to this version";
        picture.src = "/balances/session/images/" + r.id;
        report.append(picture);
      }
      for (const a of [...r.answers].reverse()) {
        const details = node("details","");
        const source = r.model !== sonar && r.status === "complete" && a.step === "Final" && htmlDocument(a.answer);
        if (source) htmlActions(report, source);
        details.open = !source && a.step === "Final";
        details.append(node("summary", source ? "HTML source" : a.step));
        if (r.mode === "session") details.append(node("p", a.input_tokens + " input tokens · " +
          a.output_tokens + " output tokens" + (a.estimate == null ? "" : " · Estimated cost " +
          number(a.estimate) + " " + (r.name || "Inference Credits"))));
        else if (r.mode) details.append(node("p", (a.rates ? pricing(a.rates) : "1 credit per input or output token") +
          " · " + a.input_tokens + " input tokens" +
          (a.cached_tokens == null ? "" : " (including " + a.cached_tokens + " cached)") + " · " +
          a.output_tokens + " output tokens · " + a.charged + " credits charged"));
        const original = reportText(r, a.answer);
        details.append(original);
        if ((!source || r.attachment) && r.status === "complete" && a.step === "Final") {
          reportActions(report, b.id, r.id, details, original);
        }
        report.append(details);
      }
      if (r.status === "complete") {
        if (r.image || (meteredOnly() && canRevise(b) && r.answers.some(a => a.step === "Final"))) revisionAction(report, b.id, r);
        if (!guest) {
          if (r.image || r.answers.some(a => a.step === "Final" && a.answer)) shareAction(report, b.id, r);
          deleteAction(report, b.id, r.id);
        }
      }
      list.append(report);
      if (guest) report.open = list.children.length === 1;
    }
  }

  async function update(current) {
    try {
      const rows = await request();
      if (current !== generation || stopped) return;
      if (busy) {
        timer = setTimeout(() => update(current), 3000);
        return;
      }
      balances = rows;
      render(el("credit").value, true);
    } catch {
      if (current === generation) el("workStatus").textContent = "Reload to check the saved Taskwell.";
    }
  }

  function stop() {
    preview?.close();
    stopped = true;
    clearTimeout(timer);
    if (!unified()) el("newWork").hidden = true;
    el("active").replaceChildren();
    el("reports").replaceChildren();
    el("workStatus").textContent = "Reload and check saved work before retrying.";
  }

  async function submitPaid(op, b) {
    if (busy || stopped || (op === "assign" && (unified() || document.body?.dataset?.recoveryOnly))) return;
    const {row, wizard} = op === "assign" ? selection() : {};
    if (op === "assign") b = row && balanceFor(row);
    if (!b || !balances.includes(b)) return;
    const data = {op,credit:b.id,version:b.version};
    const message = el(op === "assign" ? "progressPaid" : "workStatus");
    if (op === "assign") {
      const input = el("task");
      data.title = row.metered ? cleanText(input.value) : input.value.trim();
      data.route = row.route;
      if (row.metered) {
        data.op = "meter";
        Object.assign(data, wizardTerms(b, row));
        data.rate_version = row.rate_version;
        if (!Number.isSafeInteger(data.cap) || data.cap < 1) {
          message.textContent = "Check your available credits and refresh rates.";
          return;
        }
      } else {
        data.cap = research(row) ? 1 : Number(el("cap").value);
        data.price = row.price;
        if (row.max_tender) data.max_tender = row.max_tender;
      }
      if (!data.title || /cashu[AB]/i.test(data.title)) {
        message.textContent = "Describe your Taskwell without including a token.";
        return;
      }
      const limit = taskLimit(row, wizard);
      if ([...data.title].length > limit) {
        message.textContent = "Shorten your instructions to " + limit + " characters.";
        return;
      }
      data.title += guidance(wizard);
      const risk = el("risk").textContent;
      if (!confirm(data.title + "\n\n" + wizard.name + " · " + b.name +
        "\nSpend up to " + data.cap.toLocaleString("en-US") + (data.cap === 1 ? " credit?" : " credits?") + "\n" + risk)) return;
    } else if (op === "cancel") {
      if (!b.assignment?.can_cancel || !confirm("Cancel “" + b.assignment.title +
        "”? Completed steps stay charged. Release " + b.assignment.reserved +
        " credits only if Clear402 confirms cancellation and the mint reports them unspent.")) return;
      data.id = b.assignment.id;
    } else {
      if (!b.assignment || !confirm("Resume “" + b.assignment.title + "” using " + b.name +
        " within its original spending limit?")) return;
      data.id = b.assignment.id;
    }
    return submitPurchase(data, b, message, op);
  }

  async function submitPurchase(data, b, message, op = "revision") {
    busy = true;
    const controls = document.querySelectorAll("#newWork select, #newWork input, #newWork textarea, #active button, #credit, #run");
    controls.forEach(c => c.disabled = true);
    message.textContent = "Checking saved balance…";
    try {
      await request(data);
      balances = await request();
      if (op === "assign") {
        const input = el(unified() ? "sessionTask" : "task");
        input.value = "";
        if (unified()) input.oninput?.();
      }
      message.textContent = "";
      render(b.id);
      el("work").scrollIntoView({block:"nearest"});
    } catch (error) {
      if (op === "assign" && error === 422) {
        message.textContent = "This text exceeds the model’s context. Shorten it or choose another wizard. No credits were reserved.";
        return;
      }
      if (op === "revision" && [400, 409, 422].includes(error)) {
        message.textContent = error === 422 ? "This result is too long to revise in full. No credits were reserved." :
          "Could not start the revision. Check the saved version, balance and current rates.";
        return;
      }
      stop();
      el("work").hidden = false;
      el("workStatus").textContent = op === "cancel"
        ? "Release not confirmed. Reload to check saved work. Recover a settled purchase or retry cancellation before starting again."
        : "Could not confirm this request. Reload and check saved work before retrying.";
    } finally {
      busy = false;
      controls.forEach(c => c.disabled = false);
      compare();
    }
  }
  if (document.body?.dataset?.shared === "yes") return {formattedPart, htmlDocument, openPreview};
  if (document.getElementById("funding").dataset?.unified !== "yes") {
    document.getElementById("funding").onchange = () => budget(true);
    document.getElementById("run").onclick = () => submitPaid("assign");
  }
  return {render:show, choices, stop, loadMetered,
    pricing, sessionWizards, sessionProgress, healthUpload, revisionPicker, countText, preferred, wizardGroup, wizardLabelFor,
    matchingWizards: rows => sessionWizards(rows).map(w => w.name)};
})();
