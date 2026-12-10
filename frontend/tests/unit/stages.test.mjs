import test from "node:test";
import assert from "node:assert/strict";
import { advanceStage, STAGES } from "../../public/js/stages.js";

test("starts empty and reaches the first phase on a knowledge tool", () => {
  assert.equal(advanceStage(null, []), null);
  assert.equal(advanceStage(null, ["search_knowledge"]), "find");
  assert.equal(advanceStage(null, ["list_services"]), "find");
});
test("each action tool maps to its phase", () => {
  assert.equal(advanceStage(null, ["estimate_scope"]), "estimate");
  assert.equal(advanceStage(null, ["capture_lead"]), "lead");
  assert.equal(advanceStage(null, ["request_consultation"]), "consult");
});
test("phase never moves backwards", () => {
  assert.equal(advanceStage("lead", ["search_knowledge"]), "lead");
  assert.equal(advanceStage("consult", ["list_services", "estimate_scope"]), "consult");
});
test("furthest tool in one turn wins", () => {
  assert.equal(advanceStage("find", ["get_current_datetime", "capture_lead", "request_consultation"]), "consult");
});
test("unknown tools and bad input are ignored", () => {
  assert.equal(advanceStage(null, ["get_current_datetime", "made_up"]), null);
  assert.equal(advanceStage("find", ["made_up"]), "find");
  assert.equal(advanceStage("find", null), "find");
  assert.equal(advanceStage("bogus", undefined), null);
});
test("there are four phases in order", () => {
  assert.deepEqual(STAGES.map((s) => s.id), ["find", "estimate", "lead", "consult"]);
});