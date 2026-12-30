(function (global) {
  "use strict";

  function describe(assessment, { stale = false, dirtyDrafts = 0, needsRecheck = false } = {}) {
    if (!assessment) {
      return {
        ready: false,
        readinessText: stale ? "Снимок устарел" : "Готовность к выпуску ещё не оценена",
        readinessClass: "warn",
        coverageText: "Охват не подтверждён",
        coverageClass: "warn",
        issueCountsText: "Количество замечаний неизвестно",
        issueCountsClass: "info",
        draftText: `Несохранённых в окне: ${Number(dirtyDrafts) || 0}`,
        draftClass: Number(dirtyDrafts) > 0 ? "warn" : "info",
        message: stale
          ? "XML изменён после снимка. Запустите проверку, чтобы получить актуальную оценку."
          : needsRecheck
            ? "XML изменился после предыдущей оценки готовности. Нажмите «Перед релизом» или запустите проверку."
            : "Запустите проверку или нажмите «Перед релизом», чтобы получить оценку Worker.",
        details: [stale ? "Снимок устарел относительно текущего XML." : "Оценка готовности ещё не запрошена."],
      };
    }

    const total = Number(assessment.records_total);
    const checked = Number(assessment.records_checked);
    const hasCounts = Number.isFinite(total) && Number.isFinite(checked);
    const complete = hasCounts && total > 0 && checked === total;
    const coverageText = hasCounts && total > 0
      ? `${checked}/${total} записей (${Math.min(100, Math.round(checked * 100 / total))}%)`
      : hasCounts && total === 0
        ? "Записей в области проверки нет"
        : "Охват не подтверждён";
    const blocking = Number(assessment.blocking_errors || 0);
    const warnings = Number(assessment.warnings || 0);
    const info = Number(assessment.info || 0);
    const savedDrafts = Number(assessment.pending_drafts || 0);
    const ready = Boolean(assessment.ready) && !stale;
    const status = stale ? "stale" : String(assessment.status || "unverified");
    const validationReasons = assessment.validation_messages?.length
      ? assessment.validation_messages
      : (assessment.validation_errors || []);
    const details = [
      ...validationReasons,
      ...(assessment.missing_mandatory_analyzers || []).map((name) => `Не подтверждён обязательный модуль ${name}.`),
      ...(assessment.optional_limitations || []).map((item) => `Ограничение необязательного модуля ${item}.`),
      ...(stale ? ["Снимок устарел относительно текущего XML."] : []),
    ].filter((item) => String(item || "").trim());

    return {
      ready,
      readinessText: stale
        ? "Снимок устарел (готовность не подтверждена)"
        : `${ready ? "Готовность подтверждена" : "Готовность не подтверждена"} (${status})`,
      readinessClass: ready ? "ok" : "warn",
      coverageText: `Охват: ${coverageText}`,
      coverageClass: complete ? "ok" : "warn",
      issueCountsText: `Замечания — ошибки: ${blocking}, предупреждения: ${warnings}, сведения: ${info}`,
      issueCountsClass: blocking ? "err" : "info",
      draftText: `Черновики Worker: ${savedDrafts}; ещё не сохранено в окне: ${Number(dirtyDrafts) || 0}`,
      draftClass: savedDrafts || dirtyDrafts ? "warn" : "info",
      message: stale ? "XML изменён после снимка. Перепроверьте файл." : String(assessment.message || ""),
      details: [...new Set(details.map(String))],
    };
  }

  global.ModQAReleaseStatus = { describe };
})(window);
