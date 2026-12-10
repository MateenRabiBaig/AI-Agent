// DOM layer. Rule: content is only ever added as text nodes (never innerHTML), so model output
// cannot inject markup or script.
import { STAGES, stageIndex } from "./stages.js";
import { tokenize } from "./text.js";

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value == null || value === false) continue;
    if (key === "class") el.className = value;
    else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat()) if (child != null) el.append(child);   // strings become Text nodes
  return el;
}

function renderBody(text) {
  const body = h("div", { class: "msg__body" });
  for (const seg of tokenize(text)) {
    body.append(seg.type === "link"
      ? h("a", { href: seg.href, target: "_blank", rel: "noopener noreferrer" }, seg.text)
      : seg.text);
  }
  return body;
}

function assistantAvatar() {
  return h("span", { class: "msg__avatar", "aria-hidden": "true" });
}

export function mountChat(root, { config, store, controller }) {
  // ---- static skeleton ----
  const stageItems = STAGES.map((s, i) =>
    h("li", { class: "stages__item", "data-stage": s.id },
      h("span", { class: "stages__num", "aria-hidden": "true" }, String(i + 1)),
      h("span", { class: "stages__label" }, s.label)));
  const stageList = h("ol", { class: "stages", "aria-label": "Conversation phase" }, stageItems);

  const resetBtn = h("button", { type: "button", class: "btn btn--ghost", id: "reset", onclick: () => controller.reset() },
    "New chat");
  const header = h("header", { class: "chat__header" },
    h("div", { class: "brand" },
      h("img", { class: "brand__mark", src: "brand-icon.png", alt: "" }),
      h("div", {},
        h("h1", { class: "brand__title" }, "Shellsort AI Assistant"),
        h("p", { class: "brand__sub" }, "Explore Shellsort’s services and plan your next project"))),
    resetBtn);

  const log = h("div", { class: "log", id: "log", role: "log", "aria-live": "polite", "aria-relevant": "additions",
                         tabindex: "0", "aria-label": "Conversation" });
  const errorBox = h("div", { class: "error", role: "alert", hidden: true });

  const textarea = h("textarea", { id: "message", class: "composer__input", rows: "1", name: "message",
    maxlength: String(config.maxMessageLength), placeholder: "Ask about our services…",
    "aria-label": "Your message", autocomplete: "off" });
  const sendBtn = h("button", { type: "submit", class: "btn btn--primary", id: "send" }, "Send");
  const counter = h("span", { class: "composer__count", "aria-live": "polite" });
  const form = h("form", { class: "composer", id: "composer", novalidate: true },
    h("div", { class: "composer__row" }, textarea, sendBtn), counter);

  const notice = h("p", { class: "notice" }, config.notice,
    config.privacyUrl ? [" ", h("a", { href: config.privacyUrl, target: "_blank", rel: "noopener noreferrer" }, "Privacy policy")] : null);

  root.replaceChildren(header, stageList, log, errorBox, form, notice);

  // ---- behaviour ----
  const autosize = () => { textarea.style.height = "auto"; textarea.style.height = `${Math.min(textarea.scrollHeight, 160)}px`; };
  const submit = () => {
    if (controller.send(textarea.value)) { textarea.value = ""; autosize(); updateCounter(); }
  };
  const updateCounter = () => {
    const n = textarea.value.length;
    counter.textContent = n > config.maxMessageLength * 0.85 ? `${n} / ${config.maxMessageLength}` : "";
  };
  form.addEventListener("submit", (e) => { e.preventDefault(); submit(); });
  textarea.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
  });
  textarea.addEventListener("input", () => { autosize(); updateCounter(); });

  // ---- keep the latest message in view ----
  // Anything that changes the log's height (error banner, a multi-line message growing the input, the phone
  // keyboard opening, a window resize) must not hide the newest message, unless the visitor scrolled up on purpose.
  // Scrolling is instant (no animation), so a scroll event always reflects where the visitor really is.
  let following = true;
  log.addEventListener("scroll", () => { following = log.scrollHeight - log.scrollTop - log.clientHeight < 48; });
  if (typeof ResizeObserver === "function") {
    new ResizeObserver(() => { if (following) log.scrollTop = log.scrollHeight; }).observe(log);
  }

  // ---- rendering ----
  let renderedCount = -1;
  function render(state) {
    const current = stageIndex(state.stage);
    stageList.classList.toggle("stages--idle", current < 0);
    stageItems.forEach((li, i) => {
      li.classList.toggle("is-visited", i < current);
      li.classList.toggle("is-current", i === current);
      if (i === current) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
    });

    const needsRebuild = state.messages.length !== renderedCount || state.status === "sending" || log.dataset.sending === "1";
    if (needsRebuild) {
      const nodes = [];
      nodes.push(h("article", { class: "msg msg--assistant" },
        assistantAvatar(), h("span", { class: "sr-only" }, "Assistant: "), renderBody(config.welcome)));
      if (state.messages.length === 0) {
        nodes.push(h("div", { class: "starters", role: "group", "aria-label": "Suggested questions" },
          config.starters.map((text) => h("button", { type: "button", class: "chip", onclick: () => controller.send(text) }, text))));
      }
      for (const m of state.messages) {
        nodes.push(h("article", { class: `msg msg--${m.role}` },
          m.role === "assistant" ? assistantAvatar() : null,
          h("span", { class: "sr-only" }, m.role === "user" ? "You: " : "Assistant: "), renderBody(m.text)));
      }
      if (state.status === "sending") {
        nodes.push(h("div", { class: "msg msg--assistant typing", role: "status", "aria-label": "Assistant is typing" },
          assistantAvatar(),
          h("div", { class: "typing__dots" }, h("span", { class: "dot" }), h("span", { class: "dot" }), h("span", { class: "dot" }))));
      }
      log.replaceChildren(...nodes);
      log.dataset.sending = state.status === "sending" ? "1" : "0";
      renderedCount = state.messages.length;
    }

    if (state.error) {
      errorBox.hidden = false;
      errorBox.replaceChildren(h("span", {}, state.error.message),
        h("button", { type: "button", class: "btn btn--small", onclick: () => controller.retry() }, "Try again"));
    } else {
      errorBox.hidden = true;
      errorBox.replaceChildren();
    }
    sendBtn.disabled = state.status === "sending";
    sendBtn.textContent = state.status === "sending" ? "Sending…" : "Send";
    root.setAttribute("aria-busy", state.status === "sending" ? "true" : "false");

    if (needsRebuild) { following = true; log.scrollTop = log.scrollHeight; }   // new content always scrolls into view
  }

  store.subscribe(render);
  render(store.getState());
  // Autofocus only where there is a physical keyboard: on phones it would open the keyboard over the welcome message.
  if (window.matchMedia("(pointer: fine)").matches) textarea.focus({ preventScroll: true });
}
