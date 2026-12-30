// Project manager / recent projects renderer (AUD2-14)
window.ModQARecent = {
  render(items, ctx) {
    const { recentBox, recentList, esc, onOpen, onRerun, onRelocate } = ctx;
    if (!recentBox || !recentList) return;
    if (!items || !items.length) {
      recentBox.hidden = true;
      return;
    }
    recentBox.hidden = false;
    recentList.innerHTML = "";
    for (const item of items) {
      const row = document.createElement("div");
      row.style.cssText = "display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--panel-alt)";
      row.title = item.xml_path;
      const name = item.xml_path.split(/[\\/]/).pop() || item.xml_path;
      const recChip = item.record_count ? `<span class="chip">${item.record_count} зап.</span>` : "";
      const covChip = item.coverage_pct ? `<span class="chip">${item.coverage_pct}%</span>` : "";
      const statusChip = item.last_status
        ? `<span class="chip ${item.last_status === "ready" ? "ok" : item.last_status === "blocked" ? "err" : "warn"}">${esc(item.last_status)}</span>`
        : "";
      row.innerHTML =
        `<strong style="color:var(--ink)">${esc(name)}</strong>` +
        `<span class="chip">${esc(item.profile_id)}</span>` +
        recChip +
        covChip +
        `<span class="chip">${item.issues_left} замеч.</span>` +
        statusChip +
        `<span style="font-size:12px;color:var(--muted)">${esc(item.last_opened)}</span>` +
        `<span class="spacer"></span>` +
        (item.exists
          ? `<button type="button" class="open-rec-btn">Продолжить</button><button type="button" class="rerun-rec-btn">Перепроверить</button>`
          : `<span class="chip err">Перемещён</span><button type="button" class="reloc-btn">Найти…</button>`);
      row.querySelector(".open-rec-btn")?.addEventListener("click", () => onOpen(item));
      row.querySelector(".rerun-rec-btn")?.addEventListener("click", () => onRerun(item));
      row.querySelector(".reloc-btn")?.addEventListener("click", () => onRelocate(item));
      recentList.appendChild(row);
    }
  },
};
