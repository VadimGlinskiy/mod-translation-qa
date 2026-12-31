"""Zero-dependency local MCP (JSON-RPC 2.0 over stdio) wrapper for ModQA WorkerServer (QA-MCP).

Run:
    python -m mod_translation_qa.mcp_server --allowed-root D:\\Mods
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TextIO

from mod_translation_qa.worker.server import WorkerServer

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "mod-translation-qa", "version": "1.0.0"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "modqa_engine_info",
        "description": "Return ModQA engine version, capabilities, and protocol info.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "modqa_doctor",
        "description": "Read-only diagnostics separating engine, client, session, and optional Java/LanguageTool status.",
        "inputSchema": {"type": "object", "properties": {"profile_id": {"type": "string"}}},
    },
    {
        "name": "modqa_project_open",
        "description": "Open a mod XML project in ModQA Worker (read-only or writable).",
        "inputSchema": {
            "type": "object",
            "required": ["xml_path", "profile_id"],
            "properties": {
                "xml_path": {"type": "string"},
                "profile_id": {"type": "string"},
                "project_dir": {"type": "string"},
                "bdd_path": {"type": "string"},
                "read_only": {"type": "boolean"},
            },
        },
    },
    {
        "name": "modqa_check",
        "description": "Run QA check on the active project with explicit analyzers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "analyzers": {"type": "array", "items": {"type": "string"}},
                "force": {"type": "boolean"},
            },
        },
    },
    {
        "name": "modqa_issues",
        "description": "List detected issues for the active run with optional pagination/filtering.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "offset": {"type": "integer"},
                "limit": {"type": "integer"},
                "severity": {"type": "string"},
                "analyzer": {"type": "string"},
            },
        },
    },
    {
        "name": "modqa_context",
        "description": "Read surrounding dialogue/record context for one record_id.",
        "inputSchema": {
            "type": "object",
            "required": ["record_id"],
            "properties": {"record_id": {"type": "string"}},
        },
    },
    {
        "name": "modqa_review",
        "description": "Save a review decision (accept/ignore/defer) for an issue or record.",
        "inputSchema": {
            "type": "object",
            "required": ["decision"],
            "properties": {
                "record_id": {"type": "string"},
                "issue_id": {"type": "string"},
                "decision": {"type": "string"},
                "note": {"type": "string"},
            },
        },
    },
    {
        "name": "modqa_compare",
        "description": "Compare two saved QA runs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "base_run_id": {"type": "string"},
                "target_run_id": {"type": "string"},
            },
        },
    },
    {
        "name": "modqa_preflight",
        "description": "Evaluate release preflight readiness for the active project snapshot.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "modqa_export",
        "description": "Export QA report (json/html/csv) with optional require_fresh guard.",
        "inputSchema": {
            "type": "object",
            "required": ["output_path"],
            "properties": {
                "format": {"type": "string", "enum": ["json", "html", "csv"]},
                "output_path": {"type": "string"},
                "require_fresh": {"type": "boolean"},
            },
        },
    },
    {
        "name": "modqa_apply_patch",
        "description": "Apply a guarded single-record edit (checks read_only and expected_text).",
        "inputSchema": {
            "type": "object",
            "required": ["record_id", "after_text"],
            "properties": {
                "record_id": {"type": "string"},
                "after_text": {"type": "string"},
                "expected_text": {"type": "string"},
                "rule_id": {"type": "string"},
                "author": {"type": "string"},
                "recheck": {"type": "boolean"},
            },
        },
    },
    {
        "name": "modqa_undo",
        "description": "Undo a previously applied edit operation.",
        "inputSchema": {
            "type": "object",
            "properties": {"op_id": {"type": "string"}},
        },
    },
]

_TOOL_TO_METHOD: dict[str, str] = {
    "modqa_engine_info": "engine.info",
    "modqa_doctor": "engine.health",
    "modqa_project_open": "project.open",
    "modqa_check": "check.start",
    "modqa_issues": "issues.list",
    "modqa_context": "record.context",
    "modqa_review": "decision.save",
    "modqa_compare": "runs.compare",
    "modqa_preflight": "release.preflight",
    "modqa_export": "report.export",
    "modqa_apply_patch": "patch.apply",
    "modqa_undo": "history.undo",
}

_PATH_KEYS = ("xml_path", "project_dir", "bdd_path", "output_path", "report_path")


class _CaptureIO:
    def __init__(self) -> None:
        self._parts: list[str] = []

    def write(self, s: str) -> int:
        self._parts.append(s)
        return len(s)

    def flush(self) -> None:
        pass

    def getvalue(self) -> str:
        return "".join(self._parts)

    def clear(self) -> None:
        self._parts.clear()


class _EmptyIO:
    def readline(self) -> str:
        return ""

    def __iter__(self):
        return iter(())


class QaMcpStdioServer:
    """Thin JSON-RPC 2.0 MCP adapter wrapping ModQA WorkerServer in-process."""

    def __init__(
        self,
        *,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
        allowed_roots: list[Path] | None = None,
    ) -> None:
        self.stdin = stdin if stdin is not None else sys.stdin
        self.stdout = stdout if stdout is not None else sys.stdout
        self.stderr = stderr if stderr is not None else sys.stderr
        self.allowed_roots = [p.resolve() for p in (allowed_roots or [])]
        self._worker_out = _CaptureIO()
        self.worker = WorkerServer(
            stdin=_EmptyIO(),  # type: ignore[arg-type]
            stdout=self._worker_out,  # type: ignore[arg-type]
            stderr=self.stderr,
        )

    def _emit(self, payload: dict[str, Any]) -> None:
        self.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.stdout.flush()

    def _check_paths_allowed(self, args: dict[str, Any]) -> str | None:
        if not self.allowed_roots:
            return None
        for key in _PATH_KEYS:
            raw = args.get(key)
            if not raw:
                continue
            resolved = Path(str(raw)).resolve()
            if not any(resolved == root or root in resolved.parents for root in self.allowed_roots):
                return f"path outside allowed_roots for '{key}': {resolved}"
        return None

    def _call_worker(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._worker_out.clear()
        self.worker.handle_line(json.dumps({"request_id": "mcp", "method": method, "params": params}, ensure_ascii=False))
        lines = [ln.strip() for ln in self._worker_out.getvalue().splitlines() if ln.strip()]
        for ln in reversed(lines):
            try:
                obj = json.loads(ln)
            except ValueError:
                continue
            if isinstance(obj, dict) and obj.get("request_id") == "mcp":
                return obj
        return {"ok": False, "error": {"code": "internal_error", "message": "empty worker response"}}

    def handle_line(self, line: str) -> None:
        raw = line.strip()
        if not raw:
            return
        try:
            msg = json.loads(raw)
        except ValueError as exc:
            self._emit({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}})
            return
        if not isinstance(msg, dict):
            self._emit({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}})
            return

        msg_id = msg.get("id")
        method = str(msg.get("method") or "")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if msg_id is None:
            return

        if method == "initialize":
            self._emit({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                },
            })
            return

        if method == "ping":
            self._emit({"jsonrpc": "2.0", "id": msg_id, "result": {}})
            return

        if method == "tools/list":
            self._emit({"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}})
            return

        if method == "tools/call":
            name = str(params.get("name") or "")
            args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            w_method = _TOOL_TO_METHOD.get(name)
            if w_method is None:
                self._emit({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": f"Unknown tool: {name}"}})
                return

            path_err = self._check_paths_allowed(args)
            if path_err:
                self._emit({
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "isError": True,
                        "content": [{"type": "text", "text": json.dumps({"ok": False, "error": {"code": "forbidden_path", "message": path_err}}, ensure_ascii=False)}],
                    },
                })
                return

            resp = self._call_worker(w_method, args)
            if name == "modqa_doctor" and isinstance(resp, dict) and resp.get("ok"):
                import shutil
                res_body = resp.get("result")
                if isinstance(res_body, dict):
                    res_body.setdefault("client_connected", "unknown")
                    res_body.setdefault("session_verified", "unknown")
                    res_body.setdefault("java_available", shutil.which("java") is not None)
                    res_body.setdefault("note", "An external process cannot confirm tool visibility inside an active chat.")
            is_err = not bool(resp.get("ok", "error" not in resp))
            self._emit({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "isError": is_err,
                    "content": [{"type": "text", "text": json.dumps(resp, ensure_ascii=False)}],
                },
            })
            return

        self._emit({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})

    def run(self) -> int:
        try:
            for line in self.stdin:
                self.handle_line(line)
        finally:
            try:
                self.worker._project_close({})
            except Exception:
                pass
        return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    roots: list[Path] = []
    i = 0
    while i < len(args):
        if args[i] == "--allowed-root" and i + 1 < len(args):
            roots.append(Path(args[i + 1]))
            i += 2
            continue
        if args[i].startswith("--allowed-root="):
            roots.append(Path(args[i].split("=", 1)[1]))
        i += 1
    return QaMcpStdioServer(allowed_roots=roots).run()


if __name__ == "__main__":
    raise SystemExit(main())
