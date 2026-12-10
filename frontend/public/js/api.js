// The only module that talks to the network.
export class ChatApiError extends Error {
  /** @param {"network"|"timeout"|"busy"|"rate_limit"|"rejected"|"server"|"bad_response"} kind */
  constructor(kind, status = null) {
    super(friendlyMessage(kind));
    this.name = "ChatApiError";
    this.kind = kind;
    this.status = status;
  }
}

export function friendlyMessage(kind) {
  switch (kind) {
    case "timeout": return "The assistant took too long to answer.";
    case "network": return "Couldn't reach the assistant. Check your connection.";
    case "busy": return "The assistant is busy right now.";
    case "rate_limit": return "You're sending messages too quickly. Please wait a moment.";
    case "rejected": return "That message couldn't be sent. Try shortening it.";
    default: return "Something went wrong on our side.";
  }
}

function kindForStatus(status) {
  if (status === 503) return "busy";
  if (status === 429) return "rate_limit";
  if (status === 400 || status === 413 || status === 422) return "rejected";
  return "server";
}

export class ChatApi {
  constructor({ baseUrl = "", timeoutMs = 60000, fetchImpl = globalThis.fetch?.bind(globalThis) } = {}) {
    this._url = `${baseUrl.replace(/\/+$/, "")}/api/chat`;
    this._timeoutMs = timeoutMs;
    this._fetch = fetchImpl;
  }

  /** @returns {Promise<{sessionId: string, reply: string, toolsUsed: string[], actions: {tool: string, ok: boolean}[]}>} */
  async send(sessionId, message) {
    const controller = new AbortController();
    let timedOut = false;
    const timer = setTimeout(() => { timedOut = true; controller.abort(); }, this._timeoutMs);
    let response;
    try {
      response = await this._fetch(this._url, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ session_id: sessionId, message }),
        signal: controller.signal,
      });
    } catch {
      throw new ChatApiError(timedOut ? "timeout" : "network");
    } finally {
      clearTimeout(timer);
    }
    if (!response.ok) throw new ChatApiError(kindForStatus(response.status), response.status);

    let data;
    try {
      data = await response.json();
    } catch {
      throw new ChatApiError("bad_response", response.status);
    }
    const valid =
      data && typeof data.session_id === "string" && typeof data.reply === "string" &&
      Array.isArray(data.tools_used) && data.tools_used.every((t) => typeof t === "string");
    if (!valid) throw new ChatApiError("bad_response", response.status);

    // `actions` says whether each tool call achieved something. An older backend may not send it: then every
    // tool counts as having worked, which is the previous behaviour.
    let actions;
    if (data.actions === undefined) {
      actions = data.tools_used.map((tool) => ({ tool, ok: true }));
    } else if (Array.isArray(data.actions) && data.actions.every((a) => a && typeof a.tool === "string" && typeof a.ok === "boolean")) {
      actions = data.actions.map(({ tool, ok }) => ({ tool, ok }));
    } else {
      throw new ChatApiError("bad_response", response.status);
    }
    return { sessionId: data.session_id, reply: data.reply, toolsUsed: data.tools_used, actions };
  }
}