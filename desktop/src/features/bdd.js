// BDD status probe helper (AUD2-14 / AUD2-23)
window.ModQABdd = {
  _PROFILE_PATTERNS: [
    ["fallout4", /fallout[ _-]?4|\bfo4\b/i],
    ["fallout3", /fallout[ _-]?3|\bfo3\b/i],
    ["vegas", /new[ _-]?vegas|fallout[ _-]?nv|\bfnv\b/i],
    ["oblivion", /oblivion/i],
    ["morrowind", /morrowind/i],
    ["skyrim", /skyrim/i],
  ],
  detectMismatch(bddPath, profileId) {
    const bp = String(bddPath || "");
    const prof = String(profileId || "").toLowerCase();
    if (!bp || !prof) return null;
    for (const [id, re] of this._PROFILE_PATTERNS) {
      if (re.test(bp) && id !== prof) return id;
    }
    return null;
  },
  shortName(bddPath) {
    const bp = String(bddPath || "").trim();
    if (!bp) return "";
    return bp.split(/[\\/]/).pop() || bp;
  },
  setBadge(el, text, cls = "", title = "") {
    if (!el) return;
    if (!text) {
      el.hidden = true;
      el.title = "";
      return;
    }
    el.hidden = false;
    el.className = cls ? `chip ${cls}` : "chip";
    el.textContent = text;
    el.title = title;
  },
  async probe({ bddPath, profileId, hasProject, badgeEl, inputEl, workerCall }) {
    const bp = String(bddPath || "").trim();
    if (inputEl) inputEl.title = bp;
    if (!bp) {
      this.setBadge(badgeEl, "");
      return;
    }
    const name = this.shortName(bp);
    const mismatch = this.detectMismatch(bp, profileId);
    if (mismatch) {
      this.setBadge(
        badgeEl,
        `⚠ BDD: ${mismatch}`,
        "warn",
        `Путь похож на профиль «${mismatch}», а выбран «${profileId}».\n${bp}`
      );
      return;
    }
    if (!hasProject) {
      this.setBadge(badgeEl, `BDD: ${name}`, "info", bp);
      return;
    }
    try {
      const r = await workerCall("context.discover", { bdd_path: bp });
      if (!r?.ok) {
        this.setBadge(badgeEl, `BDD: ${r?.error?.message || "ошибка"}`, "err", bp);
        return;
      }
      const n = Number(r.result?.reference_pairs_count || 0);
      const warns = r.result?.warnings || [];
      if (n > 0) this.setBadge(badgeEl, `BDD: ${n} пар`, "ok", `${name} · ${bp}`);
      else if (warns.length) this.setBadge(badgeEl, `BDD: ${warns[0]}`, "warn", bp);
      else this.setBadge(badgeEl, `BDD: 0 пар`, "warn", `${name} · ${bp}`);
    } catch {
      this.setBadge(badgeEl, "BDD: ошибка чтения", "err", bp);
    }
  },
};
