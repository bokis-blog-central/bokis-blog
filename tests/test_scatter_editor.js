const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "..", "static", "app.js"), "utf8");
const component = script.slice(script.indexOf("  const scatterKeys ="),
  script.indexOf("  const currentGrid =", script.indexOf("  const scatterKeys =")));

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.dataset = {};
    this.attributes = {};
    this.listeners = {};
  }
  append(...children) {
    children.forEach((child) => { child.parent = this; this.children.push(child); });
  }
  querySelectorAll(selector) {
    const dataKey = {
      "[data-scatter-row]": "scatterRow",
      "[data-scatter-number]": "scatterNumber",
      "[data-crossword-scatter]": "crosswordScatter",
    }[selector];
    return this.children.flatMap((child) => [
      ...((dataKey && Object.hasOwn(child.dataset, dataKey)) || child.tag === selector ? [child] : []),
      ...child.querySelectorAll(selector),
    ]);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0]; }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  remove() { this.parent.children = this.parent.children.filter((child) => child !== this); }
}

test("scatter editor retains clue keys and renumbers after removal", () => {
  const container = new Element("div");
  let refreshed = 0;
  const context = {
    clues: { "S-2": "First ~!scat(1,1)(1,2)", "S-5": "Second ~!scat(2,1)(2,2)" },
    scatterContainer: container,
    document: { createElement: (tag) => new Element(tag) },
    applyConnections: () => { refreshed++; },
    crosswordEntryList: () => [],
    currentGrid: () => "",
  };
  vm.runInNewContext(`${component}
    scatterKeys.forEach((key) => addScatterHint(key, clues[key]));
    globalThis.addNew = () => addScatterHint(\`S-\${nextScatterId++}\`, "");
  `, context);
  let rows = container.querySelectorAll("[data-scatter-row]");
  assert.equal(rows[0].querySelector("[data-crossword-scatter]").value, context.clues["S-2"]);
  assert.equal(rows[1].querySelector("[data-crossword-scatter]").dataset.crosswordScatter, "S-5");
  rows[0].querySelector("button").listeners.click();
  rows = container.querySelectorAll("[data-scatter-row]");
  assert.equal(rows[0].querySelector("[data-crossword-scatter]").attributes["aria-label"], "Scatter hint 1");
  assert.equal(rows[0].querySelector("[data-crossword-scatter]").dataset.crosswordScatter, "S-5");
  assert.equal(refreshed, 1);
  assert.equal(context.addNew().dataset.crosswordScatter, "S-6");
});
