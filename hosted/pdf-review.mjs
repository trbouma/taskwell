// Local-only review. Never pass a file, PDF metadata or an unreviewed page to session work.
import {getDocument, GlobalWorkerOptions} from "./vendor/pdfjs/pdf.min.mjs";

GlobalWorkerOptions.workerSrc = "/vendor/pdfjs/pdf.worker.min.mjs";
const limit = 8000;
const maxBytes = 2 * 1024 * 1024;

async function pageImage(canvas) {
  const encode = type => new Promise(resolve => canvas.toBlob(resolve, type, 0.92));
  let blob = await encode("image/png");
  if (blob?.size > maxBytes) blob = await encode("image/jpeg");
  if (!blob?.size || blob.size > maxBytes) throw Error();
  const url = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = reader.onabort = () => reject(Error());
    reader.readAsDataURL(blob);
  });
  return {url, bitmap:await createImageBitmap(blob)};
}

function element(tag, text = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  return el;
}

function pageText(items) {
  let line = "", previous;
  for (const item of items) {
    if (!item.str) {
      if (item.hasEOL && line && !line.endsWith("\n")) line += "\n";
      continue;
    }
    if (line && !line.endsWith("\n") && previous) {
      const dy = Math.abs(item.transform[5] - previous.transform[5]);
      if (dy > Math.max(2, item.height / 2)) line += "\n";
      else if (item.transform[4] - previous.transform[4] - previous.width > 1 &&
               !/\s$/.test(line) && !/^\s/.test(item.str)) line += " ";
    }
    line += item.str + (item.hasEOL ? "\n" : "");
    if (line.length > 100000) throw Error();
    previous = item;
  }
  return line.replace(/\p{Zs}/gu, " ").replace(/[\u0000-\u0008\u000b-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, "").trim();
}

export async function review(file, panel, signal) {
  const data = new Uint8Array(await file.arrayBuffer());
  if (signal.aborted || !panel.isConnected) return;
  const task = getDocument({data, isEvalSupported:false, useWasm:false, useWorkerFetch:false,
    enableXfa:false, maxImageSize:16000000, stopAtErrors:true});
  const observer = new MutationObserver(() => { if (!panel.isConnected) close(); });
  observer.observe(document.body, {childList:true, subtree:true});
  let closed = false;
  const timer = setTimeout(() => {
    panel.textContent = "This PDF took too long to open. Try a shorter document.";
    close();
  }, 30000);
  function close() {
    if (closed) return;
    closed = true;
    clearTimeout(timer);
    observer.disconnect();
    signal.removeEventListener("abort", close);
    task.destroy().catch(() => {});
  }
  signal.addEventListener("abort", close, {once:true});
  try {
    const pdf = await task.promise;
    if (pdf.numPages > 12) {
      panel.textContent = "Choose a shorter PDF with up to 12 pages.";
      close();
      return;
    }
    const pages = [], missing = [];
    let total = 0;
    for (let n = 1; n <= pdf.numPages; ++n) {
      const page = await pdf.getPage(n);
      const text = pageText((await page.getTextContent()).items);
      if (!text) missing.push(n);
      else pages.push("Page " + n + "\n" + text);
      total += text.length;
      if (total > 100000) throw Error();
    }
    clearTimeout(timer);
    if (closed) return;
    const mode = element("select");
    const label = element("label", "What should the Wizard receive with your question?");
    label.append(mode);
    mode.add(new Option("Edited text only", "text"));
    for (let n = 1; n <= pdf.numPages; ++n)
      mode.add(new Option("Page " + n + " only · image", String(n)));
    const editor = element("textarea");
    editor.rows = 10;
    editor.autocomplete = "off";
    editor.spellcheck = false;
    editor.value = pages.join("\n\n");
    const edit = element("label", "Review and edit the text to send");
    edit.append(editor);
    const keep = element("button", "Keep selected text only");
    keep.type = "button";
    keep.className = "secondary";
    keep.onclick = () => {
      const selection = editor.value.slice(editor.selectionStart, editor.selectionEnd).trim();
      if (selection) {
        editor.value = selection;
        editor.oninput();
      } else {
        status.textContent = "Highlight the relevant lines in the text box first.";
      }
      editor.focus();
    };
    const preview = element("canvas");
    preview.setAttribute("aria-label", "Exact page image to send");
    const status = element("p");
    status.role = "status";
    const check = element("input");
    check.type = "checkbox";
    const consent = element("label");
    consent.className = "pdf-consent";
    consent.append(check, "I reviewed the selected content and confirmed it contains only synthetic data.");
    const note = element("p", "Your PDF stays on this device. Check numbers, units and table columns against the original. Scanned text may be missing. Remove identifying details. The answer may repeat what you send.");
    panel.replaceChildren(label, note, edit, keep, preview, status, consent);
    let rendering, version = 0, ready;
    function reset() {
      ready = null;
      check.checked = false;
      check.disabled = true;
    }
    editor.oninput = () => {
      reset();
      const text = editor.value.trim();
      const count = [...text].length;
      const invalid = /[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Zl}\p{Zp}]/u.test(text.replace(/[\n\t]/g, "")) ||
        /cashu[ab]|(?:sk|rk)-[a-f0-9]{64}|^(%PDF-|data:application\/pdf|JVBERi0)/i.test(text);
      const valid = count > 0 && count <= limit && !invalid;
      status.textContent = (missing.length ? "No text extracted on pages " + missing.join(", ") + ". " : "") +
        count.toLocaleString() + " / 8,000 characters. " + (valid ?
        "Only the edited text goes with your question. Images are excluded." :
        "Choose a page image or enter up to 8,000 characters without keys.");
      if (valid) {
        ready = {pdf_text:text};
        check.disabled = false;
      }
    };
    mode.onchange = async () => {
      const current = ++version;
      reset();
      rendering?.cancel();
      preview.hidden = true;
      edit.hidden = keep.hidden = mode.value !== "text";
      if (!edit.hidden) return editor.oninput();
      status.textContent = "Preparing page on this device…";
      try {
        const page = await pdf.getPage(Number(mode.value));
        if (current !== version || signal.aborted) return;
        const size = page.getViewport({scale:1});
        const viewport = page.getViewport({scale:1024 / Math.max(size.width, size.height)});
        const canvas = element("canvas");
        canvas.width = Math.min(1024, Math.ceil(viewport.width));
        canvas.height = Math.min(1024, Math.ceil(viewport.height));
        rendering = page.render({canvas, viewport});
        await rendering.promise;
        if (current !== version || signal.aborted) return;
        const {url, bitmap} = await pageImage(canvas);
        if (current !== version || signal.aborted) { bitmap.close(); return; }
        preview.width = bitmap.width;
        preview.height = bitmap.height;
        preview.getContext("2d").drawImage(bitmap, 0, 0);
        bitmap.close();
        preview.hidden = false;
        status.textContent = "Only this image goes with your question. Check that every label is legible. Taskwell saves it with the answer for sharing and PDF downloads. Editing extracted text does not redact the picture.";
        ready = {attachment:url};
        check.disabled = false;
      } catch {
        if (current === version) status.textContent = "Cannot render this page. Review extracted text or choose another file.";
      }
    };
    if (!pages.length) mode.value = "1";
    mode.onchange();
    return () => {
      if (closed || !panel.isConnected || !check.checked || check.disabled || !ready) return null;
      if (ready.pdf_text && editor.value.trim() !== ready.pdf_text) return null;
      return ready;
    };
  } catch (error) {
    if (closed) return;
    close();
    if (!signal.aborted) panel.textContent = error.name === "PasswordException" ?
      "Password-protected PDFs cannot be opened. Use an unlocked synthetic sample." :
      "Cannot read this PDF locally. Try a smaller, unprotected file or remove it.";
  }
}
