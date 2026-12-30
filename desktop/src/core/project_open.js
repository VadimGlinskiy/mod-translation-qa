(function (global) {
  "use strict";

  const MODES = new Set(["copy", "readonly", "original"]);

  function create(options) {
    const {
      waitUntilReady,
      ensureSourceReady,
      getMode,
      getProfileId,
      setProfileId,
      createWorkingCopy,
      chooseWorkingCopy,
      workerCall,
      beforeWorkerOpen,
      onProjectOpened,
      onProjectOpenFailed,
      isProjectSwitchCurrent,
      isProjectCurrent,
    } = options || {};

    async function open(sourcePath, { profileId = "", reportPath = "" } = {}) {
      const source = String(sourcePath || "").trim();
      if (!source) return { ok: false, stage: "source", error: "XML-файл не выбран." };

      try {
        if (typeof waitUntilReady === "function") await waitUntilReady();
        const inspection = typeof ensureSourceReady === "function"
          ? await ensureSourceReady(source)
          : null;
        if (inspection === false || inspection === null) {
          return { ok: false, stage: "inspect", error: "Не удалось проверить XML перед открытием." };
        }

        const resolvedProfile = String(
          profileId || getProfileId?.() || inspection?.suggested_profile || "skyrim"
        );
        setProfileId?.(resolvedProfile);

        const requestedMode = String(getMode?.() || "copy");
        const mode = MODES.has(requestedMode) ? requestedMode : "copy";
        let targetPath = source;
        if (mode === "copy") {
          try {
            let resolution = await createWorkingCopy(source);
            for (let attempt = 0; resolution && typeof resolution === "object" && resolution.status === "choice_required"; attempt += 1) {
              if (attempt >= 3 || typeof chooseWorkingCopy !== "function") {
                return {
                  ok: false,
                  stage: "copy",
                  sourcePath: source,
                  mode,
                  error: resolution.message || "Для существующей копии требуется явный выбор.",
                };
              }
              const choice = await chooseWorkingCopy(resolution);
              if (!choice || choice === "cancel") {
                return {
                  ok: false,
                  stage: "copy",
                  sourcePath: source,
                  mode,
                  cancelled: true,
                  error: "Открытие отменено. Файлы не изменены.",
                };
              }
              resolution = await createWorkingCopy(source, choice, resolution.existing_copy_path || "");
            }
            if (resolution && typeof resolution === "object") {
              if (resolution.status !== "ready") {
                return {
                  ok: false,
                  stage: "copy",
                  sourcePath: source,
                  mode,
                  error: resolution.message || "Не удалось разрешить рабочую копию.",
                };
              }
              targetPath = resolution.target_path || "";
            } else {
              targetPath = resolution;
            }
          } catch (error) {
            return { ok: false, stage: "copy", sourcePath: source, mode, error: String(error) };
          }
          if (!String(targetPath || "").trim()) {
            return {
              ok: false,
              stage: "copy",
              sourcePath: source,
              mode,
              error: "Не удалось создать или определить рабочую копию.",
            };
          }
        }

        let switchToken = null;
        if (typeof beforeWorkerOpen === "function") {
          try {
            switchToken = await beforeWorkerOpen({ sourcePath: source, targetPath, mode, profileId: resolvedProfile });
          } catch (error) {
            return { ok: false, stage: "switch", sourcePath: source, targetPath, mode, error: String(error) };
          }
        }
        let openResult;
        try {
          openResult = await workerCall("project.open", {
            xml_path: targetPath,
            profile_id: resolvedProfile,
            read_only: mode === "readonly",
          });
        } catch (error) {
          if (switchToken !== null) onProjectOpenFailed?.(switchToken, String(error));
          return { ok: false, stage: "open", sourcePath: source, targetPath, mode, error: String(error) };
        }
        if (!openResult?.ok) {
          if (switchToken !== null) onProjectOpenFailed?.(switchToken, openResult?.error?.message || "Не удалось открыть XML в Worker.");
          return {
            ok: false,
            stage: "open",
            sourcePath: source,
            targetPath,
            mode,
            profileId: resolvedProfile,
            openResult,
            error: openResult?.error?.message || "Не удалось открыть XML в Worker.",
          };
        }

        if (switchToken !== null && typeof isProjectSwitchCurrent === "function" && !isProjectSwitchCurrent(switchToken)) {
          return { ok: false, stage: "open", sourcePath: source, targetPath, mode, stale: true, error: "Ответ открытия относится к предыдущему переключению." };
        }
        let projectToken = switchToken;
        if (typeof onProjectOpened === "function") {
          try {
            projectToken = await onProjectOpened({
              sourcePath: source,
              targetPath,
              mode,
              profileId: resolvedProfile,
              openResult,
              switchToken,
            });
          } catch (error) {
            if (switchToken !== null) onProjectOpenFailed?.(switchToken, String(error));
            return { ok: false, stage: "state", sourcePath: source, targetPath, mode, error: String(error) };
          }
          if (projectToken === null || projectToken === false) {
            return { ok: false, stage: "open", sourcePath: source, targetPath, mode, stale: true, error: "Не удалось подтвердить актуальное состояние проекта." };
          }
        }

        let reportResult = null;
        if (String(reportPath || "").trim()) {
          if (projectToken !== null && typeof isProjectCurrent === "function" && !isProjectCurrent(projectToken)) {
            return { ok: false, stage: "import", sourcePath: source, targetPath, mode, stale: true, error: "Проект сменился до импорта отчёта." };
          }
          try {
            reportResult = await workerCall("report.import_json", {
              report_path: String(reportPath).trim(),
            });
          } catch (error) {
            reportResult = { ok: false, error: { message: String(error) } };
          }
          if (projectToken !== null && typeof isProjectCurrent === "function" && !isProjectCurrent(projectToken)) {
            return { ok: false, stage: "import", sourcePath: source, targetPath, mode, stale: true, error: "Ответ импорта относится к предыдущему проекту." };
          }
        }
        return {
          ok: true,
          sourcePath: source,
          targetPath,
          mode,
          profileId: resolvedProfile,
          projectToken,
          openResult,
          reportResult,
        };
      } catch (error) {
        return { ok: false, stage: "prepare", sourcePath: source, error: String(error) };
      }
    }

    return { open };
  }

  global.ModQAProjectOpen = { create };
})(window);
