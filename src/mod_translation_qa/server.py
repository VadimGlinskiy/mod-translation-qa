"""Localhost HTTP server providing live 'Apply fix' / 'Rollback' buttons inside HTML QA reports."""
from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import threading
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from mod_translation_qa.core.models import QaRunResult
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit
from mod_translation_qa.reports.html_report import render_html
from mod_translation_qa.storage.decisions import DecisionStore


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _live_injection(token: str, xml_path: Path) -> str:
    """Inject compact live Apply/Rollback UI into the existing static HTML report."""
    safe_xml = json.dumps(str(xml_path), ensure_ascii=False)
    safe_token = json.dumps(token)
    return f"""
<style>
.modqa-live-bar {{
  position: sticky; top: 0; z-index: 999;
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  padding: 8px 16px; background: #0f172a; color: #f8fafc;
  font-size: 13px; border-bottom: 1px solid #334155;
}}
.modqa-live-bar code {{ color: #93c5fd; background: #1e293b; padding: 2px 6px; border-radius: 4px; max-width: 280px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.modqa-live-bar .modqa-live-status {{ margin-left: auto; color: #86efac; font-variant-numeric: tabular-nums; }}
.modqa-progress-track {{ width: 100%; height: 3px; background: #1e293b; position: sticky; top: 44px; z-index: 998; }}
.modqa-progress-fill {{ height: 100%; width: 0%; background: #22c55e; transition: width 0.2s ease; }}
.modqa-live-panel {{
  margin: 10px 0; padding: 10px 12px;
  background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px;
}}
.modqa-live-panel textarea {{
  width: 100%; min-height: 68px; padding: 7px 9px; margin: 6px 0;
  font-family: inherit; font-size: 13px; line-height: 1.45;
  border: 1px solid #94a3b8; border-radius: 6px; box-sizing: border-box;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}}
.modqa-live-panel textarea.modqa-dirty {{ border-color: #2563eb; background: #eff6ff; }}
.modqa-live-actions {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
.modqa-apply-btn, .modqa-rollback-btn, .modqa-reject-btn, .modqa-use-sug-btn, .modqa-reset-btn {{
  padding: 5px 12px; border: 0; border-radius: 6px; cursor: pointer;
  font-size: 12px; font-weight: 600;
}}
.modqa-apply-btn {{ background: #15803d; color: #fff; }}
.modqa-apply-btn:hover {{ background: #166534; }}
.modqa-apply-btn:disabled {{ background: #94a3b8; cursor: default; }}
.modqa-use-sug-btn {{ background: #0369a1; color: #fff; }}
.modqa-use-sug-btn:hover {{ background: #075985; }}
.modqa-reset-btn {{ background: #e2e8f0; color: #1e293b; }}
.modqa-reset-btn:hover {{ background: #cbd5e1; }}
.modqa-rollback-btn {{ background: #b91c1c; color: #fff; }}
.modqa-rollback-btn:hover {{ background: #991b1b; }}
.modqa-reject-btn {{ background: #475569; color: #fff; }}
.modqa-reject-btn:hover {{ background: #334155; }}
.modqa-reject-scope, .modqa-rule-jump {{ padding: 4px 7px; border-radius: 6px; border: 1px solid #64748b; font-size: 12px; }}
.modqa-rule-jump {{ background: #1e293b; color: #e2e8f0; max-width: 240px; }}
.modqa-live-msg {{ font-size: 12px; color: #334155; margin-left: 4px; }}
.modqa-toggle-done {{
  padding: 4px 10px; border: 1px solid #475569; border-radius: 6px;
  background: #1e293b; color: #e2e8f0; cursor: pointer; font-size: 12px;
}}
.modqa-toggle-done:hover {{ background: #334155; }}
.modqa-auto-next {{ display: inline-flex; align-items: center; gap: 4px; font-size: 12px; color: #cbd5e1; cursor: pointer; }}
details.issue-row.modqa-done {{ display: none; }}
details.issue-row.modqa-rule-hidden {{ display: none; }}
body.modqa-show-done details.issue-row.modqa-done {{ display: block; opacity: 0.6; }}
body.modqa-show-done details.issue-row.modqa-done.modqa-rule-hidden {{ display: none; }}
body.modqa-show-done details.issue-row.modqa-done > summary {{ border-left: 4px solid #15803d; }}
</style>
<script>
(() => {{
  const TOKEN = {safe_token};
  const XML_PATH = {safe_xml};
  const HEADERS = {{ "Content-Type": "application/json", "X-ModQA-Token": TOKEN }};

  const bar = document.createElement("div");
  bar.className = "modqa-live-bar";
  const allRows = Array.from(document.querySelectorAll("details.issue-row"));
  const ruleCounts = new Map();
  allRows.forEach((r) => {{
    const rule = r.dataset.rule || "other";
    ruleCounts.set(rule, (ruleCounts.get(rule) || 0) + 1);
  }});
  const ruleOptions = Array.from(ruleCounts.entries())
    .sort((a, b) => b[1] - a[1])
    .map(([rule, cnt]) => '<option value="' + rule.replace(/"/g, "&quot;") + '">' + rule.replace(/</g, "&lt;") + ' (' + cnt + ')</option>')
    .join("");

  bar.innerHTML = '<span><strong>modqa serve</strong></span>' +
    '<code title="' + XML_PATH.replace(/"/g, "&quot;") + '">' + XML_PATH.replace(/</g, "&lt;") + '</code>' +
    '<select class="modqa-rule-jump" id="modqaRuleFilter"><option value="">Все правила (' + allRows.length + ')</option>' + ruleOptions + '</select>' +
    '<label class="modqa-auto-next"><input type="checkbox" id="modqaAutoNext" checked> Автопереход</label>' +
    '<button type="button" class="modqa-toggle-done" id="modqaToggleDone">Обработанные (0)</button>' +
    '<span class="modqa-live-status" id="modqaLiveCount">Осталось: ' + allRows.length + ' · Применено: 0 · Отклонено: 0</span>';
  const progressTrack = document.createElement("div");
  progressTrack.className = "modqa-progress-track";
  progressTrack.innerHTML = '<div class="modqa-progress-fill" id="modqaProgressFill"></div>';
  document.body.prepend(progressTrack);
  document.body.prepend(bar);

  let appliedCount = 0;
  let rejectedCount = 0;
  let showDone = false;
  let autoNext = true;
  const setCount = () => {{
    const doneTotal = document.querySelectorAll("details.issue-row.modqa-done").length;
    const left = Math.max(0, allRows.length - doneTotal);
    const el = document.getElementById("modqaLiveCount");
    if (el) el.textContent = "Осталось: " + left + " · Применено: " + appliedCount + " · Отклонено: " + rejectedCount;
    const tgl = document.getElementById("modqaToggleDone");
    if (tgl) tgl.textContent = (showDone ? "Скрыть обработанные (" : "Обработанные (") + doneTotal + ")";
    const fill = document.getElementById("modqaProgressFill");
    if (fill && allRows.length > 0) fill.style.width = ((doneTotal / allRows.length) * 100).toFixed(1) + "%";
  }};
  const ruleFilter = document.getElementById("modqaRuleFilter");
  if (ruleFilter) {{
    ruleFilter.addEventListener("change", () => {{
      const wanted = ruleFilter.value;
      allRows.forEach((r) => {{
        r.classList.toggle("modqa-rule-hidden", Boolean(wanted) && r.dataset.rule !== wanted);
      }});
    }});
  }}
  const autoNextCb = document.getElementById("modqaAutoNext");
  if (autoNextCb) {{
    autoNextCb.addEventListener("change", () => {{ autoNext = autoNextCb.checked; }});
  }}
  const openNextVisible = (fromRow) => {{
    if (!autoNext) return;
    const idx = allRows.indexOf(fromRow);
    const next = allRows.slice(idx + 1).find((r) => !r.classList.contains("modqa-done") && !r.classList.contains("modqa-rule-hidden"));
    if (next) {{
      next.open = true;
      next.scrollIntoView({{ behavior: "smooth", block: "center" }});
    }}
  }};
  const toggleBtn = document.getElementById("modqaToggleDone");
  if (toggleBtn) {{
    toggleBtn.addEventListener("click", () => {{
      showDone = !showDone;
      document.body.classList.toggle("modqa-show-done", showDone);
      setCount();
    }});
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

  async function loadRecordText(recordId, textarea, msgEl) {{
    if (textarea.dataset.loaded === "1") return;
    try {{
      const r = await fetch("/api/record?id=" + encodeURIComponent(recordId), {{ headers: {{ "X-ModQA-Token": TOKEN }} }});
      const data = await r.json();
      if (!r.ok) {{ msgEl.textContent = "Ошибка чтения: " + (data.error || r.status); return; }}
      textarea.dataset.loaded = "1";
      textarea.dataset.expected = data.translation || "";
      if (!textarea.value) textarea.value = data.translation || "";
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

    row.addEventListener("toggle", () => {{
      if (row.open) loadRecordText(recordId, ta, msg);
    }});

    applyBtn.addEventListener("click", async () => {{
      if (ta.dataset.loaded !== "1") await loadRecordText(recordId, ta, msg);
      applyBtn.disabled = true;
      msg.textContent = "Записываю...";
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
        rollbackBtn.dataset.backup = data.backup_path || "";
        rollbackBtn.style.display = data.backup_path ? "inline-block" : "none";
        msg.textContent = "Применено ✓";
        markDone(row, "resolved");
        appliedCount += 1;
        setCount();
        applyBtn.disabled = false;
        openNextVisible(row);
      }} catch (e) {{
        msg.textContent = "Ошибка сети: " + e;
        applyBtn.disabled = false;
      }}
    }});

    rollbackBtn.addEventListener("click", async () => {{
      const backup = rollbackBtn.dataset.backup || "";
      if (!backup) return;
      rollbackBtn.disabled = true;
      msg.textContent = "Откатываю...";
      try {{
        const r = await fetch("/api/rollback", {{
          method: "POST",
          headers: HEADERS,
          body: JSON.stringify({{ backup_path: backup }}),
        }});
        const data = await r.json();
        if (!r.ok) {{
          msg.textContent = "Ошибка отката: " + (data.error || r.status);
          rollbackBtn.disabled = false;
          return;
        }}
        msg.textContent = "Откат выполнен";
        rollbackBtn.style.display = "none";
        markUndone(row);
        ta.dataset.loaded = "0";
        await loadRecordText(recordId, ta, msg);
        appliedCount = Math.max(0, appliedCount - 1);
        setCount();
        rollbackBtn.disabled = false;
      }} catch (e) {{
        msg.textContent = "Ошибка сети: " + e;
        rollbackBtn.disabled = false;
      }}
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
        if (scopeSel.value === "project") {{
          msg.textContent = "Исключено для всего мода ✓";
          document.querySelectorAll('details.issue-row[data-rule="' + CSS.escape(ruleId) + '"]').forEach((r) => markDone(r, "false_positive"));
        }} else {{
          msg.textContent = "Исключено для этой записи ✓";
          markDone(row, "false_positive");
        }}
        rejectedCount += 1;
        setCount();
        openNextVisible(row);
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
    panel.prepend(box);
  }}

  document.querySelectorAll("details.issue-row").forEach(attachLivePanel);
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

    @property
    def backup_dir(self) -> Path:
        return self.xml_path.parent / ".qa_backups"

    @property
    def journal_dir(self) -> Path:
        return self.xml_path.parent / ".qa_journal"

    @property
    def decisions_path(self) -> Path:
        return self.xml_path.parent / ".qa_decisions.json"

    def render_page(self) -> bytes:
        html = render_html(self.result)
        snippet = _live_injection(self.token, self.xml_path)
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
                    self._send_json(HTTPStatus.OK, {
                        "ok": True,
                        "xml_path": str(state.xml_path),
                        "sha256": _sha256_file(state.xml_path),
                        "applied_count": state.applied_count,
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
                            "sha256": _sha256_file(state.xml_path),
                        })
                        return
                    sha = _sha256_file(state.xml_path)
                    edit = TextEdit(
                        record_ordinal=target_rec.ordinal,
                        record_id=target_rec.record_id,
                        fragment_start=0,
                        fragment_end=len(target_rec.translation),
                        before_fragment=target_rec.translation,
                        after_fragment=after_text,
                        before_text=target_rec.translation,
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
                    backup_path = Path(res.backup_path).resolve() if res.backup_path else None
                    if backup_path is not None:
                        state.allowed_backups.add(backup_path)
                    state.applied_count += 1
                    self._send_json(HTTPStatus.OK, {
                        "ok": True,
                        "record_id": record_id,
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

            if parsed.path == "/api/rollback":
                raw_backup = str(payload.get("backup_path") or "")
                if not raw_backup:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "backup_path required"})
                    return
                backup_path = Path(raw_backup).resolve()
                with state.lock:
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
