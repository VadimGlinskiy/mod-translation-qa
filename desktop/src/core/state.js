// Centralized ModQA Desktop state container (AUD-16 / AUD-18)
// Loaded before app.js via standard <script> so vanilla Tauri assets need no bundler.
window.ModQAState = {
  create() {
    let seq = 0;
    return {
      project: { xmlPath: "", profileId: "skyrim", knownSha: "", revision: 0, stale: false, token: 0 },
      run: { runId: "", active: false, paused: false, totalSignals: 0 },
      filters: { severity: "", query: "", groupByRecord: true, showOnlyDeferred: false, pageOffset: 0 },
      sets: { resolvedIds: new Set(), selectedIds: new Set(), deferredIds: new Set(), dirtyIds: new Set() },
      drafts: new Map(),
      bulk: { previewSha: "", previewId: "", lastOpId: "", matchedTotal: 0, excludedIds: new Set() },
      nextToken() {
        return ++seq;
      },
      isCurrentProject(tok) {
        return tok === this.project.token;
      },
      resetForProject(xmlPath, profileId) {
        this.project.xmlPath = xmlPath || "";
        this.project.profileId = profileId || "skyrim";
        this.project.knownSha = "";
        this.project.revision = 0;
        this.project.stale = false;
        this.project.token = ++seq;
        this.sets.resolvedIds.clear();
        this.sets.selectedIds.clear();
        this.sets.deferredIds.clear();
        this.sets.dirtyIds.clear();
        this.drafts.clear();
        this.filters.pageOffset = 0;
        this.filters.severity = "";
        return this.project.token;
      },
    };
  },
};
