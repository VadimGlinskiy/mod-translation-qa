// Regression checks for one safe project-opening flow across desktop entry points.
// Run with: node desktop/tests/project_open_mode.js
const assert = require("assert");
const fs = require("fs");
const path = require("path");

global.window = {};
const modulePath = path.join(__dirname, "..", "src", "core", "project_open.js");
assert.ok(fs.existsSync(modulePath), "shared project-open module must exist");
require(modulePath);

function makeFlow(mode, overrides = {}) {
  const calls = [];
  let selectedProfile = "skyrim";
  const flow = window.ModQAProjectOpen.create({
    waitUntilReady: async () => { calls.push(["ready"]); },
    ensureSourceReady: async (sourcePath) => {
      calls.push(["inspect", sourcePath]);
      selectedProfile = "fallout4";
      return { suggested_profile: "fallout4" };
    },
    getMode: () => { calls.push(["mode"]); return mode; },
    getProfileId: () => selectedProfile,
    setProfileId: (profileId) => { selectedProfile = profileId; calls.push(["profile", profileId]); },
    createWorkingCopy: async (sourcePath, choice = "") => {
      calls.push(["copy", sourcePath, choice]);
      if (choice && overrides.choiceResults) return overrides.choiceResults[choice];
      return overrides.copyResolution ?? overrides.copyPath ?? "C:\\mods\\sample_qa_copy.xml";
    },
    chooseWorkingCopy: async (resolution) => {
      calls.push(["choose", resolution.existing_copy_path || ""]);
      return overrides.choice || "cancel";
    },
    workerCall: async (method, params) => {
      calls.push(["worker", method, params]);
      return { ok: true, result: method === "project.open" ? { project: { file_sha256: "target-sha" } } : { imported_issues: 1 } };
    },
    beforeWorkerOpen: overrides.trackLifecycle ? async () => { calls.push(["before-open"]); return "switch-1"; } : undefined,
    onProjectOpened: overrides.trackLifecycle ? async () => { calls.push(["opened"]); return "project-1"; } : undefined,
    onProjectOpenFailed: overrides.trackLifecycle ? async (_token, message) => { calls.push(["open-failed", message]); } : undefined,
    isProjectSwitchCurrent: () => true,
    isProjectCurrent: () => true,
  });
  return { flow, calls, getSelectedProfile: () => selectedProfile };
}

async function testCopyModeWaitsForSettingsAndInspectionBeforeResolvingTarget() {
  const { flow, calls, getSelectedProfile } = makeFlow("copy");
  const result = await flow.open("C:\\mods\\sample.xml", { reportPath: "C:\\reports\\sample.json" });
  assert.strictEqual(result.ok, true);
  assert.strictEqual(result.sourcePath, "C:\\mods\\sample.xml");
  assert.strictEqual(result.targetPath, "C:\\mods\\sample_qa_copy.xml");
  assert.strictEqual(result.mode, "copy");
  assert.strictEqual(result.profileId, "fallout4");
  assert.strictEqual(getSelectedProfile(), "fallout4");
  assert.deepStrictEqual(calls.map((call) => call[0]), ["ready", "inspect", "profile", "mode", "copy", "worker", "worker"]);
  assert.deepStrictEqual(calls[5], ["worker", "project.open", {
    xml_path: "C:\\mods\\sample_qa_copy.xml",
    profile_id: "fallout4",
    read_only: false,
  }]);
  assert.deepStrictEqual(calls[6], ["worker", "report.import_json", { report_path: "C:\\reports\\sample.json" }]);
}

async function testOriginalAndReadOnlyModesOpenSourceWithCorrectWritePermission() {
  for (const [mode, readOnly] of [["original", false], ["readonly", true]]) {
    const { flow, calls } = makeFlow(mode);
    const result = await flow.open("C:\\mods\\sample.xml");
    assert.strictEqual(result.ok, true);
    assert.strictEqual(result.targetPath, "C:\\mods\\sample.xml");
    assert.strictEqual(calls.some((call) => call[0] === "copy"), false);
    const openCall = calls.find((call) => call[0] === "worker");
    assert.deepStrictEqual(openCall[2], {
      xml_path: "C:\\mods\\sample.xml",
      profile_id: "fallout4",
      read_only: readOnly,
    });
  }
}

async function testCopyCreationFailureNeverOpensTheOriginal() {
  const { flow, calls } = makeFlow("copy", { copyPath: "" });
  const result = await flow.open("C:\\mods\\sample.xml");
  assert.strictEqual(result.ok, false);
  assert.strictEqual(result.stage, "copy");
  assert.strictEqual(calls.some((call) => call[0] === "worker"), false);
}

async function testUnverifiedCopyRequiresExplicitChoiceBeforeOpening() {
  const { flow, calls } = makeFlow("copy", {
    copyResolution: {
      status: "choice_required",
      source_path: "C:\\mods\\sample.xml",
      existing_copy_path: "C:\\mods\\sample_qa_copy.xml",
      message: "manifest is missing",
    },
    choice: "open_existing",
    choiceResults: {
      open_existing: { status: "ready", target_path: "C:\\mods\\sample_qa_copy.xml" },
    },
  });
  const result = await flow.open("C:\\mods\\sample.xml");
  assert.strictEqual(result.ok, true);
  assert.strictEqual(result.targetPath, "C:\\mods\\sample_qa_copy.xml");
  assert.deepStrictEqual(calls.map((call) => call[0]), ["ready", "inspect", "profile", "mode", "copy", "choose", "copy", "worker"]);
}

async function testCancellingCopyConflictNeverOpensTheOriginal() {
  const { flow, calls } = makeFlow("copy", {
    copyResolution: { status: "choice_required", source_path: "C:\\mods\\sample.xml", existing_copy_path: "C:\\mods\\sample_qa_copy.xml" },
    choice: "cancel",
  });
  const result = await flow.open("C:\\mods\\sample.xml");
  assert.strictEqual(result.ok, false);
  assert.strictEqual(result.stage, "copy");
  assert.strictEqual(calls.some((call) => call[0] === "worker"), false);
}

async function testLifecycleInvalidatesOnlyAfterCopyChoiceAndCommitsAfterWorkerOpen() {
  const { flow, calls } = makeFlow("copy", { trackLifecycle: true });
  const result = await flow.open("C:\\mods\\sample.xml");
  assert.strictEqual(result.ok, true);
  assert.strictEqual(result.projectToken, "project-1");
  assert.ok(calls.findIndex((call) => call[0] === "before-open") < calls.findIndex((call) => call[0] === "worker"));
  assert.ok(calls.findIndex((call) => call[0] === "opened") > calls.findIndex((call) => call[0] === "worker"));

  const cancelled = makeFlow("copy", {
    trackLifecycle: true,
    copyResolution: { status: "choice_required", source_path: "C:\\mods\\sample.xml", existing_copy_path: "C:\\mods\\sample_qa_copy.xml" },
    choice: "cancel",
  });
  await cancelled.flow.open("C:\\mods\\sample.xml");
  assert.strictEqual(cancelled.calls.some((call) => call[0] === "before-open"), false);
}

async function testFailedWorkerOpenMarksLifecycleUnconfirmed() {
  const calls = [];
  const flow = window.ModQAProjectOpen.create({
    waitUntilReady: async () => {},
    ensureSourceReady: async () => ({}),
    getMode: () => "original",
    getProfileId: () => "skyrim",
    beforeWorkerOpen: async () => "switch-1",
    onProjectOpenFailed: async (token, message) => calls.push([token, message]),
    isProjectSwitchCurrent: () => true,
    workerCall: async () => ({ ok: false, error: { message: "worker refused" } }),
  });
  const result = await flow.open("C:\\mods\\sample.xml");
  assert.strictEqual(result.ok, false);
  assert.deepStrictEqual(calls, [["switch-1", "worker refused"]]);
}

async function testReportImportUsesTheSameResolvedTargetAsProjectOpen() {
  const { flow, calls } = makeFlow("copy");
  await flow.open("C:\\mods\\sample.xml", { reportPath: "C:\\reports\\sample.json" });
  const methods = calls.filter((call) => call[0] === "worker");
  assert.strictEqual(methods[1][1], "report.import_json");
  assert.strictEqual(methods[1][2].report_path, "C:\\reports\\sample.json");
}

function testDesktopRoutesUseOneProjectOpenFlow() {
  const app = fs.readFileSync(path.join(__dirname, "..", "src", "app.js"), "utf8");
  const reportImport = fs.readFileSync(path.join(__dirname, "..", "src", "core", "report_import.js"), "utf8");
  assert.doesNotMatch(app, /workerCall\("project\.open"/);
  assert.doesNotMatch(app, /workerCall\("report\.import_json"/);
  assert.match(app, /selectXmlSource\(item\.xml_path, item\.profile_id\)/);
  assert.match(app, /selectXmlSource\(xml\)/);
  assert.match(app, /selectXmlSource\(p\)/);
  assert.match(app, /projectOpenFlow\.open\(xmlPath\)/);
  assert.match(app, /await openStartupProject\(startupContext\.xmlPath\)/);
  assert.match(app, /reportImporter\.importReport\(\{ reportPath: path, issueId, token \}\)/);
  assert.match(reportImport, /projectCall\("report\.import_json"/);
  assert.match(reportImport, /issueNavigation\?\.open\(issueId/);
  assert.match(app, /issue_id: exactIssueId/);
  assert.match(app, /dataset\.agentIssueId/);
  assert.ok(app.indexOf("const chosen = selectedAnalyzers()") < app.indexOf("projectOpenFlow.open(xmlPath)"));
  assert.ok(app.indexOf("persistDirtyDrafts(previousToken)") < app.indexOf("projectOpenFlow.open(xmlPath)"));
  assert.match(app, /Worker не подтвердил цель проекта/);
}

(async () => {
  await testCopyModeWaitsForSettingsAndInspectionBeforeResolvingTarget();
  await testOriginalAndReadOnlyModesOpenSourceWithCorrectWritePermission();
  await testCopyCreationFailureNeverOpensTheOriginal();
  await testUnverifiedCopyRequiresExplicitChoiceBeforeOpening();
  await testCancellingCopyConflictNeverOpensTheOriginal();
  await testLifecycleInvalidatesOnlyAfterCopyChoiceAndCommitsAfterWorkerOpen();
  await testFailedWorkerOpenMarksLifecycleUnconfirmed();
  await testReportImportUsesTheSameResolvedTargetAsProjectOpen();
  testDesktopRoutesUseOneProjectOpenFlow();
  console.log("DT01_PROJECT_OPEN_MODE_OK");
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
