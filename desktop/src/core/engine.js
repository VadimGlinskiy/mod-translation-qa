// Thin Tauri IPC wrapper for worker calls (AUD-16)
window.ModQAEngine = {
  createClient(invoke) {
    return {
      async call(method, params = {}) {
        return await invoke("worker_call", { method, params });
      },
    };
  },
};
