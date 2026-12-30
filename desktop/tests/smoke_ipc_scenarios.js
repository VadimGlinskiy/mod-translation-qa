// Fast automated JS smoke tests for ModQA Desktop modules with mocked IPC (AUD-20)
// Run: node desktop/tests/smoke_ipc_scenarios.js
const assert = require("assert");

global.window = {};
require("../src/core/state.js");
require("../src/core/format.js");
require("../src/core/engine.js");
require("../src/core/project_open.js");
require("../src/features/bdd.js");

// 1. State isolation & stale response guard
const state = window.ModQAState.create();
const tokA = state.resetForProject("C:\\Mods\\A\\mod.xml", "skyrim");
state.drafts.set("INFO:1", { base_text: "a", draft_text: "b", revision: 1 });
const tokB = state.resetForProject("C:\\Mods\\B\\mod.xml", "fallout4");
assert.strictEqual(state.isCurrentProject(tokA), false);
assert.strictEqual(state.isCurrentProject(tokB), true);
assert.strictEqual(state.drafts.size, 0);

// 2. Token highlighting, missing markers & word diff
const fmt = window.ModQAFormat;
assert.deepStrictEqual(fmt.missingTokens("Hello %PCName <br>", "Привет <br>"), ["%PCName"]);
assert.deepStrictEqual(fmt.missingTokens("Hello %PCName", "Привет %PCName"), []);
const diff = fmt.diffTokensHtml("Привет мир", "Привет друг");
assert.ok(diff.includes("hl-del") && diff.includes("hl-ins"));

// 3. Mocked IPC client
(async () => {
  const calls = [];
  const client = window.ModQAEngine.createClient(async (cmd, args) => {
    calls.push({ cmd, args });
    if (args.method === "engine.info") return { ok: true, result: { protocol_version: "1.0" } };
    if (args.method === "check.start" && Array.isArray(args.params.analyzers) && args.params.analyzers.length === 0) {
      return { ok: false, error: { code: "bad_request", message: "empty" } };
    }
    return { ok: true, result: {} };
  });

  const info = await client.call("engine.info", { protocol_version: "1.0" });
  assert.strictEqual(info.ok, true);
  assert.strictEqual(info.result.protocol_version, "1.0");

  const empty = await client.call("check.start", { analyzers: [] });
  assert.strictEqual(empty.ok, false);
  assert.strictEqual(empty.error.code, "bad_request");

  assert.strictEqual(calls.length, 2);

  // 4. Project-open routes the resolved target, selected profile, and write mode through IPC.
  let selectedProfile = "skyrim";
  const projectOpen = window.ModQAProjectOpen.create({
    waitUntilReady: async () => {},
    ensureSourceReady: async () => ({ suggested_profile: "fallout4" }),
    getMode: () => "copy",
    getProfileId: () => selectedProfile,
    setProfileId: (profileId) => { selectedProfile = profileId; },
    createWorkingCopy: async () => ({ status: "ready", target_path: "C:\\Mods\\sample_qa_copy.xml" }),
    workerCall: (method, params) => client.call(method, params),
  });
  const opened = await projectOpen.open("C:\\Mods\\sample.xml", { profileId: "fallout4" });
  assert.strictEqual(opened.ok, true);
  assert.strictEqual(opened.targetPath, "C:\\Mods\\sample_qa_copy.xml");
  assert.strictEqual(selectedProfile, "fallout4");
  assert.deepStrictEqual(calls[2], {
    cmd: "worker_call",
    args: {
      method: "project.open",
      params: {
        xml_path: "C:\\Mods\\sample_qa_copy.xml",
        profile_id: "fallout4",
        read_only: false,
      },
    },
  });

  // 5. Cancelled copy conflicts never reach the Worker.
  let cancelledWorkerCalls = 0;
  const cancelledFlow = window.ModQAProjectOpen.create({
    waitUntilReady: async () => {},
    ensureSourceReady: async () => ({}),
    getMode: () => "copy",
    getProfileId: () => "skyrim",
    createWorkingCopy: async () => ({
      status: "choice_required",
      source_path: "C:\\Mods\\source.xml",
      existing_copy_path: "C:\\Mods\\source_qa_copy.xml",
      message: "manifest is missing",
    }),
    chooseWorkingCopy: async () => "cancel",
    workerCall: async () => { cancelledWorkerCalls += 1; return { ok: true }; },
  });
  const cancelled = await cancelledFlow.open("C:\\Mods\\source.xml");
  assert.strictEqual(cancelled.cancelled, true);
  assert.strictEqual(cancelledWorkerCalls, 0);

  // 6. Delayed replies from an obsolete project switch are discarded.
  let releaseOpen;
  let signalWorkerStart;
  let switchGeneration = 1;
  const workerStarted = new Promise((resolve) => { signalWorkerStart = resolve; });
  const delayedFlow = window.ModQAProjectOpen.create({
    waitUntilReady: async () => {},
    ensureSourceReady: async () => ({}),
    getMode: () => "original",
    getProfileId: () => "skyrim",
    beforeWorkerOpen: async () => "switch-a",
    isProjectSwitchCurrent: (token) => token === `switch-${switchGeneration === 1 ? "a" : "b"}`,
    workerCall: (method, params) => new Promise((resolve) => {
      assert.strictEqual(method, "project.open");
      assert.deepStrictEqual(params, {
        xml_path: "C:\\Mods\\delayed.xml",
        profile_id: "skyrim",
        read_only: false,
      });
      releaseOpen = resolve;
      signalWorkerStart();
    }),
  });
  const delayedResult = delayedFlow.open("C:\\Mods\\delayed.xml");
  await workerStarted;
  switchGeneration = 2;
  releaseOpen({ ok: true, result: { project: { xml_path: "C:\\Mods\\delayed.xml" } } });
  const staleOpen = await delayedResult;
  assert.strictEqual(staleOpen.ok, false);
  assert.strictEqual(staleOpen.stale, true);

  // 7. IPC exceptions restore the failed-project state through the open-failure callback.
  let failedSwitch = null;
  const failedFlow = window.ModQAProjectOpen.create({
    waitUntilReady: async () => {},
    ensureSourceReady: async () => ({}),
    getMode: () => "original",
    getProfileId: () => "skyrim",
    beforeWorkerOpen: async () => "switch-failed",
    onProjectOpenFailed: (token, message) => { failedSwitch = [token, message]; },
    workerCall: async () => { throw new Error("Worker connection closed"); },
  });
  const failedOpen = await failedFlow.open("C:\\Mods\\broken.xml");
  assert.strictEqual(failedOpen.ok, false);
  assert.strictEqual(failedOpen.stage, "open");
  assert.deepStrictEqual(failedSwitch, ["switch-failed", "Error: Worker connection closed"]);

  // 8. BDD profile-mismatch detection & filename label (AUD2-23)
  assert.strictEqual(
    window.ModQABdd.detectMismatch("D:\\Projects\\fallout4-mod-translator\\data\\bdd.sqlite", "skyrim"),
    "fallout4"
  );
  assert.strictEqual(
    window.ModQABdd.detectMismatch("D:\\Projects\\skyrim-mod-translator\\data\\bdd.sqlite", "skyrim"),
    null
  );
  assert.strictEqual(
    window.ModQABdd.shortName("D:\\Projects\\skyrim-mod-translator\\data\\bdd.sqlite"),
    "bdd.sqlite"
  );
  const badge = { hidden: true, className: "", textContent: "", title: "" };
  await window.ModQABdd.probe({
    bddPath: "D:\\Projects\\fallout4-mod-translator\\data\\bdd.sqlite",
    profileId: "skyrim",
    hasProject: false,
    badgeEl: badge,
  });
  assert.strictEqual(badge.className, "chip warn");
  assert.ok(badge.textContent.includes("fallout4"));

  console.log("AUD20_JS_IPC_SCENARIOS_OK");
})();
