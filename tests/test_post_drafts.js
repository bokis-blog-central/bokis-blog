const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "..", "static", "app.js"), "utf8");
const initializer = script.slice(script.indexOf("function draftWordCount("),
  script.indexOf("function initializeHiddenBok()"));

function setup(fetchOverride) {
  const names = ["title", "body", "video_url", "text_color", "title_color",
    "background_color", "accent_color", "surface_color", "button_text_color"];
  const elements = Object.fromEntries(names.map((name) => [name, { name, value: "" }]));
  elements.image = { files: [], value: "" };
  elements.remove_image = { checked: false };
  const handlers = {};
  const status = { textContent: "" };
  let submitted;
  const form = {
    dataset: { draftId: "7", draftUser: "2", draftSave: "/draft/7/save",
      draftEdit: "/draft/7", draftList: "/drafts" },
    elements,
    querySelector(selector) {
      return { "[data-draft-status]": status, "[data-draft-image]": { hidden: true },
        "[data-post-editor]": null }[selector];
    },
    addEventListener(name, fn) { handlers[name] = fn; },
    requestSubmit(button) { submitted = button; },
  };
  const storage = new Map();
  let interval;
  let delay;
  let request;
  const context = {
    document: { querySelector: () => form, querySelectorAll: () => [] },
    localStorage: {
      getItem: (key) => storage.get(key) || null,
      setItem: (key, value) => storage.set(key, value),
      removeItem: (key) => storage.delete(key),
    },
    location: { pathname: "/draft/7" },
    history: {},
    window: { confirm: () => true },
    setInterval: (fn, ms) => { interval = fn; delay = ms; },
    setTimeout, clearTimeout,
    FormData: class { constructor() { this.title = elements.title.value; } },
    fetch: fetchOverride || (async (_url, options) => {
      request = options.body;
      return { ok: true, redirected: false, json: async () => ({ has_image: false }) };
    }),
    console,
  };
  vm.runInNewContext(`${initializer}\ninitializeDrafts();`, context);
  return { elements, handlers, storage, status, tick: () => interval(),
    getDelay: () => delay, getRequest: () => request, getSubmitted: () => submitted };
}

test("keeps recent edits locally and autosaves them after one minute", async () => {
  const page = setup();
  assert.equal(page.getDelay(), 60000);
  page.elements.body.value = Array(20).fill("word").join(" ");
  page.elements.title.value = "Unfinished";
  page.handlers.input({ target: page.elements.title });
  assert.equal(JSON.parse(page.storage.get("boki-draft-2-7")).title, "Unfinished");
  page.tick();
  await new Promise(setImmediate);
  assert.equal(page.getRequest().title, "Unfinished");
  assert.equal(page.storage.size, 0);
  assert.equal(page.status.textContent, "Draft saved.");
});

test("keeps newer recovery data when an older save finishes", async () => {
  let finish;
  const page = setup(() => new Promise((resolve) => { finish = resolve; }));
  page.elements.body.value = Array(20).fill("word").join(" ");
  page.elements.title.value = "First";
  page.handlers.input({ target: page.elements.title });
  page.tick();
  page.elements.title.value = "Newer";
  page.handlers.input({ target: page.elements.title });
  finish({ ok: true, redirected: false, json: async () => ({ has_image: false }) });
  await new Promise(setImmediate);
  assert.equal(JSON.parse(page.storage.get("boki-draft-2-7")).title, "Newer");
  assert.match(page.status.textContent, /newer changes/i);
});

test("does not recover or autosave short edits, retaining the last eligible version", async () => {
  const page = setup();
  page.elements.body.value = Array(19).fill("word").join(" ") + " [b][/b]";
  page.handlers.input({ target: page.elements.body });
  page.tick();
  await new Promise(setImmediate);
  assert.equal(page.storage.size, 0);
  assert.equal(page.getRequest(), undefined);
  page.elements.body.value = "[b]" + Array(20).fill("word").join(" ") + "[/b]";
  page.handlers.input({ target: page.elements.body });
  const valid = page.storage.get("boki-draft-2-7");
  assert.ok(valid);
  page.elements.body.value = "short";
  page.handlers.input({ target: page.elements.body });
  page.tick();
  await new Promise(setImmediate);
  assert.equal(page.storage.get("boki-draft-2-7"), valid);
  assert.equal(page.getRequest(), undefined);
});

test("short posts can still be published without saving a draft", async () => {
  const page = setup();
  page.elements.body.value = "short post";
  const button = { hasAttribute: () => false };
  let prevented = false;
  await page.handlers.submit({ submitter: button, preventDefault: () => { prevented = true; } });
  assert.equal(prevented, true);
  assert.equal(page.getSubmitted(), button);
  assert.equal(page.getRequest(), undefined);
});

test("lists local crash recovery only for eligible drafts", () => {
  const item = (id) => ({
    dataset: { draftUser: "2", localDraft: id },
    hidden: true,
    title: { textContent: "" },
    querySelector() { return this.title; },
  });
  const short = item("1");
  const eligible = item("2");
  const empty = { hidden: false };
  const storage = {
    "boki-draft-2-1": JSON.stringify({ title: "Short", body: Array(19).fill("word").join(" ") }),
    "boki-draft-2-2": JSON.stringify({ title: "Long", body: Array(20).fill("word").join(" ") }),
  };
  const document = {
    querySelector: (selector) => selector === "[data-no-drafts]" ? empty : null,
    querySelectorAll: (selector) => selector === "[data-local-draft]" ? [short, eligible] : [],
  };
  vm.runInNewContext(`${initializer}\ninitializeDrafts();`, {
    document, localStorage: { getItem: (key) => storage[key] }, console,
  });
  assert.equal(short.hidden, true);
  assert.equal(eligible.hidden, false);
  assert.equal(eligible.title.textContent, "Long");
  assert.equal(empty.hidden, true);
});
