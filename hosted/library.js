"use strict";
const el = id => document.getElementById(id);
let link, version = 0, reports = [], busy = false, pending;
const can = permission => link.allowed.includes(permission);
const status = message => { el("notice").textContent = message; };
async function request(data) {
  const response = await fetch("/library/data", data ? {
    method:"POST", headers:{"Content-Type":"application/json",
      "X-Taskwell-CSRF":document.querySelector('meta[name="taskwell-csrf"]').content},
    body:JSON.stringify({...data, id:link.id}), cache:"no-store", redirect:"error"
  } : {cache:"no-store", redirect:"error"});
  if (response.status !== 200) throw response.status;
  return response.json();
}
async function work(fn, note = "notice", write = null) {
  if (busy) return;
  if (write && pending && JSON.stringify(write) !== JSON.stringify(pending)) {
    el(note).textContent = "Retry the original save before making another change.";
    return;
  }
  busy = true;
  document.querySelectorAll("button,input,textarea,select").forEach(node => node.disabled = true);
  el(note).textContent = write ? "Saving…" : "Loading…";
  try {
    await fn();
    if (write) el("retry").hidden = true;
  } catch (code) {
    if (code === 401 || code === 403) {
      pending = null;
      el("retry").hidden = true;
      for (const id of ["settings","reader","archive","import"]) el(id).hidden = true;
      el("body").textContent = el("title").textContent = "";
      el("reports").replaceChildren();
      status(code === 401 ? "Sign in again from Home." : "Check your Acorn connection and permissions.");
    } else if (write && ![400,409,413].includes(code)) {
      pending = write;
      el("retry").hidden = false;
      el("retry").onclick = () => work(fn, note, write);
      status("Save pending. Retry the original save before leaving this tab.");
      el("retry").scrollIntoView({block:"nearest"});
      el(note).textContent = "Save pending. Keep your original work and retry the same save. No assignment will run.";
    } else {
      if (write) {
        pending = null;
        el("retry").hidden = true;
      }
      el(note).textContent = ({
        400:"Check your input, sensitive content and Acorn storage limits.",
        409:"Another edit was saved. Reload and review before making changes.",
        413:"This report exceeds the storage limit.",
        429:"Please wait a moment and try again."
      })[code] || "Acorn is unavailable. Try again shortly.";
    }
  } finally {
    busy = false;
    document.querySelectorAll("button,input,textarea,select").forEach(node => node.disabled = false);
  }
}
function render() {
  el("body").classList.toggle("large", el("size").value === "large");
  const rows = [...reports].sort();
  if (el("order").value === "newest") rows.reverse();
  el("reports").replaceChildren();
  el("summary").textContent = can("report.list") ? (rows.length ? "Saved by date and report ID" : "No saved reports yet.") : "";
  for (const id of rows) {
    const item = document.createElement(can("report.read") ? "button" : "p");
    item.textContent = new Date(Number(id.split("_")[1])*1000).toLocaleString() + " · " + id.slice(-8);
    if (can("report.read")) item.onclick = () => openReport(id);
    el("reports").append(item);
  }
}
function openReport(record) {
  work(async () => {
    el("reader").hidden = true;
    const result = await request({op:"report.read",record});
    if (!result.record) return status("Report unavailable.");
    el("title").textContent = result.record.payload.title;
    el("body").textContent = result.record.payload.markdown;
    el("reader").hidden = false;
    el("reader").scrollIntoView({block:"nearest"});
    status("Report opened.");
  });
}
el("download").onclick = () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([el("body").textContent], {type:"text/markdown"}));
  a.download = "taskwell-report.md";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
el("lookup").onsubmit = event => { event.preventDefault(); openReport(el("record").value.trim()); };
el("size").onchange = el("order").onchange = render;
el("prefs").onsubmit = event => {
  event.preventDefault();
  const data = {op:version ? "preferences.update" : "preferences.create", size:el("size").value, order:el("order").value};
  if (version) data.version = version;
  work(async () => {
    const result = await request(data);
    pending = null;
    version = result.version;
    el("size").value = data.size;
    el("order").value = data.order;
    render();
    status("Connected to OakGate");
    el("saveprefs").hidden = !can("preferences.update");
    el("prefnote").textContent = "Saved preferences · version " + version;
  }, "prefnote", data);
};
el("file").onchange = async () => {
  const file = el("file").files[0];
  if (!file) return;
  if (file.size > 16384) {
    el("file").value = "";
    el("saved").textContent = "Choose a file smaller than 16 KiB.";
    return;
  }
  el("markdown").value = await file.text();
  el("name").value = file.name.replace(/\.(md|markdown|txt)$/i, "");
};
el("save").onsubmit = event => {
  event.preventDefault();
  const data = {op:"report.create",title:el("name").value.trim(),markdown:el("markdown").value};
  work(async () => {
    const result = await request(data);
    pending = null;
    status("Connected to OakGate");
    el("saved").textContent = "Saved · " + result.record_id;
    if (can("report.list") && !reports.includes(result.record_id)) reports.push(result.record_id);
    render();
  }, "saved", data);
};
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
work(async () => {
  link = await request();
  el("import").hidden = !can("report.create");
  if (location.hash === "#garden" && can("report.create")) {
    el("name").value = "Compare two garden proposals";
    el("markdown").value = "Raised beds offer a faster first harvest. Fruit trees need more time to mature.";
    el("import").scrollIntoView();
  }
  if (can("preferences.read")) {
    const {record} = await request({op:"preferences.read"});
    if (record) {
      version = record.version;
      el("size").value = record.payload.size;
      el("order").value = record.payload.order;
    }
  }
  el("saveprefs").hidden = !can(version ? "preferences.update" : "preferences.create");
  el("settings").hidden = !can("preferences.read") && el("saveprefs").hidden;
  el("archive").hidden = !can("report.list") && !can("report.read");
  el("lookup").hidden = can("report.list") || !can("report.read");
  if (can("report.list")) reports = (await request({op:"report.list"})).reports;
  render();
  status("Connected to OakGate");
});
