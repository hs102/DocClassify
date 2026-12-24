"use strict";
// Everything except the test page also works without this file.
document.documentElement.classList.add("js");

const menu = document.querySelector(".menu");
if (menu) {
  const small = window.matchMedia("(max-width: 45rem)");
  const show = () => { menu.hidden = !small.matches; };
  small.addEventListener("change", show);
  show();
  menu.addEventListener("click", () => {
    const open = document.getElementById("nav").classList.toggle("open");
    menu.setAttribute("aria-expanded", String(open));
  });
}

// Blue (no attribute), light, dark, or whatever the system uses. theme.js applies the choice on the next page.
const themes = document.querySelector(".themes");
if (themes) {
  const root = document.documentElement;
  const mark = () => {
    for (const button of themes.children) {
      button.setAttribute("aria-pressed", String(button.dataset.themeChoice === (root.dataset.theme || "blue")));
    }
  };
  themes.hidden = false;
  mark();
  themes.addEventListener("click", (event) => {
    const choice = event.target.closest("button")?.dataset.themeChoice;
    if (!choice) return;
    if (choice === "blue") delete root.dataset.theme;
    else root.dataset.theme = choice;
    try {
      if (choice === "blue") localStorage.removeItem("theme");
      else localStorage.setItem("theme", choice);
    } catch { /* storage is blocked, so it lasts for this page */ }
    mark();
  });
}

// One day's numbers beside the pointer, or with the arrow keys. The usage page has them all in a table.
for (const chart of document.querySelectorAll(".chart")) {
  const days = [...chart.querySelectorAll("g")];
  const svg = chart.querySelector("svg");
  const tip = document.createElement("div");
  tip.className = "tip";
  tip.setAttribute("role", "status");
  tip.hidden = true;
  chart.append(tip);
  svg.tabIndex = 0;
  let current = -1;
  const show = (index) => {
    days[current]?.classList.remove("on");
    current = index;
    const day = days[index];
    tip.hidden = !day;
    if (!day) return;
    day.classList.add("on");
    const title = document.createElement("strong");
    title.textContent = day.dataset.day;
    const rows = [["", "Checks", "total"], ["match", "Match", "match"], ["needs_review", "Needs review", "needsReview"],
      ["no_match", "No match", "noMatch"], ["error", "Not checked", "error"]].map(([name, label, field]) => {
      const row = document.createElement("div");
      if (name) {
        const key = document.createElement("span");
        key.className = `key ${name}`;
        row.append(key);
      }
      const value = document.createElement("b");
      value.textContent = day.dataset[field];
      row.append(label, value);
      return row;
    });
    tip.replaceChildren(title, ...rows);
    const slot = day.querySelector(".slot").getBoundingClientRect();
    const box = chart.getBoundingClientRect();
    const right = slot.right - box.left + 8;
    const x = right + tip.offsetWidth > box.width ? slot.left - box.left - tip.offsetWidth - 8 : right;
    tip.style.transform = `translate(${Math.max(0, Math.round(x))}px, 8px)`;
  };
  days.forEach((day, i) => {
    day.querySelector("title").remove(); // or the browser shows its own as well
    day.addEventListener("pointerenter", () => show(i));
  });
  svg.addEventListener("pointerleave", () => show(-1));
  svg.addEventListener("blur", () => show(-1));
  svg.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (step) {
      event.preventDefault();
      show(Math.min(days.length - 1, Math.max(0, current + step)));
    } else if (event.key === "Escape") show(-1);
  });
}

for (const button of document.querySelectorAll("[data-copy]")) {
  if (!navigator.clipboard) continue;
  button.hidden = false;
  button.addEventListener("click", async () => {
    await navigator.clipboard.writeText(document.getElementById(button.dataset.copy).textContent);
    button.textContent = "Copied";
  });
}

// Show that a form is on its way. Cleared if the page is shown again with the back button.
document.addEventListener("submit", (event) => {
  if (!event.defaultPrevented && event.submitter) event.submitter.classList.add("busy");
});
window.addEventListener("pageshow", () => {
  for (const button of document.querySelectorAll(".busy")) button.classList.remove("busy");
});

// Add and remove rows of rules.
for (const fieldset of document.querySelectorAll("[data-rules]")) {
  const rows = fieldset.querySelector(".rows");
  const blank = rows.lastElementChild.cloneNode(true);
  const add = fieldset.querySelector(".add");
  const renumber = () => {
    [...rows.children].forEach((row, i) => {
      const label = row.querySelector("label");
      const text = row.querySelector("textarea");
      label.textContent = `${fieldset.dataset.rules}, rule ${i + 1}`;
      text.id = label.htmlFor = `${text.name}-${i + 1}`;
    });
    add.disabled = rows.children.length >= 20;
  };
  const prepare = (row) => {
    const remove = row.querySelector(".remove");
    remove.hidden = false;
    remove.addEventListener("click", () => {
      if (rows.children.length > 1) row.remove();
      else row.querySelector("textarea").value = "";
      renumber();
      add.focus();
    });
  };
  // One empty row is enough when rows can be added.
  const empty = [...rows.children].filter((row) => !row.querySelector("textarea").value);
  empty.slice(1).forEach((row) => row.remove());
  [...rows.children].forEach(prepare);
  add.hidden = false;
  add.addEventListener("click", () => {
    const row = blank.cloneNode(true);
    row.querySelector("textarea").value = "";
    row.classList.add("new");
    rows.append(row);
    prepare(row);
    renumber();
    row.querySelector("textarea").focus();
  });
  renumber();
}

// Suggest the key from the name until the person writes their own.
const key = document.querySelector("[data-suggest]");
if (key) {
  const name = document.getElementById(key.dataset.suggest);
  let own = key.value !== "";
  key.addEventListener("input", () => { own = key.value !== ""; });
  name.addEventListener("input", () => {
    if (!own) key.value = name.value.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 64);
  });
}

// The test page: send one file at a time. File names stay in this browser.
const test = document.getElementById("test");
if (test) {
  const input = document.getElementById("files");
  const chosen = document.getElementById("chosen");
  const run = document.getElementById("run");
  const progress = document.getElementById("progress");
  const results = document.getElementById("results");
  const body = results.querySelector("tbody");
  const all = document.getElementById("all");
  const meter = document.getElementById("meter");
  let samples = [];

  for (const button of all.querySelectorAll("button")) {
    button.addEventListener("click", () => {
      for (const radio of chosen.querySelectorAll(`input[value="${button.dataset.all}"]`)) radio.click();
    });
  }

  const element = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const ready = () => { run.disabled = !samples.length || samples.some((s) => !s.expected); };

  input.addEventListener("change", () => {
    chosen.replaceChildren();
    samples = [...input.files].map((file, i) => {
      const sample = { file, expected: "" };
      const group = element("fieldset");
      group.className = "sample";
      group.append(element("legend", file.name));
      for (const [value, text] of [["match", "Should match"], ["other", "Should not match"]]) {
        const label = element("label");
        const radio = element("input");
        radio.type = "radio";
        radio.name = `expected-${i}`;
        radio.value = value;
        radio.addEventListener("change", () => { sample.expected = value; ready(); });
        label.append(radio, ` ${text}`);
        group.append(label);
      }
      chosen.append(group);
      return sample;
    });
    all.hidden = samples.length < 2;
    ready();
  });

  const count = (outcome) => {
    const cell = results.querySelector(`[data-count="${outcome}"]`);
    if (cell) cell.textContent = String(Number(cell.textContent) + 1);
  };
  const failed = (sample, message) => {
    const row = element("tr");
    const name = element("th", sample.file.name);
    name.scope = "row";
    const result = element("td");
    result.append(element("strong", "Not checked"));
    row.append(name, element("td", sample.expected === "match" ? "Should match" : "Should not match"),
      result, element("td", message));
    body.append(row);
    count("unchecked");
  };

  // Returns true if there is no point in sending the rest.
  const check = async (sample) => {
    if (sample.file.size > 10 * 1024 * 1024) {
      failed(sample, "This file is larger than 10 MB.");
      return false;
    }
    const form = new FormData();
    form.append("expected", sample.expected);
    form.append("file", sample.file, "sample");
    let response, text;
    try {
      response = await fetch(test.dataset.url, {
        method: "POST", body: form, headers: { "X-CSRF-Token": test.dataset.csrf }, redirect: "error",
      });
      text = await response.text();
    } catch {
      failed(sample, "The server could not be reached.");
      return false;
    }
    if (response.ok) {
      const holder = element("template");
      holder.innerHTML = text; // our own server's escaped HTML
      const row = holder.content.querySelector("tr");
      row.querySelector("[data-file]").textContent = sample.file.name;
      body.append(row);
      count(row.dataset.outcome);
      return false;
    }
    const error = new DOMParser().parseFromString(text, "text/html").querySelector("[data-error]");
    failed(sample, error ? error.textContent : "Something went wrong.");
    return [401, 403].includes(response.status) || error?.dataset.code === "monthly_limit_reached";
  };

  test.addEventListener("submit", async (event) => {
    event.preventDefault();
    run.disabled = input.disabled = true;
    body.replaceChildren();
    for (const cell of results.querySelectorAll("[data-count]")) cell.textContent = "0";
    results.hidden = false;
    meter.max = samples.length;
    meter.value = 0;
    meter.hidden = false;
    run.classList.add("busy");
    let stopped = false;
    for (const [i, sample] of samples.entries()) {
      progress.textContent = `Checking ${i + 1} of ${samples.length}`;
      stopped = await check(sample);
      meter.value = i + 1;
      if (stopped) break;
    }
    progress.textContent = stopped ? "Stopped. See the last row." : `Done: ${samples.length} checked.`;
    input.disabled = false;
    run.classList.remove("busy");
    ready();
  });
}
