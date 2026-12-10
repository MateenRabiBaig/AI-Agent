import test from "node:test";
import assert from "node:assert/strict";
import { ChatApi, ChatApiError } from "../../public/js/api.js";

const ok = (body) => async () => ({ ok: true, status: 200, json: async () => body });
const status = (code) => async () => ({ ok: false, status: code, json: async () => ({}) });
const GOOD = { session_id: "abc", reply: "hi", tools_used: ["search_knowledge"] };

test("sends the right request and maps the response", async () => {
  let seen;
  const api = new ChatApi({ baseUrl: "http://x/", fetchImpl: async (url, init) => { seen = { url, init }; return ok(GOOD)(); } });
  const out = await api.send("sid", "hello");
  assert.equal(seen.url, "http://x/api/chat");
  assert.equal(seen.init.method, "POST");
  assert.deepEqual(JSON.parse(seen.init.body), { session_id: "sid", message: "hello" });
  assert.deepEqual(out, { sessionId: "abc", reply: "hi", toolsUsed: ["search_knowledge"],
                          actions: [{ tool: "search_knowledge", ok: true }] });
});
test("actions from the backend are passed through, including failed ones", async () => {
  const body = { ...GOOD, tools_used: ["capture_lead"], actions: [{ tool: "capture_lead", ok: false }] };
  const out = await new ChatApi({ fetchImpl: ok(body) }).send(null, "x");
  assert.deepEqual(out.actions, [{ tool: "capture_lead", ok: false }]);
});
test("malformed actions are rejected, not guessed at", async () => {
  for (const actions of ["no", [{ tool: "x" }], [{ tool: 1, ok: true }], [{ tool: "x", ok: "yes" }], [null], {}]) {
    await assert.rejects(new ChatApi({ fetchImpl: ok({ ...GOOD, actions }) }).send(null, "x"),
      (e) => e.kind === "bad_response", JSON.stringify(actions));
  }
});
test("first message sends session_id null", async () => {
  let body;
  await new ChatApi({ fetchImpl: async (_u, init) => { body = JSON.parse(init.body); return ok(GOOD)(); } }).send(null, "x");
  assert.equal(body.session_id, null);
});
for (const [code, kind] of [[503, "busy"], [429, "rate_limit"], [422, "rejected"], [413, "rejected"], [500, "server"], [502, "server"], [404, "server"]]) {
  test(`HTTP ${code} maps to '${kind}'`, async () => {
    await assert.rejects(new ChatApi({ fetchImpl: status(code) }).send(null, "x"),
      (e) => e instanceof ChatApiError && e.kind === kind && e.status === code && e.message.length > 5);
  });
}
test("network failure maps to 'network'", async () => {
  await assert.rejects(new ChatApi({ fetchImpl: async () => { throw new TypeError("Failed to fetch"); } }).send(null, "x"),
    (e) => e.kind === "network");
});
test("a hung request times out and is aborted", async () => {
  let aborted = false;
  const hang = (_u, { signal }) => new Promise((_, reject) => signal.addEventListener("abort", () => { aborted = true; reject(new DOMException("a", "AbortError")); }));
  await assert.rejects(new ChatApi({ fetchImpl: hang, timeoutMs: 20 }).send(null, "x"), (e) => e.kind === "timeout");
  assert.ok(aborted);
});
test("malformed success responses are rejected, not trusted", async () => {
  for (const body of [{}, { session_id: 1, reply: "x", tools_used: [] }, { session_id: "a", reply: null, tools_used: [] },
                      { session_id: "a", reply: "x", tools_used: "no" }, { session_id: "a", reply: "x", tools_used: [1] }, null]) {
    await assert.rejects(new ChatApi({ fetchImpl: ok(body) }).send(null, "x"), (e) => e.kind === "bad_response", JSON.stringify(body));
  }
  await assert.rejects(new ChatApi({ fetchImpl: async () => ({ ok: true, status: 200, json: async () => { throw new SyntaxError("x"); } }) }).send(null, "x"),
    (e) => e.kind === "bad_response");
});
