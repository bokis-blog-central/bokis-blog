const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "..", "static", "app.js"), "utf8");
const solver = script.slice(script.indexOf("function initializeCrosswordSolver()"),
  script.indexOf("function initializeAdminSearch()"));
const normalize = script.slice(script.indexOf("const CROSSWORD_CELL_CHARACTERS"),
  script.indexOf("function normalizedColor"));

function createSolver(indexes, entryData) {
  const document = { activeElement: null };
  const squares = indexes.map((index) => {
    const classes = new Set();
    return {
      dataset: { row: String(Math.floor(index / 15) + 1), col: String(index % 15 + 1) },
      classList: {
        add: (name) => classes.add(name),
        remove: (name) => classes.delete(name),
        contains: (name) => classes.has(name),
      },
      setAttribute() {},
    };
  });
  const cells = indexes.map((index, i) => {
    const listeners = {};
    return {
      dataset: { crosswordCell: String(index) },
      value: "",
      addEventListener: (name, callback) => { listeners[name] = callback; },
      dispatch: (name, event = {}) => listeners[name]?.(event),
      closest: () => squares[i],
      select() {},
      focus() {
        if (document.activeElement === this) return;
        document.activeElement?.dispatch("blur");
        document.activeElement = this;
        this.dispatch("focus");
      },
      click() {
        this.dispatch("mousedown");
        this.focus();
        this.dispatch("click");
      },
      type(value) {
        this.value = value;
        this.dispatch("input");
      },
    };
  });
  const entries = entryData.map((data) => {
    const listeners = {};
    return {
      dataset: data,
      parentElement: { append() {} },
      querySelector: () => null,
      addEventListener: (name, callback) => { listeners[name] = callback; },
      click: () => listeners.click(),
    };
  });
  document.querySelectorAll = (selector) => {
    if (selector === "[data-crossword-entry]") return entries;
    if (selector === "[data-crossword-cell]") return cells;
    if (selector === "[data-crossword-square]") return squares;
    if (selector === ".crossword-square.is-active-word") {
      return squares.filter((square) => square.classList.contains("is-active-word"));
    }
    return [];
  };
  document.querySelector = (selector) => {
    const match = selector.match(/^\[data-crossword-entry\]\[data-direction="(.*?)"\]\[data-row="(.*?)"\]\[data-col="(.*?)"\]$/);
    if (match) return entries.find((entry) => entry.dataset.direction === match[1]
      && entry.dataset.row === match[2] && entry.dataset.col === match[3]) ?? null;
    return null;
  };
  vm.runInNewContext(`${normalize}\n${solver}\ninitializeCrosswordSolver();`, {
    document,
    window: { addEventListener() {} },
    localStorage: { removeItem() {} },
    setTimeout() {},
    clearTimeout() {},
  });
  return { document, cells: new Map(cells.map((cell) => [Number(cell.dataset.crosswordCell), cell])),
    entries, squares: new Map(indexes.map((index, i) => [index, squares[i]])) };
}

test("isolated scatter cells advance and backspace in clue order", () => {
  const { document, cells, squares } = createSolver([0, 32, 100], [
    { direction: "scatter", cells: "32,0,100", row: "2", col: "2" },
  ]);
  cells.get(32).click();
  assert.ok(squares.get(100).classList.contains("is-active-word"));
  cells.get(32).type("A");
  assert.equal(document.activeElement, cells.get(0));
  cells.get(0).type("B");
  assert.equal(document.activeElement, cells.get(100));
  let prevented = false;
  cells.get(100).dispatch("keydown", { key: "Backspace", preventDefault: () => { prevented = true; } });
  assert.ok(prevented);
  assert.equal(document.activeElement, cells.get(0));
  cells.get(0).click();
  cells.get(0).type("C");
  assert.equal(document.activeElement, cells.get(100));
});

test("shared cells switch between regular and multiple scatter answers", () => {
  const { document, cells, entries } = createSolver([0, 1, 32, 100], [
    { direction: "across", row: "0", col: "0", length: "2" },
    { direction: "scatter", cells: "0,32", row: "0", col: "0" },
    { direction: "scatter", cells: "0,100", row: "0", col: "0" },
  ]);
  cells.get(0).click();
  cells.get(0).type("A");
  assert.equal(document.activeElement, cells.get(1));
  cells.get(0).click();
  cells.get(0).click();
  cells.get(0).type("B");
  assert.equal(document.activeElement, cells.get(32));
  cells.get(0).click();
  let prevented = false;
  cells.get(0).dispatch("keydown", { key: " ", preventDefault: () => { prevented = true; } });
  assert.ok(prevented);
  cells.get(0).type("C");
  assert.equal(document.activeElement, cells.get(100));
  entries[1].click();
  assert.equal(document.activeElement, cells.get(32));
  cells.get(32).type("D");
  cells.get(0).click();
  cells.get(0).type("E");
  assert.equal(document.activeElement, cells.get(32));
});
