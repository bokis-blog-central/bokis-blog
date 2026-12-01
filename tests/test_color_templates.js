const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = readFileSync(join(__dirname, "..", "static", "app.js"), "utf8");
const colorFunction = script.slice(script.indexOf("function normalizedColor"), script.indexOf("function updateColorPreview"));
const templateFunction = script.slice(script.indexOf("function initializeColorTemplates"), script.indexOf("function initializeAvatarCrop"));

function openEditor(storage) {
  const fields = {};
  const names = ["title_color", "text_color", "background_color", "accent_color", "surface_color", "button_text_color"];
  names.forEach((name) => { fields[name] = { value: "#123456", dispatchEvent() {} }; });
  const controls = {
    "[data-template-name]": { value: "" },
    "[data-template-status]": { textContent: "" },
    "[data-template-list]": {
      value: "", options: [],
      replaceChildren(option) { this.options = [option]; },
      add(option) { this.options.push(option); },
    },
  };
  for (const selector of ["[data-template-save]", "[data-template-load]", "[data-template-delete]"]) {
    controls[selector] = { addEventListener(_type, handler) { this.click = handler; } };
  }
  const form = {
    dataset: { colorTemplates: "7" },
    elements: { namedItem(name) { return fields[name]; } },
    querySelector(selector) { return controls[selector]; },
  };
  const context = {
    document: { querySelector: () => form },
    localStorage: {
      getItem: (key) => storage.get(key) || null,
      setItem: (key, value) => storage.set(key, value),
    },
    Option: function (text, value) { this.text = text; this.value = value; },
    Event: function () {},
  };
  vm.runInNewContext(`const HEX_COLOR = /^#?[0-9a-f]{6}$/i; ${colorFunction} ${templateFunction} initializeColorTemplates();`, context);
  return { fields, controls };
}

test("color templates persist, apply and delete on this browser", () => {
  const storage = new Map();
  const first = openEditor(storage);
  first.controls["[data-template-name]"].value = "My colors";
  first.controls["[data-template-save]"].click();
  const second = openEditor(storage);
  second.controls["[data-template-list]"].value = "My colors";
  second.fields.title_color.value = "#FFFFFF";
  second.controls["[data-template-load]"].click();
  assert.equal(second.fields.title_color.value, "#123456");
  second.controls["[data-template-delete]"].click();
  assert.equal(JSON.parse(storage.get("boki-color-templates-7"))["My colors"], undefined);
});
