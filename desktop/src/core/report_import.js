(function (global) {
  "use strict";

  function create({ state, projectCall, issueNavigation, loadIssuesPage, onFailure, onAssessment, onStatus } = {}) {
    async function importReport({ reportPath, issueId = "", token } = {}) {
      const path = String(reportPath || "").trim();
      if (!path) return { ok: false, stage: "report", error: "Путь к JSON-отчёту не выбран." };
      if (!state?.isCurrentProject(token)) {
        return { ok: false, stage: "import", stale: true, error: "Проект сменился до импорта отчёта." };
      }

      let imported;
      try {
        imported = await projectCall("report.import_json", { report_path: path }, token);
      } catch (error) {
        const failure = { ok: false, stage: "report", error: String(error), filePath: path };
        onFailure?.(failure);
        return failure;
      }
      if (!state.isCurrentProject(token)) {
        return { ok: false, stage: "import", stale: true, error: "Ответ импорта относится к предыдущему проекту." };
      }
      if (!imported?.ok) {
        const failure = {
          ok: false,
          stage: "report",
          error: imported?.error || "Неизвестная ошибка импорта JSON-отчёта.",
          filePath: path,
          stale: String(imported?.error?.code || "").toLowerCase() === "conflict",
        };
        onFailure?.(failure);
        return failure;
      }
      if (imported.result?.stale) {
        const failure = { ok: false, stage: "report", error: "stale snapshot", filePath: path, stale: true };
        onFailure?.(failure);
        return failure;
      }

      state.completeImport(token, {
        runId: imported.result?.run_id || "",
        totalSignals: imported.result?.imported_issues || 0,
      });
      let releaseCheck;
      try {
        releaseCheck = await projectCall("release.preflight", {}, token);
      } catch (error) {
        const failure = { ok: false, stage: "worker", error: String(error), filePath: path };
        onFailure?.(failure);
        return failure;
      }
      if (!state.isCurrentProject(token)) {
        return { ok: false, stage: "import", stale: true, error: "Проект сменился во время проверки отчёта." };
      }
      if (!releaseCheck?.ok) {
        const failure = {
          ok: false,
          stage: "worker",
          error: releaseCheck?.error || "Не удалось проверить готовность импортированного отчёта.",
          filePath: path,
        };
        onFailure?.(failure);
        return failure;
      }

      const assessment = releaseCheck.result || {};
      const validationErrors = assessment.validation_errors || [];
      onAssessment?.(assessment);
      if (validationErrors.length) {
        const reasons = assessment.validation_messages?.length ? assessment.validation_messages : validationErrors;
        onFailure?.({ stage: "report_validation", error: reasons.join(" "), filePath: path });
      }

      if (issueId) {
        const navigation = await issueNavigation?.open(issueId, {
          issueIdsMissing: Number(imported.result?.issue_ids_missing || 0),
        });
        if (!navigation?.ok) {
          onStatus?.(navigation?.message || `Не удалось найти замечание ${issueId} в снимке.`);
          return { ok: false, stage: "navigation", imported: imported.result, assessment, navigation };
        }
        onStatus?.(`Открыто замечание ${issueId} из импортированного снимка.`);
      } else {
        await loadIssuesPage?.();
        if (!state.isCurrentProject(token)) return { ok: false, stage: "import", stale: true, error: "Проект сменился при загрузке замечаний." };
        const reasons = assessment.validation_messages?.length ? assessment.validation_messages : validationErrors;
        onStatus?.(validationErrors.length
          ? `Снимок доступен для просмотра. Готовность не подтверждена. ${reasons.join(" ")}`
          : `Снимок импортирован (${imported.result?.imported_issues || 0} замеч.) без повторного анализа.`);
      }
      return { ok: true, imported: imported.result, assessment, validationErrors };
    }

    return { importReport };
  }

  global.ModQAReportImport = { create };
})(window);
