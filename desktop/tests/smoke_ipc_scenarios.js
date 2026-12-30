// Fast automated JS smoke tests for ModQA Desktop modules with mocked IPC (AUD-20)
// Run: node desktop/tests/smoke_ipc_scenarios.js
const assert = require("assert");

global.window = {};
require("../src/core/state.js");
require("../src/core/format.js");
require("../src/core/engine.js");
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

  // 4. BDD profile-mismatch detection & filename label (AUD2-23)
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
