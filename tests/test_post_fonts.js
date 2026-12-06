const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "..", "static", "app.js"), "utf8");
const initializer = script.slice(script.indexOf("function renderPostPreview("),
  script.indexOf("function initializeHiddenBok()"));

function setup(text, start, end, choice = "impact") {
  const body = {
    value: text, selectionStart: start, selectionEnd: end, maxLength: 20000,
    setRangeText(value, from, to) {
      this.value = this.value.slice(0, from) + value + this.value.slice(to);
    },
    focus() {},
    setSelectionRange(from, to) { this.selectionStart = from; this.selectionEnd = to; },
    dispatchEvent() {},
  };
  const font = { value: choice };
  const status = { textContent: "" };
  let handler;
  const apply = { addEventListener: (_, listener) => { handler = listener; } };
  const document = {
    querySelectorAll: () => [],
    querySelector: (selector) => ({
      "[data-post-font]": font, "[data-apply-post-font]": apply, "[data-post-font-status]": status,
    })[selector],
    getElementById: () => body,
  };
  vm.runInNewContext(`${initializer}\ninitializeFormatting();`, {
    document, Event: class {},
  });
  return { body, font, status, apply: () => handler() };
}

test("applies a font to each selected paragraph", () => {
  const page = setup("one\n\ntwo", 0, 8);
  page.apply();
  assert.equal(page.body.value, "[font=impact]one[/font]\n\n[font=impact]two[/font]");
});

test("inserts font tags at the cursor and reports invalid operations", () => {
  const page = setup("hello", 2, 2, "");
  page.apply();
  assert.equal(page.body.value, "hello");
  assert.match(page.status.textContent, /Choose/);
  page.font.value = "impact";
  page.apply();
  assert.equal(page.body.value, "he[font=impact][/font]llo");
  assert.equal(page.body.selectionStart, 15);
  const full = setup("x".repeat(20000), 0, 1);
  full.apply();
  assert.equal(full.body.value.length, 20000);
  assert.match(full.status.textContent, /character limit/);
});

test("serializes styled text across paragraph boundaries", () => {
  const context = { Node: { TEXT_NODE: 3, ELEMENT_NODE: 1 } };
  vm.runInNewContext(initializer, context);
  const text = (value) => ({ nodeType: 3, nodeValue: value });
  const element = (tagName, children, classNames = []) => {
    const node = { nodeType: 1, tagName, childNodes: children, classList: classNames,
      getAttribute: () => null };
    children.forEach((child, index) => {
      child.parentNode = node;
      child.previousSibling = children[index - 1] || null;
    });
    return node;
  };
  const editor = element("DIV", [
    element("STRONG", [text("first\n")]),
    text("\n"),
    element("SPAN", [element("EM", [text("second")])], ["post-font-impact"]),
  ]);
  assert.equal(context.serializePostEditor(editor),
    "[b]first[/b]\n\n[font=impact][i]second[/i][/font]");
});

test("does not turn a styled empty line into an extra line", () => {
  const context = { Node: { TEXT_NODE: 3, ELEMENT_NODE: 1 } };
  vm.runInNewContext(initializer, context);
  const text = (value) => ({ nodeType: 3, nodeValue: value });
  const element = (tagName, children) => {
    const node = { nodeType: 1, tagName, childNodes: children, classList: [], getAttribute: () => null };
    children.forEach((child, index) => {
      child.parentNode = node;
      child.previousSibling = children[index - 1] || null;
    });
    return node;
  };
  const editor = element("DIV", [
    element("B", [text("first")]),
    element("DIV", [element("B", [element("BR", [])])]),
    element("DIV", [element("B", [text("second")])]),
  ]);
  assert.equal(context.serializePostEditor(editor), "[b]first[/b]\n\n[b]second[/b]");
});

test("serializes browser inline styling", () => {
  const context = { Node: { TEXT_NODE: 3, ELEMENT_NODE: 1 } };
  vm.runInNewContext(initializer, context);
  const text = { nodeType: 3, nodeValue: "Styled" };
  const span = { nodeType: 1, tagName: "SPAN", childNodes: [text], classList: [],
    getAttribute: () => null, style: { fontFamily: '"post-font-impact"', fontWeight: "700",
      fontStyle: "italic", textDecorationLine: "underline line-through" } };
  const editor = { childNodes: [span] };
  assert.equal(context.serializePostEditor(editor),
    "[font=impact][b][i][u][s]Styled[/s][/u][/i][/b][/font]");
});

test("serializes selected text size and the default font", () => {
  const context = { Node: { TEXT_NODE: 3, ELEMENT_NODE: 1 } };
  vm.runInNewContext(initializer, context);
  const text = { nodeType: 3, nodeValue: "Styled" };
  const span = { nodeType: 1, tagName: "SPAN", childNodes: [text], classList: ["post-font-default"],
    getAttribute: () => null, style: { fontSize: "24px" } };
  assert.equal(context.serializePostEditor({ childNodes: [span] }),
    "[font=default][size=24]Styled[/size][/font]");
});
