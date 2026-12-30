(function (global) {
  "use strict";

  function create({ state, projectCall, onChange, setTimeoutFn = setTimeout, clearTimeoutFn = clearTimeout } = {}) {
    let revision = 0;
    const timers = new Map();

    function get(recordId) {
      return state?.drafts.get(recordId) || null;
    }

    function nextRevision() {
      return ++revision;
    }

    function put(recordId, draft) {
      if (!recordId || !draft || typeof draft.draft_text !== "string") return false;
      state.drafts.set(recordId, draft);
      if (draft.draft_text === draft.base_text) state.sets.dirtyIds.delete(recordId);
      else state.sets.dirtyIds.add(recordId);
      onChange?.();
      return true;
    }

    function remove(recordId) {
      cancel(recordId);
      state.drafts.delete(recordId);
      state.sets.dirtyIds.delete(recordId);
      onChange?.();
    }

    function cancel(recordId) {
      const timer = timers.get(recordId);
      if (timer !== undefined) clearTimeoutFn(timer);
      timers.delete(recordId);
    }

    function schedule(recordId, callback, delayMs = 350) {
      cancel(recordId);
      const timer = setTimeoutFn(() => {
        timers.delete(recordId);
        Promise.resolve().then(callback).catch(() => {});
      }, delayMs);
      timers.set(recordId, timer);
    }

    function clearTimers() {
      for (const timer of timers.values()) clearTimeoutFn(timer);
      timers.clear();
    }

    async function saveAll(token) {
      if (!state?.sets?.dirtyIds?.size) return true;
      if (!state.isCurrentProject(token)) return false;
      for (const recordId of [...state.sets.dirtyIds]) {
        const draft = get(recordId);
        if (!draft || typeof draft.draft_text !== "string") continue;
        cancel(recordId);
        const saved = await projectCall("draft.save", {
          record_id: recordId,
          base_text: draft.base_text || "",
          draft_text: draft.draft_text,
          revision: draft.revision || 0,
        }, token);
        if (!saved?.ok || !state.isCurrentProject(token)) return false;
      }
      return state.isCurrentProject(token);
    }

    return { get, nextRevision, put, remove, cancel, schedule, clearTimers, saveAll };
  }

  global.ModQADrafts = { create };
})(window);
