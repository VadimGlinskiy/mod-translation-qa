// Regression checks for clearing stale progress after a stopped check.
// Run with: node desktop/tests/progress.js
const assert = require("assert");

global.window = {};
require("../src/core/progress.js");

const classes = new Set(["indeterminate"]);
const ui = {
  bar: { hidden: false },
  fill: {
    classList: {
      remove(name) { classes.delete(name); },
    },
    style: { width: "63%" },
  },
  text: { textContent: "LondonWorldSpace · 63%" },
};

window.ModQAProgress.clear(ui);
assert.strictEqual(ui.bar.hidden, true);
assert.strictEqual(ui.fill.style.width, "0%");
assert.strictEqual(classes.has("indeterminate"), false);
assert.strictEqual(ui.text.textContent, "");

console.log("DT09_PROGRESS_RESET_OK");
