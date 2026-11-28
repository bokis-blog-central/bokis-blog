const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "..", "static", "app.js"), "utf8");
const initializer = script.slice(script.indexOf("function initializeBoknections()"),
  script.indexOf("function initializeFormatting()"));

function setup(serverPlacement, legacyPlacement, response) {
  const slot = () => ({
    child: null,
    append(tile) { this.child = tile; tile.parentElement = this; },
    querySelector() { return this.child; },
    setAttribute() {},
    addEventListener() {},
  });
  const slots = [slot(), slot(), slot()];
  const field = { querySelectorAll: () => slots };
  const tile = { dataset: { word: "one" }, setAttribute() {}, addEventListener() {} };
  const pool = { append() {}, addEventListener() {} };
  tile.parentElement = pool;
  const button = { addEventListener() {} };
  const status = { textContent: "" };
  const root = {
    dataset: { playable: "true", storageKey: "legacy", version: "1",
      placement: JSON.stringify(serverPlacement), progressUrl: "/boknections/progress",
      csrf: "token" },
    querySelector: (selector) => ({
      "[data-bokn-status]": status, "[data-bokn-pool]": pool,
      "[data-bokn-check]": button, "[data-bokn-wild]": null,
    })[selector],
    querySelectorAll: (selector) => ({
      "[data-bokn-tile]": [tile], "[data-bokn-field]": [field],
    })[selector] || [],
  };
  const values = new Map(legacyPlacement ? [["legacy", JSON.stringify(legacyPlacement)]] : []);
  const storage = {
    getItem: (key) => values.get(key) ?? null,
    removeItem: (key) => values.delete(key),
  };
  const requests = [];
  vm.runInNewContext(`${initializer}\ninitializeBoknections();`, {
    document: { querySelector: (selector) => selector === "[data-boknections]" ? root : null },
    sessionStorage: { getItem: () => null, removeItem() {} },
    localStorage: storage, URLSearchParams, console,
    fetch: async (url, options) => { requests.push({ url, options }); return response; },
  });
  return { slots, values, requests, status };
}

test("legacy live placement migrates to the account and survives failed saves", async () => {
  const legacy = { groups: [["one", null, null]], wild: null };
  const success = setup(null, legacy, { ok: true });
  await new Promise(setImmediate);
  assert.equal(success.slots[0].child.dataset.word, "one");
  assert.equal(success.requests[0].options.body.get("version"), "1");
  assert.deepEqual(JSON.parse(success.requests[0].options.body.get("state")), legacy);
  assert.equal(success.values.has("legacy"), false);

  const failure = setup(null, legacy, { ok: false });
  await new Promise(setImmediate);
  assert.equal(failure.values.has("legacy"), true);
  assert.equal(failure.status.textContent, "Could not save your placement.");
});

test("account placement takes priority over an old browser placement", async () => {
  const page = setup({ groups: [[null, "one", null]], wild: null },
    { groups: [["one", null, null]], wild: null }, { ok: true });
  await new Promise(setImmediate);
  assert.equal(page.slots[1].child.dataset.word, "one");
  assert.equal(page.requests.length, 0);
});
