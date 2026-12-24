"use strict";
// The upload widget (docs/WIDGET.md). It only reads the file field. A failure on our side must never
// stop an upload, so anything that goes wrong here shows nothing.
(() => {
  if (window.docclassifyWidget || !document.currentScript || !("adoptedStyleSheets" in Document.prototype)) return;
  window.docclassifyWidget = true;

  const api = new URL("./", document.currentScript.src);
  const FIELDS = "input[type=file][data-docclassify]";
  const RENEW = ["invalid_token", "token_used_up"];
  const ICONS = {
    checking: "M8 1.75a6.25 6.25 0 1 1-6.25 6.25",
    match: "M8 1.75a6.25 6.25 0 1 0 0 12.5a6.25 6.25 0 1 0 0-12.5M5.2 8.200l1.9 1.900 3.700-3.900",
    needs_review: "M3.5 8.500l3 3 6-6.500",
    no_match: "M8 1.75a6.25 6.25 0 1 0 0 12.5a6.25 6.25 0 1 0 0-12.5M8 4.800v3.900M8 11.100v.1",
  };
  const fields = new WeakMap();
  const tokens = new Map();

  // The !important rules on the host beat the page's own, so its styles cannot hide or move the widget.
  const style = new CSSStyleSheet();
  style.replaceSync(`
    :host { display: contents !important; }
    :host([data-state]) { display: block !important; visibility: visible !important; opacity: 1 !important;
      position: static !important; float: none !important; inline-size: auto !important; block-size: auto !important;
      margin: 0 !important; padding: 0 !important; border: 0 !important; transform: none !important; }
    .box { position: absolute; inline-size: 1px; block-size: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap;
      --bg: #fff; --ink: #17181a; --edge: #d8d9dd; --field: #7c8088; --accent: #0067ba;
      --match: #14704a; --quiet: #5f636b; --no: #b0263c; }
    :host([data-dark]) .box { --bg: #16181a; --ink: #ededef; --edge: #34373c; --field: #797e86; --accent: #86c5ff;
      --match: #62cb9b; --quiet: #9da1a9; --no: #f58c99; }
    :host([data-state]) .box { position: static; inline-size: auto; block-size: auto; overflow: visible; clip-path: none;
      white-space: normal; box-sizing: border-box; display: flex; flex-wrap: wrap; align-items: flex-start; gap: 8px;
      max-inline-size: 30rem; margin-block-start: 6px; padding: 7px 10px; border: 1px solid var(--edge); border-radius: 8px;
      background: var(--bg); color: var(--ink); font-size: 13.5px; line-height: 20px; font-weight: 400; font-style: normal;
      letter-spacing: normal; word-spacing: normal; text-transform: none; text-align: start; text-indent: 0; text-shadow: none; }
    svg { flex: none; inline-size: 16px; block-size: 16px; margin-block-start: 2px; fill: none; stroke: currentColor;
      stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; color: var(--quiet); }
    [data-state=match] svg { color: var(--match); }
    [data-state=no_match] svg { color: var(--no); }
    [data-state=checking] svg { color: var(--accent); animation: turn 1s linear infinite; }
    @keyframes turn { to { transform: rotate(1turn); } }
    @media (prefers-reduced-motion: reduce) { [data-state=checking] svg { animation: none; } }
    .message { flex: 1; min-inline-size: 0; overflow-wrap: anywhere; }
    .actions { display: flex; flex-wrap: wrap; gap: 8px; flex-basis: 100%; padding-inline-start: 24px; }
    [hidden] { display: none; }
    button { min-block-size: 28px; min-inline-size: 24px; padding: 3px 10px; border: 1px solid var(--field); border-radius: 8px;
      background: transparent; color: inherit; font: inherit; cursor: pointer; }
    button.primary { border-color: var(--accent); background: var(--accent); color: var(--on-accent); font-weight: 600; }
    :focus-visible { outline: 2px solid var(--ink); outline-offset: 2px; }
  `);

  // Black or white, whichever reads better on the business's colour.
  const readable = (under, over) => {
    const paint = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
    for (const color of [under, over]) {
      paint.fillStyle = color;
      paint.fillRect(0, 0, 1, 1);
    }
    const [r, g, b] = [...paint.getImageData(0, 0, 1, 1).data].map((value) => {
      const part = value / 255;
      return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 ? "#000" : "#fff";
  };

  // Shows one state under the field, or nothing when there is no state.
  const show = (field, state, message = "") => {
    const { input, host, box, icon, words, actions, own } = field;
    if (!state) {
      host.removeAttribute("data-state");
      box.removeAttribute("data-state");
      icon.setAttribute("hidden", "");
      actions.hidden = true;
      words.textContent = "";
      return;
    }
    if (host.previousSibling !== input) input.after(host);
    const { color, theme, textChoose, textKeep } = input.dataset;
    host.toggleAttribute("data-dark", theme === "dark");
    if (color && CSS.supports("color", color)) own.style.setProperty("--accent", color, "important");
    else own.style.removeProperty("--accent");
    host.dataset.state = box.dataset.state = state;
    icon.removeAttribute("hidden");
    icon.firstChild.setAttribute("d", ICONS[state]);
    words.textContent = message;
    actions.hidden = state !== "no_match";
    const [choose, keep] = actions.children;
    choose.textContent = textChoose || "Choose another file";
    keep.textContent = textKeep || "Use it anyway";
    if (state === "no_match") {
      const under = getComputedStyle(box).backgroundColor;
      own.style.setProperty("--on-accent", readable(under, getComputedStyle(choose).backgroundColor));
    }
  };

  const emit = (input, result, kept) => {
    input.dispatchEvent(new CustomEvent("docclassify:result", { bubbles: true, detail: { ...result, kept } }));
  };

  const clear = (field) => {
    field.abort?.abort();
    field.result = null;
    field.hidden?.remove();
    show(field, null);
  };

  const tokenAddress = (input) => {
    if (!input.dataset.tokenUrl) throw new Error("no token route");
    const url = new URL(input.dataset.tokenUrl, document.baseURI);
    url.searchParams.set("document_type", input.dataset.docclassify);
    return url.href;
  };

  // A token from the business's own route, reused until 30 seconds before it expires.
  const getToken = async (address, signal) => {
    const cached = tokens.get(address);
    if (cached && Date.parse(cached.expires_at) - Date.now() > 30000) return cached;
    const abort = new AbortController();
    signal.addEventListener("abort", () => abort.abort());
    const timer = setTimeout(() => abort.abort(), 10000);
    try {
      const response = await fetch(address, { credentials: "same-origin", cache: "no-store", signal: abort.signal });
      const token = response.ok ? await response.json() : null;
      if (typeof token?.token !== "string") throw new Error("no token");
      tokens.set(address, token);
      return token;
    } finally {
      clearTimeout(timer);
    }
  };

  // XMLHttpRequest says when the upload has finished: 60 seconds to send, then 10 for the answer.
  const upload = (token, file, signal) => new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    let timer = setTimeout(() => request.abort(), 60000);
    signal.addEventListener("abort", () => request.abort());
    request.upload.addEventListener("load", () => {
      clearTimeout(timer);
      timer = setTimeout(() => request.abort(), 10000);
    });
    request.addEventListener("loadend", () => {
      clearTimeout(timer);
      try {
        resolve({ status: request.status, body: JSON.parse(request.responseText) });
      } catch (error) {
        reject(error);
      }
    });
    request.open("POST", new URL("v1/widget/checks", api));
    request.setRequestHeader("Authorization", `Bearer ${token.token}`);
    const form = new FormData();
    form.append("file", file, "upload"); // the file's name stays in this browser
    request.send(form);
  });

  const check = async (field, file, signal) => {
    const { input } = field;
    const current = () => !signal.aborted && input.files.length === 1 && input.files[0] === file;
    const address = tokenAddress(input);
    let token, status, body;
    for (let attempt = 0; attempt < 2; attempt++) {
      token = await getToken(address, signal);
      if (!current()) return show(field, null);
      show(field, token.shadow ? null : "checking", input.dataset.textChecking || "Checking your document");
      ({ status, body } = await upload(token, file, signal).catch((error) => {
        if (!signal.aborted) tokens.delete(address); // it may be a refusal that the browser could not read
        throw error;
      }));
      if (!current()) return show(field, null);
      if (!RENEW.includes(body?.error?.code)) break;
      tokens.delete(address);
    }

    let result;
    if (status === 200 && typeof body?.id === "string" && (body.shadow || ["match", "needs_review", "no_match"].includes(body.verdict))) {
      result = { id: body.id, verdict: body.verdict, reason_code: body.reason_code, message: body.message };
    } else if (status === 422 && typeof body?.error?.code === "string" && typeof body.error.message === "string") {
      result = { id: null, verdict: null, reason_code: body.error.code, message: body.error.message };
    } else {
      return show(field, null);
    }
    const quiet = Boolean(token.shadow || body.shadow);
    if (quiet) result = { id: result.id, verdict: null, reason_code: null, message: null };
    field.result = result;
    field.token = token;

    if (result.id && input.name) {
      const hidden = field.hidden = document.createElement("input");
      hidden.type = "hidden";
      hidden.name = input.dataset.resultName || `${input.name}_check`;
      hidden.value = result.id;
      if (input.hasAttribute("form")) hidden.setAttribute("form", input.getAttribute("form"));
    }
    const { textMatch, textReview, textNoMatch } = input.dataset;
    if (quiet) show(field, null);
    else if (result.verdict === "match") show(field, "match", textMatch || "Looks right");
    else if (result.verdict === "needs_review") show(field, "needs_review", textReview || "Added");
    // The business's own "wrong document" wording does not fit a file we could not read.
    else show(field, "no_match", (result.verdict && textNoMatch) || result.message || "This may be the wrong document.");
    if (field.hidden) (field.host.parentNode ? field.host : input).after(field.hidden);
    emit(input, result, false);
  };

  const element = (tag, name) => {
    const node = document.createElement(tag);
    if (name) node.className = name;
    return node;
  };

  const attach = (input) => {
    if (fields.has(input)) return;
    const host = element("docclassify-note");
    const root = host.attachShadow({ mode: "open" });
    const accent = new CSSStyleSheet();
    accent.insertRule(".box {}");
    root.adoptedStyleSheets = [style, accent];

    const box = element("div", "box");
    const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    icon.setAttribute("viewBox", "0 0 16 16");
    icon.setAttribute("aria-hidden", "true");
    icon.setAttribute("hidden", "");
    icon.append(document.createElementNS("http://www.w3.org/2000/svg", "path"));
    const text = element("span", "message");
    text.setAttribute("role", "status"); // here before its text ever changes, so the change is read out
    const actions = element("div", "actions");
    actions.hidden = true;
    const choose = element("button", "primary");
    const keep = element("button");
    choose.type = keep.type = "button";
    actions.append(choose, keep);
    const words = element("bdi"); // keeps punctuation in place on a right-to-left page
    text.append(words);
    box.append(icon, text, actions);
    root.append(box);

    const field = { input, host, box, icon, words, actions, own: accent.cssRules[0] };
    fields.set(input, field);
    // Inside a <label>, a click on the message must not open the file picker.
    host.addEventListener("click", (event) => event.preventDefault());
    choose.addEventListener("click", () => input.click());
    keep.addEventListener("click", () => {
      const { result, token } = field;
      if (!result) return;
      if (result.id) {
        fetch(new URL(`v1/widget/checks/${encodeURIComponent(result.id)}/keep`, api), {
          method: "POST", headers: { Authorization: `Bearer ${token.token}` }, keepalive: true,
        }).catch(() => {});
      }
      show(field, "needs_review", input.dataset.textReview || "Added");
      input.focus();
      if (document.activeElement !== input) { // a field the page keeps out of sight cannot take focus
        text.tabIndex = -1;
        text.focus();
      }
      emit(input, result, true);
    });
    input.addEventListener("change", () => {
      clear(field);
      if (input.files.length !== 1) return;
      const abort = field.abort = new AbortController();
      check(field, input.files[0], abort.signal).catch(() => {
        if (!abort.signal.aborted) show(field, null);
      });
    });
    input.after(host);
  };

  const scan = (node) => {
    if (node.matches?.(FIELDS)) attach(node);
    node.querySelectorAll?.(FIELDS).forEach(attach);
  };
  new MutationObserver((changes) => {
    for (const change of changes) {
      if (change.type === "attributes") scan(change.target);
      else change.addedNodes.forEach(scan);
    }
  }).observe(document.documentElement, { childList: true, subtree: true, attributeFilter: ["data-docclassify", "type"] });
  scan(document.documentElement);

  // A reset empties the field without a change event. Wait, in case the page cancels the reset.
  document.addEventListener("reset", (event) => setTimeout(() => {
    if (event.defaultPrevented) return;
    for (const control of event.target.elements ?? []) {
      const field = fields.get(control);
      if (field) clear(field);
    }
  }), true);
})();
