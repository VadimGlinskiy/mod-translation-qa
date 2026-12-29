"""Persistent stdio JSON Lines worker for ModQA Desktop (Rust + Tauri 2)."""
from __future__ import annotations

from mod_translation_qa.worker.server import MAX_LINE_BYTES, PROTOCOL_VERSION, WorkerServer

__all__ = ["MAX_LINE_BYTES", "PROTOCOL_VERSION", "WorkerServer"]
