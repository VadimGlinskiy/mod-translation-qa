// Centralized ModQA Desktop state container (AUD-16 / AUD-18)
// Loaded before app.js via standard <script> so vanilla Tauri assets need no bundler.
window.ModQAState = {
  create() {
    let seq = 0;
    return {
      project: {
        sourcePath: "",
        xmlPath: "",
        profileId: "skyrim",
        mode: "copy",
        knownSha: "",
        revision: 0,
        stale: false,
        opened: false,
        switching: false,
        token: 0,
      },
      run: { runId: "", projectToken: 0, status: "idle", active: false, paused: false, totalSignals: 0 },
      filters: { severity: "", query: "", groupByRecord: true, showOnlyDeferred: false, pageOffset: 0 },
      sets: { resolvedIds: new Set(), selectedIds: new Set(), deferredIds: new Set(), dirtyIds: new Set() },
      drafts: new Map(),
      bulk: { previewSha: "", previewId: "", lastOpId: "", matchedTotal: 0, excludedIds: new Set() },
      nextToken() {
        return ++seq;
      },
      isCurrentProject(tok) {
        return tok === this.project.token && this.project.opened && !this.project.switching;
      },
      isCurrentProjectSwitch(tok) {
        return tok === this.project.token && this.project.switching;
      },
      resetForProject(xmlPath, profileId, options = {}) {
        this.project.sourcePath = options.sourcePath || xmlPath || "";
        this.project.xmlPath = options.targetPath || xmlPath || "";
        this.project.profileId = profileId || "skyrim";
        this.project.mode = options.mode || "copy";
        this.project.knownSha = options.knownSha || "";
        this.project.revision = 0;
        this.project.stale = false;
        this.project.opened = options.opened !== false;
        this.project.switching = false;
        this.project.token = ++seq;
        this.run.runId = options.runId || "";
        this.run.projectToken = this.project.token;
        this.run.status = options.runStatus || "opened";
        this.run.active = false;
        this.run.paused = false;
        this.run.totalSignals = Number(options.totalSignals || 0);
        this.sets.resolvedIds.clear();
        this.sets.selectedIds.clear();
        this.sets.deferredIds.clear();
        this.sets.dirtyIds.clear();
        this.drafts.clear();
        this.filters.pageOffset = 0;
        this.filters.severity = "";
        this.filters.query = "";
        this.filters.showOnlyDeferred = false;
        this.bulk.previewSha = "";
        this.bulk.previewId = "";
        this.bulk.lastOpId = "";
        this.bulk.matchedTotal = 0;
        this.bulk.excludedIds.clear();
        return this.project.token;
      },
      openProject(info = {}, expectedSwitchToken = null) {
        if (expectedSwitchToken !== null && !this.isCurrentProjectSwitch(expectedSwitchToken)) return null;
        return this.resetForProject(info.targetPath || "", info.profileId || "skyrim", info);
      },
      beginProjectSwitch() {
        this.project.token = ++seq;
        this.project.switching = true;
        this.project.opened = false;
        this.run.projectToken = this.project.token;
        this.run.status = "opening";
        this.run.active = false;
        this.run.paused = false;
        return this.project.token;
      },
      failProjectSwitch(token, _message = "") {
        if (token !== this.project.token) return false;
        this.project.switching = false;
        this.project.opened = false;
        this.run.status = "open_failed";
        this.run.active = false;
        return true;
      },
      beginRun(token) {
        if (token !== this.project.token || !this.project.opened || this.project.switching) return false;
        this.run.projectToken = token;
        this.run.status = "checking";
        this.run.active = true;
        this.run.paused = false;
        this.run.runId = "";
        this.run.totalSignals = 0;
        return true;
      },
      completeRun(token, { runId = "", totalSignals = 0 } = {}) {
        if (token !== this.project.token || token !== this.run.projectToken || !this.project.opened) return false;
        this.run.status = "checked";
        this.run.active = false;
        this.run.paused = false;
        this.run.runId = runId;
        this.run.totalSignals = Number(totalSignals || 0);
        return true;
      },
      completeImport(token, { runId = "", totalSignals = 0 } = {}) {
        if (token !== this.project.token || !this.project.opened) return false;
        this.run.projectToken = token;
        this.run.status = "imported";
        this.run.active = false;
        this.run.runId = runId;
        this.run.totalSignals = Number(totalSignals || 0);
        return true;
      },
      failRun(token) {
        if (token !== this.project.token || token !== this.run.projectToken) return false;
        this.run.status = "failed";
        this.run.active = false;
        return true;
      },
      cancelRun(token) {
        if (token !== this.project.token || token !== this.run.projectToken) return false;
        this.run.status = "cancelled";
        this.run.active = false;
        this.run.paused = false;
        this.run.runId = "";
        this.run.totalSignals = 0;
        return true;
      },
      setKnownSha(token, knownSha) {
        if (token !== this.project.token || !this.project.opened) return false;
        this.project.knownSha = String(knownSha || "");
        this.project.stale = false;
        this.run.status = "stale";
        this.run.active = false;
        this.run.paused = false;
        this.run.runId = "";
        this.run.totalSignals = 0;
        return true;
      },
      markStale(token) {
        if (token !== this.project.token || !this.project.opened) return false;
        this.project.stale = true;
        this.run.status = "stale";
        return true;
      },
      markWorkerRestarted() {
        this.project.token = ++seq;
        this.project.opened = false;
        this.project.switching = false;
        this.run.projectToken = this.project.token;
        this.run.status = "worker_lost";
        this.run.active = false;
        this.run.paused = false;
        this.run.runId = "";
        this.run.totalSignals = 0;
        this.bulk.previewSha = "";
        this.bulk.previewId = "";
        this.bulk.lastOpId = "";
        this.bulk.matchedTotal = 0;
        this.bulk.excludedIds.clear();
        return this.project.token;
      },
      canWrite(token = this.project.token) {
        return token === this.project.token && this.project.opened && !this.project.switching && !this.project.stale && this.project.mode !== "readonly";
      },
      canExport(token = this.project.token) {
        return token === this.project.token && this.project.opened && !this.project.switching && !this.project.stale && ["checked", "imported"].includes(this.run.status);
      },
      canCancelRun(token = this.project.token) {
        return token === this.project.token && this.project.opened && this.run.projectToken === token && this.run.active;
      },
    };
  },
};
