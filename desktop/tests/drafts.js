// Draft persistence, debounce replacement and project-token checks.
// Run with: node desktop/tests/drafts.js
const assert = require("assert");
global.window = {};
require("../src/core/state.js");
require("../src/features/drafts.js");

async function testDraftsSaveOnlyForCurrentProject() {
  const state = window.ModQAState.create();
  const token = state.openProject({ sourcePath: "a.xml", targetPath: "a.xml", mode: "original" });
  const calls = [];
  const drafts = window.ModQADrafts.create({ state, projectCall: async (...args) => { calls.push(args); return { ok: true }; } });
  const revision = drafts.nextRevision();
  drafts.put("record-1", { base_text: "before", draft_text: "after", revision });
  assert.strictEqual(state.sets.dirtyIds.has("record-1"), true);
  assert.strictEqual(await drafts.saveAll(token), true);
  assert.strictEqual(calls.length, 1);
  assert.strictEqual(calls[0][0], "draft.save");

  const staleToken = state.beginProjectSwitch();
  assert.strictEqual(await drafts.saveAll(staleToken), false);
  assert.strictEqual(calls.length, 1);
}

async function testScheduledDraftValidationUsesNewestCallbackAndCanClearTimers() {
  const state = window.ModQAState.create();
  state.openProject({ sourcePath: "a.xml", targetPath: "a.xml", mode: "original" });
  const drafts = window.ModQADrafts.create({ state, projectCall: async () => ({ ok: true }) });
  let value = "old";
  drafts.schedule("record-1", () => { value = "old-fired"; }, 10);
  drafts.schedule("record-1", () => { value = "new-fired"; }, 5);
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.strictEqual(value, "new-fired");
  drafts.schedule("record-1", () => { value = "cancelled"; }, 20);
  drafts.clearTimers();
  await new Promise((resolve) => setTimeout(resolve, 30));
  assert.strictEqual(value, "new-fired");
}

(async () => {
  await testDraftsSaveOnlyForCurrentProject();
  await testScheduledDraftValidationUsesNewestCallbackAndCanClearTimers();
  console.log("DT08_DRAFTS_OK");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
