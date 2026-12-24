---
name: mod-translation-qa
description: Run and interpret offline QA for Russian game translations in EET/XML, inspect findings with nearby record context, and prepare validated local patches. Use for mod-translation review with modqa.
---

# Mod Translation QA

Use the installed `modqa` CLI as the QA engine. Do not copy analyzer rules into this Skill and do not edit an XML directly from a report.

## Workflow

1. Find the translated EET/XML file or project directory. Choose the matching game profile: `morrowind`, `oblivion`, `skyrim`, `fallout3`, `vegas` or `fallout4`. Prefer the exact translated XML as the target; the engine discovers nearby manifests, glossaries, notes and reference files automatically.
2. Run the normal check, then request the compact agent summary:

   ```powershell
   modqa check "D:\path\to\mod.xml" --profile morrowind --report json --quiet
   modqa agent summary "D:\path\to\mod.xml" --profile morrowind
   ```

   For a project directory, pass the directory to both commands. The agent summary is JSON. It reports analyzer status and context files as well as findings. If `LanguageTool` is unavailable, note its reported status; other analyzers can still finish. Add `--no-language-tool` when the caller explicitly wants that analyzer disabled.

3. Classify each finding before proposing edits:
   - **Confirmed error**: directly supported by the XML, a game rule, or a supplied authoritative reference. State the evidence.
   - **Probable error**: the wording looks wrong, but context or a source meaning is uncertain. Inspect context or ask the user before changing it.
   - **Recommendation**: a style or consistency improvement that does not prove the current translation is wrong. Keep it optional.
   - **False positive**: the finding conflicts with reliable source context or a confirmed user decision. Record the evidence; do not silently suppress it.

4. For a finding that needs review, fetch only its record and nearby context:

   ```powershell
   modqa agent issue "D:\path\to\mod.xml" --issue-id qai_... --with-context --profile morrowind
   ```

   Use the `id` from the latest summary. It is bound to the file path and current file contents. If it is stale, run the summary again. Inspect `original`, `translation`, `previous`, `next`, `speaker`, `quest`, glossary matches and context-file evidence. Do not infer plot or terminology from an analyzer message alone.

5. If an edit is warranted, prepare a JSON patch using the `schema_version`, `file_path`, `file_sha256`, record ordinal and ID, `translation_sha256`, and exact local edit spans (`start`, `end`, `before`, `after`). Offsets are zero-based Python Unicode character indexes into the full translation string, not UTF-8 byte positions or JavaScript UTF-16 indexes. Base them on the full translation string from issue context, not on clipped display text. Change only the text needed to resolve the finding; preserve tags, placeholders, line breaks and game identifiers. See `docs/AGENT_API.md` for the complete schema.

6. Apply through the guarded command and review its result:

   ```powershell
   modqa agent apply-patch "D:\path\to\mod.xml" --patch "patch.json" --profile morrowind --recheck
   ```

   The command checks hashes and record identity, validates each edit against profile rules, tests the result on a temporary XML, then writes with a backup and journal and rechecks the changed records. Only treat `status: applied` as success. If rejected as stale, refresh the issue context and prepare a new patch. If a post-write recheck rolls back, inspect the reported blocking findings before trying again.

7. Re-run `modqa agent summary` (and `modqa check` when a full report is needed) after accepted edits. Report what changed, what remains, and any analyzer that did not run.

8. Use the AI Reviewer only when the user asks for a deeper review and an endpoint is configured. It accepts one record that the local analyzers flagged, prints the exact request and recipient, and asks the user before sending. A declined request sends no text. The response is a strict, evidence-labeled recommendation; it does not edit XML. Configure `QA_AI_ENABLED=1`, `QA_AI_PROVIDER=openai-compatible`, `QA_AI_MODEL` and `QA_AI_BASE_URL`. External endpoints also require `QA_AI_ALLOW_EXTERNAL=1` and the API key in the configured environment variable.

## Dictionaries and confirmed decisions

- Add a confirmed source-to-target term to the selected profile's `terminology.yaml`. Put the actual source or user-approved reference in its `origin`; include applicable forms and field scope when needed.
- Add a confirmed spelling exception to `exceptions.yaml` only when the word is valid for this game. Add a scoped regex exception only when the exact analyzer finding is demonstrably correct in context. Put the evidence and user decision in `note`.
- Record user decisions and their evidence in the project's QA decision log. Include game, record locator, decision, source file/reference and the user's confirmation. An AI suggestion or an unverified machine translation is not a confirmed source. This repository provides a template in `docs/QA_DECISIONS.md`.
- After a dictionary or exception edit, run `modqa dictionary validate --profile <game>` and re-run QA on affected XML. Do not convert an uncertain finding into a global exception.

Keep this Skill standalone. It is installed separately from the six game translation Skills and contains no Python analyzer implementation.
