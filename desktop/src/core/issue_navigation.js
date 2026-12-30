(function (global) {
  "use strict";

  function create({ loadExactIssue, focusIssue } = {}) {
    async function open(issueId, { issueIdsMissing = 0 } = {}) {
      const requestedId = String(issueId || "").trim();
      if (!requestedId) return { ok: false, reason: "missing_id", message: "Не передан ID замечания." };
      if (typeof loadExactIssue !== "function") {
        return { ok: false, reason: "no_snapshot", message: "Нет загруженного снимка замечаний." };
      }

      let response;
      try {
        response = await loadExactIssue(requestedId);
      } catch (error) {
        return { ok: false, reason: "load_failed", message: String(error) };
      }
      if (!response?.ok) {
        return {
          ok: false,
          reason: "load_failed",
          message: response?.error?.message || "Не удалось найти замечание в текущем снимке.",
        };
      }

      const rows = Array.isArray(response.result?.issues) ? response.result.issues : [];
      const match = rows.find((issue) => issue.issue_id === requestedId || issue.agent_issue_id === requestedId);
      if (!match) {
        if (issueIdsMissing > 0) {
          return {
            ok: false,
            reason: "ids_missing",
            message: "Отчёт не содержит ID замечаний. Экспортируйте новый JSON-отчёт для точного перехода.",
          };
        }
        return {
          ok: false,
          reason: "not_found",
          message: "Замечание отсутствует в импортированном снимке. Проверьте, что передан отчёт того же запуска.",
        };
      }

      if (typeof focusIssue === "function") await focusIssue(requestedId, match);
      return { ok: true, issue: match };
    }

    return { open };
  }

  global.ModQAIssueNavigation = { create };
})(window);
