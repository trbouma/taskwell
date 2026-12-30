"use strict";
// Loaded before balances.js. All operations stay with the selected balance.
window.funding = (() => {
  let active, sequence = 0, timer, expiry;
  const recovery = () => !el("qr-create");
  const image = () => el("qr-image");
  function clearCode() {
    const canvas = image();
    canvas.hidden = true;
    // Discard the previous payment request even if the canvas is shown again.
    canvas.width = canvas.height = 0;
  }
  function hide() {
    clearTimeout(timer);
    clearTimeout(expiry);
    clearCode();
    if (!recovery()) el("qr-form").hidden = true;
    el("qr-check").hidden = true;
    el("qr-transit").hidden = el("qr-settled").hidden = true;
  }
  function draw(rows) {
    const canvas = image(), ctx = canvas.getContext("2d");
    canvas.width = canvas.height = rows.length * 5;
    ctx.fillStyle = "white";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "black";
    rows.forEach((row, y) => [...row].forEach((bit, x) => {
      if (bit === "1") ctx.fillRect(x*5, y*5, 5, 5);
    }));
    canvas.hidden = false;
  }
  function show(balance) {
    const key = balance.id + ":" + balance.version;
    if (recovery()) {
      el("topup").hidden = !balance.qr_pending && !balance.funding;
      if (el("topup").hidden) {
        ++sequence;
        active = undefined;
        hide();
        return;
      }
    } else {
      const limit = balance.qr_limit ?? 1000;
      el("qr-name").textContent = balance.name + " · up to " + limit.toLocaleString("en-US") + " per request";
      el("qr-amount").max = limit;
      el("qr-create").onclick = () => check(balance, true);
    }
    el("qr-check").onclick = () => check(balance);
    if (active === key) return;
    active = key;
    check(balance);
  }
  async function check(b, create = false) {
    const message = el("qr-status");
    const data = {op:create ? "qr-create" : "qr-status", credit:b.id, version:b.version};
    if (create) {
      data.amount = Number(el("qr-amount").value);
      if (!Number.isInteger(data.amount) || data.amount < 1 || data.amount > (b.qr_limit ?? 1000)) {
        el("qr-settled").hidden = true;
        message.textContent = "Choose a whole amount from 1 to " + (b.qr_limit ?? 1000).toLocaleString("en-US") + ".";
        return;
      }
    }
    const current = ++sequence;
    const wasWaiting = !image().hidden && image().dataset.credit === b.id;
    const wasInTransit = !el("qr-transit").hidden && image().dataset.credit === b.id;
    clearTimeout(timer);
    if (create || data.credit !== image().dataset.credit) {
      hide();
      message.textContent = create ? "Preparing payment request…" : "";
    }
    try {
      const result = await request(data);
      if (current !== sequence) return;
      const {state, amount, qr, remaining} = result;
      hide();
      if (result.reserved && !b.funding && !busy) {
        const latest = (await request()).find(row => row.id === b.id);
        if (current !== sequence) return;
        if (latest.funding && !busy) {
          balances[balances.indexOf(selected())] = latest;
          active = latest.id + ":" + latest.version;
          render(latest.id, true);
          b = latest;
        }
      }
      if (state === "disabled") {
        message.textContent = "QR top-up is unavailable for this credit. Paste a token instead.";
        return;
      }
      if (["idle","complete","expired"].includes(state)) {
        if (state === "complete") {
          // A quick mint refresh can finish between polls. Keep the transition
          // visible while fetching the updated balance, never before receipt.
          if (wasWaiting || wasInTransit) {
            el("qr-transit").hidden = false;
            message.textContent = "Updating your " + b.name + " balance…";
          }
          const [rows] = await Promise.all([
            request(),
            wasWaiting ? new Promise(resolve => setTimeout(resolve, 700)) : null
          ]);
          if (sequence !== current) return;
          const latest = rows.find(row => row.id === b.id);
          if (busy) {
            timer = setTimeout(() => check(b), 1000);
            return;
          }
          el("qr-transit").hidden = true;
          el("qr-settled").hidden = false;
          message.textContent = "Last QR top-up received: " + amount + " " + b.name + ".";
          if (latest.version > selected().version) {
            balances[balances.indexOf(selected())] = latest;
            // Keep the checkmark visible while rendering the credited version.
            active = latest.id + ":" + latest.version;
            render(b.id, true);
            b = latest;
          }
        }
        if (state !== "complete") {
          message.textContent = state === "expired" ?
            "Request expired. If you already paid, check your wallet before trying again." : "";
        }
        if (!recovery()) el("qr-form").hidden = !!(b.pending || b.assignment || b.count >= 100);
        return;
      }
      const amountLabel = amount + " " + b.name;
      if (recovery() && state === "waiting") {
        message.textContent = "Checking a previous QR request. Do not pay again.";
      } else if (state === "waiting" && qr) {
        image().dataset.credit = b.id;
        draw(qr);
        message.textContent = "Open Scan in OakGate and approve " + amountLabel + ". Pay once. Valid for " + remaining + " seconds.";
        expiry = setTimeout(() => {
          clearCode();
          message.textContent = "Checking for payment. Do not pay again.";
        }, remaining * 1000);
      } else if (state === "preparing") {
        message.textContent = "Preparing payment request…";
      } else if (state === "review") {
        message.textContent = "Payment needs review. Do not pay again. Reference " + result.reference;
        return;
      } else {
        if (state === "refreshing" || state === "ready") {
          el("qr-transit").hidden = false;
          message.textContent = state === "ready" ?
            "Received " + amountLabel + ". Finish pending work or free balance space to complete the deposit." :
            amountLabel + " in transit. Do not pay again.";
        } else {
          message.textContent = "Checking for payment. Do not pay again.";
        }
      }
      timer = setTimeout(() => check(b), 4000);
    } catch {
      if (current !== sequence) return;
      hide();
      message.textContent = "Could not confirm the request. Check payment before trying again.";
      el("qr-check").hidden = false;
    }
  }
  window.addEventListener("pagehide", () => { ++sequence; hide(); });
  return {show};
})();
