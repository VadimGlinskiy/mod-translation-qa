// Report import lifecycle checks without triggering an analysis.
// Run with: node desktop/tests/report_import.js
const assert = require("assert");
global.window = {};
require("../src/core/state.js");
require("../src/core/report_import.js");

async function testImportAndAssessmentAvoidReanalysis() {
  const state = window.ModQAState.create();
  const token = state.openProject({ sourcePath: "a.xml", targetPath: "a_copy.xml", mode: "copy" });
  const calls = [];
  const statuses = [];
  let assessment = null;
  const importer = window.ModQAReportImport.create({
    state,
    projectCall: async (method, params) => {
      calls.push([method, params]);
      return method === "report.import_json"
        ? { ok: true, result: { run_id: "run-1", imported_issues: 2 } }
        : { ok: true, result: { ready: false, status: "partial", records_total: 4, records_checked: 3, validation_errors: ["coverage_incomplete"] } };
    },
    issueNavigation: { open: async () => ({ ok: true }) },
    loadIssuesPage: async () => calls.push(["issues.list"]),
    onAssessment: (value) => { assessment = value; },
    onStatus: (value) => statuses.push(value),
  });

  const result = await importer.importReport({ reportPath: "run.json", token });
  assert.strictEqual(result.ok, true);
  assert.strictEqual(state.run.status, "imported");
  assert.deepStrictEqual(calls.map((call) => call[0]), ["report.import_json", "release.preflight", "issues.list"]);
  assert.strictEqual(assessment.records_total, 4);
  assert.match(statuses[0], /Готовность не подтверждена/);
  assert.strictEqual(calls.some((call) => call[0] === "check.start"), false);
}

async function testStaleImportReturnsActionableFailure() {
  const state = window.ModQAState.create();
  const token = state.openProject({ sourcePath: "a.xml", targetPath: "a.xml", mode: "original" });
  const failures = [];
  const importer = window.ModQAReportImport.create({
    state,
    projectCall: async () => ({ ok: false, error: { code: "conflict", message: "hash mismatch" } }),
    onFailure: (failure) => failures.push(failure),
  });
  const result = await importer.importReport({ reportPath: "stale.json", token });
  assert.strictEqual(result.ok, false);
  assert.strictEqual(result.stale, true);
  assert.strictEqual(failures[0].stage, "report");
}

(async () => {
  await testImportAndAssessmentAvoidReanalysis();
  await testStaleImportReturnsActionableFailure();
  console.log("DT08_REPORT_IMPORT_OK");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
