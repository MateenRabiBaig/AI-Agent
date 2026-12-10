// Application logic with no DOM: validates input, calls the API, updates the store.
export function createController({ store, api, config }) {
  async function run(text) {
    try {
      const { sessionId, reply, actions } = await api.send(store.getState().sessionId, text);
      const succeededTools = actions.filter((a) => a.ok).map((a) => a.tool);     // a declined or failed call does not count
      store.dispatch({ type: "REPLY_RECEIVED", sessionId, reply, succeededTools });
    } catch (err) {
      store.dispatch({
        type: "SEND_FAILED",
        kind: err?.kind ?? "network",
        message: err?.message ?? "Something went wrong.",
      });
    }
  }

  return {
    /** Returns true if the message was accepted. */
    send(rawText) {
      const text = String(rawText ?? "").trim();
      if (!text || text.length > config.maxMessageLength) return false;
      if (store.getState().status === "sending") return false;      // one request at a time
      store.dispatch({ type: "SEND_STARTED", text });
      run(text);
      return true;
    },
    /** Re-sends the last visitor message after a failure, without showing it twice. */
    retry() {
      const state = store.getState();
      if (state.status === "sending" || !state.error) return false;
      const last = [...state.messages].reverse().find((m) => m.role === "user");
      if (!last) return false;
      store.dispatch({ type: "RETRY_STARTED" });
      run(last.text);
      return true;
    },
    reset() {
      store.dispatch({ type: "RESET" });
    },
  };
}