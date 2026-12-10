import test from "node:test";
import assert from "node:assert/strict";
import { createStore, initialState, reducer } from "../../public/js/state.js";

test("a sent message appears immediately and puts the chat in 'sending'", () => {
  const s = reducer(initialState(), { type: "SEND_STARTED", text: "hi" });
  assert.deepEqual(s.messages.map((m) => [m.role, m.text]), [["user", "hi"]]);
  assert.equal(s.status, "sending");
});
test("a reply is added, the session id and phase updated", () => {
  let s = reducer(initialState(), { type: "SEND_STARTED", text: "hi" });
  s = reducer(s, { type: "REPLY_RECEIVED", sessionId: "S1", reply: "hello", succeededTools: ["estimate_scope"] });
  assert.equal(s.messages.at(-1).text, "hello");
  assert.equal(s.sessionId, "S1");
  assert.equal(s.stage, "estimate");
  assert.equal(s.status, "idle");
});
test("message ids are unique and increasing", () => {
  let s = initialState();
  for (const t of ["a", "b", "c"]) s = reducer(s, { type: "SEND_STARTED", text: t });
  const ids = s.messages.map((m) => m.id);
  assert.deepEqual(ids, [...new Set(ids)].sort((a, b) => a - b));
});
test("a failure keeps the visitor's message and shows an error; retry clears it without a duplicate", () => {
  let s = reducer(initialState(), { type: "SEND_STARTED", text: "hi" });
  s = reducer(s, { type: "SEND_FAILED", kind: "busy", message: "busy" });
  assert.equal(s.status, "idle");
  assert.deepEqual(s.error, { kind: "busy", message: "busy" });
  assert.equal(s.messages.length, 1);
  s = reducer(s, { type: "RETRY_STARTED" });
  assert.equal(s.error, null);
  assert.equal(s.status, "sending");
  assert.equal(s.messages.length, 1);
});
test("reset returns to a clean slate", () => {
  let s = reducer(initialState(), { type: "SEND_STARTED", text: "hi" });
  s = reducer(s, { type: "REPLY_RECEIVED", sessionId: "S", reply: "x", succeededTools: ["capture_lead"] });
  assert.deepEqual(reducer(s, { type: "RESET" }), initialState());
});
test("the reducer never mutates its input", () => {
  const before = initialState();
  const frozen = Object.freeze({ ...before, messages: Object.freeze([]) });
  assert.doesNotThrow(() => reducer(frozen, { type: "SEND_STARTED", text: "x" }));
});
test("store notifies subscribers and supports unsubscribe", () => {
  const store = createStore();
  const seen = [];
  const off = store.subscribe((s) => seen.push(s.status));
  store.dispatch({ type: "SEND_STARTED", text: "x" });
  off();
  store.dispatch({ type: "RESET" });
  assert.deepEqual(seen, ["sending"]);
});
