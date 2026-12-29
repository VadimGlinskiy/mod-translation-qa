// Display preferences feature: editor font size, wrap, and card density (AUD-16)
window.ModQAPrefs = {
  apply(edFontSel, edWrapCb, densitySel) {
    const fs = localStorage.getItem("modqa_ed_font") || "13px";
    const wrap = localStorage.getItem("modqa_ed_wrap") !== "0";
    const density = localStorage.getItem("modqa_density") || "comfortable";
    document.documentElement.style.setProperty("--ed-font-size", fs);
    document.documentElement.setAttribute("data-density", density);
    if (edFontSel) edFontSel.value = fs;
    if (edWrapCb) edWrapCb.checked = wrap;
    if (densitySel) densitySel.value = density;
    for (const ta of document.querySelectorAll(".ed-ta")) {
      ta.classList.toggle("nowrap", !wrap);
    }
  },
};
