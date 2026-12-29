"""Localhost HTTP server providing live Apply / Per-Record Undo / Recheck / Safe Bulk Replace in HTML QA reports."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from mod_translation_qa.core.models import QaRunResult, RecordKind
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit
from mod_translation_qa.reports.html_report import render_html
from mod_translation_qa.storage.decisions import DecisionStore

_PROTECTED_SCRIPT_GRUPS = frozenset({"SCPT"})
_PROTECTED_SCRIPT_CHAMPS = frozenset({"SCTX", "SCDA"})


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_protected_script_record(rec: Any) -> bool:
    ident = getattr(rec, "identity", None)
    if ident is None:
        return False
    return (
        str(ident.grup or "").upper() in _PROTECTED_SCRIPT_GRUPS
        or str(ident.champ or "").upper() in _PROTECTED_SCRIPT_CHAMPS
    )


def _live_injection(token: str, xml_path: Path, *, stale_report: bool, report_sha: str, current_sha: str) -> str:
    """Inject compact live Apply / Per-Record Undo / Recheck / Safe Bulk UI into the HTML report."""
    safe_xml = json.dumps(str(xml_path), ensure_ascii=False)
    safe_token = json.dumps(token)
    safe_stale = json.dumps(bool(stale_report))
    safe_report_sha = json.dumps(report_sha[:12] if report_sha else "")
    safe_current_sha = json.dumps(current_sha[:12] if current_sha else "")
    return f"""
<style>
.modqa-live-bar {{
  position: sticky; top: 0; z-index: 999;
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  padding: 8px 16px; background: var(--panel); color: var(--ink);
  font-size: 13px; border-bottom: 1px solid var(--line);
}}
.modqa-live-bar code {{ color: var(--teal); background: var(--panel-alt); padding: 2px 6px; border-radius: 4px; max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.modqa-live-bar .modqa-live-status {{ margin-left: auto; color: var(--teal); font-variant-numeric: tabular-nums; font-weight: 600; }}
.modqa-stale-banner {{
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  padding: 8px 16px; background: var(--amber-soft); color: var(--amber);
  border-bottom: 1px solid var(--amber); font-size: 13px; font-weight: 600;
}}
.modqa-progress-track {{ width: 100%; height: 3px; background: var(--line); position: sticky; top: 44px; z-index: 998; }}
.modqa-progress-fill {{ height: 100%; width: 0%; background: var(--teal); transition: width 0.2s ease; }}
.modqa-live-panel {{
  margin: 10px 0; padding: 10px 12px;
  background: var(--panel-alt); color: var(--ink);
  border: 1px solid var(--line); border-radius: 6px;
}}
.modqa-live-panel code {{ color: var(--teal); background: var(--chip-bg); padding: 1px 5px; border-radius: 4px; }}
.modqa-live-panel textarea {{
  width: 100%; min-height: 72px; padding: 8px 10px; margin: 8px 0;
  font-family: inherit; font-size: 13px; line-height: 1.45;
  color: var(--ink); background: var(--paper);
  border: 1px solid var(--line); border-radius: 6px; box-sizing: border-box;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}}
.modqa-live-panel textarea:focus {{ outline: none; border-color: var(--teal); }}
.modqa-live-panel textarea.modqa-dirty {{ border-color: var(--blue); background: var(--blue-soft); }}
.modqa-live-actions {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
.modqa-apply-btn, .modqa-rollback-btn, .modqa-reject-btn, .modqa-use-sug-btn, .modqa-reset-btn {{
  padding: 5px 12px; border: 1px solid transparent; border-radius: 6px; cursor: pointer;
  font-size: 12px; font-weight: 600;
}}
.modqa-apply-btn {{ background: #15803d; color: #fff; }}
.modqa-apply-btn:hover {{ background: #166534; }}
.modqa-apply-btn:disabled {{ background: var(--line); color: var(--muted); cursor: default; }}
.modqa-use-sug-btn {{ background: var(--blue-soft); color: var(--blue); border-color: var(--blue); }}
.modqa-use-sug-btn:hover {{ filter: brightness(1.08); }}
.modqa-reset-btn {{ background: var(--chip-bg); color: var(--ink); border-color: var(--line); }}
.modqa-reset-btn:hover {{ filter: brightness(1.1); }}
.modqa-rollback-btn {{ background: var(--red-soft); color: var(--red); border-color: var(--red); }}
.modqa-rollback-btn:hover {{ filter: brightness(1.1); }}
.modqa-reject-btn {{ background: var(--chip-bg); color: var(--muted); border-color: var(--line); }}
.modqa-reject-btn:hover {{ color: var(--ink); }}
.modqa-reject-scope, .modqa-rule-jump {{
  padding: 4px 7px; border-radius: 6px; font-size: 12px;
  background: var(--chip-bg); color: var(--ink); border: 1px solid var(--line);
}}
.modqa-rule-jump {{ max-width: 240px; }}
.modqa-live-msg {{ font-size: 12px; color: var(--muted); margin-left: 4px; }}
.modqa-recheck-warn {{
  margin-top: 6px; padding: 6px 8px; border-radius: 6px;
  background: var(--amber-soft); color: var(--amber); font-size: 12px;
}}
.modqa-toggle-done {{
  padding: 4px 10px; border: 1px solid var(--line); border-radius: 6px;
  background: var(--chip-bg); color: var(--ink); cursor: pointer; font-size: 12px;
}}
.modqa-toggle-done:hover {{ border-color: var(--teal); }}
.modqa-auto-next {{ display: inline-flex; align-items: center; gap: 4px; font-size: 12px; color: var(--muted); cursor: pointer; }}
.modqa-bulk-drawer {{
  display: none; padding: 10px 16px; background: var(--panel-alt);
  border-bottom: 1px solid var(--line); color: var(--ink); font-size: 13px;
}}
.modqa-bulk-drawer.open {{ display: flex; flex-direction: column; gap: 8px; }}
.modqa-bulk-row {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
.modqa-bulk-input {{
  padding: 5px 9px; border-radius: 6px; border: 1px solid var(--line);
  background: var(--paper); color: var(--ink); font-size: 13px; min-width: 210px;
}}
.modqa-bulk-preview {{
  font-size: 12px; color: var(--muted); max-height: 140px; overflow-y: auto;
  background: var(--paper); border: 1px solid var(--line); border-radius: 6px; padding: 6px 10px;
}}
details.issue-row.modqa-done {{ display: none; }}
details.issue-row.modqa-rule-hidden {{ display: none; }}
body.modqa-show-done details.issue-row.modqa-done {{ display: block; opacity: 0.6; }}
body.modqa-show-done details.issue-row.modqa-done.modqa-rule-hidden {{ display: none; }}
body.modqa-show-done details.issue-row.modqa-done > summary {{ border-left: 4px solid #15803d; }}
details.issue-row.modqa-has-remaining > summary {{ border-left: 4px solid var(--amber); }}
body.modqa-readonly .modqa-apply-btn,
body.modqa-readonly .modqa-bulk-toggle {{ display: none; }}
</style>
<script>
(() => {{
  const TOKEN = {safe_token};
  const XML_PATH = {safe_xml};
  const STALE_REPORT = {safe_stale};
  const REPORT_SHA = {safe_report_sha};
  const CURRENT_SHA = {safe_current_sha};
  const HEADERS = {{ "Content-Type": "application/json", "X-ModQA-Token": TOKEN }};

  const getRows = () => Array.from(document.querySelectorAll("details.issue-row"));
  const isRowVisible = (row) => {{
    if (!row || row.hidden) return false;
    if (row.classList.contains("modqa-done") || row.classList.contains("modqa-rule-hidden")) return false;
    const cs = window.getComputedStyle(row);
    return cs.display !== "none" && cs.visibility !== "hidden";
  }};

  const initialRows = getRows();
  const ruleCounts = new Map();
  initialRows.forEach((r) => {{
    const rule = r.dataset.rule || "other";
    ruleCounts.set(rule, (ruleCounts.get(rule) || 0) + 1);
  }});
  const ruleOptions = Array.from(ruleCounts.entries())
    .sort((a, b) => b[1] - a[1])
    .map(([rule, cnt]) => '<option value="' + rule.replace(/"/g, "&quot;") + '">' + rule.replace(/</g, "&lt;") + ' (' + cnt + ')</option>')
    .join("");

  const bar = document.createElement("div");
  bar.className = "modqa-live-bar";
  bar.innerHTML = '<span><strong>modqa serve</strong></span>' +
    '<code title="' + XML_PATH.replace(/"/g, "&quot;") + '">' + XML_PATH.replace(/</g, "&lt;") + '</code>' +
    '<select class="modqa-rule-jump" id="modqaRuleFilter"><option value="">Все правила (' + initialRows.length + ')</option>' + ruleOptions + '</select>' +
    '<button type="button" class="modqa-toggle-done modqa-bulk-toggle" id="modqaBulkToggle">Массовая замена</button>' +
    '<button type="button" class="modqa-toggle-done" id="modqaUndoLastBtn" title="Отменить последнюю операцию (Ctrl+Z)" disabled>Отменить (Ctrl+Z)</button>' +
    '<label class="modqa-auto-next"><input type="checkbox" id="modqaAutoNext" checked> Автопереход</label>' +
    '<button type="button" class="modqa-toggle-done" id="modqaToggleDone">Обработанные (0)</button>' +
    '<span class="modqa-live-status" id="modqaLiveCount">Осталось: ' + initialRows.length + ' · Применено: 0 · Отклонено: 0</span>';

  const bulkDrawer = document.createElement("div");
  bulkDrawer.className = "modqa-bulk-drawer";
  bulkDrawer.id = "modqaBulkDrawer";
  bulkDrawer.innerHTML =
    '<div class="modqa-bulk-row">' +
      '<input class="modqa-bulk-input" id="modqaBulkFind" placeholder="Найти в переводе (напр. посольство Талмора)">' +
      '<span>→</span>' +
      '<input class="modqa-bulk-input" id="modqaBulkReplace" placeholder="Заменить на (напр. Талморское посольство)">' +
      '<select class="modqa-reject-scope" id="modqaBulkScope">' +
        '<option value="filtered">Текущая выборка</option>' +
        '<option value="all">Весь XML</option>' +
      '</select>' +
      '<label class="modqa-auto-next"><input type="checkbox" id="modqaBulkCase" checked> Учитывать регистр</label>' +
      '<button type="button" class="modqa-reset-btn" id="modqaBulkPreviewBtn">Предпросмотр</button>' +
      '<button type="button" class="modqa-apply-btn" id="modqaBulkApplyBtn" disabled>Применить массово</button>' +
      '<span class="modqa-live-msg" id="modqaBulkMsg"></span>' +
    '</div>' +
    '<div class="modqa-bulk-preview" id="modqaBulkPreview" style="display:none"></div>';

  const progressTrack = document.createElement("div");
  progressTrack.className = "modqa-progress-track";
  progressTrack.innerHTML = '<div class="modqa-progress-fill" id="modqaProgressFill"></div>';
  document.body.prepend(progressTrack);
  document.body.prepend(bulkDrawer);
  if (STALE_REPORT) {{
    const stale = document.createElement("div");
    stale.className = "modqa-stale-banner";
    stale.innerHTML =
      '<span>⚠ Файл изменился после проверки (отчёт: ' + REPORT_SHA + ', диск: ' + CURRENT_SHA + '). Результаты могут быть устаревшими.</span>' +
      '<button type="button" class="modqa-reset-btn" id="modqaReadOnlyBtn">Только для чтения</button>';
    document.body.prepend(stale);
    const roBtn = document.getElementById("modqaReadOnlyBtn");
    if (roBtn) {{
      roBtn.addEventListener("click", () => {{
        document.body.classList.add("modqa-readonly");
        roBtn.disabled = true;
        roBtn.textContent = "Режим чтения включён";
      }});
    }}
  }}
  document.body.prepend(bar);

  let appliedCount = 0;
  let rejectedCount = 0;
  let showDone = false;
  let autoNext = true;
  const undoStack = [];

  const undoLastBtn = document.getElementById("modqaUndoLastBtn");
  const setCount = () => {{
    const rows = getRows();
    const doneTotal = rows.filter((r) => r.classList.contains("modqa-done")).length;
    const left = Math.max(0, rows.length - doneTotal);
    const el = document.getElementById("modqaLiveCount");
    if (el) el.textContent = "Осталось: " + left + " · Применено: " + appliedCount + " · Отклонено: " + rejectedCount;
    const tgl = document.getElementById("modqaToggleDone");
    if (tgl) tgl.textContent = (showDone ? "Скрыть обработанные (" : "Обработанные (") + doneTotal + ")";
    const fill = document.getElementById("modqaProgressFill");
    if (fill && rows.length > 0) fill.style.width = ((doneTotal / rows.length) * 100).toFixed(1) + "%";
    if (undoLastBtn) undoLastBtn.disabled = undoStack.length === 0;
  }};

  const ruleFilter = document.getElementById("modqaRuleFilter");
  if (ruleFilter) {{
    ruleFilter.addEventListener("change", () => {{
      const wanted = ruleFilter.value;
      getRows().forEach((r) => {{
        r.classList.toggle("modqa-rule-hidden", Boolean(wanted) && r.dataset.rule !== wanted);
      }});
    }});
  }}
  const autoNextCb = document.getElementById("modqaAutoNext");
  if (autoNextCb) {{
    autoNextCb.addEventListener("change", () => {{ autoNext = autoNextCb.checked; }});
  }}
  const adjustSectionCount = (row, delta) => {{
    const sec = row.closest("section.issue-section");
    if (!sec) return;
    const badge = sec.querySelector(".section-count");
    if (!badge) return;
    const n = parseInt(badge.textContent || "0", 10);
    if (!Number.isNaN(n)) badge.textContent = String(Math.max(0, n + delta));
  }};
  const markDone = (row, reviewState) => {{
    if (row.classList.contains("modqa-done")) return;
    row.open = false;
    row.classList.remove("modqa-has-remaining");
    row.classList.add("modqa-done");
    row.dataset.review = reviewState;
    const sel = row.querySelector(".review-select");
    if (sel) sel.value = reviewState;
    adjustSectionCount(row, -1);
  }};
  const markUndone = (row) => {{
    if (!row.classList.contains("modqa-done")) return;
    row.classList.remove("modqa-done");
    row.dataset.review = "open";
    const sel = row.querySelector(".review-select");
    if (sel) sel.value = "open";
    adjustSectionCount(row, 1);
  }};
  const openNextVisible = (fromRow, anchorTop) => {{
    if (!autoNext) return;
    const rows = getRows();
    const idx = rows.indexOf(fromRow);
    const next = rows.slice(idx + 1).find((r) => isRowVisible(r));
    if (next) {{
      next.open = true;
      if (typeof anchorTop === "number") {{
        const delta = next.getBoundingClientRect().top - anchorTop;
        if (Math.abs(delta) > 1) window.scrollBy(0, delta);
      }}
    }}
  }};

  const undoOperation = async (opId, msgEl) => {{
    const r = await fetch("/api/rollback", {{
      method: "POST",
      headers: HEADERS,
      body: JSON.stringify({{ op_id: opId }}),
    }});
    const data = await r.json();
    if (!r.ok) {{
      if (msgEl) msgEl.textContent = "Ошибка отката: " + (data.error || r.status);
      return false;
    }}
    const idx = undoStack.findIndex((o) => o.op_id === opId);
    let recIds = data.record_ids || [];
    if (idx >= 0) {{
      undoStack.splice(idx, 1);
    }}
    const idSet = new Set(recIds);
    getRows().forEach((row) => {{
      if (idSet.has(row.dataset.record || "")) {{
        markUndone(row);
        const ta = row.querySelector(".modqa-live-panel textarea");
        if (ta) ta.dataset.loaded = "0";
      }}
    }});
    appliedCount = Math.max(0, appliedCount - recIds.length);
    setCount();
    if (msgEl) msgEl.textContent = "Операция отменена ✓";
    return true;
  }};

  if (undoLastBtn) {{
    undoLastBtn.addEventListener("click", async () => {{
      const last = undoStack[undoStack.length - 1];
      if (!last) return;
      await undoOperation(last.op_id, document.getElementById("modqaBulkMsg"));
    }});
  }}
  document.addEventListener("keydown", (e) => {{
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {{
      const tag = (document.activeElement && document.activeElement.tagName) || "";
      if (tag === "TEXTAREA" || tag === "INPUT") return;
      const last = undoStack[undoStack.length - 1];
      if (!last) return;
      e.preventDefault();
      undoOperation(last.op_id, document.getElementById("modqaBulkMsg"));
    }}
  }});

  // SRV-04: Safe bulk replace (bound to preview SHA-256 + scope + skips scripts)
  const bulkToggle = document.getElementById("modqaBulkToggle");
  if (bulkToggle) bulkToggle.addEventListener("click", () => bulkDrawer.classList.toggle("open"));
  const bulkFind = document.getElementById("modqaBulkFind");
  const bulkReplace = document.getElementById("modqaBulkReplace");
  const bulkScope = document.getElementById("modqaBulkScope");
  const bulkCase = document.getElementById("modqaBulkCase");
  const bulkPreviewBtn = document.getElementById("modqaBulkPreviewBtn");
  const bulkApplyBtn = document.getElementById("modqaBulkApplyBtn");
  const bulkMsg = document.getElementById("modqaBulkMsg");
  const bulkPreview = document.getElementById("modqaBulkPreview");
  let bulkPreviewState = null;
  const invalidateBulkPreview = () => {{
    bulkPreviewState = null;
    if (bulkApplyBtn) {{
      bulkApplyBtn.disabled = true;
      bulkApplyBtn.textContent = "Применить массово";
    }}
  }};
  [bulkFind, bulkReplace, bulkScope, bulkCase].forEach((el) => {{
    if (el) el.addEventListener("input", invalidateBulkPreview);
    if (el) el.addEventListener("change", invalidateBulkPreview);
  }});
  const runBulk = async (dryRun) => {{
    const find = bulkFind.value || "";
    const repl = bulkReplace.value || "";
    if (!find) {{ bulkMsg.textContent = "Введите текст для поиска."; return; }}
    const scope = bulkScope.value || "filtered";
    const targetIds = scope === "filtered"
      ? Array.from(new Set(getRows().filter((r) => isRowVisible(r)).map((r) => r.dataset.record || "").filter(Boolean)))
      : null;
    if (!dryRun && !bulkPreviewState) {{
      bulkMsg.textContent = "Сначала нажмите «Предпросмотр».";
      return;
    }}
    bulkPreviewBtn.disabled = true;
    bulkApplyBtn.disabled = true;
    bulkMsg.textContent = dryRun ? "Считаю совпадения..." : "Применяю...";
    try {{
      const r = await fetch("/api/bulk-replace", {{
        method: "POST",
        headers: HEADERS,
        body: JSON.stringify({{
          find,
          replace: repl,
          case_sensitive: bulkCase.checked,
          scope,
          record_ids: targetIds,
          dry_run: dryRun,
          preview_sha256: dryRun ? "" : bulkPreviewState.sha256,
        }}),
      }});
      const data = await r.json();
      if (!r.ok) {{
        bulkMsg.textContent = "Ошибка: " + (data.error || r.status);
        if (r.status === 409) invalidateBulkPreview();
        return;
      }}
      if (dryRun) {{
        const skipped = data.skipped_protected ? (", пропущено скриптов: " + data.skipped_protected) : "";
        bulkMsg.textContent = "Будут изменены: " + data.matched_records + " записей (вхождений: " + data.occurrences + skipped + ")";
        bulkPreviewState = data.matched_records > 0 ? {{ sha256: data.preview_sha256 }} : null;
        bulkApplyBtn.disabled = data.matched_records === 0;
        bulkApplyBtn.textContent = data.matched_records ? ("Применить к " + data.matched_records + " записям") : "Применить массово";
        if (data.samples && data.samples.length) {{
          bulkPreview.style.display = "block";
          bulkPreview.innerHTML = data.samples.map((s) =>
            '<div><code>' + s.record_id + '</code>: ' +
            s.before.replace(/</g, "&lt;") + ' <strong>→</strong> ' + s.after.replace(/</g, "&lt;") + '</div>'
          ).join("");
        }} else {{
          bulkPreview.style.display = "none";
        }}
      }} else {{
        bulkMsg.textContent = "Готово! Обновлено записей: " + data.applied_records + " ✓";
        bulkPreview.style.display = "none";
        invalidateBulkPreview();
        if (data.op_id) undoStack.push({{ op_id: data.op_id, record_ids: data.record_ids || [] }});
        const changedIds = new Set(data.record_ids || []);
        getRows().forEach((row) => {{
          if (changedIds.has(row.dataset.record || "")) markDone(row, "resolved");
        }});
        appliedCount += data.applied_records || 0;
        setCount();
      }}
    }} catch (e) {{
      bulkMsg.textContent = "Ошибка сети: " + e;
    }} finally {{
      bulkPreviewBtn.disabled = false;
    }}
  }};
  if (bulkPreviewBtn) bulkPreviewBtn.addEventListener("click", () => runBulk(true));
  if (bulkApplyBtn) bulkApplyBtn.addEventListener("click", () => runBulk(false));

  const toggleBtn = document.getElementById("modqaToggleDone");
  if (toggleBtn) {{
    toggleBtn.addEventListener("click", () => {{
      showDone = !showDone;
      document.body.classList.toggle("modqa-show-done", showDone);
      setCount();
    }});
  }}

  async function loadRecordText(recordId, textarea, msgEl) {{
    if (textarea.dataset.loaded === "1") return;
    try {{
      const r = await fetch("/api/record?id=" + encodeURIComponent(recordId), {{ headers: {{ "X-ModQA-Token": TOKEN }} }});
      const data = await r.json();
      if (!r.ok) {{ msgEl.textContent = "Ошибка чтения: " + (data.error || r.status); return; }}
      textarea.dataset.loaded = "1";
      textarea.dataset.expected = data.translation || "";
      textarea.value = data.translation || "";
      textarea.classList.remove("modqa-dirty");
    }} catch (e) {{
      msgEl.textContent = "Сервер недоступен: " + e;
    }}
  }}

  function attachLivePanel(row) {{
    const recordId = row.dataset.record || "";
    const ruleId = row.dataset.rule || "live_fix";
    const suggestion = row.dataset.suggestion || "";
    const panel = row.querySelector(".detail-panel");
    if (!recordId || !panel || panel.querySelector(".modqa-live-panel")) return;

    const box = document.createElement("div");
    box.className = "modqa-live-panel";
    const title = document.createElement("div");
    title.innerHTML = "<strong>Живое исправление в XML</strong>" + (suggestion ? " · предложение: <code>" + suggestion.replace(/</g, "&lt;") + "</code>" : "");
    const ta = document.createElement("textarea");
    ta.placeholder = "Загрузка текущего перевода...";
    ta.addEventListener("input", () => {{
      ta.classList.toggle("modqa-dirty", ta.dataset.loaded === "1" && ta.value !== (ta.dataset.expected || ""));
    }});
    const actions = document.createElement("div");
    actions.className = "modqa-live-actions";
    const applyBtn = document.createElement("button");
    applyBtn.type = "button";
    applyBtn.className = "modqa-apply-btn";
    applyBtn.textContent = "Применить исправление";
    const useSugBtn = suggestion ? document.createElement("button") : null;
    if (useSugBtn) {{
      useSugBtn.type = "button";
      useSugBtn.className = "modqa-use-sug-btn";
      useSugBtn.textContent = "Вставить предложение";
      useSugBtn.addEventListener("click", async () => {{
        if (ta.dataset.loaded !== "1") await loadRecordText(recordId, ta, msg);
        ta.value = suggestion;
        ta.classList.toggle("modqa-dirty", ta.value !== (ta.dataset.expected || ""));
        msg.textContent = "Предложение подставлено — проверьте и нажмите «Применить»";
      }});
    }}
    const resetBtn = document.createElement("button");
    resetBtn.type = "button";
    resetBtn.className = "modqa-reset-btn";
    resetBtn.textContent = "Сбросить";
    resetBtn.addEventListener("click", () => {{
      if (ta.dataset.loaded === "1") {{
        ta.value = ta.dataset.expected || "";
        ta.classList.remove("modqa-dirty");
        msg.textContent = "";
      }}
    }});
    const rollbackBtn = document.createElement("button");
    rollbackBtn.type = "button";
    rollbackBtn.className = "modqa-rollback-btn";
    rollbackBtn.textContent = "Откатить";
    rollbackBtn.style.display = "none";
    const scopeSel = document.createElement("select");
    scopeSel.className = "modqa-reject-scope";
    scopeSel.innerHTML = '<option value="record">Эта запись</option><option value="project">Весь мод</option>';
    const rejectBtn = document.createElement("button");
    rejectBtn.type = "button";
    rejectBtn.className = "modqa-reject-btn";
    rejectBtn.textContent = "Отклонить (ложное)";
    const msg = document.createElement("span");
    msg.className = "modqa-live-msg";
    const recheckBox = document.createElement("div");
    recheckBox.className = "modqa-recheck-warn";
    recheckBox.style.display = "none";

    applyBtn.addEventListener("click", async () => {{
      if (ta.dataset.loaded !== "1") await loadRecordText(recordId, ta, msg);
      applyBtn.disabled = true;
      recheckBox.style.display = "none";
      msg.textContent = "Записываю и перепроверяю...";
      try {{
        const r = await fetch("/api/apply", {{
          method: "POST",
          headers: HEADERS,
          body: JSON.stringify({{
            record_id: recordId,
            after_text: ta.value,
            expected_text: ta.dataset.expected,
            rule_id: ruleId,
          }}),
        }});
        const data = await r.json();
        if (!r.ok) {{
          msg.textContent = "Ошибка: " + (data.error || r.status);
          applyBtn.disabled = false;
          return;
        }}
        ta.dataset.expected = ta.value;
        ta.classList.remove("modqa-dirty");
        if (data.op_id) {{
          rollbackBtn.dataset.opId = data.op_id;
          rollbackBtn.style.display = "inline-block";
          undoStack.push({{ op_id: data.op_id, record_ids: [recordId] }});
        }}
        appliedCount += 1;
        applyBtn.disabled = false;
        if (data.recheck_status === "remaining" && Array.isArray(data.remaining_issues) && data.remaining_issues.length) {{
          row.classList.add("modqa-has-remaining");
          msg.textContent = "Сохранено, но остались замечания";
          recheckBox.style.display = "block";
          recheckBox.innerHTML = data.remaining_issues
            .map((it) => "⚠ <code>" + it.rule_id + "</code>: " + (it.message || "").replace(/</g, "&lt;"))
            .join("<br>");
          setCount();
          return;
        }}
        const anchorTop = row.getBoundingClientRect().top;
        msg.textContent = "Исправлено ✓";
        markDone(row, "resolved");
        setCount();
        openNextVisible(row, anchorTop);
      }} catch (e) {{
        msg.textContent = "Ошибка сети: " + e;
        applyBtn.disabled = false;
      }}
    }});

    rollbackBtn.addEventListener("click", async () => {{
      const opId = rollbackBtn.dataset.opId || "";
      if (!opId) return;
      rollbackBtn.disabled = true;
      const ok = await undoOperation(opId, msg);
      if (ok) {{
        rollbackBtn.style.display = "none";
        await loadRecordText(recordId, ta, msg);
      }}
      rollbackBtn.disabled = false;
    }});

    rejectBtn.addEventListener("click", async () => {{
      if (ta.dataset.loaded !== "1") await loadRecordText(recordId, ta, msg);
      rejectBtn.disabled = true;
      msg.textContent = "Сохраняю исключение...";
      try {{
        const r = await fetch("/api/reject", {{
          method: "POST",
          headers: HEADERS,
          body: JSON.stringify({{
            record_id: recordId,
            rule_id: ruleId,
            scope: scopeSel.value,
            scope_key: scopeSel.value === "project" ? ruleId : "",
            reason: "rejected_in_modqa_serve",
          }}),
        }});
        const data = await r.json();
        if (!r.ok) {{
          msg.textContent = "Ошибка: " + (data.error || r.status);
          rejectBtn.disabled = false;
          return;
        }}
        const anchorTop = row.getBoundingClientRect().top;
        if (scopeSel.value === "project") {{
          msg.textContent = "Исключено для всего мода ✓";
          getRows().filter((r2) => r2.dataset.rule === ruleId).forEach((r2) => markDone(r2, "false_positive"));
        }} else {{
          msg.textContent = "Исключено для этой записи ✓";
          markDone(row, "false_positive");
        }}
        rejectedCount += 1;
        setCount();
        openNextVisible(row, anchorTop);
      }} catch (e) {{
        msg.textContent = "Ошибка сети: " + e;
        rejectBtn.disabled = false;
      }}
    }});

    box.appendChild(title);
    box.appendChild(ta);
    actions.appendChild(applyBtn);
    if (useSugBtn) actions.appendChild(useSugBtn);
    actions.appendChild(resetBtn);
    actions.appendChild(rollbackBtn);
    actions.appendChild(scopeSel);
    actions.appendChild(rejectBtn);
    actions.appendChild(msg);
    box.appendChild(actions);
    box.appendChild(recheckBox);
    panel.prepend(box);
  }}

  // SRV-05: Attach on initial rows AND dynamically on any cloned rows created by grouping toggles.
  document.addEventListener("toggle", (ev) => {{
    const row = ev.target;
    if (row && row.matches && row.matches("details.issue-row") && row.open) {{
      attachLivePanel(row);
      const ta = row.querySelector(".modqa-live-panel textarea");
      const msg = row.querySelector(".modqa-live-msg");
      if (ta && msg) loadRecordText(row.dataset.record || "", ta, msg);
    }}
  }}, true);
  initialRows.forEach(attachLivePanel);
}})();
</script>
"""


@dataclass
class LiveServerState:
    xml_path: Path
    result: QaRunResult
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    lock: threading.Lock = field(default_factory=threading.Lock)
    applied_count: int = 0
    rejected_count: int = 0
    allowed_backups: set[Path] = field(default_factory=set)
    operations: dict[str, dict[str, Any]] = field(default_factory=dict)
    _recheck_engine: Any = field(default=None, repr=False)

    @property
    def backup_dir(self) -> Path:
        return self.xml_path.parent / ".qa_backups"

    @property
    def journal_dir(self) -> Path:
        return self.xml_path.parent / ".qa_journal"

    @property
    def decisions_path(self) -> Path:
        return self.xml_path.parent / ".qa_decisions.json"

    def is_stale_report(self) -> tuple[bool, str, str]:
        report_sha = str(getattr(self.result, "file_sha256", "") or "")
        current_sha = _sha256_file(self.xml_path)
        stale = bool(report_sha and current_sha and report_sha != current_sha)
        return stale, report_sha, current_sha

    def _get_recheck_engine(self) -> Any:
        if self._recheck_engine is None:
            from mod_translation_qa.config import QaConfig
            from mod_translation_qa.core.engine import QAEngine

            profile_id = str(getattr(self.result, "profile_id", "") or "skyrim")
            cfg = QaConfig(language_tool=False)
            self._recheck_engine = QAEngine(profile_id, cfg)
        return self._recheck_engine

    def recheck_record(self, record_id: str) -> list[dict[str, str]]:
        """Re-run QA analyzers on the single modified record (SRV-02)."""
        try:
            engine = self._get_recheck_engine()
            res = engine.check_file(
                self.xml_path,
                record_ids={record_id},
                only_translated=False,
                progress=False,
            )
            return [
                {
                    "rule_id": issue.rule_id,
                    "severity": issue.severity.value,
                    "message": issue.message,
                }
                for issue in res.issues
            ]
        except Exception:
            return []

    def render_page(self) -> bytes:
        html = render_html(self.result)
        stale, report_sha, current_sha = self.is_stale_report()
        snippet = _live_injection(
            self.token,
            self.xml_path,
            stale_report=stale,
            report_sha=report_sha,
            current_sha=current_sha,
        )
        if "</body>" in html:
            html = html.replace("</body>", snippet + "\n</body>", 1)
        else:
            html += snippet
        return html.encode("utf-8")


def _make_handler(state: LiveServerState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self) -> bool:
            return secrets.compare_digest(self.headers.get("X-ModQA-Token", ""), state.token)

        def _read_json(self) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b"{}"
                obj = json.loads(raw.decode("utf-8"))
                return obj if isinstance(obj, dict) else None
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                return None

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/":
                body = state.render_page()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path == "/api/status":
                with state.lock:
                    stale, report_sha, current_sha = state.is_stale_report()
                    self._send_json(HTTPStatus.OK, {
                        "ok": True,
                        "xml_path": str(state.xml_path),
                        "sha256": current_sha,
                        "report_sha256": report_sha,
                        "stale_report": stale,
                        "applied_count": state.applied_count,
                        "rejected_count": state.rejected_count,
                        "operations_count": len(state.operations),
                    })
                return
            if parsed.path == "/api/record":
                if not self._authorized():
                    self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "invalid token"})
                    return
                qs = parse_qs(parsed.query)
                record_id = (qs.get("id") or [""])[0]
                if not record_id:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "missing id"})
                    return
                with state.lock:
                    for rec in EetParser().iter_records(state.xml_path):
                        if rec.record_id == record_id:
                            self._send_json(HTTPStatus.OK, {
                                "ok": True,
                                "record_id": rec.record_id,
                                "original": rec.original,
                                "translation": rec.translation,
                            })
                            return
                self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"record not found: {record_id}"})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if not self._authorized():
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "invalid token"})
                return
            parsed = urlparse(self.path)
            payload = self._read_json()
            if payload is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "invalid JSON"})
                return

            if parsed.path == "/api/apply":
                record_id = str(payload.get("record_id") or "")
                after_text = payload.get("after_text")
                expected_text = payload.get("expected_text")
                rule_id = str(payload.get("rule_id") or "live_fix")
                if not record_id or not isinstance(after_text, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "record_id and after_text required"})
                    return
                with state.lock:
                    target_rec = None
                    for rec in EetParser().iter_records(state.xml_path):
                        if rec.record_id == record_id:
                            target_rec = rec
                            break
                    if target_rec is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"record not found: {record_id}"})
                        return
                    if isinstance(expected_text, str) and target_rec.translation != expected_text:
                        self._send_json(HTTPStatus.CONFLICT, {
                            "ok": False,
                            "error": "translation changed on disk since card was loaded",
                        })
                        return
                    if target_rec.translation == after_text:
                        self._send_json(HTTPStatus.OK, {
                            "ok": True,
                            "record_id": record_id,
                            "unchanged": True,
                            "recheck_status": "fixed",
                            "remaining_issues": [],
                            "sha256": _sha256_file(state.xml_path),
                        })
                        return
                    before_text = target_rec.translation
                    sha = _sha256_file(state.xml_path)
                    edit = TextEdit(
                        record_ordinal=target_rec.ordinal,
                        record_id=target_rec.record_id,
                        fragment_start=0,
                        fragment_end=len(before_text),
                        before_fragment=before_text,
                        after_fragment=after_text,
                        before_text=before_text,
                        after_text=after_text,
                        rule_id=rule_id,
                        level="review",
                    )
                    res = EetWriter().apply(
                        state.xml_path,
                        [edit],
                        expected_file_sha256=sha,
                        backup_dir=state.backup_dir,
                        journal_dir=state.journal_dir,
                        metadata={"source": "modqa_serve", "record_id": record_id},
                    )
                    op_id = uuid.uuid4().hex[:12]
                    backup_path = Path(res.backup_path).resolve() if res.backup_path else None
                    if backup_path is not None:
                        state.allowed_backups.add(backup_path)
                    state.operations[op_id] = {
                        "op_id": op_id,
                        "kind": "single",
                        "edits": [{"record_id": record_id, "before_text": before_text, "after_text": after_text}],
                        "backup_path": str(backup_path) if backup_path else "",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "undone": False,
                    }
                    state.applied_count += 1
                    remaining = state.recheck_record(record_id)
                    recheck_status = "remaining" if remaining else "fixed"
                    self._send_json(HTTPStatus.OK, {
                        "ok": True,
                        "op_id": op_id,
                        "record_id": record_id,
                        "recheck_status": recheck_status,
                        "remaining_issues": remaining,
                        "backup_path": str(backup_path) if backup_path else "",
                        "journal_path": str(res.journal_path) if res.journal_path else "",
                        "sha256": _sha256_file(state.xml_path),
                    })
                return

            if parsed.path == "/api/reject":
                record_id = str(payload.get("record_id") or "")
                rule_id = str(payload.get("rule_id") or "")
                scope = str(payload.get("scope") or "record")
                if scope not in {"record", "project"}:
                    scope = "record"
                scope_key = str(payload.get("scope_key") or "")
                reason = str(payload.get("reason") or "rejected_in_modqa_serve")
                if not record_id or not rule_id:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "record_id and rule_id required"})
                    return
                with state.lock:
                    target_rec = None
                    for rec in EetParser().iter_records(state.xml_path):
                        if rec.record_id == record_id:
                            target_rec = rec
                            break
                    if target_rec is None:
                        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"record not found: {record_id}"})
                        return
                    store = DecisionStore(state.decisions_path)
                    decision = store.record(
                        mod_scope=state.xml_path.stem,
                        record_uid=target_rec.record_id,
                        rule_id=rule_id,
                        rule_version="1",
                        translation_text=target_rec.translation,
                        verdict="false_positive",
                        reason=reason,
                        scope=scope,  # type: ignore[arg-type]
                        scope_key=scope_key,
                        original_text=target_rec.original,
                    )
                    state.rejected_count += 1
                    self._send_json(HTTPStatus.OK, {
                        "ok": True,
                        "decisions_path": str(state.decisions_path),
                        "scope": decision.scope,
                        "record_id": record_id,
                        "rule_id": rule_id,
                    })
                return

            if parsed.path == "/api/bulk-replace":
                find_text = payload.get("find")
                replace_text = payload.get("replace")
                case_sensitive = bool(payload.get("case_sensitive", True))
                dry_run = bool(payload.get("dry_run", True))
                scope = str(payload.get("scope") or "all")
                raw_ids = payload.get("record_ids")
                allowed_ids = set(str(x) for x in raw_ids) if scope == "filtered" and isinstance(raw_ids, list) else None
                preview_sha = str(payload.get("preview_sha256") or "")
                if not isinstance(find_text, str) or not find_text or not isinstance(replace_text, str):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "find (non-empty) and replace required"})
                    return
                pattern = re.compile(re.escape(find_text), 0 if case_sensitive else re.IGNORECASE)
                with state.lock:
                    current_sha = _sha256_file(state.xml_path)
                    if not dry_run and preview_sha and preview_sha != current_sha:
                        self._send_json(HTTPStatus.CONFLICT, {
                            "ok": False,
                            "error": "file changed since preview; run preview again",
                        })
                        return
                    edits: list[TextEdit] = []
                    op_edits: list[dict[str, str]] = []
                    samples: list[dict[str, str]] = []
                    total_occ = 0
                    skipped_protected = 0
                    for rec in EetParser().iter_records(state.xml_path):
                        if allowed_ids is not None and rec.record_id not in allowed_ids:
                            continue
                        trad = rec.translation
                        if not trad:
                            continue
                        new_trad, n = pattern.subn(lambda _m: replace_text, trad)
                        if n <= 0 or new_trad == trad:
                            continue
                        if _is_protected_script_record(rec) or getattr(rec, "kind", None) == RecordKind.SCRIPT:
                            skipped_protected += 1
                            continue
                        total_occ += n
                        edits.append(TextEdit(
                            record_ordinal=rec.ordinal,
                            record_id=rec.record_id,
                            fragment_start=0,
                            fragment_end=len(trad),
                            before_fragment=trad,
                            after_fragment=new_trad,
                            before_text=trad,
                            after_text=new_trad,
                            rule_id="bulk_replace",
                            level="review",
                        ))
                        op_edits.append({"record_id": rec.record_id, "before_text": trad, "after_text": new_trad})
                        if len(samples) < 8:
                            samples.append({
                                "record_id": rec.record_id,
                                "before": trad.replace("\n", " ")[:110],
                                "after": new_trad.replace("\n", " ")[:110],
                            })
                    if dry_run or not edits:
                        self._send_json(HTTPStatus.OK, {
                            "ok": True,
                            "dry_run": True,
                            "scope": scope,
                            "matched_records": len(edits),
                            "occurrences": total_occ,
                            "skipped_protected": skipped_protected,
                            "preview_sha256": current_sha,
                            "samples": samples,
                        })
                        return
                    res = EetWriter().apply(
                        state.xml_path,
                        edits,
                        expected_file_sha256=current_sha,
                        backup_dir=state.backup_dir,
                        journal_dir=state.journal_dir,
                        metadata={"source": "modqa_serve_bulk", "find": find_text, "replace": replace_text, "scope": scope},
                    )
                    op_id = uuid.uuid4().hex[:12]
                    backup_path = Path(res.backup_path).resolve() if res.backup_path else None
                    if backup_path is not None:
                        state.allowed_backups.add(backup_path)
                    state.operations[op_id] = {
                        "op_id": op_id,
                        "kind": "bulk",
                        "edits": op_edits,
                        "backup_path": str(backup_path) if backup_path else "",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "undone": False,
                    }
                    state.applied_count += len(edits)
                    self._send_json(HTTPStatus.OK, {
                        "ok": True,
                        "dry_run": False,
                        "op_id": op_id,
                        "applied_records": len(edits),
                        "occurrences": total_occ,
                        "skipped_protected": skipped_protected,
                        "record_ids": [e.record_id for e in edits],
                        "backup_path": str(backup_path) if backup_path else "",
                        "journal_path": str(res.journal_path) if res.journal_path else "",
                        "sha256": _sha256_file(state.xml_path),
                    })
                return

            if parsed.path == "/api/rollback":
                op_id = str(payload.get("op_id") or "")
                raw_backup = str(payload.get("backup_path") or "")
                with state.lock:
                    # SRV-01: Safe per-record undo by operation_id (never overwrites unrelated later edits!).
                    if op_id:
                        op = state.operations.get(op_id)
                        if op is None or op.get("undone"):
                            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"operation not found or already undone: {op_id}"})
                            return
                        by_id = {rec.record_id: rec for rec in EetParser().iter_records(state.xml_path)}
                        inv_edits: list[TextEdit] = []
                        for item in op["edits"]:
                            rec = by_id.get(item["record_id"])
                            if rec is None:
                                self._send_json(HTTPStatus.CONFLICT, {"ok": False, "error": f"record missing: {item['record_id']}"})
                                return
                            if rec.translation != item["after_text"]:
                                self._send_json(HTTPStatus.CONFLICT, {
                                    "ok": False,
                                    "error": f"record {item['record_id']} was modified later; undo refused to avoid data loss",
                                })
                                return
                            inv_edits.append(TextEdit(
                                record_ordinal=rec.ordinal,
                                record_id=rec.record_id,
                                fragment_start=0,
                                fragment_end=len(rec.translation),
                                before_fragment=rec.translation,
                                after_fragment=item["before_text"],
                                before_text=rec.translation,
                                after_text=item["before_text"],
                                rule_id="undo",
                                level="review",
                            ))
                        sha = _sha256_file(state.xml_path)
                        EetWriter().apply(
                            state.xml_path,
                            inv_edits,
                            expected_file_sha256=sha,
                            backup_dir=state.backup_dir,
                            journal_dir=state.journal_dir,
                            metadata={"source": "modqa_serve_undo", "op_id": op_id},
                        )
                        op["undone"] = True
                        state.applied_count = max(0, state.applied_count - len(inv_edits))
                        self._send_json(HTTPStatus.OK, {
                            "ok": True,
                            "op_id": op_id,
                            "record_ids": [e.record_id for e in inv_edits],
                            "sha256": _sha256_file(state.xml_path),
                        })
                        return

                    # Explicit legacy full-backup restore (only when caller explicitly passes backup_path).
                    if not raw_backup:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "op_id or backup_path required"})
                        return
                    backup_path = Path(raw_backup).resolve()
                    if backup_path not in state.allowed_backups or not backup_path.is_file():
                        self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "unknown backup path"})
                        return
                    shutil.copy2(backup_path, state.xml_path)
                    state.applied_count = max(0, state.applied_count - 1)
                    self._send_json(HTTPStatus.OK, {
                        "ok": True,
                        "sha256": _sha256_file(state.xml_path),
                    })
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not found"})

    return Handler


def create_server(xml_path: Path, result: QaRunResult, *, port: int = 8765) -> tuple[ThreadingHTTPServer, LiveServerState]:
    state = LiveServerState(xml_path=Path(xml_path).resolve(), result=result)
    server = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(state))
    return server, state
