// Bulk replacement permission and one-preview lifecycle regression checks.
// Run with: node desktop/tests/bulk_replace.js
const assert = require("assert");
global.window = {};
require("../src/core/state.js");
require("../src/features/bulk_replace.js");

function makeElement() {
  const handlers = new Map();
  return {
    value: "",
    checked: true,
    disabled: false,
    hidden: true,
    textContent: "",
    innerHTML: "",
    addEventListener(name, callback) { handlers.set(name, callback); },
    async click() { await handlers.get("click")?.(); },
    querySelectorAll() { return []; },
    focus() {},
  };
}

const ids = ["bulkPanel", "bulkToggleBtn", "bulkFind", "bulkReplace", "bulkCaseCb", "bulkScopeSel", "bulkPreviewBtn", "bulkApplyBtn", "bulkUndoBtn", "bulkInfo", "bulkSamples"];
const elements = Object.fromEntries(ids.map((id) => [id, makeElement()]));
global.document = { getElementById: (id) => elements[id] || null };

async function testReadonlyBlocksPreviewAndApply() {
  const state = window.ModQAState.create();
  const token = state.openProject({ sourcePath: "a.xml", targetPath: "a.xml", mode: "readonly" });
  let calls = 0;
  const bulk = window.ModQABulkReplace.create({
    state,
    projectCall: async () => { calls += 1; return { ok: true, result: {} }; },
    getSelectedIds: () => new Set(["1"]),
    esc: String,
  });
  assert.strictEqual(elements.bulkPreviewBtn.disabled, true);
  await elements.bulkPreviewBtn.click();
  await elements.bulkApplyBtn.click();
  assert.strictEqual(calls, 0);
  bulk.reset();
  assert.strictEqual(state.isCurrentProject(token), true);
}

(async () => {
  await testReadonlyBlocksPreviewAndApply();
  console.log("DT08_BULK_REPLACE_OK");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
