// External-change polling idempotence and stale-state checks.
// Run with: node desktop/tests/external_sync.js
const assert = require("assert");
global.window = {};
require("../src/core/state.js");
require("../src/features/external_sync.js");

async function testStartIsIdempotentAndStaleResultsDisableWrites() {
  const state = window.ModQAState.create();
  const token = state.openProject({ sourcePath: "a.xml", targetPath: "a.xml", mode: "original", knownSha: "sha-a" });
  let intervalAdds = 0;
  let intervalClears = 0;
  let focusAdds = 0;
  let focusRemoves = 0;
  let assessmentRefreshes = 0;
  let focusHandler;
  const syncer = window.ModQAExternalSync.create({
    state,
    project: state.project,
    projectCall: async () => ({ ok: true, result: { changed: true, synced: false, diff_summary: { added_count: 1, removed_count: 0, modified_count: 0 } } }),
    dirtyIds: new Set(),
    staleBanner: { hidden: true, querySelector: () => ({ textContent: "" }) },
    refreshReleaseAssessment: async () => { assessmentRefreshes += 1; },
    windowObject: {
      addEventListener: (name, handler) => { if (name === "focus") { focusAdds += 1; focusHandler = handler; } },
      removeEventListener: (name) => { if (name === "focus") focusRemoves += 1; },
    },
    setIntervalFn: () => { intervalAdds += 1; return 7; },
    clearIntervalFn: () => { intervalClears += 1; },
  });
  syncer.start();
  syncer.start();
  assert.strictEqual(intervalAdds, 1);
  assert.strictEqual(focusAdds, 1);
  await syncer.sync();
  assert.strictEqual(state.project.stale, true);
  assert.strictEqual(state.canWrite(token), false);
  assert.strictEqual(assessmentRefreshes, 1);
  assert.strictEqual(typeof focusHandler, "function");
  syncer.stop();
  syncer.stop();
  assert.strictEqual(intervalClears, 1);
  assert.strictEqual(focusRemoves, 1);
}

(async () => {
  await testStartIsIdempotentAndStaleResultsDisableWrites();
  console.log("DT08_EXTERNAL_SYNC_OK");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
