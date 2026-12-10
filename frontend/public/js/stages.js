export const STAGES = Object.freeze([
  { id: "find", label: "Find a service" },
  { id: "estimate", label: "Sample estimate" },
  { id: "lead", label: "Share details" },
  { id: "consult", label: "Request a call" },
]);

const TOOL_TO_STAGE = Object.freeze({
  list_services: "find",
  search_knowledge: "find",
  estimate_scope: "estimate",
  capture_lead: "lead",
  request_consultation: "consult",
});

export function stageIndex(id) {
  return STAGES.findIndex((s) => s.id === id);
}

/** Furthest phase reached so far. Unknown tools (e.g. get_current_datetime) never move it. */
export function advanceStage(currentId, toolsUsed) {
  let best = stageIndex(currentId);
  for (const tool of Array.isArray(toolsUsed) ? toolsUsed : []) {
    const idx = stageIndex(TOOL_TO_STAGE[tool]);
    if (idx > best) best = idx;
  }
  return best < 0 ? null : STAGES[best].id;
}