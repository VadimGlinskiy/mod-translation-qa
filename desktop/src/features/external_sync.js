(function (global) {
  "use strict";

  function create({
    state,
    project,
    projectCall,
    dirtyIds,
    loadIssuesPage,
    statusEl,
    staleBanner,
    refreshReleaseAssessment,
    shouldPause = () => false,
    windowObject = global,
    setIntervalFn = setInterval,
    clearIntervalFn = clearInterval,
  } = {}) {
    let syncInFlight = false;
    let timerId = null;
    let focusHandler = null;

    async function sync() {
      const token = project?.token;
      if (syncInFlight || !project?.opened || !project.knownSha || shouldPause()) return;
      syncInFlight = true;
      try {
        const response = await projectCall("project.sync_external", {}, token);
        if (!state.isCurrentProject(token)) return;
        if (!response?.ok || !response.result?.changed) return;
        if (response.result.synced) {
          state.setKnownSha(token, response.result.current_sha256 || project.knownSha);
          const modified = (response.result.modified_ids || []).length;
          if (modified > 0) {
            if (dirtyIds.size === 0) await loadIssuesPage?.();
            if (!state.isCurrentProject(token)) return;
            if (statusEl) {
              statusEl.textContent =
                `Синхронизировано с внешними правками: ${modified} зап. ` +
                `(убрано замеч.: ${response.result.removed_issues ?? 0}, новых: ${response.result.added_issues ?? 0}).`;
            }
            if (staleBanner) staleBanner.hidden = true;
          }
        } else {
          state.markStale(token);
          const summary = response.result.diff_summary;
          const message = staleBanner?.querySelector("span");
          if (message && summary) {
            message.textContent =
              `⚠ Файл XML изменён извне (добавлено: ${summary.added_count}, удалено: ${summary.removed_count}, изменено: ${summary.modified_count}). Черновики сохранены.`;
          }
          if (staleBanner) staleBanner.hidden = false;
        }
        await refreshReleaseAssessment?.(token);
      } finally {
        syncInFlight = false;
      }
    }

    function start() {
      if (timerId !== null) return;
      focusHandler = () => { void sync(); };
      windowObject.addEventListener("focus", focusHandler);
      timerId = setIntervalFn(() => { void sync(); }, 3000);
    }

    function stop() {
      if (timerId === null) return;
      windowObject.removeEventListener("focus", focusHandler);
      clearIntervalFn(timerId);
      timerId = null;
      focusHandler = null;
    }

    return { start, stop, sync };
  }

  global.ModQAExternalSync = { create };
})(window);
