// Text escaping, token highlighting, and word-level LCS diff helpers (AUD-16)
window.ModQAFormat = (() => {
  const TOKEN_RE = /(%[A-Za-z0-9_]+|%\d*\$?[dsf]|<[^>]+>|\[pagebreak\]|\\[nrt])/g;

  const esc = (s) => String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

  function highlightTokens(text) {
    return esc(text).replace(/(&lt;[^&]+&gt;|%[A-Za-z0-9_]+|%\d*\$?[dsf]|\[pagebreak\]|\\[nrt])/g, '<span class="hl-ins">$&</span>');
  }

  function missingTokens(orig, trad) {
    const srcTokens = [...new Set((String(orig || "").match(TOKEN_RE) || []))];
    return srcTokens.filter((t) => !String(trad || "").includes(t));
  }

  function diffTokensHtml(before, after) {
    const a = String(before || "").match(/(\s+|[^\s]+)/g) || [];
    const b = String(after || "").match(/(\s+|[^\s]+)/g) || [];
    if (a.length * b.length > 40000) {
      return `<span class="hl-del">${esc(before)}</span>\n<span class="hl-ins">${esc(after)}</span>`;
    }
    const m = a.length;
    const n = b.length;
    const dp = Array.from({ length: m + 1 }, () => new Uint16Array(n + 1));
    for (let i = m - 1; i >= 0; i--) {
      for (let j = n - 1; j >= 0; j--) {
        dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
      }
    }
    const out = [];
    let i = 0;
    let j = 0;
    while (i < m && j < n) {
      if (a[i] === b[j]) {
        out.push(esc(a[i]));
        i++;
        j++;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        out.push(`<span class="hl-del">${esc(a[i])}</span>`);
        i++;
      } else {
        out.push(`<span class="hl-ins">${esc(b[j])}</span>`);
        j++;
      }
    }
    while (i < m) out.push(`<span class="hl-del">${esc(a[i++])}</span>`);
    while (j < n) out.push(`<span class="hl-ins">${esc(b[j++])}</span>`);
    return out.join("");
  }

  return { esc, highlightTokens, missingTokens, diffTokensHtml };
})();
