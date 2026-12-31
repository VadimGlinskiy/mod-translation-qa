"""Compact context-saving helpers for ModQA agents and MCP (QA-TOK-01..QA-TOK-06)."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any


# --- QA-TOK-01: Compact issue summary with explicit coverage ---
def summarize_compact(
    issues: list[dict[str, Any]],
    *,
    records_checked: int = 0,
    coverage_complete: bool = True,
) -> dict[str, Any]:
    by_sev: Counter[str] = Counter()
    by_analyzer: Counter[str] = Counter()
    by_rule: Counter[str] = Counter()
    for iss in issues:
        by_sev[str(iss.get("severity") or "info")] += 1
        by_analyzer[str(iss.get("analyzer") or "unknown")] += 1
        by_rule[str(iss.get("rule_id") or "unknown")] += 1
    return {
        "total": len(issues),
        "records_checked": records_checked,
        "coverage_complete": bool(coverage_complete),
        "clean": (len(issues) == 0) and bool(coverage_complete),
        "by_severity": dict(by_sev),
        "by_analyzer": dict(by_analyzer),
        "top_rules": [{"rule_id": r, "count": c} for r, c in by_rule.most_common(10)],
    }


# --- QA-TOK-02: Deterministic independent pagination ---
def paginate_sequence(items: list[Any], *, offset: int = 0, limit: int = 50) -> dict[str, Any]:
    total = len(items)
    off = max(0, int(offset))
    lim = max(1, min(500, int(limit)))
    page = items[off : off + lim]
    next_off = off + len(page)
    return {
        "items": page,
        "offset": off,
        "limit": lim,
        "total": total,
        "has_more": next_off < total,
        "next_offset": next_off if next_off < total else None,
    }


# --- QA-TOK-03: Budgeted evidence snippet ---
def compact_evidence(text: str, fragment: str = "", *, max_chars: int = 200) -> dict[str, Any]:
    full = str(text or "")
    if len(full) <= max_chars:
        return {"snippet": full, "truncated": False, "char_len": len(full)}
    frag = str(fragment or "").strip()
    pos = full.find(frag) if frag else -1
    if pos >= 0:
        start = max(0, pos - max_chars // 3)
        end = min(len(full), start + max_chars)
    else:
        start, end = 0, max_chars
    return {"snippet": full[start:end], "truncated": True, "char_len": len(full)}


# --- QA-TOK-04: Homogeneous defect grouping ---
def group_homogeneous_defects(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for iss in issues:
        key = (
            str(iss.get("analyzer") or ""),
            str(iss.get("rule_id") or ""),
            str(iss.get("suggestion") or ""),
        )
        groups[key].append(iss)
    out = []
    for (analyzer, rule_id, suggestion), items in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        out.append({
            "group_id": f"{analyzer}.{rule_id}:{hash(suggestion) & 0xFFFF:04x}",
            "analyzer": analyzer,
            "rule_id": rule_id,
            "suggestion": suggestion,
            "count": len(items),
            "sample_ids": [str(x.get("record_id") or "") for x in items[:3]],
        })
    return out


# --- QA-TOK-05: Incremental recheck delta ---
def summarize_recheck_delta(
    before_keys: set[str],
    after_keys: set[str],
    *,
    rechecked_count: int,
    skipped_analyzers: list[str] | tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        "rechecked_count": int(rechecked_count),
        "new": sorted(after_keys - before_keys),
        "resolved": sorted(before_keys - after_keys),
        "remaining": sorted(before_keys & after_keys),
        "skipped_analyzers": list(skipped_analyzers),
    }


# --- QA-TOK-06: QA traffic metrics (no game text) ---
def summarize_qa_traffic(events: list[dict[str, Any]]) -> dict[str, Any]:
    total_calls = len(events)
    req_bytes = sum(int(e.get("request_bytes") or 0) for e in events)
    resp_bytes = sum(int(e.get("response_bytes") or 0) for e in events)
    return {
        "total_calls": total_calls,
        "total_request_bytes": req_bytes,
        "total_response_bytes": resp_bytes,
    }
