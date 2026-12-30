(function (global) {
  "use strict";

  function create({ state, projectCall, getSelectedIds, loadIssuesPage, onXmlChanged, esc } = {}) {
    const controls = {
      panel: document.getElementById("bulkPanel"),
      toggle: document.getElementById("bulkToggleBtn"),
      find: document.getElementById("bulkFind"),
      replace: document.getElementById("bulkReplace"),
      caseSensitive: document.getElementById("bulkCaseCb"),
      scope: document.getElementById("bulkScopeSel"),
      preview: document.getElementById("bulkPreviewBtn"),
      apply: document.getElementById("bulkApplyBtn"),
      undo: document.getElementById("bulkUndoBtn"),
      info: document.getElementById("bulkInfo"),
      samples: document.getElementById("bulkSamples"),
    };
    let previewSha = "";
    let previewId = "";
    let lastOpId = "";
    let matchedTotal = 0;
    let excludedIds = new Set();

    function syncControls() {
      const canWrite = Boolean(state?.canWrite());
      if (controls.preview) controls.preview.disabled = !canWrite;
      if (controls.apply) controls.apply.disabled = !canWrite || !previewId || matchedTotal === 0;
      if (controls.undo) controls.undo.disabled = !canWrite || !lastOpId;
    }

    function invalidate() {
      previewSha = "";
      previewId = "";
      excludedIds.clear();
      syncControls();
    }

    function reset() {
      invalidate();
      lastOpId = "";
      matchedTotal = 0;
      if (controls.undo) controls.undo.hidden = true;
      if (controls.samples) controls.samples.innerHTML = "";
      if (controls.info) controls.info.textContent = "";
      syncControls();
    }

    function refreshSummary(result) {
      if (!controls.info) return;
      const toApply = Math.max(0, matchedTotal - excludedIds.size);
      controls.info.textContent =
        `Найдено записей: ${matchedTotal} (к применению: ${toApply}, исключено: ${excludedIds.size}), ` +
        `вхождений: ${result.occurrences}, пропущено скриптов: ${result.skipped_protected}.`;
      if (controls.apply) controls.apply.disabled = !state?.canWrite() || toApply === 0;
    }

    async function preview() {
      const token = state?.project?.token;
      if (!state?.canWrite(token)) return;
      const find = controls.find?.value || "";
      const replace = controls.replace?.value ?? "";
      if (!find) {
        if (controls.info) controls.info.textContent = "Укажите текст для поиска.";
        return;
      }
      const scope = controls.scope?.value || "all";
      const selected = getSelectedIds?.() || new Set();
      if (scope === "filtered" && selected.size === 0) {
        if (controls.info) controls.info.textContent = "Отметьте хотя бы одну запись галочкой или выберите «Весь XML».";
        invalidate();
        return;
      }
      let response;
      try {
        response = await projectCall("patch.bulk_replace", {
          find,
          replace,
          case_sensitive: controls.caseSensitive ? controls.caseSensitive.checked : true,
          dry_run: true,
          scope,
          record_ids: scope === "filtered" ? [...selected] : null,
        }, token);
      } catch (error) {
        if (controls.info) controls.info.textContent = String(error);
        invalidate();
        return;
      }
      if (!state.isCurrentProject(token)) return;
      if (!response?.ok) {
        if (controls.info) controls.info.textContent = response?.error?.message || "Ошибка предпросмотра";
        invalidate();
        return;
      }

      const result = response.result || {};
      previewSha = result.preview_sha256 || "";
      previewId = result.preview_id || "";
      matchedTotal = Number(result.matched_records || 0);
      excludedIds.clear();
      refreshSummary(result);
      if (controls.samples) {
        controls.samples.innerHTML = (result.samples || []).map((sample) =>
          `<label style="display:flex;align-items:baseline;gap:6px;margin-top:3px;padding:3px 6px;border-left:2px solid var(--line);cursor:pointer">` +
          `<input type="checkbox" class="bulk-row-cb" data-rec="${esc(sample.record_id)}" checked>` +
          `<span><code>${esc(sample.record_id)}</code>: <span class="hl-del">${esc(sample.before)}</span> → <span class="hl-ins">${esc(sample.after)}</span></span></label>`
        ).join("");
        for (const checkbox of controls.samples.querySelectorAll(".bulk-row-cb")) {
          checkbox.addEventListener("change", () => {
            const recordId = checkbox.getAttribute("data-rec") || "";
            if (checkbox.checked) excludedIds.delete(recordId);
            else if (recordId) excludedIds.add(recordId);
            refreshSummary(result);
          });
        }
      }
      syncControls();
    }

    async function apply() {
      const token = state?.project?.token;
      if (!previewSha || !previewId || !state?.canWrite(token)) return;
      const scope = controls.scope?.value || "all";
      let response;
      try {
        response = await projectCall("patch.bulk_replace", {
          find: controls.find?.value || "",
          replace: controls.replace?.value ?? "",
          case_sensitive: controls.caseSensitive ? controls.caseSensitive.checked : true,
          dry_run: false,
          scope,
          record_ids: scope === "filtered" ? [...(getSelectedIds?.() || new Set())] : null,
          exclude_record_ids: [...excludedIds],
          preview_sha256: previewSha,
          preview_id: previewId,
        }, token, { write: true });
      } catch (error) {
        if (controls.info) controls.info.textContent = String(error);
        return;
      }
      if (!state.isCurrentProject(token)) return;
      if (!response?.ok) {
        if (controls.info) controls.info.textContent = response?.error?.message || "Ошибка применения пакета";
        return;
      }
      lastOpId = response.result?.op_id || "";
      onXmlChanged?.(token, response.result || {});
      if (controls.undo) controls.undo.hidden = !lastOpId;
      invalidate();
      if (controls.info) {
        controls.info.textContent = `Применено записей: ${response.result.applied_records} (вхождений: ${response.result.occurrences}, op_id: ${lastOpId}).`;
      }
      syncControls();
      await loadIssuesPage?.();
    }

    async function undo() {
      const token = state?.project?.token;
      if (!lastOpId || !state?.canWrite(token)) return;
      let response;
      try {
        response = await projectCall("history.undo", { op_id: lastOpId }, token, { write: true });
      } catch (error) {
        if (controls.info) controls.info.textContent = String(error);
        return;
      }
      if (!state.isCurrentProject(token)) return;
      if (response?.ok) {
        onXmlChanged?.(token, response.result || {});
        if (controls.info) controls.info.textContent = `Пакет ${lastOpId} безопасно отменён.`;
        lastOpId = "";
        if (controls.undo) controls.undo.hidden = true;
        syncControls();
        await loadIssuesPage?.();
      } else if (controls.info) {
        controls.info.textContent = response?.error?.message || "Не удалось отменить пакет";
      }
    }

    controls.toggle?.addEventListener("click", () => {
      if (!controls.panel) return;
      controls.panel.hidden = !controls.panel.hidden;
      if (!controls.panel.hidden) controls.find?.focus();
    });
    controls.find?.addEventListener("input", invalidate);
    controls.replace?.addEventListener("input", invalidate);
    controls.caseSensitive?.addEventListener("change", invalidate);
    controls.scope?.addEventListener("change", invalidate);
    controls.preview?.addEventListener("click", preview);
    controls.apply?.addEventListener("click", apply);
    controls.undo?.addEventListener("click", undo);
    syncControls();
    return { invalidate, reset, syncControls };
  }

  global.ModQABulkReplace = { create };
})(window);
