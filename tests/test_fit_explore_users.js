const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "..", "static", "app.js"), "utf8");
const fitFunction = script.slice(script.indexOf("function fitExploreUsers()"), script.indexOf("\ninitializeArchiveFilter();"));

function fit({ url = "https://example.test/explore?type=all", page = "1", total = "80", postsHeight = 1200, rowCount = 10 } = {}) {
  let destination = null;
  const rows = Array.from({ length: rowCount }, () => ({ getBoundingClientRect: () => ({ height: 40 }) }));
  const users = { children: rows };
  const section = { dataset: { userPage: page, userTotal: total }, querySelector: () => users };
  const document = { querySelector: (selector) => selector === "[data-user-pagination]" ? section : {
    getBoundingClientRect: () => ({ height: postsHeight }),
  } };
  const window = {
    location: { href: url, replace: (value) => { destination = value; } },
    getComputedStyle: () => ({ rowGap: "10px", marginBottom: "20px" }),
    history: { state: null, replaceState: (_state, _title, value) => { destination = value; } },
  };
  vm.runInNewContext(`${fitFunction}\nfitExploreUsers();`, { document, window, URL });
  return destination && new URL(destination);
}

test("user page size fits the posts column and retains filters", () => {
  const url = fit({ url: "https://example.test/explore?q=test&type=all&sort=liked&page=2" });
  assert.equal(url.searchParams.get("user_per_page"), "24");
  assert.equal(url.searchParams.get("user_fit"), "1");
  assert.equal(url.searchParams.get("q"), "test");
  assert.equal(url.searchParams.get("page"), "2");
});

test("refines the page size using the larger sample and finalizes the URL", () => {
  const url = fit({ url: "https://example.test/explore?user_per_page=20&user_fit=1", rowCount: 20 });
  assert.equal(url.searchParams.get("user_per_page"), "24");
  assert.equal(url.searchParams.get("user_fit"), null);
});

test("existing page sizes and later user pages are not recalculated", () => {
  assert.equal(fit({ url: "https://example.test/explore?user_per_page=23" }), null);
  assert.equal(fit({ page: "2" }), null);
});
