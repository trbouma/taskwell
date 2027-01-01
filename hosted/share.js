"use strict";
function node(tag, text) {
  const item = document.createElement(tag);
  item.textContent = text;
  return item;
}

async function displayShare() {
  const status = document.getElementById("status");
  const result = document.getElementById("result");
  const token = location.hash.slice(1);
  try {
    if (!/^[A-Za-z0-9_-]{43}$/.test(token)) throw Error();
    const response = await fetch("/share/result", {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(token),
      credentials:"omit", cache:"no-store", redirect:"error", referrerPolicy:"no-referrer"
    });
    if (response.status === 410) {
      status.textContent = "This shared image has expired.";
      return;
    }
    if (!response.ok) throw Error();
    if (["image/png", "image/svg+xml"].includes(response.headers.get("Content-Type"))) {
      const image = node("img", "");
      image.alt = "Shared Taskwell image";
      image.src = URL.createObjectURL(await response.blob());
      result.append(image);
    } else {
      const data = await response.json();
      const source = !data.research && window.assignments.htmlDocument(data.answer);
      if (source) {
        const preview = node("button", "Open interactive preview");
        preview.onclick = () => window.assignments.openPreview(source);
        result.append(node("p", "This shared page runs in a sandbox. Keep passwords and payment details private."), preview);
      } else if (data.parts.length) {
        for (const part of data.parts) result.append(window.assignments.formattedPart(part));
      } else result.textContent = data.answer;
      if (data.attachment) {
        const image = node("img", "");
        image.alt = "Image attached to this answer";
        const bytes = Uint8Array.from(atob(data.attachment), c => c.charCodeAt(0));
        image.src = URL.createObjectURL(new Blob([bytes], {type:"image/png"}));
        result.prepend(image);
      }
    }
    status.hidden = true;
  } catch {
    status.textContent = "This link is unavailable. Check the link or ask the sender for a new one.";
  }
}
window.addEventListener("hashchange", () => location.reload());
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
displayShare();
