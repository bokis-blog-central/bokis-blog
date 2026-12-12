const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "..", "static", "app.js"), "utf8");
const initializer = script.slice(script.indexOf("function initializeHiddenBok()"),
  script.indexOf("function initializeNotificationBell()"));

function setup(response) {
  const primary = { hidden: false };
  const alternate = { hidden: true };
  const button = { disabled: false, textContent: "Show alternate hint" };
  const status = { textContent: "" };
  const choice = { value: "1" };
  let handler;
  let request;
  const form = {
    action: "/hidden-bok/hint",
    elements: { enabled: choice },
    querySelector: (selector) => selector === "button" ? button : status,
    addEventListener: (_, listener) => { handler = listener; },
  };
  const document = {
    querySelector: (selector) => ({
      "[data-hidden-hint-form]": form,
      "[data-primary-hint]": primary,
      "[data-alternate-hint]": alternate,
    })[selector] || null,
  };
  vm.runInNewContext(`${initializer}\ninitializeHiddenBok();`, {
    document, URLSearchParams, FormData: class {
      constructor() { return [["enabled", choice.value], ["version", "1"]]; }
    },
    fetch: async (url, options) => { request = { url, options }; return response; },
  });
  return { primary, alternate, button, status, choice, handler, request: () => request };
}

test("switching the hint updates the display after saving the choice", async () => {
  const page = setup({ ok: true, json: async () => ({ enabled: true }) });
  await page.handler({ preventDefault() {} });
  assert.equal(page.request().options.body.get("enabled"), "1");
  assert.equal(page.primary.hidden, true);
  assert.equal(page.alternate.hidden, false);
  assert.equal(page.choice.value, "0");
  assert.equal(page.button.textContent, "Show primary hint");
  assert.equal(page.button.disabled, false);
});

test("an unavailable hint leaves the display unchanged and reports the error", async () => {
  const page = setup({ ok: false, json: async () => ({ error: "Hint unavailable." }) });
  await page.handler({ preventDefault() {} });
  assert.equal(page.primary.hidden, false);
  assert.equal(page.alternate.hidden, true);
  assert.equal(page.choice.value, "1");
  assert.equal(page.status.textContent, "Hint unavailable.");
  assert.equal(page.button.disabled, false);
});

test("Hidden Bok checks with the check button outside its answer form", async () => {
  const button = { disabled: false };
  const status = { textContent: "" };
  const input = { value: "", addEventListener() {} };
  let submit;
  const form = { addEventListener: (_, listener) => { submit = listener; } };
  const word = { querySelectorAll: () => [input] };
  const root = {
    dataset: { csrf: "csrf", version: "1", progressUrl: "/progress" },
    querySelector: (selector) => ({
      "[data-hidden-form]": form,
      "[data-hidden-status]": status,
      "[data-hidden-check]": button,
    })[selector],
    querySelectorAll: () => [word],
  };
  vm.runInNewContext(`${initializer}\ninitializeHiddenBok();`, {
    document: { querySelector: (selector) => selector === "[data-hidden-bok]" ? root : null },
    window: { addEventListener() {} },
    Intl, URLSearchParams, clearTimeout() {}, setTimeout() {},
    fetch: async () => ({ ok: true, json: async () => ({ solved: false, cells: [["A"]] }) }),
  });
  await submit({ preventDefault() {} });
  assert.equal(status.textContent, "Fill every box before checking.");
  assert.equal(button.disabled, false);
  input.value = "A";
  await submit({ preventDefault() {} });
  assert.equal(status.textContent, "Not quite. Correct characters have been kept.");
  assert.equal(button.disabled, false);
  assert.equal(input.disabled, false);
});

test("incorrect checks display saved correct characters and prevent edits in flight", async () => {
  const button = { disabled: false };
  const status = { textContent: "" };
  const inputs = ["A", "X"].map((value) => ({ value, disabled: false, addEventListener() {} }));
  let submit;
  let finish;
  const form = { addEventListener: (_, listener) => { submit = listener; } };
  const root = {
    dataset: { csrf: "csrf", version: "1", checkUrl: "/check" },
    querySelector: (selector) => ({
      "[data-hidden-form]": form,
      "[data-hidden-status]": status,
      "[data-hidden-check]": button,
    })[selector],
    querySelectorAll: () => [{ querySelectorAll: () => inputs }],
  };
  vm.runInNewContext(`${initializer}\ninitializeHiddenBok();`, {
    document: { querySelector: (selector) => selector === "[data-hidden-bok]" ? root : null },
    window: { addEventListener() {} },
    Intl, URLSearchParams, clearTimeout() {}, setTimeout() {},
    fetch: () => new Promise((resolve) => { finish = resolve; }),
  });
  const checking = submit({ preventDefault() {} });
  await Promise.resolve();
  assert.ok(inputs.every((input) => input.disabled));
  finish({ ok: true, json: async () => ({ solved: false, cells: [["A", ""]] }) });
  await checking;
  assert.deepEqual(inputs.map((input) => input.value), ["A", ""]);
  assert.ok(inputs.every((input) => !input.disabled));
  assert.equal(status.textContent, "Not quite. Correct characters have been kept.");
});
