// Everything a deployer might change lives here. Override from the host page with:
//   <script>window.SHELLSORT_CHAT_CONFIG = { apiBase: "https://api.example.com" }</script>
const DEFAULTS = {
  apiBase: "",                       // "" = same origin as this page
  requestTimeoutMs: 60000,           // free-tier models can be slow
  maxMessageLength: 2000,            // must match the backend's ChatRequest limit
  maxStoredMessages: 100,
  storageKey: "shellsort-chat-v1",
  privacyUrl: null,                  // set to the company's privacy policy URL before real use
  welcome:
    "Hi! I'm Shellsort's AI assistant. Ask me about our services, get a sample estimate, " +
    "or request a follow-up from the team.",
  notice:
    "Your contact details are recorded only if you agree in the chat. " +
    "Estimates are samples, not quotations.",
  starters: [
    "What services do you offer?",
    "I need a rough cost estimate for a mobile app",
    "I'd like to talk to your team",
  ],
};

export function buildConfig(overrides = globalThis.SHELLSORT_CHAT_CONFIG ?? {}) {
  return Object.freeze({ ...DEFAULTS, ...overrides });
}

export const CONFIG = buildConfig();
