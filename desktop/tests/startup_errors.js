// Regression checks for clear, actionable startup/import error descriptions.
// Run with: node desktop/tests/startup_errors.js
const assert = require("assert");
global.window = {};
require("../src/core/startup_errors.js");

const describe = window.ModQAStartupErrors.describe;
const stale = describe({ stage: "report", error: { code: "conflict", message: "hash mismatch" }, filePath: "D:\\mods\\run.json" });
assert.strictEqual(stale.kind, "stale_report");
assert.match(stale.message, /D:\\mods\\run\.json/);
assert.strictEqual(stale.action, "recheck_or_choose_report");

const missing = describe({ stage: "report", error: { code: "not_found", message: "missing" }, filePath: "D:\\mods\\missing.json" });
assert.strictEqual(missing.kind, "report_missing");
assert.strictEqual(missing.action, "choose_report");

const invalid = describe({ stage: "report", error: { code: "bad_request", message: "invalid JSON" }, filePath: "report.json" });
assert.strictEqual(invalid.kind, "report_invalid");
assert.match(invalid.message, /Исходный XML не изменён/);

const incompatible = describe({ stage: "report_validation", error: "schema_version_unsupported", filePath: "report.json" });
assert.strictEqual(incompatible.kind, "report_incompatible");
assert.match(incompatible.message, /готовность не подтверждена/);
const invalidVersionless = describe({ stage: "report_validation", error: "analyzer_status_missing", filePath: "report.json" });
assert.strictEqual(invalidVersionless.kind, "report_validation_failed");
assert.match(invalidVersionless.message, /доступен для просмотра/);

const xml = describe({ stage: "xml", error: "access denied", filePath: "D:\\mods\\mod.xml" });
assert.strictEqual(xml.kind, "xml_unavailable");
assert.strictEqual(xml.action, "choose_xml");

const worker = describe({ stage: "open", error: "Worker connection closed", filePath: "mod.xml" });
assert.strictEqual(worker.kind, "worker_stopped");
assert.strictEqual(worker.action, "restart_worker");
const stoppedEngine = describe({ stage: "startup", error: "engine process exited", filePath: "mod.xml" });
assert.strictEqual(stoppedEngine.kind, "worker_stopped");
console.log("DT06_STARTUP_ERRORS_OK");
