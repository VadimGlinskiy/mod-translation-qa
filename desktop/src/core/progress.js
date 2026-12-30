// Reset the transient check-progress UI after cancellation or Worker restart.
window.ModQAProgress = {
  clear({ bar, fill, text } = {}) {
    if (bar) bar.hidden = true;
    if (fill) {
      fill.classList.remove("indeterminate");
      fill.style.width = "0%";
    }
    if (text) text.textContent = "";
  },
};
