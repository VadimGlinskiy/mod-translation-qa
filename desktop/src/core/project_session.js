(function (global) {
  "use strict";

  function create({ state, workerCall } = {}) {
    async function call(token, method, params = {}, { write = false, exportResult = false } = {}) {
      if (!state?.isCurrentProject(token)) {
        return { ok: false, stale: true, error: { code: "stale_project", message: "Цель проекта больше не подтверждена." } };
      }
      if (write && !state.canWrite(token)) {
        return { ok: false, blocked: true, error: { code: "write_blocked", message: "Запись недоступна для открытого проекта." } };
      }
      if (exportResult && !state.canExport(token)) {
        return { ok: false, blocked: true, error: { code: "export_blocked", message: "Экспорт недоступен без подтверждённого результата проверки." } };
      }
      const response = await workerCall(method, params);
      if (!state.isCurrentProject(token)) {
        return { ok: false, stale: true, error: { code: "stale_project", message: "Ответ относится к предыдущему проекту." } };
      }
      return response;
    }

    return { call };
  }

  global.ModQAProjectSession = { create };
})(window);
