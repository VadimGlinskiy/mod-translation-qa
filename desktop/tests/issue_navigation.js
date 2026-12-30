// Regression checks for exact issue-id navigation.
// Run with: node desktop/tests/issue_navigation.js
const assert = require("assert");
const fs = require("fs");
const path = require("path");

global.window = {};
const modulePath = path.join(__dirname, "..", "src", "core", "issue_navigation.js");
assert.ok(fs.existsSync(modulePath), "issue-navigation module must exist");
require(modulePath);

async function testExactIdLoadsAndFocusesOneIssue() {
  const calls = [];
  const navigation = window.ModQAIssueNavigation.create({
    loadExactIssue: async (id) => {
      calls.push(["load", id]);
      return { ok: true, result: { total: 1, issues: [{ issue_id: id, record_id: "INFO:1", rule_id: "second" }] } };
    },
    focusIssue: async (id, issue) => calls.push(["focus", id, issue.rule_id]),
  });
  const result = await navigation.open("issue-second");
  assert.strictEqual(result.ok, true);
  assert.deepStrictEqual(calls, [["load", "issue-second"], ["focus", "issue-second", "second"]]);
}

async function testAgentIdAliasMatchesExactlyAndSimilarIdDoesNot() {
  let requested = "";
  const navigation = window.ModQAIssueNavigation.create({
    loadExactIssue: async (id) => {
      requested = id;
      return { ok: true, result: { issues: [{ issue_id: "worker-id", agent_issue_id: "qai_exact" }] } };
    },
  });
  assert.strictEqual((await navigation.open("qai_exact")).ok, true);
  assert.strictEqual(requested, "qai_exact");
  const mismatch = await navigation.open("qai_exact-similar");
  assert.strictEqual(mismatch.ok, false);
  assert.strictEqual(mismatch.reason, "not_found");
}

async function testLegacyReportAndAbsentSnapshotExplainTheLimit() {
  const noIdNavigation = window.ModQAIssueNavigation.create({
    loadExactIssue: async () => ({ ok: true, result: { total: 0, issues: [] } }),
  });
  const legacy = await noIdNavigation.open("old-id", { issueIdsMissing: 2 });
  assert.strictEqual(legacy.reason, "ids_missing");
  assert.match(legacy.message, /новый JSON-отчёт/);
  const noSnapshot = await window.ModQAIssueNavigation.create().open("old-id");
  assert.strictEqual(noSnapshot.reason, "no_snapshot");
}

async function testWorkerFailureSurfacesItsReason() {
  const navigation = window.ModQAIssueNavigation.create({
    loadExactIssue: async () => ({ ok: false, error: { message: "нет снимка" } }),
  });
  const result = await navigation.open("issue-id");
  assert.strictEqual(result.reason, "load_failed");
  assert.strictEqual(result.message, "нет снимка");
}

(async () => {
  await testExactIdLoadsAndFocusesOneIssue();
  await testAgentIdAliasMatchesExactlyAndSimilarIdDoesNot();
  await testLegacyReportAndAbsentSnapshotExplainTheLimit();
  await testWorkerFailureSurfacesItsReason();
  console.log("DT04_ISSUE_NAVIGATION_OK");
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
