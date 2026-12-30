// Release status wording and completeness regression checks.
// Run with: node desktop/tests/release_status.js
const assert = require("assert");
global.window = {};
require("../src/core/release_status.js");

const describe = window.ModQAReleaseStatus.describe;
const ready = describe({
  ready: true,
  status: "ready",
  records_total: 4,
  records_checked: 4,
  pending_drafts: 0,
  blocking_errors: 0,
  warnings: 1,
  info: 2,
  message: "Готово.",
});
assert.strictEqual(ready.ready, true);
assert.match(ready.coverageText, /4\/4 записей \(100%\)/);
assert.match(ready.issueCountsText, /ошибки: 0, предупреждения: 1, сведения: 2/);
assert.strictEqual(ready.coverageClass, "ok");

const partial = describe({
  ready: false,
  status: "partial",
  records_total: 4,
  records_checked: 1,
  missing_mandatory_analyzers: ["technical"],
  message: "Покрытие неполное.",
}, { dirtyDrafts: 2 });
assert.strictEqual(partial.ready, false);
assert.match(partial.coverageText, /1\/4 записей \(25%\)/);
assert.match(partial.details.join(" "), /обязательный модуль technical/);
assert.match(partial.draftText, /ещё не сохранено в окне: 2/);

const stale = describe({ ready: true, status: "ready", records_total: 2, records_checked: 2 }, { stale: true });
assert.strictEqual(stale.ready, false);
assert.match(stale.readinessText, /Снимок устарел/);

const empty = describe({ ready: false, status: "no_records", records_total: 0, records_checked: 0 });
assert.match(empty.coverageText, /Записей в области проверки нет/);

const notChecked = describe(null, { needsRecheck: true });
assert.match(notChecked.message, /изменился после предыдущей оценки/);
console.log("DT07_RELEASE_STATUS_OK");
