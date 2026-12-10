import test from "node:test";
import assert from "node:assert/strict";
import { buildConfig } from "../../public/js/config.js";
import { ChatApiError } from "../../public/js/api.js";
import { createController } from "../../public/js/controller.js";
import { createStore } from "../../public/js/state.js";

const config = buildConfig({ maxMessageLength: 20 });
const tick = () => new Promise((r) => setTimeout(r, 0));
function rig(sendImpl) {
  const calls = [];
  const api = { send: async (sid, msg) => { calls.push([sid, msg]); return sendImpl(calls.length); } };
  const store = createStore();
  return { store, calls, ctl: createController({ store, api, config }) };
}
const reply = (text, tools = [], okFor = () => true) => ({ sessionId: "S1", reply: text, toolsUsed: tools,
  actions: tools.map((tool) => ({ tool, ok: okFor(tool) })) });

test("a valid message is sent, trimmed, and the reply is stored", async () => {
  const { store, calls, ctl } = rig(() => reply("hello", ["list_services"]));
  assert.equal(ctl.send("  hi  "), true);
  assert.equal(store.getState().status, "sending");
  await tick();
  assert.deepEqual(calls, [[null, "hi"]]);
  assert.equal(store.getState().messages.at(-1).text, "hello");
  assert.equal(store.getState().stage, "find");
});
test("the session id from the first reply is reused for the next message", async () => {
  const { calls, ctl } = rig(() => reply("ok"));
  ctl.send("one"); await tick(); ctl.send("two"); await tick();
  assert.deepEqual(calls.map((c) => c[0]), [null, "S1"]);
});
test("empty, whitespace-only and over-long messages are refused", () => {
  const { store, ctl } = rig(() => reply("x"));
  assert.equal(ctl.send(""), false);
  assert.equal(ctl.send("   \n "), false);
  assert.equal(ctl.send("x".repeat(21)), false);
  assert.equal(ctl.send(null), false);
  assert.equal(store.getState().messages.length, 0);
});
test("a second message while one is in flight is ignored", async () => {
  const { calls, ctl } = rig(() => reply("x"));
  assert.equal(ctl.send("first"), true);
  assert.equal(ctl.send("second"), false);
  await tick();
  assert.equal(calls.length, 1);
});
test("failure shows an error; retry re-sends the same text once, without a duplicate bubble", async () => {
  const { store, calls, ctl } = rig((n) => { if (n === 1) throw new ChatApiError("busy", 503); return reply("recovered"); });
  ctl.send("hello"); await tick();
  assert.equal(store.getState().error.kind, "busy");
  assert.equal(ctl.retry(), true); await tick();
  assert.deepEqual(calls.map((c) => c[1]), ["hello", "hello"]);
  assert.equal(store.getState().messages.filter((m) => m.role === "user").length, 1);
  assert.equal(store.getState().messages.at(-1).text, "recovered");
  assert.equal(store.getState().error, null);
});
test("retry does nothing when there is no error", () => {
  const { ctl } = rig(() => reply("x"));
  assert.equal(ctl.retry(), false);
});
test("an unexpected exception type still becomes a visible error, not a crash", async () => {
  const { store, ctl } = rig(() => { throw new Error("boom"); });
  ctl.send("hi"); await tick();
  assert.equal(store.getState().status, "idle");
  assert.ok(store.getState().error);
});
test("reset clears everything", async () => {
  const { store, ctl } = rig(() => reply("x", ["capture_lead"]));
  ctl.send("hi"); await tick(); ctl.reset();
  assert.equal(store.getState().messages.length, 0);
  assert.equal(store.getState().sessionId, null);
  assert.equal(store.getState().stage, null);
});
test("only tools that SUCCEEDED move the phase bar", async () => {
  const { store, ctl } = rig(() => reply("nothing saved", ["capture_lead"], () => false));
  ctl.send("hi"); await tick();
  assert.equal(store.getState().stage, null);
});
test("a failed call does not pull back a phase already reached", async () => {
  const { store, ctl } = rig((n) => n === 1 ? reply("a", ["estimate_scope"]) : reply("b", ["capture_lead"], () => false));
  ctl.send("one"); await tick(); ctl.send("two"); await tick();
  assert.equal(store.getState().stage, "estimate");
});
