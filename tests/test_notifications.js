const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "..", "static", "app.js"), "utf8");
const bellFunction = script.slice(script.indexOf("function initializeNotificationBell"), script.indexOf("function initializeLikeButtons"));
const likeFunction = script.slice(script.indexOf("function initializeLikeButtons"), script.indexOf("function initializeScoreAdminSearch"));
const tick = () => new Promise((resolve) => setImmediate(resolve));

test("bell refreshes counts, reports errors, and retries when visible", async () => {
  let badge = null;
  const attributes = {};
  const listeners = {};
  const calls = [];
  let result = { unread: 2 };
  const bell = {
    dataset: { unreadUrl: "/notifications/unread" },
    querySelector: () => badge,
    append(element) { badge = element; },
    setAttribute(name, value) { attributes[name] = value; },
  };
  const document = {
    hidden: false,
    querySelector: () => bell,
    createElement() {
      return { setAttribute() {}, remove() { badge = null; } };
    },
    addEventListener(name, callback) { listeners[name] = callback; },
  };
  const context = {
    document,
    window: {
      setInterval(callback, delay) { listeners.interval = callback; assert.equal(delay, 30000); },
      addEventListener(name, callback) { listeners[name] = callback; },
    },
    fetch: async (url, options) => {
      calls.push({ url, options });
      if (result instanceof Error) throw result;
      return { ok: true, json: async () => result };
    },
    console: { error() {} },
  };
  vm.runInNewContext(`${bellFunction} initializeNotificationBell();`, context);
  await tick();
  assert.equal(calls[0].url, "/notifications/unread");
  assert.equal(calls[0].options.cache, "no-store");
  assert.equal(badge.textContent, "2");
  assert.equal(attributes["aria-label"], "Notifications, 2 unread");

  document.hidden = true;
  listeners.interval();
  await tick();
  assert.equal(calls.length, 1);
  document.hidden = false;
  result = { unread: 0 };
  listeners.visibilitychange();
  await tick();
  assert.equal(badge, null);
  assert.equal(attributes["aria-label"], "Notifications");

  result = new Error("offline");
  listeners.interval();
  await tick();
  assert.equal(badge.textContent, "!");
  assert.match(attributes["aria-label"], /unavailable/);
  result = { unread: 3 };
  listeners.focus();
  await tick();
  assert.equal(badge.textContent, "3");
  assert.equal(bell.title, "Notifications");
});

test("a successful AJAX like immediately refreshes notifications", async () => {
  let submit;
  let refreshed = 0;
  const button = {
    classList: { toggle() {} },
    setAttribute() {},
    getAttribute() { return null; },
    querySelector() { return null; },
    textContent: "",
  };
  const form = {
    action: "/post/1/like",
    querySelector: () => button,
    addEventListener(_name, callback) { submit = callback; },
  };
  const context = {
    document: { querySelectorAll: () => [form] },
    fetch: async () => ({ ok: true, json: async () => ({ liked: true, like_count: 1 }) }),
    FormData: function () {},
    URLSearchParams: function () {},
    console,
    refreshNotifications: () => { refreshed++; },
  };
  vm.runInNewContext(`${likeFunction} initializeLikeButtons(refreshNotifications);`, context);
  await submit({ preventDefault() {} });
  assert.equal(refreshed, 1);
  assert.equal(button.disabled, false);
});

test("a refresh requested during an in-flight check fetches again", async () => {
  let release;
  let requests = 0;
  let badge;
  const bell = {
    dataset: { unreadUrl: "/notifications/unread" },
    querySelector: () => badge,
    append(element) { badge = element; },
    setAttribute() {},
  };
  const context = {
    document: {
      querySelector: () => bell,
      createElement: () => ({ setAttribute() {}, remove() { badge = null; } }),
      addEventListener() {},
    },
    window: { setInterval() {}, addEventListener() {} },
    fetch: async () => {
      requests++;
      if (requests === 1) await new Promise((resolve) => { release = resolve; });
      return { ok: true, json: async () => ({ unread: requests }) };
    },
    console,
  };
  const refresh = vm.runInNewContext(`${bellFunction} initializeNotificationBell();`, context);
  const pending = refresh();
  release();
  await pending;
  assert.equal(requests, 2);
  assert.equal(badge.textContent, "2");
});
