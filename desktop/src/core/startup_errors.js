(function (global) {
  "use strict";

  function describe({ stage = "startup", error = null, filePath = "" } = {}) {
    const code = String(error?.code || "").toLowerCase();
    const raw = typeof error === "string" ? error : String(error?.message || "");
    const message = raw.trim() || "Неизвестная ошибка.";
    const lower = message.toLowerCase();
    const file = String(filePath || "").trim();
    const fileText = file ? ` Файл: ${file}.` : "";

    if (code === "conflict" || lower.includes("не соответствует содержимому открытого xml")) {
      return {
        kind: "stale_report",
        message: `Отчёт относится к другой версии XML.${fileText} Снимок не загружен. Проверьте XML заново или выберите подходящий отчёт.`,
        action: "recheck_or_choose_report",
      };
    }
    if (stage === "report" && code === "not_found") {
      return {
        kind: "report_missing",
        message: `JSON-отчёт недоступен.${fileText} Выберите другой отчёт и повторите импорт.`,
        action: "choose_report",
      };
    }
    if (stage === "report" && (code === "bad_request" || lower.includes("json") || lower.includes("schema"))) {
      return {
        kind: "report_invalid",
        message: `Не удалось прочитать JSON-отчёт.${fileText} Проверьте файл или выберите другой отчёт. Исходный XML не изменён.`,
        action: "choose_report",
      };
    }
    if (stage === "report_validation") {
      const incompatible = lower.includes("schema_version_unsupported") || lower.includes("schema_version_missing");
      return {
        kind: incompatible ? "report_incompatible" : "report_validation_failed",
        message: incompatible
          ? `Схема JSON-отчёта несовместима или не указана.${fileText} Замечания доступны для просмотра, готовность не подтверждена. Выберите новый отчёт или проверьте XML заново.`
          : `Отчёт доступен для просмотра, готовность не подтверждена.${fileText} ${message} Проверьте XML заново или выберите другой отчёт.`,
        action: "choose_report_or_recheck",
      };
    }
    if (stage === "xml" || (stage === "open" && (code === "not_found" || lower.includes("xml")))) {
      return {
        kind: "xml_unavailable",
        message: `XML недоступен или не читается.${fileText} Выберите существующий XML и повторите открытие. ${message}`,
        action: "choose_xml",
      };
    }
    if (["worker", "ipc", "broken pipe", "eof", "connection", "engine", "process exited", "channel closed"].some((term) => lower.includes(term))) {
      return {
        kind: "worker_stopped",
        message: `Worker остановлен или недоступен.${fileText} Перезапустите движок и повторите запуск. ${message}`,
        action: "restart_worker",
      };
    }
    return {
      kind: `${stage}_failed`,
      message: `Не удалось выполнить действие.${fileText} ${message}`,
      action: "retry",
    };
  }

  global.ModQAStartupErrors = { describe };
})(window);
