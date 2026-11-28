const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "..", "static", "app.js"), "utf8");

test("archive sort and dates submit automatically", () => {
  const sort = { value: "new", addEventListener: (type, handler) => { sort.change = handler; } };
  const inputs = Array.from({ length: 2 }, () => ({
    addEventListener(type, handler) { this.change = handler; },
  }));
  const dates = { hidden: true, querySelectorAll: () => inputs };
  let submissions = 0;
  const form = {
    querySelector: (selector) => selector === "[data-archive-sort]" ? sort : dates,
    requestSubmit: () => { submissions++; },
  };
  const document = {
    addEventListener: () => {},
    querySelector: (selector) => selector === "[data-archive-filter]" ? form : null,
    querySelectorAll: () => [],
  };
  vm.runInNewContext(script, {
    document, window: { addEventListener: () => {} }, localStorage: { removeItem: () => {} }, console,
  });
  sort.value = "custom";
  sort.change();
  assert.equal(dates.hidden, false);
  assert.equal(submissions, 1);
  inputs[0].change();
  inputs[1].change();
  assert.equal(submissions, 3);
  sort.value = "old";
  sort.change();
  assert.equal(dates.hidden, true);
  assert.equal(submissions, 4);
});
