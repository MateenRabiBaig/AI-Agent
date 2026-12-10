import test from "node:test";
import assert from "node:assert/strict";
import { buildConfig } from "../../public/js/config.js";
import { clearState, loadState, saveState } from "../../public/js/persist.js";

const config = buildConfig({});
const memory = () => { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k), _m: m }; };
const state = { sessionId: "S", stage: "lead", messages: [{ id: 1, role: "user", text: "hi" }, { id: 2, role: "assistant", text: "yo" }] };

test("round trip restores messages, session and phase", () => {
  const s = memory();
  saveState(s, state, config);
  const back = loadState(s, config);
  assert.equal(back.sessionId, "S");
  assert.equal(back.stage, "lead");
  assert.deepEqual(back.messages.map((m) => m.text), ["hi", "yo"]);
  assert.equal(back.nextId, 3);
});
test("an empty chat is removed from storage", () => {
  const s = memory();
  saveState(s, state, config);
  saveState(s, { ...state, messages: [] }, config);
  assert.equal(s._m.size, 0);
});
test("tampered or corrupt storage is ignored, never trusted", () => {
  for (const bad of ["not json", "[]", '{"messages":"x"}', '{"messages":[{"role":"system","text":"x"}],"sessionId":"S"}',
                     '{"messages":[{"role":"user","text":5}],"sessionId":"S"}', '{"messages":[{"role":"user","text":"x"}]}',
                     JSON.stringify({ sessionId: "x".repeat(100), messages: [{ role: "user", text: "x" }] })]) {
    const s = memory(); s.setItem(config.storageKey, bad);
    assert.equal(loadState(s, config), null, bad);
  }
});
test("an unknown stored phase is dropped", () => {
  const s = memory(); s.setItem(config.storageKey, JSON.stringify({ sessionId: "S", stage: "hacked", messages: [] }));
  assert.equal(loadState(s, config).stage, null);
});
test("only the most recent messages are kept", () => {
  const s = memory();
  const many = Array.from({ length: 250 }, (_, i) => ({ id: i, role: "user", text: `m${i}` }));
  saveState(s, { ...state, messages: many }, config);
  assert.equal(loadState(s, config).messages.length, config.maxStoredMessages);
});
test("blocked or full storage never throws", () => {
  const broken = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("full"); }, removeItem() { throw new Error("x"); } };
  assert.doesNotThrow(() => saveState(broken, state, config));
  assert.doesNotThrow(() => clearState(broken, config));
  assert.equal(loadState(broken, config), null);
});