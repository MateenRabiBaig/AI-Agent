import { stageIndex } from "./stages.js";

// Stored in sessionStorage: survives a reload but is wiped when the tab closes (the chat can contain
// contact details). Storage content is never trusted: it is validated on the way back in.
function validMessages(raw, config) {
  if (!Array.isArray(raw)) return null;
  const clean = [];
  for (const m of raw.slice(-config.maxStoredMessages)) {
    if (!m || (m.role !== "user" && m.role !== "assistant") || typeof m.text !== "string") return null;
    clean.push({ role: m.role, text: m.text.slice(0, 20000) });
  }
  return clean;
}

export function loadState(storage, config) {
  try {
    const parsed = JSON.parse(storage.getItem(config.storageKey) ?? "null");
    if (!parsed || typeof parsed !== "object") return null;
    const messages = validMessages(parsed.messages, config);
    const sessionId = typeof parsed.sessionId === "string" && parsed.sessionId.length <= 64 ? parsed.sessionId : null;
    if (!messages || (messages.length > 0 && !sessionId)) return null;
    return {
      sessionId,
      messages: messages.map((m, i) => ({ id: i + 1, ...m })),
      nextId: messages.length + 1,
      stage: stageIndex(parsed.stage) >= 0 ? parsed.stage : null,
    };
  } catch {
    return null;
  }
}

export function saveState(storage, state, config) {
  try {
    if (state.messages.length === 0) { storage.removeItem(config.storageKey); return; }
    storage.setItem(config.storageKey, JSON.stringify({
      sessionId: state.sessionId,
      stage: state.stage,
      messages: state.messages.slice(-config.maxStoredMessages).map(({ role, text }) => ({ role, text })),
    }));
  } catch {
    /* storage full or blocked: the chat still works, it just won't survive a reload */
  }
}

export function clearState(storage, config) {
  try { storage.removeItem(config.storageKey); } catch { /* ignore */ }
}