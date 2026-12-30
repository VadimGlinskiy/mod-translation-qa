// Terms search renderer (AUD2-14)
window.ModQATerms = {
  renderSearchResults(res, { termsList, termsInfo, esc, onJump }) {
    if (!termsList || !termsInfo) return;
    termsInfo.textContent = `Найдено: ${res.total}`;
    termsList.innerHTML = (res.items || []).map((it) =>
      `<div style="padding:4px 6px;border-bottom:1px solid var(--line);display:flex;gap:8px;align-items:baseline;flex-wrap:wrap">` +
      `<button type="button" class="term-jump-btn" data-rec="${esc(it.record_id)}" style="padding:1px 6px;font-size:11px"><code>${esc(it.record_id)}</code></button>` +
      `<span style="color:var(--muted)">${esc(it.original)}</span> → <span>${esc(it.translation)}</span></div>`
    ).join("") || `<div style="color:var(--muted)">Совпадений нет.</div>`;
    for (const btn of termsList.querySelectorAll(".term-jump-btn")) {
      btn.addEventListener("click", () => {
        const target = btn.getAttribute("data-rec");
        if (target && onJump) onJump(target);
      });
    }
  },
};
