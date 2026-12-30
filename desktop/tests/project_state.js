// Regression checks for project generations, target confirmation and stale IPC replies.
// Run with: node desktop/tests/project_state.js
const assert = require("assert");

global.window = {};
require("../src/core/state.js");
require("../src/core/project_session.js");

async function testLifecycleKeepsTargetRunAndPermissionsTogether() {
  const state = window.ModQAState.create();
  const tokenA = state.openProject({
    sourcePath: "C:\\mods\\a.xml",
    targetPath: "C:\\mods\\a_qa_copy.xml",
    profileId: "fallout4",
    mode: "copy",
    knownSha: "sha-a",
  });
  assert.strictEqual(state.project.sourcePath, "C:\\mods\\a.xml");
  assert.strictEqual(state.project.xmlPath, "C:\\mods\\a_qa_copy.xml");
  assert.strictEqual(state.project.profileId, "fallout4");
  assert.strictEqual(state.project.mode, "copy");
  assert.strictEqual(state.project.knownSha, "sha-a");
  assert.strictEqual(state.canWrite(tokenA), true);
  assert.strictEqual(state.canExport(tokenA), false);

  assert.strictEqual(state.beginRun(tokenA), true);
  assert.strictEqual(state.completeRun(tokenA, { runId: "run-a", totalSignals: 3 }), true);
  assert.strictEqual(state.run.status, "checked");
  assert.strictEqual(state.canExport(tokenA), true);
  assert.strictEqual(state.canWrite(tokenA), true);

  const tokenB = state.beginProjectSwitch();
  assert.strictEqual(state.isCurrentProject(tokenA), false);
  assert.strictEqual(state.canWrite(tokenB), false);
  assert.strictEqual(state.canExport(tokenB), false);
  assert.strictEqual(state.failProjectSwitch(tokenB, "open failed"), true);
  assert.strictEqual(state.project.opened, false);
  assert.strictEqual(state.canWrite(tokenB), false);
}

async function testReadonlyAndWorkerRestartBlockWritesAndExports() {
  const state = window.ModQAState.create();
  const token = state.openProject({ sourcePath: "source.xml", targetPath: "source.xml", mode: "readonly", knownSha: "sha" });
  assert.strictEqual(state.canWrite(token), false);
  assert.strictEqual(state.completeRun(token, { runId: "view-run", totalSignals: 1 }), true);
  assert.strictEqual(state.canExport(token), true);
  let workerCalls = 0;
  const session = window.ModQAProjectSession.create({
    state,
    workerCall: async () => { workerCalls += 1; return { ok: true }; },
  });
  const blockedWrite = await session.call(token, "patch.apply", {}, { write: true });
  assert.strictEqual(blockedWrite.blocked, true);
  assert.strictEqual(workerCalls, 0);
  assert.strictEqual((await session.call(token, "report.export", {}, { exportResult: true })).ok, true);
  const lostToken = state.markWorkerRestarted();
  assert.strictEqual(state.project.opened, false);
  assert.strictEqual(state.run.status, "worker_lost");
  assert.strictEqual(state.canExport(lostToken), false);
  assert.strictEqual((await session.call(lostToken, "report.export", {}, { exportResult: true })).stale, true);
  assert.strictEqual(workerCalls, 1);
}

async function testFileWriteInvalidatesExportSnapshotButKeepsEditingAvailable() {
  const state = window.ModQAState.create();
  const token = state.openProject({ sourcePath: "source.xml", targetPath: "copy.xml", mode: "copy", knownSha: "before" });
  assert.strictEqual(state.beginRun(token), true);
  assert.strictEqual(state.completeRun(token, { runId: "fresh-run", totalSignals: 4 }), true);
  assert.strictEqual(state.canExport(token), true);

  let workerCalls = 0;
  const session = window.ModQAProjectSession.create({
    state,
    workerCall: async () => { workerCalls += 1; return { ok: true }; },
  });
  assert.strictEqual(state.setKnownSha(token, "after-edit"), true);
  assert.strictEqual(state.run.status, "stale");
  assert.strictEqual(state.run.runId, "");
  assert.strictEqual(state.canWrite(token), true);
  assert.strictEqual(state.canExport(token), false);

  const blockedExport = await session.call(token, "report.export", {}, { exportResult: true });
  assert.strictEqual(blockedExport.ok, false);
  assert.strictEqual(blockedExport.blocked, true);
  assert.strictEqual(workerCalls, 0);
}

async function testDelayedOldProjectReplyIsDiscarded() {
  const state = window.ModQAState.create();
  const tokenA = state.openProject({ sourcePath: "a.xml", targetPath: "a.xml", mode: "original" });
  let release;
  const session = window.ModQAProjectSession.create({
    state,
    workerCall: () => new Promise((resolve) => { release = resolve; }),
  });
  const pending = session.call(tokenA, "issues.list", {});
  const switchToken = state.beginProjectSwitch();
  state.openProject({ sourcePath: "b.xml", targetPath: "b.xml", mode: "original" });
  assert.notStrictEqual(switchToken, tokenA);
  release({ ok: true, result: { issues: [{ record_id: "from-a" }] } });
  const result = await pending;
  assert.strictEqual(result.stale, true);

  let releaseB;
  const pendingB = window.ModQAProjectSession.create({
    state,
    workerCall: () => new Promise((resolve) => { releaseB = resolve; }),
  }).call(state.project.token, "record.context", {});
  const tokenAAgain = state.beginProjectSwitch();
  state.openProject({ sourcePath: "a.xml", targetPath: "a.xml", mode: "original" });
  assert.notStrictEqual(tokenAAgain, state.project.token);
  releaseB({ ok: true, result: { record_id: "from-b" } });
  assert.strictEqual((await pendingB).stale, true);
}

(async () => {
  await testLifecycleKeepsTargetRunAndPermissionsTogether();
  await testReadonlyAndWorkerRestartBlockWritesAndExports();
  await testFileWriteInvalidatesExportSnapshotButKeepsEditingAvailable();
  await testDelayedOldProjectReplyIsDiscarded();
  console.log("DT05_PROJECT_STATE_OK");
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
