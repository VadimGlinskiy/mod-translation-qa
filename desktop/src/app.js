(() => {
  const invoke = window.__TAURI__?.core?.invoke;
  const listen = window.__TAURI__?.event?.listen;

  const xmlInput = document.getElementById("xmlPath");
  const bddInput = document.getElementById("bddPath");
  const profileSel = document.getElementById("profileSel");
  const modeSel = document.getElementById("modeSel");
  const pickXmlBtn = document.getElementById("pickXmlBtn");
  const pickBddBtn = document.getElementById("pickBddBtn");
  const bddStatus = document.getElementById("bddStatus");
  const runBtn = document.getElementById("runBtn");
  const stopCheckBtn = document.getElementById("stopCheckBtn");
  const restartEngineBtn = document.getElementById("restartEngineBtn");
  const checkUpdateBtn = document.getElementById("checkUpdateBtn");
  const updateBanner = document.getElementById("updateBanner");
  const updateText = document.getElementById("updateText");
  const installUpdateBtn = document.getElementById("installUpdateBtn");
  const dismissUpdateBtn = document.getElementById("dismissUpdateBtn");
  const helpBtn = document.getElementById("helpBtn");
  const helpPanel = document.getElementById("helpPanel");
  const edFontSel = document.getElementById("edFontSel");
  const edWrapCb = document.getElementById("edWrapCb");
  const densitySel = document.getElementById("densitySel");
  const engineBadge = document.getElementById("engineBadge");
  const statusEl = document.getElementById("status");
  const liveBar = document.getElementById("liveBar");
  const liveBarFill = document.getElementById("liveBarFill");
  const liveBarText = document.getElementById("liveBarText");
  const staleBanner = document.getElementById("staleBanner");
  const resumePrompt = document.getElementById("resumePrompt");
  const resumeContinueBtn = document.getElementById("resumeContinueBtn");
  const resumeRerunBtn = document.getElementById("resumeRerunBtn");
  const recheckStaleBtn = document.getElementById("recheckStaleBtn");
  const dismissStaleBtn = document.getElementById("dismissStaleBtn");
  const preflightBox = document.getElementById("preflightBox");
  const presetSel = document.getElementById("presetSel");
  const presetBadge = document.getElementById("presetBadge");
  const modulesList = document.getElementById("modulesList");
  const modulesWarn = document.getElementById("modulesWarn");
  const recentBox = document.getElementById("recentBox");
  const recentList = document.getElementById("recentList");
  const statsEl = document.getElementById("stats");
  const resultsToolbar = document.getElementById("resultsToolbar");
  const issueSearch = document.getElementById("issueSearch");
  const groupByRecCb = document.getElementById("groupByRecCb");
  const reviewModeBtn = document.getElementById("reviewModeBtn");
  const deferredFilterBtn = document.getElementById("deferredFilterBtn");
  const bulkToggleBtn = document.getElementById("bulkToggleBtn");
  const termsToggleBtn = document.getElementById("termsToggleBtn");
  const termsPanel = document.getElementById("termsPanel");
  const termsQuery = document.getElementById("termsQuery");
  const termsSearchBtn = document.getElementById("termsSearchBtn");
  const termsVariantsBtn = document.getElementById("termsVariantsBtn");
  const termsUnifyBtn = document.getElementById("termsUnifyBtn");
  const decisionsExportBtn = document.getElementById("decisionsExportBtn");
  const termsInfo = document.getElementById("termsInfo");
  const termsList = document.getElementById("termsList");
  const navBackBtn = document.getElementById("navBackBtn");
  const bulkPanel = document.getElementById("bulkPanel");
  const bulkFind = document.getElementById("bulkFind");
  const bulkReplace = document.getElementById("bulkReplace");
  const bulkCaseCb = document.getElementById("bulkCaseCb");
  const bulkScopeSel = document.getElementById("bulkScopeSel");
  const selectedBadge = document.getElementById("selectedBadge");
  const selectPageBtn = document.getElementById("selectPageBtn");
  const clearSelBtn = document.getElementById("clearSelBtn");
  const bulkPreviewBtn = document.getElementById("bulkPreviewBtn");
  const bulkApplyBtn = document.getElementById("bulkApplyBtn");
  const bulkUndoBtn = document.getElementById("bulkUndoBtn");
  const bulkInfo = document.getElementById("bulkInfo");
  const bulkSamples = document.getElementById("bulkSamples");
  const resetFiltersBtn = document.getElementById("resetFiltersBtn");
  const exportHtmlBtn = document.getElementById("exportHtmlBtn");
  const exportJsonBtn = document.getElementById("exportJsonBtn");
  const exportCsvBtn = document.getElementById("exportCsvBtn");
  const preflightReleaseBtn = document.getElementById("preflightReleaseBtn");
  const compareToggleBtn = document.getElementById("compareToggleBtn");
  const comparePanel = document.getElementById("comparePanel");
  const cmpOldSel = document.getElementById("cmpOldSel");
  const cmpNewSel = document.getElementById("cmpNewSel");
  const cmpRunBtn = document.getElementById("cmpRunBtn");
  const cmpInfo = document.getElementById("cmpInfo");
  const reviewProgress = document.getElementById("reviewProgress");
  const pagerBar = document.getElementById("pagerBar");
  const prevPageBtn = document.getElementById("prevPageBtn");
  const nextPageBtn = document.getElementById("nextPageBtn");
  const pageInfo = document.getElementById("pageInfo");
  const issuesEl = document.getElementById("issues");

  const { esc, highlightTokens, missingTokens, diffTokensHtml } = window.ModQAFormat;
  const appState = window.ModQAState.create();

  let lastOpId = "";
  let draftRev = 0;
  const draftTimers = new Map(); // per-record debounce timers (AUD2-07)
  let presetsMap = {};
  let catalogItems = [];
  let rulesCatalog = {};
  let activeSev = "";
  let pageOffset = 0;
  const PAGE_LIMIT = 50;
  let resolvedIds = appState.sets.resolvedIds;
  let selectedIds = appState.sets.selectedIds;
  let deferredIds = appState.sets.deferredIds;

  function updateSelectedUi() {
    if (selectedBadge) {
      selectedBadge.hidden = selectedIds.size === 0;
      selectedBadge.textContent = `Выбрано: ${selectedIds.size}`;
    }
    if (clearSelBtn) clearSelBtn.hidden = selectedIds.size === 0;
  }
  let showOnlyDeferred = false;
  let reviewMode = false;
  let dirtyIds = appState.sets.dirtyIds;
  const draftStore = appState.drafts; // record_id -> { base_text, draft_text, revision } (AUD-05)
  let lastTotalSignals = 0;
  let currentXmlTarget = "";
  let knownSha = "";
  const navBackStack = [];

  function updateNavBackBtn() {
    if (!navBackBtn) return;
    if (!navBackStack.length) {
      navBackBtn.hidden = true;
      return;
    }
    const top = navBackStack[navBackStack.length - 1];
    navBackBtn.hidden = false;
    navBackBtn.textContent = `← Вернуться к ${top.fromId ? top.fromId.split(":").slice(-2).join(":") : "списку"}`;
  }

  async function jumpToRecord(targetRecordId, fromRecordId) {
    navBackStack.push({
      fromId: fromRecordId,
      q: issueSearch ? issueSearch.value : "",
      activeSev,
      pageOffset,
      scrollY: window.scrollY,
    });
    updateNavBackBtn();
    activeSev = "";
    pageOffset = 0;
    if (issueSearch) issueSearch.value = targetRecordId;
    await loadIssuesPage();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  navBackBtn?.addEventListener("click", async () => {
    const prev = navBackStack.pop();
    updateNavBackBtn();
    if (!prev) return;
    activeSev = prev.activeSev;
    pageOffset = prev.pageOffset;
    if (issueSearch) issueSearch.value = prev.q;
    await loadIssuesPage();
    window.scrollTo({ top: prev.scrollY, behavior: "smooth" });
  });

  // Disable browser reload menu & Ctrl+R/F5 in desktop shell (allow copy/paste in text fields).
  document.addEventListener("contextmenu", (ev) => {
    const tag = (ev.target && ev.target.tagName) ? ev.target.tagName.toUpperCase() : "";
    if (tag !== "INPUT" && tag !== "TEXTAREA") {
      ev.preventDefault();
    }
  });
  window.addEventListener("keydown", (ev) => {
    const key = (ev.key || "").toLowerCase();
    if (key === "f5" || ((ev.ctrlKey || ev.metaKey) && key === "r")) {
      ev.preventDefault();
    }
  });

  window.addEventListener("beforeunload", (ev) => {
    if (dirtyIds.size > 0) {
      ev.preventDefault();
      ev.returnValue = "";
    }
  });

  if (!invoke) {
    engineBadge.textContent = "● Демо (без Tauri)";
    statusEl.textContent = "Запущено в браузере (стенд DESK-00 доступен; проверка XML работает в ModQA.exe).";
    return;
  }

  const engineClient = window.ModQAEngine.createClient(invoke);
  const workerCall = (method, params = {}) => engineClient.call(method, params);

  function selectedAnalyzers() {
    if (!modulesList) return [];
    return [...modulesList.querySelectorAll("input[type=checkbox]:checked")].map((el) => el.value);
  }

  function syncModulesWarning() {
    const chosen = selectedAnalyzers();
    if (modulesWarn) modulesWarn.hidden = chosen.length > 0;
    runBtn.disabled = chosen.length === 0;
  }

  function applyPreset(presetId) {
    const preset = presetsMap[presetId];
    if (!preset || !modulesList) return;
    const set = new Set(preset.analyzers || []);
    for (const cb of modulesList.querySelectorAll("input[type=checkbox]")) {
      cb.checked = set.has(cb.value);
    }
    if (presetBadge) presetBadge.textContent = preset.title || presetId;
    syncModulesWarning();
  }

  let catalogBound = false;
  let catalogRetryTimer = null;

  async function loadAnalyzersCatalog(attempt = 0) {
    if (!modulesList || !presetSel) return;
    clearTimeout(catalogRetryTimer);
    let r = null;
    try {
      r = await workerCall("analyzers.list");
    } catch {
      r = null;
    }
    if (!r?.ok || !r.result?.presets) {
      presetSel.innerHTML = `<option value="">Ожидание движка…</option>`;
      if (presetBadge) presetBadge.textContent = "Ожидание движка…";
      if (attempt < 5) {
        catalogRetryTimer = setTimeout(() => loadAnalyzersCatalog(attempt + 1), 1500);
      }
      return;
    }
    catalogItems = r.result?.catalog || [];
    presetsMap = r.result?.presets || {};

    presetSel.innerHTML = "";
    for (const [id, p] of Object.entries(presetsMap)) {
      const opt = document.createElement("option");
      opt.value = id;
      opt.textContent = p.title || id;
      presetSel.appendChild(opt);
    }
    const customOpt = document.createElement("option");
    customOpt.value = "custom";
    customOpt.textContent = "Пользовательская";
    presetSel.appendChild(customOpt);

    modulesList.innerHTML = "";
    for (const item of catalogItems) {
      const lbl = document.createElement("label");
      lbl.style.cssText = "display:flex;gap:8px;align-items:flex-start;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--panel-alt);cursor:pointer;font-size:12px";
      lbl.innerHTML =
        `<input type="checkbox" value="${esc(item.id)}" style="margin-top:2px">` +
        `<div><strong>${esc(item.title)}</strong>` +
        `<div style="color:var(--muted);margin-top:2px">${esc(item.description)}</div>` +
        (item.dependency ? `<div style="color:var(--amber);margin-top:2px">${esc(item.dependency)}</div>` : "") +
        `</div>`;
      lbl.querySelector("input").addEventListener("change", () => {
        presetSel.value = "custom";
        if (presetBadge) presetBadge.textContent = "Пользовательская";
        syncModulesWarning();
      });
      modulesList.appendChild(lbl);
    }

    if (!catalogBound) {
      catalogBound = true;
      presetSel.addEventListener("change", () => {
        if (presetSel.value !== "custom") applyPreset(presetSel.value);
      });
    }
    if (presetsMap.recommended) {
      presetSel.value = "recommended";
      applyPreset("recommended");
    }
  }

  async function refreshEngineBadge(restart = false) {
    engineBadge.textContent = restart ? "● Перезапуск…" : "● Движок…";
    try {
      const resp = await invoke(restart ? "engine_restart" : "engine_info");
      if (resp?.ok) {
        const ver = resp.result?.engine_version || "?";
        engineBadge.textContent = `● Движок v${ver}`;
        engineBadge.style.color = "var(--green)";
        engineBadge.style.borderColor = "var(--green)";
      } else {
        engineBadge.textContent = "● Ошибка движка";
        engineBadge.style.color = "var(--red)";
        engineBadge.style.borderColor = "var(--red)";
        statusEl.textContent = resp?.error?.message || "Не удалось подключиться к движку.";
      }
    } catch (err) {
      engineBadge.textContent = "● Ошибка движка";
      engineBadge.style.color = "var(--red)";
      statusEl.textContent = String(err);
    }
  }

  function renderRecent(items = []) {
    window.ModQARecent.render(items, {
      recentBox,
      recentList,
      esc,
      onOpen: (item) => {
        xmlInput.value = item.xml_path;
        profileSel.value = item.profile_id;
        inspectSelectedXml(item.xml_path);
      },
      onRerun: (item) => {
        xmlInput.value = item.xml_path;
        profileSel.value = item.profile_id;
        runBtn?.click();
      },
      onRelocate: async () => {
        const p = await invoke("pick_xml");
        if (p) {
          xmlInput.value = p;
          inspectSelectedXml(p);
        }
      },
    });
  }

  async function inspectSelectedXml(xmlPath) {
    if (!xmlPath || !preflightBox) return;
    const r = await workerCall("project.inspect", { xml_path: xmlPath });
    if (!r?.ok) {
      preflightBox.hidden = false;
      preflightBox.innerHTML = `<span class="chip err">${esc(r?.error?.message || "Ошибка чтения XML")}</span>`;
      return;
    }
    const info = r.result;
    if (info.suggested_profile) profileSel.value = info.suggested_profile;
    const kb = Math.round((info.size_bytes || 0) / 1024);
    preflightBox.hidden = false;
    preflightBox.innerHTML =
      `<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">` +
      `<strong>${esc(info.file_name)}</strong>` +
      `<span class="chip">${kb.toLocaleString("ru-RU")} KB</span>` +
      `<span class="chip">${esc(info.encoding)}${info.bom ? " + BOM" : ""}</span>` +
      `<span class="chip">${esc(info.newline_style)}</span>` +
      `<span class="chip">${info.record_count.toLocaleString("ru-RU")} записей (${info.translated_count.toLocaleString("ru-RU")} перев.)</span>` +
      `</div>` +
      `<div class="bench-note" style="margin-top:6px">${esc(info.profile_reason)}</div>`;
  }

  let bddByProfile = {};

  const probeBddStatus = () => window.ModQABdd.probe({
    bddPath: bddInput.value,
    profileId: profileSel.value,
    hasProject: Boolean(currentXmlTarget),
    badgeEl: bddStatus,
    inputEl: bddInput,
    workerCall,
  });

  async function loadUserSettings() {
    try {
      const s = await invoke("load_settings");
      if (s?.theme === "light" || s?.theme === "dark") {
        document.documentElement.setAttribute("data-theme", s.theme);
      }
      if (s?.default_profile) profileSel.value = s.default_profile;
      bddByProfile = (s?.bdd_paths_by_profile && typeof s.bdd_paths_by_profile === "object")
        ? { ...s.bdd_paths_by_profile }
        : {};
      const legacyBdd = s?.last_bdd_path || "";
      const safeLegacy = (legacyBdd && !window.ModQABdd.detectMismatch(legacyBdd, profileSel.value))
        ? legacyBdd
        : "";
      const profBdd = bddByProfile[profileSel.value] || safeLegacy;
      if (profBdd) bddInput.value = profBdd;
      renderRecent(s?.recent_projects || []);
      probeBddStatus();
    } catch {}
  }

  async function persistSettings() {
    try {
      const bp = bddInput.value.trim();
      bddByProfile[profileSel.value] = bp;
      const cur = await invoke("load_settings");
      await invoke("save_settings", {
        newSettings: {
          theme: document.documentElement.getAttribute("data-theme") || "dark",
          default_profile: profileSel.value,
          last_bdd_path: bp,
          bdd_paths_by_profile: bddByProfile,
          recent_projects: cur?.recent_projects || [],
        },
      });
    } catch {}
  }

  profileSel.addEventListener("change", () => {
    bddInput.value = bddByProfile[profileSel.value] || "";
    persistSettings();
    probeBddStatus();
  });
  bddInput.addEventListener("change", () => {
    bddByProfile[profileSel.value] = bddInput.value.trim();
    persistSettings();
    probeBddStatus();
  });
  document.getElementById("themeToggleBtn")?.addEventListener("click", () => {
    setTimeout(persistSettings, 0);
  });
  restartEngineBtn?.addEventListener("click", () => refreshEngineBadge(true));

  let pendingUpdateUrl = "";
  checkUpdateBtn?.addEventListener("click", async () => {
    checkUpdateBtn.disabled = true;
    const prevLabel = checkUpdateBtn.textContent;
    checkUpdateBtn.textContent = "Проверка…";
    try {
      const r = await invoke("check_for_update");
      if (updateBanner) updateBanner.hidden = false;
      if (!r?.ok) {
        if (updateText) updateText.textContent = `Ошибка проверки обновлений: ${r?.error || "нет связи с GitHub"}`;
        if (installUpdateBtn) installUpdateBtn.hidden = true;
      } else if (r.update_available && r.latest_version) {
        pendingUpdateUrl = r.download_url || "";
        if (updateText) {
          updateText.textContent = pendingUpdateUrl
            ? `Доступно обновление ${r.latest_version} (текущая: v${r.current_version}).`
            : `Доступен релиз ${r.latest_version} (текущая: v${r.current_version}), архив ещё не прикреплён.`;
        }
        if (installUpdateBtn) installUpdateBtn.hidden = !pendingUpdateUrl;
      } else if (!r.latest_version) {
        if (updateText) updateText.textContent = `На GitHub пока нет опубликованных релизов (текущая: v${r.current_version}).`;
        if (installUpdateBtn) installUpdateBtn.hidden = true;
      } else {
        if (updateText) updateText.textContent = `Установлена актуальная версия (v${r.current_version}).`;
        if (installUpdateBtn) installUpdateBtn.hidden = true;
      }
    } catch (err) {
      if (updateBanner) updateBanner.hidden = false;
      if (updateText) updateText.textContent = `Ошибка: ${err}`;
      if (installUpdateBtn) installUpdateBtn.hidden = true;
    } finally {
      checkUpdateBtn.disabled = false;
      checkUpdateBtn.textContent = prevLabel;
    }
  });
  installUpdateBtn?.addEventListener("click", async () => {
    if (!pendingUpdateUrl) return;
    installUpdateBtn.disabled = true;
    if (updateText) updateText.textContent = "Скачивание и установка обновления… приложение перезапустится.";
    try {
      await invoke("install_update", { downloadUrl: pendingUpdateUrl });
    } catch (err) {
      if (updateText) updateText.textContent = `Не удалось установить обновление: ${err}`;
      installUpdateBtn.disabled = false;
    }
  });
  dismissUpdateBtn?.addEventListener("click", () => {
    if (updateBanner) updateBanner.hidden = true;
  });

  if (listen) {
    let liveStreamCount = 0;
    listen("worker-event", (ev) => {
      const payload = ev?.payload;
      if (payload?.event === "issues.added") {
        const items = payload.data?.items || [];
        if (payload.data?.offset === 0) liveStreamCount = 0;
        liveStreamCount += items.length;
        if (issuesEl && items.length && issuesEl.children.length < 25) {
          for (const it of items.slice(0, 25 - issuesEl.children.length)) {
            const card = renderIssueCard(it);
            card.dataset.livePreview = "1";
            issuesEl.appendChild(card);
          }
        }
        return;
      }
      if (payload?.event === "check.progress") {
        const d = payload.data || {};
        if (liveBar && liveBarFill && liveBarText) {
          if (d.phase === "done") {
            liveBar.hidden = false;
            liveBarFill.classList.remove("indeterminate");
            liveBarFill.style.width = "100%";
            liveBarText.textContent = `Готово · ${(d.processed ?? 0).toLocaleString("ru-RU")} записей`;
            setTimeout(() => { liveBar.hidden = true; }, 900);
          } else if (d.phase === "analyzing" && d.total) {
            const pct = Math.min(100, Math.round(((d.processed || 0) / d.total) * 100));
            liveBar.hidden = false;
            liveBarFill.classList.remove("indeterminate");
            liveBarFill.style.width = `${pct}%`;
            const ent = d.entity ? `${d.entity} · ` : "";
            const iss = d.issues != null ? ` · ${d.issues.toLocaleString("ru-RU")} замеч.` : "";
            liveBarText.textContent = `${ent}${(d.processed || 0).toLocaleString("ru-RU")} / ${d.total.toLocaleString("ru-RU")} (${pct}%)${iss}`;
          } else {
            liveBar.hidden = false;
            liveBarFill.classList.add("indeterminate");
            liveBarText.textContent = d.entity ? `${d.entity}…` : `Анализ (${d.phase || "загрузка"})…`;
          }
        }
        statusEl.textContent = d.phase === "done"
          ? `Проверка завершена (${d.processed ?? 0} записей).`
          : `Анализ (${d.phase || "работа"})…`;
      }
    });
    listen("tauri://drag-drop", (event) => {
      const paths = event?.payload?.paths || [];
      const xml = paths.find((p) => p.toLowerCase().endsWith(".xml"));
      if (xml) {
        xmlInput.value = xml;
        statusEl.textContent = "Файл готов к проверке: " + xml;
        inspectSelectedXml(xml);
      }
    });
  }

  pickXmlBtn.addEventListener("click", async () => {
    const p = await invoke("pick_xml");
    if (p) {
      xmlInput.value = p;
      inspectSelectedXml(p);
    }
  });

  document.addEventListener("keydown", (ev) => {
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "o") {
      ev.preventDefault();
      pickXmlBtn.click();
    }
  });

  pickBddBtn.addEventListener("click", async () => {
    const p = await invoke("pick_bdd");
    if (p) {
      bddInput.value = p;
      bddByProfile[profileSel.value] = p;
      persistSettings();
      probeBddStatus();
    }
  });

  async function loadRulesCatalog() {
    const r = await workerCall("rules.catalog");
    if (r?.ok && r.result?.rules) rulesCatalog = r.result.rules;
  }

  function updateDeferredBadge() {
    if (!deferredFilterBtn) return;
    deferredFilterBtn.textContent = `Отложенные (${deferredIds.size})`;
    deferredFilterBtn.classList.toggle("primary", showOnlyDeferred);
  }

  function renderIssueCard(issue) {
    const div = document.createElement("div");
    div.className = "issue";
    const meta = rulesCatalog[issue.rule_id] || null;
    const title = meta?.title || issue.message || issue.rule_id;
    const sevCls = issue.severity === "error" || issue.severity === "critical" ? "err" : issue.severity === "warning" ? "warn" : "info";
    const groupBadge = issue.issue_count > 1 ? ` <span class="chip">${issue.issue_count} замеч.</span>` : "";
    const allRulesList = Array.isArray(issue.all_rules) ? issue.all_rules.join(", ") : issue.rule_id;
    const msgText = String(issue.message || "").trim();
    const showMsg = msgText && msgText !== String(title || "").trim();
    const prevOrig = String(issue.original_text || issue.original_fragment || "");
    const prevTrans = String(issue.translated_text || "");
    const idParts = String(issue.record_id || "").split(":");
    const shortId = idParts.length >= 4 ? `${idParts[0]} · ${idParts[2]} · ${idParts[3]}` : String(issue.record_id || "");
    const previewHtml = (prevOrig || prevTrans || issue.rule_id === "technical.untranslated_status_zero")
      ? `<div class="card-preview" title="Двойной клик — открыть полный текст в большом окне" style="margin-top:6px;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--panel-alt);font-size:12px;line-height:1.45;max-height:110px;overflow-y:auto;white-space:pre-wrap;word-break:break-word;cursor:pointer">` +
          `<div><span style="color:var(--muted)">Оригинал:</span> ${prevOrig ? esc(prevOrig) : `<em style="color:var(--muted)">(пусто)</em>`}</div>` +
          `<div style="margin-top:4px;padding-top:4px;border-top:1px dashed var(--line)"><span style="color:var(--muted)">Перевод:</span> ${prevTrans ? esc(prevTrans) : `<em style="color:var(--muted)">(нет перевода)</em>`}</div>` +
        `</div>`
      : "";
    const infoHint = String(issue.rule_id || "").includes("untranslated_status_zero")
      ? `<div style="margin-top:3px;color:var(--muted);font-size:12px">Подсказка: это непереведённая строка (STATUS=0). Для поиска ошибок в готовом переводе отфильтруйте <code>error</code> / <code>warning</code>.</div>`
      : "";
    div.innerHTML =
      `<div class="meta">` +
        `<input type="checkbox" class="row-select-cb" ${selectedIds.has(issue.record_id) ? "checked" : ""} title="Выбрать запись для массовой операции" style="margin:0;cursor:pointer">` +
        `<span class="chip ${sevCls}">${esc(issue.severity)}</span>${groupBadge}` +
        `<strong>${esc(title)}</strong>` +
        `<span class="chip" title="${esc(issue.record_id)}" style="font-weight:400;opacity:0.85">${esc(shortId)}</span>` +
        `<span class="spacer"></span>` +
        `<span class="chip card-state">${deferredIds.has(issue.record_id) ? "Отложено" : "Открыто"}</span>` +
      `</div>` +
      (showMsg ? `<div style="margin-top:2px">${esc(msgText)}</div>` : "") +
      infoHint +
      previewHtml +
      (meta?.consequence ? `<div style="margin-top:3px;color:var(--muted);font-size:12px">Последствие: ${esc(meta.consequence)}</div>` : "") +
      (meta?.recommendation ? `<div style="margin-top:2px;color:var(--teal);font-size:12px">Совет: ${esc(meta.recommendation)}</div>` : "") +
      (issue.bdd_canon ? `<div style="margin-top:4px;color:var(--green);font-size:12px">Канон BDD: «${esc(issue.bdd_canon)}»</div>` : "") +
      (issue.suggestion ? `<div style="margin-top:4px;color:var(--teal);font-size:12px">Вариант: ${esc(issue.suggestion)}</div>` : "") +
      `<div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap;align-items:center">` +
        `<button type="button" class="edit-btn" title="Открыть редактор, чтобы изменить перевод этой строки">Исправить</button>` +
        (issue.bdd_canon ? `<button type="button" class="use-bdd-btn">Подставить из BDD</button>` : "") +
        (issue.suggestion ? `<button type="button" class="use-sug-btn">Подставить предложение</button>` : "") +
        `<button type="button" class="defer-btn" title="Временно отложить запись и вернуться к ней позже">${deferredIds.has(issue.record_id) ? "Вернуть в работу" : "Отложить"}</button>` +
        `<select class="reject-scope" title="Область исключения для кнопки «Допустимо»" style="font-size:12px;padding:4px 6px">` +
          `<option value="record">Эта запись</option>` +
          `<option value="project">Весь проект</option>` +
        `</select>` +
        `<button type="button" class="reject-btn" title="Считать текст правильным и скрыть это замечание">Допустимо</button>` +
      `</div>` +
      `<details class="ctx-details" style="margin-top:6px;font-size:12px;color:var(--muted)">` +
        `<summary style="cursor:pointer">Контекст и соседние реплики</summary>` +
        `<div class="ctx-body" style="margin-top:6px">Загрузка при раскрытии…</div>` +
      `</details>` +
      `<details style="margin-top:4px;font-size:12px;color:var(--muted)">` +
        `<summary style="cursor:pointer">Подробности</summary>` +
        `<div style="margin-top:4px">ID: <code>${esc(issue.record_id)}</code> · Правила: <code>${esc(allRulesList)}</code> · Категория: ${esc(issue.category || "")}</div>` +
      `</details>` +
      `<div class="inline-edit" hidden style="margin-top:8px">` +
        `<div class="editor-grid">` +
          `<div class="editor-box"><label>ОРИГИНАЛ (только чтение)</label><div class="ed-orig"></div></div>` +
          `<div class="editor-box"><label>ПЕРЕВОД (редактируемый)</label><textarea class="ed-ta" spellcheck="false"></textarea></div>` +
        `</div>` +
        `<div class="ed-markers"></div>` +
        `<div class="ed-diff-box" hidden></div>` +
        `<div style="margin-top:4px;display:flex;gap:6px;align-items:center;flex-wrap:wrap">` +
          `<button type="button" class="primary save-btn">Применить</button>` +
          `<button type="button" class="reset-btn">Сбросить</button>` +
          `<button type="button" class="expand-btn">Развернуть</button>` +
          `<button type="button" class="undo-btn" hidden>Отменить</button>` +
          `<span class="draft-status" style="font-size:12px;color:var(--muted)"></span>` +
        `</div>` +
      `</div>`;

    const stateBadge = div.querySelector(".card-state");
    const rowCb = div.querySelector(".row-select-cb");
    rowCb?.addEventListener("change", () => {
      if (rowCb.checked) selectedIds.add(issue.record_id);
      else selectedIds.delete(issue.record_id);
      updateSelectedUi();
      invalidateBulkPreview();
    });
    const ctxDetails = div.querySelector(".ctx-details");
    const ctxBody = div.querySelector(".ctx-body");
    let ctxLoaded = false;

    const openFullTextModal = async () => {
      let fullOrig = prevOrig;
      let fullTrans = prevTrans;
      try {
        const rec = await workerCall("record.get", { record_id: issue.record_id });
        if (rec?.ok && rec.result) {
          if (typeof rec.result.original === "string") fullOrig = rec.result.original;
          if (typeof rec.result.translation === "string") fullTrans = rec.result.translation;
        }
      } catch {}
      document.getElementById("modqaFullTextModal")?.remove();
      const backdrop = document.createElement("div");
      backdrop.id = "modqaFullTextModal";
      backdrop.style.cssText = "position:fixed;inset:0;z-index:9999;background:rgba(0,0,0,0.65);display:flex;align-items:center;justify-content:center;padding:24px";
      backdrop.innerHTML =
        `<div style="width:min(1100px,95vw);max-height:88vh;display:flex;flex-direction:column;background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px;box-shadow:0 18px 48px rgba(0,0,0,0.45)">` +
          `<div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">` +
            `<span class="chip ${sevCls}">${esc(issue.severity)}</span>` +
            `<strong style="flex:1;color:var(--ink)">${esc(title)} · <code>${esc(shortId)}</code></strong>` +
            `<button type="button" class="modal-edit-btn">Исправить</button>` +
            `<button type="button" class="modal-close-btn">Закрыть</button>` +
          `</div>` +
          `<div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;flex:1;min-height:0;overflow:hidden">` +
            `<div style="display:flex;flex-direction:column;min-height:0">` +
              `<div style="font-size:12px;color:var(--muted);margin-bottom:4px">ОРИГИНАЛ</div>` +
              `<div style="flex:1;overflow-y:auto;padding:10px;border:1px solid var(--line);border-radius:6px;background:var(--panel-alt);white-space:pre-wrap;word-break:break-word;font-size:13px;line-height:1.5">${fullOrig ? esc(fullOrig) : `<em style="color:var(--muted)">(пусто)</em>`}</div>` +
            `</div>` +
            `<div style="display:flex;flex-direction:column;min-height:0">` +
              `<div style="font-size:12px;color:var(--muted);margin-bottom:4px">ПЕРЕВОД</div>` +
              `<div style="flex:1;overflow-y:auto;padding:10px;border:1px solid var(--line);border-radius:6px;background:var(--panel-alt);white-space:pre-wrap;word-break:break-word;font-size:13px;line-height:1.5">${fullTrans ? esc(fullTrans) : `<em style="color:var(--muted)">(нет перевода)</em>`}</div>` +
            `</div>` +
          `</div>` +
        `</div>`;
      const closeModal = () => {
        document.removeEventListener("keydown", onEsc);
        backdrop.remove();
      };
      const onEsc = (ev) => {
        if (ev.key === "Escape") closeModal();
      };
      backdrop.addEventListener("click", (ev) => {
        if (ev.target === backdrop) closeModal();
      });
      backdrop.querySelector(".modal-close-btn")?.addEventListener("click", closeModal);
      backdrop.querySelector(".modal-edit-btn")?.addEventListener("click", () => {
        closeModal();
        div.querySelector(".edit-btn")?.click();
      });
      document.addEventListener("keydown", onEsc);
      document.body.appendChild(backdrop);
    };
    div.querySelector(".card-preview")?.addEventListener("dblclick", openFullTextModal);
    div.querySelector(".meta")?.addEventListener("dblclick", openFullTextModal);

    function safeBookPreview(text) {
      return String(text ?? "")
        .replace(/\[pagebreak\]/gi, "\n── страница ──\n")
        .replace(/<br\s*\/?>/gi, "\n")
        .replace(/<\/?p[^>]*>/gi, "\n\n")
        .replace(/<\/?font[^>]*>/gi, "");
    }

    ctxDetails?.addEventListener("toggle", async () => {
      if (!ctxDetails.open || ctxLoaded) return;
      ctxLoaded = true;
      ctxBody.textContent = "Загрузка контекста…";
      const r = await workerCall("record.context", { record_id: issue.record_id });
      if (!r?.ok) {
        ctxBody.textContent = r?.error?.message || "Контекст недоступен";
        return;
      }
      const c = r.result;
      const parts = [];
      if (c.is_script) {
        parts.push(`<div class="chip err" style="margin-bottom:6px">Защищённый код скрипта (${esc(c.grup)}:${esc(c.champ)})</div>`);
      }
      if (c.is_book) {
        parts.push(`<div class="chip info" style="margin-bottom:6px">Книга (${esc(c.grup)}:${esc(c.champ)}) · приближённый безопасный предпросмотр</div>`);
      }
      if (c.dialogue_meta?.speaker) {
        parts.push(`<div>Говорящий: <strong>${esc(c.dialogue_meta.speaker)}</strong></div>`);
      }
      for (const n of c.neighbors || []) {
        const lbl = n.position === "prev" ? "Предыдущая (соседство в XML)" : "Следующая (соседство в XML)";
        parts.push(
          `<div style="margin-top:4px;padding:4px 6px;border-left:2px solid var(--line)">` +
          `<strong>${lbl}:</strong> <button type="button" class="jump-rec-btn" data-rec="${esc(n.record_id)}" style="padding:1px 6px;font-size:11px"><code>${esc(n.record_id)}</code></button> — ${esc(n.translation || n.original)}</div>`
        );
      }
      if ((c.same_original || []).length) {
        parts.push(`<div style="margin-top:6px"><strong>Повторы того же оригинала (${c.same_original.length}):</strong></div>`);
        for (const s of c.same_original) {
          parts.push(`<div style="margin-left:8px"><button type="button" class="jump-rec-btn" data-rec="${esc(s.record_id)}" style="padding:1px 6px;font-size:11px"><code>${esc(s.record_id)}</code></button> → ${esc(s.translation)}</div>`);
        }
      }
      if (c.is_book) {
        parts.push(
          `<div style="margin-top:6px"><button type="button" class="book-prev-btn">Предпросмотр книги</button>` +
          `<div class="book-prev-out" hidden style="margin-top:4px;padding:8px;border:1px solid var(--line);border-radius:6px;background:var(--paper);white-space:pre-wrap"></div></div>`
        );
      }
      ctxBody.innerHTML = parts.join("") || "Нет соседних реплик или повторов.";
      for (const jb of ctxBody.querySelectorAll(".jump-rec-btn")) {
        jb.addEventListener("click", () => {
          const target = jb.getAttribute("data-rec");
          if (target) jumpToRecord(target, issue.record_id);
        });
      }
      const bpBtn = ctxBody.querySelector(".book-prev-btn");
      const bpOut = ctxBody.querySelector(".book-prev-out");
      if (bpBtn && bpOut) {
        bpBtn.addEventListener("click", async () => {
          bpOut.hidden = !bpOut.hidden;
          if (!bpOut.hidden) {
            await ensureLoaded();
            bpOut.textContent = safeBookPreview(ta.value || loadedText);
          }
        });
      }
    });
    const editBtn = div.querySelector(".edit-btn");
    const useBddBtn = div.querySelector(".use-bdd-btn");
    const useSugBtn = div.querySelector(".use-sug-btn");
    const deferBtn = div.querySelector(".defer-btn");
    const rejectScopeSel = div.querySelector(".reject-scope");
    const rejectBtn = div.querySelector(".reject-btn");
    const box = div.querySelector(".inline-edit");
    const origEl = div.querySelector(".ed-orig");
    const ta = div.querySelector(".ed-ta");
    const markersEl = div.querySelector(".ed-markers");
    const diffBox = div.querySelector(".ed-diff-box");
    const saveBtn = div.querySelector(".save-btn");
    const resetBtn = div.querySelector(".reset-btn");
    const expandBtn = div.querySelector(".expand-btn");
    const undoBtn = div.querySelector(".undo-btn");
    const draftStatus = div.querySelector(".draft-status");
    let loadedText = "";
    let origText = "";

    function setState(label, cls = "") {
      if (!stateBadge) return;
      stateBadge.textContent = label;
      stateBadge.className = "chip card-state" + (cls ? ` ${cls}` : "");
    }

    function refreshDiff() {
      if (!diffBox) return;
      const sections = [];
      if (ta.value !== loadedText) {
        sections.push(
          `<div class="ed-diff"><div class="ed-diff-lbl">ИЗМЕНЕНИЯ: исходный перевод → черновик</div>` +
          `${diffTokensHtml(loadedText, ta.value)}</div>`
        );
      }
      if (issue.suggestion && issue.suggestion !== loadedText && issue.suggestion !== ta.value) {
        sections.push(
          `<div class="ed-diff"><div class="ed-diff-lbl">ПРЕДЛОЖЕНИЕ: текущий черновик → вариант</div>` +
          `${diffTokensHtml(ta.value, issue.suggestion)}</div>`
        );
      }
      diffBox.hidden = sections.length === 0;
      diffBox.innerHTML = sections.join("");
    }

    function refreshMissingMarkers() {
      if (!markersEl) return;
      const miss = missingTokens(origText, ta.value);
      markersEl.innerHTML = "";
      for (const tok of miss) {
        const b = document.createElement("button");
        b.type = "button";
        b.style.cssText = "padding:2px 7px;font-size:11px;border-radius:999px";
        b.textContent = `+ ${tok}`;
        b.title = `Вставить ${tok} в позицию курсора`;
        b.addEventListener("click", () => {
          const s = ta.selectionStart ?? ta.value.length;
          const e = ta.selectionEnd ?? s;
          ta.focus();
          ta.setRangeText(tok, s, e, "end");
          ta.dispatchEvent(new Event("input"));
        });
        markersEl.appendChild(b);
      }
    }

    async function ensureLoaded() {
      if (loadedText || origText) return;
      const r = await workerCall("record.get", { record_id: issue.record_id });
      if (r?.ok) {
        origText = r.result.original || "";
        loadedText = r.result.translation || "";
        origEl.innerHTML = highlightTokens(origText);
        ta.value = loadedText;
        refreshMissingMarkers();
        refreshDiff();
      }
    }

    editBtn.addEventListener("click", async () => {
      box.hidden = !box.hidden;
      if (!box.hidden) await ensureLoaded();
    });

    useBddBtn?.addEventListener("click", async () => {
      box.hidden = false;
      await ensureLoaded();
      ta.value = issue.bdd_canon || "";
      ta.dispatchEvent(new Event("input"));
    });

    useSugBtn?.addEventListener("click", async () => {
      box.hidden = false;
      await ensureLoaded();
      ta.value = issue.suggestion || "";
      ta.dispatchEvent(new Event("input"));
    });

    resetBtn.addEventListener("click", () => {
      ta.value = loadedText;
      ta.classList.remove("dirty");
      dirtyIds.delete(issue.record_id);
      setState("Открыто");
      draftStatus.textContent = "";
      refreshMissingMarkers();
      refreshDiff();
    });

    expandBtn.addEventListener("click", () => {
      const exp = ta.classList.toggle("expanded");
      expandBtn.textContent = exp ? "Свернуть" : "Развернуть";
    });

    deferBtn.addEventListener("click", () => {
      if (deferredIds.has(issue.record_id)) {
        deferredIds.delete(issue.record_id);
        div.style.opacity = "1";
        deferBtn.textContent = "Отложить";
        setState("Открыто");
      } else {
        deferredIds.add(issue.record_id);
        div.style.opacity = "0.55";
        deferBtn.textContent = "Вернуть в работу";
        setState("Отложено", "warn");
      }
      updateDeferredBadge();
    });

    // Restore saved draft for this record if present (AUD-05)
    const savedDraft = draftStore.get(issue.record_id);
    if (savedDraft && typeof savedDraft.draft_text === "string" && savedDraft.draft_text !== loadedText) {
      ta.value = savedDraft.draft_text;
      ta.classList.add("dirty");
      dirtyIds.add(issue.record_id);
      setState("Черновик", "info");
    }
    saveBtn.disabled = ta.value === loadedText;

    ta.addEventListener("input", () => {
      const isDirty = ta.value !== loadedText;
      saveBtn.disabled = !isDirty;
      ta.classList.toggle("dirty", isDirty);
      const rev = ++draftRev;
      if (isDirty) {
        dirtyIds.add(issue.record_id);
        draftStore.set(issue.record_id, { base_text: loadedText, draft_text: ta.value, revision: rev });
        setState("Изменено", "info");
      } else {
        dirtyIds.delete(issue.record_id);
        draftStore.delete(issue.record_id);
        setState("Открыто");
      }
      refreshMissingMarkers();
      refreshDiff();

      clearTimeout(draftTimers.get(issue.record_id));
      draftStatus.textContent = isDirty ? "Проверка черновика…" : "";
      const timerId = setTimeout(async () => {
        draftTimers.delete(issue.record_id);
        if (isDirty) {
          workerCall("draft.save", {
            record_id: issue.record_id,
            base_text: loadedText,
            draft_text: ta.value,
            revision: rev,
          });
        } else {
          workerCall("draft.delete", { record_id: issue.record_id });
        }
        const r = await workerCall("record.validate", {
          record_id: issue.record_id,
          draft_text: ta.value,
          draft_revision: rev,
        });
        if (r?.ok && !r.result?.stale) {
          const n = (r.result?.issues || []).length;
          draftStatus.textContent = n === 0 ? "Черновик чист (предв.)" : `Осталось замечаний: ${n} (предв.)`;
        }
      }, 350);
      draftTimers.set(issue.record_id, timerId);
    });

    saveBtn.addEventListener("click", async () => {
      if (ta.value === loadedText) {
        saveBtn.disabled = true;
        saveBtn.title = "Сначала измените текст в поле перевода";
        draftStatus.textContent = "Текст не изменён";
        return;
      }
      const submittedText = ta.value;
      const tSave0 = performance.now();
      saveBtn.disabled = true;
      saveBtn.textContent = "Сохранение…";
      draftStatus.textContent = "Сохраняю в XML и перепроверяю…";
      setState("Сохранение…", "info");
      let r;
      try {
        r = await workerCall("patch.apply", {
          record_id: issue.record_id,
          after_text: submittedText,
          expected_text: loadedText,
          rule_id: issue.rule_id,
        });
      } catch (err) {
        saveBtn.textContent = "Применить";
        saveBtn.disabled = ta.value === loadedText;
        draftStatus.textContent = err?.message || "Ошибка сохранения";
        setState("Ошибка", "err");
        return;
      }
      saveBtn.textContent = "Применить";
      if (!r?.ok) {
        saveBtn.disabled = ta.value === loadedText;
        draftStatus.textContent = r?.error?.message || "Ошибка сохранения";
        setState("Ошибка", "err");
        return;
      }
      const res = r.result || {};
      const elapsedS = ((performance.now() - tSave0) / 1000).toFixed(1);
      if (res.unchanged) {
        saveBtn.disabled = true;
        saveBtn.title = "Сначала измените текст в поле перевода";
        draftStatus.textContent = "Текст не изменён";
        return;
      }
      if (res.sha256) knownSha = res.sha256;
      loadedText = submittedText;
      if (ta.value === submittedText) {
        ta.classList.remove("dirty");
        dirtyIds.delete(issue.record_id);
        draftStore.delete(issue.record_id);
        saveBtn.disabled = true;
        saveBtn.title = "Сначала измените текст в поле перевода";
      }
      // Update inline card preview immediately with saved translation
      const previewEl = div.querySelector(".card-preview");
      if (previewEl) {
        const transLine = previewEl.querySelectorAll("div")[1];
        if (transLine) {
          transLine.innerHTML = `<span style="color:var(--muted)">Перевод:</span> ${submittedText ? esc(submittedText) : `<em style="color:var(--muted)">(нет перевода)</em>`}`;
        }
      }
      draftStatus.textContent = `Сохранено (${elapsedS} с)`;
      refreshDiff();
      lastOpId = res.op_id || "";
      undoBtn.hidden = !lastOpId;

      const status = res.recheck_status || "";
      if (status === "failed" || status === "incomplete") {
        setState("Сохранено, проверка неполная", "warn");
        draftStatus.textContent = `Сохранено, проверить не удалось: ${res.recheck_error || status}`;
      } else if (status === "skipped") {
        setState("Сохранено (без проверки)", "info");
        draftStatus.textContent = "Сохранено без повторной проверки";
      } else if (res.verification_complete && (res.remaining_issues || []).length === 0) {
        resolvedIds.add(issue.record_id);
        setState("Исправлено", "ok");
        updateReviewProgress();
        draftStatus.textContent = "Сохранено · исправлено";
      } else {
        const rem = (res.remaining_issues || []).length;
        setState(`Остались замечания (${rem})`, "warn");
        draftStatus.textContent = `Сохранено · осталось: ${rem}`;
      }
    });

    undoBtn.addEventListener("click", async () => {
      if (!lastOpId) return;
      const r = await workerCall("history.undo", { op_id: lastOpId });
      if (r?.ok) {
        if (r.result?.sha256) knownSha = r.result.sha256;
        const rec = await workerCall("record.get", { record_id: issue.record_id });
        if (rec?.ok) {
          loadedText = rec.result.translation || "";
          ta.value = loadedText;
        }
        ta.classList.remove("dirty");
        dirtyIds.delete(issue.record_id);
        resolvedIds.delete(issue.record_id);
        updateReviewProgress();
        setState("Открыто");
        undoBtn.hidden = true;
        refreshMissingMarkers();
        refreshDiff();
        draftStatus.textContent = "Изменение отменено";
      } else {
        draftStatus.textContent = r?.error?.message || "Не удалось отменить";
      }
    });

    rejectBtn.addEventListener("click", async () => {
      const scope = rejectScopeSel ? rejectScopeSel.value : "record";
      const r = await workerCall("decision.save", {
        record_id: issue.record_id,
        rule_id: issue.rule_id,
        scope,
        verdict: "false_positive",
      });
      if (r?.ok) {
        div.style.opacity = "0.45";
        setState(scope === "project" ? "Допустимо (проект)" : "Допустимо", "info");
        resolvedIds.add(issue.record_id);
        updateReviewProgress();
      }
    });

    return div;
  }

  function updateReviewProgress() {
    if (!reviewProgress) return;
    reviewProgress.textContent = `Разобрано ${resolvedIds.size}${lastTotalSignals ? ` / ${lastTotalSignals}` : ""}`;
  }

  async function loadIssuesPage() {
    const q = issueSearch ? issueSearch.value.trim() : "";
    const group = groupByRecCb ? groupByRecCb.checked : true;
    const effLimit = reviewMode ? 1 : PAGE_LIMIT;
    const listRes = await workerCall("issues.list", {
      offset: pageOffset,
      limit: effLimit,
      severity: activeSev,
      q,
      group_by_record: group,
      only_record_ids: showOnlyDeferred ? [...deferredIds] : null,
    });
    if (!listRes?.ok) return;
    const res = listRes.result;
    const counts = res.counts || {};
    const bySev = counts.by_severity || {};
    lastTotalSignals = counts.unique_records || counts.total_signals || 0;
    updateReviewProgress();
    updateDeferredBadge();

    statsEl.innerHTML =
      `<button type="button" class="chip ${activeSev === "" ? "ok" : ""}" data-sev="">Все: ${counts.total_signals ?? 0} (${counts.unique_records ?? 0} зап.)</button>` +
      `<button type="button" class="chip err" data-sev="error">Ошибки: ${bySev.error ?? 0}</button>` +
      `<button type="button" class="chip warn" data-sev="warning">Предупреждения: ${bySev.warning ?? 0}</button>` +
      `<button type="button" class="chip info" data-sev="info">Подсказки: ${bySev.info ?? 0}</button>`;
    for (const btn of statsEl.querySelectorAll("button[data-sev]")) {
      btn.addEventListener("click", () => {
        activeSev = btn.getAttribute("data-sev") || "";
        pageOffset = 0;
        loadIssuesPage();
      });
    }

    if (resultsToolbar) resultsToolbar.hidden = false;
    if (pagerBar) pagerBar.hidden = res.total <= effLimit;
    if (prevPageBtn) prevPageBtn.disabled = pageOffset === 0;
    if (nextPageBtn) nextPageBtn.disabled = !res.has_more;
    const start = res.total ? pageOffset + 1 : 0;
    const end = Math.min(res.total, pageOffset + (res.issues || []).length);
    if (pageInfo) pageInfo.textContent = reviewMode ? `Карточка ${start} из ${res.total}` : `Показано ${start}–${end} из ${res.total}`;

    issuesEl.innerHTML = "";
    const visible = res.issues || [];
    for (const issue of visible) {
      const card = renderIssueCard(issue);
      if (resolvedIds.has(issue.record_id)) card.style.opacity = "0.45";
      if (deferredIds.has(issue.record_id) && !showOnlyDeferred) card.style.opacity = "0.55";
      issuesEl.appendChild(card);
    }
  }

  let searchTimer = null;
  issueSearch?.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      pageOffset = 0;
      loadIssuesPage();
    }, 200);
  });
  groupByRecCb?.addEventListener("change", () => {
    pageOffset = 0;
    loadIssuesPage();
  });
  reviewModeBtn?.addEventListener("click", () => {
    reviewMode = !reviewMode;
    reviewModeBtn.classList.toggle("primary", reviewMode);
    pageOffset = 0;
    loadIssuesPage();
  });
  deferredFilterBtn?.addEventListener("click", () => {
    showOnlyDeferred = !showOnlyDeferred;
    updateDeferredBadge();
    loadIssuesPage();
  });
  resetFiltersBtn?.addEventListener("click", () => {
    activeSev = "";
    showOnlyDeferred = false;
    if (issueSearch) issueSearch.value = "";
    pageOffset = 0;
    loadIssuesPage();
  });
  prevPageBtn?.addEventListener("click", () => {
    const step = reviewMode ? 1 : PAGE_LIMIT;
    pageOffset = Math.max(0, pageOffset - step);
    loadIssuesPage();
  });
  nextPageBtn?.addEventListener("click", () => {
    const step = reviewMode ? 1 : PAGE_LIMIT;
    pageOffset += step;
    loadIssuesPage();
  });
  exportHtmlBtn?.addEventListener("click", async () => {
    if (!currentXmlTarget) return;
    const out = currentXmlTarget.replace(/\.xml$/i, "_qa_report.html");
    const r = await workerCall("report.export", { format: "html", output_path: out });
    statusEl.textContent = r?.ok ? `HTML экспортирован: ${r.result.output_path}` : (r?.error?.message || "Ошибка экспорта");
  });
  exportJsonBtn?.addEventListener("click", async () => {
    if (!currentXmlTarget) return;
    const out = currentXmlTarget.replace(/\.xml$/i, "_qa_report.json");
    const r = await workerCall("report.export", { format: "json", output_path: out });
    statusEl.textContent = r?.ok ? `JSON экспортирован: ${r.result.output_path}` : (r?.error?.message || "Ошибка экспорта");
  });
  compareToggleBtn?.addEventListener("click", async () => {
    if (!comparePanel) return;
    comparePanel.hidden = !comparePanel.hidden;
    if (!comparePanel.hidden) {
      const r = await workerCall("runs.list");
      const runs = r?.ok ? (r.result.runs || []) : [];
      for (const sel of [cmpOldSel, cmpNewSel]) {
        if (!sel) continue;
        sel.innerHTML = runs.map((x) => `<option value="${esc(x.run_id)}">${esc(x.run_id)} (${x.total} замеч., ${esc(x.profile_id)})</option>`).join("");
      }
      if (runs.length >= 2 && cmpOldSel && cmpNewSel) {
        cmpOldSel.value = runs[runs.length - 2].run_id;
        cmpNewSel.value = runs[runs.length - 1].run_id;
      }
      if (cmpInfo) cmpInfo.textContent = runs.length < 2 ? "Нужно ≥ 2 прогонов" : `Доступно прогонов: ${runs.length}`;
    }
  });
  cmpRunBtn?.addEventListener("click", async () => {
    const oldId = cmpOldSel?.value || "";
    const newId = cmpNewSel?.value || "";
    if (!oldId || !newId || !cmpInfo) return;
    const r = await workerCall("runs.compare", { old_run_id: oldId, new_run_id: newId });
    if (!r?.ok) {
      cmpInfo.textContent = r?.error?.message || "Ошибка сравнения";
      return;
    }
    const d = r.result;
    cmpInfo.textContent = `Исправлено: ${d.resolved_count} · Осталось: ${d.remaining_count} · Новых: ${d.new_count}`;
  });
  exportCsvBtn?.addEventListener("click", async () => {
    if (!currentXmlTarget) return;
    const out = currentXmlTarget.replace(/\.xml$/i, "_qa_report.csv");
    const r = await workerCall("report.export", { format: "csv", output_path: out });
    statusEl.textContent = r?.ok ? `CSV экспортирован: ${r.result.output_path}` : (r?.error?.message || "Ошибка экспорта");
  });
  let bulkPreviewSha = "";
  let bulkPreviewId = "";
  let bulkLastOpId = "";
  let bulkMatchedTotal = 0;
  let bulkExcludedIds = new Set();

  function invalidateBulkPreview() {
    bulkPreviewSha = "";
    bulkPreviewId = "";
    bulkExcludedIds.clear();
    if (bulkApplyBtn) bulkApplyBtn.disabled = true;
  }

  termsToggleBtn?.addEventListener("click", () => {
    if (!termsPanel) return;
    termsPanel.hidden = !termsPanel.hidden;
    if (!termsPanel.hidden) termsQuery?.focus();
  });

  async function runTermsSearch() {
    const query = termsQuery?.value.trim() || "";
    if (!query || !termsList || !termsInfo) return;
    const r = await workerCall("terms.search", { query, limit: 50 });
    if (!r?.ok) {
      termsInfo.textContent = r?.error?.message || "Ошибка";
      return;
    }
    window.ModQATerms.renderSearchResults(r.result, {
      termsList,
      termsInfo,
      esc,
      onJump: (target) => jumpToRecord(target, ""),
    });
  }

  termsSearchBtn?.addEventListener("click", runTermsSearch);
  termsVariantsBtn?.addEventListener("click", async () => {
    const query = termsQuery?.value.trim() || "";
    if (!query || !termsList || !termsInfo) return;
    const r = await workerCall("terms.variants", {
      query,
      bdd_path: bddInput.value.trim() || null,
    });
    if (!r?.ok) {
      termsInfo.textContent = r?.error?.message || "Ошибка";
      return;
    }
    const vars = r.result.variants || [];
    termsInfo.textContent = `Вариантов: ${vars.length}`;
    termsList.innerHTML = vars.map((v) => {
      const cls = v.status === "canon" ? "ok" : v.status === "approved" ? "info" : "";
      return `<div style="padding:4px 6px;border-bottom:1px solid var(--line);display:flex;gap:8px;align-items:center;flex-wrap:wrap">` +
        `<span class="chip ${cls}">${esc(v.source_label)}</span>` +
        `<span class="chip">${esc(v.status_label)}</span>` +
        `<strong style="flex:1;min-width:140px">${esc(v.target)}</strong>` +
        `<button type="button" class="use-var-btn" data-val="${esc(v.target)}" style="padding:1px 7px;font-size:11px">В замену</button>` +
      `</div>`;
    }).join("") || `<div style="color:var(--muted)">Варианты не найдены.</div>`;
    for (const b of termsList.querySelectorAll(".use-var-btn")) {
      b.addEventListener("click", () => {
        const val = b.getAttribute("data-val") || "";
        if (bulkPanel) bulkPanel.hidden = false;
        if (bulkReplace) bulkReplace.value = val;
        invalidateBulkPreview();
        bulkFind?.focus();
      });
    }
  });
  termsUnifyBtn?.addEventListener("click", () => {
    const query = termsQuery?.value.trim() || "";
    if (!bulkPanel) return;
    bulkPanel.hidden = false;
    if (bulkFind) bulkFind.value = query;
    invalidateBulkPreview();
    if (bulkInfo) {
      bulkInfo.textContent = "Мастер унификации: сравните найденные варианты, укажите замену и нажмите «Предпросмотр».";
    }
    bulkReplace?.focus();
  });
  decisionsExportBtn?.addEventListener("click", async () => {
    if (!currentXmlTarget) return;
    const out = currentXmlTarget.replace(/\.xml$/i, "_decisions_export.json");
    const r = await workerCall("decisions.export", { output_path: out });
    if (termsInfo) {
      termsInfo.textContent = r?.ok
        ? `Экспортировано решений: ${r.result.count}`
        : (r?.error?.message || "Ошибка экспорта");
    }
  });
  termsQuery?.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      runTermsSearch();
    }
  });

  bulkToggleBtn?.addEventListener("click", () => {
    if (!bulkPanel) return;
    bulkPanel.hidden = !bulkPanel.hidden;
    if (!bulkPanel.hidden) bulkFind?.focus();
  });
  bulkFind?.addEventListener("input", invalidateBulkPreview);
  bulkReplace?.addEventListener("input", invalidateBulkPreview);
  bulkCaseCb?.addEventListener("change", invalidateBulkPreview);

  selectPageBtn?.addEventListener("click", () => {
    for (const cb of issuesEl.querySelectorAll(".row-select-cb")) {
      cb.checked = true;
      cb.dispatchEvent(new Event("change"));
    }
  });
  clearSelBtn?.addEventListener("click", () => {
    selectedIds.clear();
    for (const cb of issuesEl.querySelectorAll(".row-select-cb")) cb.checked = false;
    updateSelectedUi();
    invalidateBulkPreview();
  });
  bulkScopeSel?.addEventListener("change", invalidateBulkPreview);

  bulkPreviewBtn?.addEventListener("click", async () => {
    const find = bulkFind?.value || "";
    const replace = bulkReplace?.value ?? "";
    if (!find) {
      if (bulkInfo) bulkInfo.textContent = "Укажите текст для поиска.";
      return;
    }
    const scope = bulkScopeSel ? bulkScopeSel.value : "all";
    if (scope === "filtered" && selectedIds.size === 0) {
      if (bulkInfo) bulkInfo.textContent = "Отметьте хотя бы одну запись галочкой или выберите «Весь XML».";
      invalidateBulkPreview();
      return;
    }
    const r = await workerCall("patch.bulk_replace", {
      find,
      replace,
      case_sensitive: bulkCaseCb ? bulkCaseCb.checked : true,
      dry_run: true,
      scope,
      record_ids: scope === "filtered" ? [...selectedIds] : null,
    });
    if (!r?.ok) {
      if (bulkInfo) bulkInfo.textContent = r?.error?.message || "Ошибка предпросмотра";
      invalidateBulkPreview();
      return;
    }
    const d = r.result;
    bulkPreviewSha = d.preview_sha256 || "";
    bulkPreviewId = d.preview_id || "";
    bulkMatchedTotal = d.matched_records || 0;
    bulkExcludedIds.clear();
    if (bulkApplyBtn) bulkApplyBtn.disabled = bulkMatchedTotal === 0;
    function refreshBulkSummary() {
      if (!bulkInfo) return;
      const toApply = Math.max(0, bulkMatchedTotal - bulkExcludedIds.size);
      bulkInfo.textContent =
        `Найдено записей: ${bulkMatchedTotal} (к применению: ${toApply}, исключено: ${bulkExcludedIds.size}), ` +
        `вхождений: ${d.occurrences}, пропущено скриптов: ${d.skipped_protected}.`;
      if (bulkApplyBtn) bulkApplyBtn.disabled = toApply === 0;
    }
    refreshBulkSummary();
    if (bulkSamples) {
      bulkSamples.innerHTML = (d.samples || []).map((s) =>
        `<label style="display:flex;align-items:baseline;gap:6px;margin-top:3px;padding:3px 6px;border-left:2px solid var(--line);cursor:pointer">` +
        `<input type="checkbox" class="bulk-row-cb" data-rec="${esc(s.record_id)}" checked>` +
        `<span><code>${esc(s.record_id)}</code>: <span class="hl-del">${esc(s.before)}</span> → <span class="hl-ins">${esc(s.after)}</span></span></label>`
      ).join("");
      for (const cb of bulkSamples.querySelectorAll(".bulk-row-cb")) {
        cb.addEventListener("change", () => {
          const rid = cb.getAttribute("data-rec") || "";
          if (cb.checked) bulkExcludedIds.delete(rid);
          else if (rid) bulkExcludedIds.add(rid);
          refreshBulkSummary();
        });
      }
    }
  });

  bulkApplyBtn?.addEventListener("click", async () => {
    if (!bulkPreviewSha || !bulkPreviewId) return;
    const scope = bulkScopeSel ? bulkScopeSel.value : "all";
    const r = await workerCall("patch.bulk_replace", {
      find: bulkFind?.value || "",
      replace: bulkReplace?.value ?? "",
      case_sensitive: bulkCaseCb ? bulkCaseCb.checked : true,
      dry_run: false,
      scope,
      record_ids: scope === "filtered" ? [...selectedIds] : null,
      exclude_record_ids: [...bulkExcludedIds],
      preview_sha256: bulkPreviewSha,
      preview_id: bulkPreviewId,
    });
    if (!r?.ok) {
      if (bulkInfo) bulkInfo.textContent = r?.error?.message || "Ошибка применения пакета";
      return;
    }
    bulkLastOpId = r.result?.op_id || "";
    if (r.result?.sha256) knownSha = r.result.sha256;
    if (bulkUndoBtn) bulkUndoBtn.hidden = !bulkLastOpId;
    invalidateBulkPreview();
    if (bulkInfo) {
      bulkInfo.textContent = `Применено записей: ${r.result.applied_records} (вхождений: ${r.result.occurrences}, op_id: ${bulkLastOpId}).`;
    }
    loadIssuesPage();
  });

  bulkUndoBtn?.addEventListener("click", async () => {
    if (!bulkLastOpId) return;
    const r = await workerCall("history.undo", { op_id: bulkLastOpId });
    if (r?.ok) {
      if (r.result?.sha256) knownSha = r.result.sha256;
      if (bulkInfo) bulkInfo.textContent = `Пакет ${bulkLastOpId} безопасно отменён.`;
      bulkLastOpId = "";
      bulkUndoBtn.hidden = true;
      loadIssuesPage();
    } else if (bulkInfo) {
      bulkInfo.textContent = r?.error?.message || "Не удалось отменить пакет";
    }
  });

  helpBtn?.addEventListener("click", () => {
    if (helpPanel) helpPanel.hidden = !helpPanel.hidden;
  });

  const applyDisplayPrefs = () => window.ModQAPrefs.apply(edFontSel, edWrapCb, densitySel);
  edFontSel?.addEventListener("change", () => {
    localStorage.setItem("modqa_ed_font", edFontSel.value);
    applyDisplayPrefs();
  });
  edWrapCb?.addEventListener("change", () => {
    localStorage.setItem("modqa_ed_wrap", edWrapCb.checked ? "1" : "0");
    applyDisplayPrefs();
  });
  densitySel?.addEventListener("change", () => {
    localStorage.setItem("modqa_density", densitySel.value);
    applyDisplayPrefs();
  });
  applyDisplayPrefs();

  let focusedCardIdx = 0;

  function focusIssueCard(idx) {
    const cards = [...issuesEl.querySelectorAll(".issue")];
    if (!cards.length) return;
    focusedCardIdx = Math.max(0, Math.min(cards.length - 1, idx));
    cards.forEach((c, i) => {
      c.style.outline = i === focusedCardIdx ? "2px solid var(--teal)" : "";
    });
    cards[focusedCardIdx].scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  document.addEventListener("keydown", (ev) => {
    const tag = document.activeElement?.tagName;
    const isTyping = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "h") {
      ev.preventDefault();
      if (bulkPanel) {
        bulkPanel.hidden = false;
        bulkFind?.focus();
      }
      return;
    }
    if (ev.key === "Escape") {
      if (helpPanel && !helpPanel.hidden) { helpPanel.hidden = true; return; }
      if (bulkPanel && !bulkPanel.hidden) { bulkPanel.hidden = true; return; }
      if (document.activeElement === issueSearch) {
        issueSearch.value = "";
        pageOffset = 0;
        loadIssuesPage();
      }
      return;
    }
    if (isTyping) return;
    if (ev.key === "?") {
      if (helpPanel) helpPanel.hidden = !helpPanel.hidden;
    } else if (ev.key.toLowerCase() === "j") {
      if (reviewMode && nextPageBtn && !nextPageBtn.disabled) nextPageBtn.click();
      else focusIssueCard(focusedCardIdx + 1);
    } else if (ev.key.toLowerCase() === "k") {
      if (reviewMode && prevPageBtn && !prevPageBtn.disabled) prevPageBtn.click();
      else focusIssueCard(focusedCardIdx - 1);
    } else if (ev.key.toLowerCase() === "e") {
      const cards = [...issuesEl.querySelectorAll(".issue")];
      cards[focusedCardIdx]?.querySelector(".edit-btn")?.click();
    } else if (ev.key === "/") {
      ev.preventDefault();
      issueSearch?.focus();
    }
  });

  let forceNextRun = false;

  resumeContinueBtn?.addEventListener("click", () => {
    if (resumePrompt) resumePrompt.hidden = true;
    statusEl.textContent = "Продолжена текущая вычитка (без повторного анализа).";
  });
  resumeRerunBtn?.addEventListener("click", () => {
    if (resumePrompt) resumePrompt.hidden = true;
    forceNextRun = true;
    runBtn.click();
  });

  stopCheckBtn?.addEventListener("click", async () => {
    stopCheckBtn.disabled = true;
    statusEl.textContent = "Остановка проверки…";
    let cancelled = false;
    try {
      const cancelPromise = workerCall("check.cancel", {});
      const timeoutPromise = new Promise((_, rej) => setTimeout(() => rej(new Error("timeout")), 2500));
      const res = await Promise.race([cancelPromise, timeoutPromise]);
      cancelled = Boolean(res?.ok);
    } catch {
      cancelled = false;
    }
    if (!cancelled) {
      await invoke("engine_stop_check");
      setTimeout(() => refreshEngineBadge(false), 200);
    }
  });

  preflightReleaseBtn?.addEventListener("click", async () => {
    if (!currentXmlTarget) {
      statusEl.textContent = "Сначала откройте и проверьте XML.";
      return;
    }
    const r = await workerCall("release.preflight", {});
    if (!r?.ok) {
      statusEl.textContent = `Ошибка проверки перед релизом: ${r?.error?.message || "неизвестно"}`;
      return;
    }
    const pf = r.result || {};
    const icon = pf.ready ? "✓" : "⚠";
    statusEl.textContent = `${icon} Релиз (${pf.status}): ${pf.message || ""} [ошибок: ${pf.blocking_errors ?? 0}, предупр.: ${pf.warnings ?? 0}, черновиков: ${pf.pending_drafts ?? 0}]`;
  });

  runBtn.addEventListener("click", async () => {
    const xmlPath = xmlInput.value.trim();
    if (!xmlPath) {
      statusEl.textContent = "Укажите или выберите XML-файл.";
      return;
    }
    if (!forceNextRun && currentXmlTarget && currentXmlTarget === xmlPath && knownSha && lastTotalSignals > 0 && resumePrompt) {
      resumePrompt.hidden = false;
      return;
    }
    const doForce = forceNextRun;
    forceNextRun = false;
    if (resumePrompt) resumePrompt.hidden = true;
    runBtn.disabled = true;
    if (bddInput) bddInput.disabled = true;
    if (pickBddBtn) pickBddBtn.disabled = true;
    if (restartEngineBtn) restartEngineBtn.disabled = true;
    if (stopCheckBtn) { stopCheckBtn.hidden = false; stopCheckBtn.disabled = false; }
    statusEl.textContent = "Открытие проекта…";
    statsEl.innerHTML = "";
    issuesEl.innerHTML = "";

    try {
      let targetXml = xmlPath;
      const mode = modeSel ? modeSel.value : "copy";
      if (mode === "copy") {
        targetXml = await invoke("create_working_copy", { srcXml: xmlPath });
        xmlInput.value = targetXml;
      }
      const openRes = await workerCall("project.open", {
        xml_path: targetXml,
        profile_id: profileSel.value,
        read_only: mode === "readonly",
      });
      if (!openRes?.ok) {
        statusEl.textContent = "Ошибка открытия: " + (openRes?.error?.message || "неизвестно");
        return;
      }
      const runTok = appState.resetForProject(targetXml, profileSel.value);
      if (recentBox) recentBox.hidden = true;
      statusEl.textContent = "Проверка выполняется…";
      if (liveBar && liveBarFill && liveBarText) {
        liveBar.hidden = false;
        liveBarFill.classList.add("indeterminate");
        liveBarText.textContent = "Чтение XML…";
      }
      const chosen = selectedAnalyzers();
      if (chosen.length === 0) {
        statusEl.textContent = "Не выбран ни один модуль проверки. Отметьте хотя бы один анализатор.";
        if (liveBar) liveBar.hidden = true;
        return;
      }
      // Restore saved drafts from SQLite for this project (AUD-05)
      draftStore.clear();
      try {
        const dr = await workerCall("draft.list", {});
        if (dr?.ok) {
          for (const d of dr.result?.drafts || []) {
            draftStore.set(d.record_id, d);
          }
        }
      } catch {}
      const checkRes = await workerCall("check.start", {
        analyzers: chosen,
        language_tool: chosen.includes("grammar"),
        bdd_path: bddInput.value.trim() || null,
        force: doForce,
      });
      if (!appState.isCurrentProject(runTok)) return; // discard stale response from previous project (AUD2-13)
      if (!checkRes?.ok) {
        statusEl.textContent = "Ошибка проверки: " + (checkRes?.error?.message || "неизвестно");
        return;
      }
      const sum = checkRes.result?.summary || {};
      const total = sum.total ?? 0;
      currentXmlTarget = targetXml;
      knownSha = openRes.result?.project?.file_sha256 || "";
      if (staleBanner) staleBanner.hidden = true;
      resolvedIds = new Set();
      pageOffset = 0;
      activeSev = "";
      try {
        const checkedN = Number(sum.records_checked || 0);
        const totalRecsN = Number(sum.records_total || sum.records_seen || 0);
        const realCov = (totalRecsN > 0 && checkedN >= 0)
          ? Math.min(100, Math.round((checkedN / totalRecsN) * 100))
          : null;
        const bySev = sum.by_severity || {};
        const hasBlocking = ((bySev.error || 0) + (bySev.critical || 0)) > 0;
        const updated = await invoke("add_recent_project", {
          xmlPath: targetXml,
          profileId: profileSel.value,
          issuesLeft: total,
          recordCount: checkedN || null,
          coveragePct: realCov,
          lastStatus: hasBlocking ? "blocked" : (realCov === 100 ? "ready" : "partial"),
        });
        if (updated?.recent_projects) renderRecent(updated.recent_projects);
      } catch {}
      const cacheNote = checkRes.result?.cache_hit ? " (из кэша)" : "";
      statusEl.textContent = `Готово${cacheNote}: проверено ${sum.records_checked ?? "?"} записей, найдено ${total} замечаний.`;
      await loadIssuesPage();
    } catch (err) {
      statusEl.textContent = "Ошибка: " + err;
    } finally {
      runBtn.disabled = false;
      if (bddInput) bddInput.disabled = false;
      if (pickBddBtn) pickBddBtn.disabled = false;
      if (restartEngineBtn) restartEngineBtn.disabled = false;
      if (stopCheckBtn) stopCheckBtn.hidden = true;
      probeBddStatus();
    }
  });

  recheckStaleBtn?.addEventListener("click", () => {
    if (staleBanner) staleBanner.hidden = true;
    runBtn.click();
  });
  dismissStaleBtn?.addEventListener("click", () => {
    if (staleBanner) staleBanner.hidden = true;
  });
  let syncInFlight = false;
  async function syncExternalChanges() {
    if (syncInFlight || !currentXmlTarget || !knownSha || runBtn.disabled) return;
    syncInFlight = true;
    try {
      const r = await workerCall("project.sync_external");
      if (!r?.ok || !r.result?.changed) return;
      if (r.result.synced) {
        knownSha = r.result.current_sha256 || knownSha;
        const nMod = (r.result.modified_ids || []).length;
        if (nMod > 0) {
          if (dirtyIds.size === 0) {
            await loadIssuesPage();
          }
          statusEl.textContent =
            `Синхронизировано с внешними правками: ${nMod} зап. ` +
            `(убрано замеч.: ${r.result.removed_issues ?? 0}, новых: ${r.result.added_issues ?? 0}).`;
          if (staleBanner) staleBanner.hidden = true;
        }
      } else if (staleBanner) {
        const ds = r.result.diff_summary;
        const msgEl = staleBanner.querySelector("span");
        if (msgEl && ds) {
          msgEl.textContent =
            `⚠ Файл XML изменён извне (добавлено: ${ds.added_count}, удалено: ${ds.removed_count}, изменено: ${ds.modified_count}). Черновики сохранены.`;
        }
        staleBanner.hidden = false;
      }
    } finally {
      syncInFlight = false;
    }
  }

  window.addEventListener("focus", syncExternalChanges);
  setInterval(syncExternalChanges, 3000);

  loadUserSettings();
  refreshEngineBadge(false).then(async () => {
    await Promise.all([loadAnalyzersCatalog(), loadRulesCatalog()]);
    try {
      const sargs = await invoke("get_startup_args");
      if (sargs?.xml_path) {
        xmlInput.value = sargs.xml_path;
        await inspectSelectedXml(sargs.xml_path);
        if (sargs.report_json) {
          const oRes = await workerCall("project.open", {
            xml_path: sargs.xml_path,
            profile_id: profileSel.value,
            read_only: (modeSel ? modeSel.value : "copy") === "readonly",
          });
          if (oRes?.ok) {
            currentXmlTarget = sargs.xml_path;
            knownSha = oRes.result?.project?.file_sha256 || "";
            const imp = await workerCall("report.import_json", { report_path: sargs.report_json });
            if (imp?.ok) {
              if (recentBox) recentBox.hidden = true;
              if (imp.result?.stale && staleBanner) staleBanner.hidden = false;
              if (sargs.issue_id && issueSearch) issueSearch.value = sargs.issue_id;
              await loadIssuesPage();
              if (sargs.issue_id && issuesEl.children.length === 0) {
                statusEl.textContent = `Замечание «${sargs.issue_id}» не найдено (возможно, уже исправлено).`;
              } else {
                statusEl.textContent = `Снимок CLI импортирован (${imp.result.imported_issues} замеч.) без повторного анализа.`;
              }
            }
          }
        }
      }
    } catch {}
  });
})();
