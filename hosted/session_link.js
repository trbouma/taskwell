"use strict";
// Independent of the working balance, assignment picker and payment journal.
(() => {
  const field = el("sessionKey"), status = el("sessionStatus");
  let connected = "", pending;

  function forget() {
    pending?.abort();
    pending = undefined;
    connected = field.value = status.textContent = "";
    field.disabled = el("sessionConnect").disabled = el("sessionRefresh").disabled = false;
    el("sessionEntry").hidden = false;
    el("sessionDetails").hidden = el("sessionActions").hidden = true;
    el("sessionAmounts").textContent = el("sessionIdentity").textContent = "";
    el("sessionModels").replaceChildren();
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
      status.textContent = "Connected · " + result.state + " · checked " + new Date().toLocaleTimeString();
    } catch {
      if (!controller.signal.aborted) status.textContent = "Could not check the session. Try again.";
    } finally {
      if (pending === controller) {
        pending = undefined;
        field.disabled = el("sessionConnect").disabled = el("sessionRefresh").disabled = false;
      }
    }
  }

  window.addEventListener("pagehide", forget);
  el("sessionForget").onclick = forget;
  el("sessionConnect").onclick = el("sessionRefresh").onclick = check;
  field.onkeydown = event => { if (event.key === "Enter") check(); };
})();
