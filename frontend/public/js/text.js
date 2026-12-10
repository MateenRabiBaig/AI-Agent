// Turns plain reply text into safe segments. The view renders them with text nodes and <a> elements;
// no HTML is ever parsed, so markup in a reply is shown literally.
const TOKEN = new RegExp(
  [
    "(https?:\\/\\/[^\\s<>\"']+)",                                   // 1: full URL
    "(www\\.[A-Za-z0-9-]+(?:\\.[A-Za-z0-9-]+)+(?:\\/[^\\s<>\"']*)?)", // 2: www.example.com
    "([A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\\.[A-Za-z0-9-]+)*\\.[A-Za-z]{2,})", // 3: email
  ].join("|"),
  "gi",
);
const TRAILING_PUNCTUATION = /[.,;:!?)\]}]+$/;

export function safeHttpUrl(candidate) {
  try {
    const url = new URL(candidate);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}

function pushText(segments, text) {
  if (!text) return;
  const last = segments[segments.length - 1];
  if (last && last.type === "text") last.text += text;
  else segments.push({ type: "text", text });
}

export function tokenize(input) {
  const text = String(input ?? "");
  const segments = [];
  let cursor = 0;
  for (const match of text.matchAll(TOKEN)) {
    pushText(segments, text.slice(cursor, match.index));
    let raw = match[0];
    let trailing = "";
    if (!match[3]) {
      const t = raw.match(TRAILING_PUNCTUATION);
      if (t) { trailing = t[0]; raw = raw.slice(0, -trailing.length); }
    }
    let href = null;
    if (match[3]) href = `mailto:${raw}`;
    else href = safeHttpUrl(match[2] ? `https://${raw}` : raw);
    if (href) segments.push({ type: "link", text: raw, href });
    else pushText(segments, raw);
    pushText(segments, trailing);
    cursor = match.index + match[0].length;
  }
  pushText(segments, text.slice(cursor));
  return segments;
}