import { ChatApi } from "./api.js";
import { CONFIG } from "./config.js";
import { createController } from "./controller.js";
import { clearState, loadState, saveState } from "./persist.js";
import { createStore, initialState } from "./state.js";
import { mountChat } from "./view.js";

function sessionStorageOrNull() {
  try { return window.sessionStorage; } catch { return null; }     // can throw when storage is blocked
}

const storage = sessionStorageOrNull();
const saved = storage ? loadState(storage, CONFIG) : null;
const store = createStore(saved ? { ...initialState(), ...saved } : initialState());
const api = new ChatApi({ baseUrl: CONFIG.apiBase, timeoutMs: CONFIG.requestTimeoutMs });
const controller = createController({ store, api, config: CONFIG });

if (storage) {
  store.subscribe((state) => {
    if (state.messages.length === 0) clearState(storage, CONFIG); else saveState(storage, state, CONFIG);
  });
}

mountChat(document.getElementById("app"), { config: CONFIG, store, controller });