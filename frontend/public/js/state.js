import { advanceStage } from "./stages.js";

export function initialState() {
  return { sessionId: null, messages: [], stage: null, status: "idle", error: null, nextId: 1 };
}

const withMessage = (state, role, text) => ({
  ...state,
  messages: [...state.messages, { id: state.nextId, role, text }],
  nextId: state.nextId + 1,
});

export function reducer(state, action) {
  switch (action.type) {
    case "SEND_STARTED":
      return { ...withMessage(state, "user", action.text), status: "sending", error: null };
    case "RETRY_STARTED":
      return { ...state, status: "sending", error: null };
    case "REPLY_RECEIVED":
      return {
        ...withMessage(state, "assistant", action.reply),
        sessionId: action.sessionId,
        stage: advanceStage(state.stage, action.succeededTools),
        status: "idle",
        error: null,
      };
    case "SEND_FAILED":
      return { ...state, status: "idle", error: { kind: action.kind, message: action.message } };
    case "HYDRATE":
      return { ...initialState(), ...action.saved };
    case "RESET":
      return initialState();
    default:
      return state;
  }
}

export function createStore(initial = initialState()) {
  let state = initial;
  const listeners = new Set();
  return {
    getState: () => state,
    dispatch(action) {
      state = reducer(state, action);
      listeners.forEach((fn) => fn(state));
    },
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };
}