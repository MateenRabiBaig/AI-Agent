import test from "node:test";
import assert from "node:assert/strict";
import { safeHttpUrl, tokenize } from "../../public/js/text.js";

const links = (s) => tokenize(s).filter((x) => x.type === "link");

test("plain text is one text segment", () => {
  assert.deepEqual(tokenize("Hello there"), [{ type: "text", text: "Hello there" }]);
  assert.deepEqual(tokenize(""), []);
  assert.deepEqual(tokenize(null), []);
});
test("emails become mailto links", () => {
  assert.deepEqual(links("Write to contact@shellsorttechnologies.com today"),
    [{ type: "link", text: "contact@shellsorttechnologies.com", href: "mailto:contact@shellsorttechnologies.com" }]);
});
test("urls and www addresses become https links; trailing punctuation stays outside", () => {
  const segs = tokenize("See https://shellsorttechnologies.com/. Or www.example.com, thanks");
  assert.deepEqual(segs.filter((s) => s.type === "link").map((s) => s.href),
    ["https://shellsorttechnologies.com/", "https://www.example.com/"]);
  assert.equal(segs.map((s) => s.text).join(""), "See https://shellsorttechnologies.com/. Or www.example.com, thanks");
});
test("dangerous schemes are never linked", () => {
  for (const evil of ["javascript:alert(1)", "data:text/html,<script>1</script>", "vbscript:x", "JaVaScRiPt:alert(1)"]) {
    assert.deepEqual(links(evil), [], evil);
  }
});
test("html in text stays literal text", () => {
  const segs = tokenize('<img src=x onerror="alert(1)"> and <script>alert(2)</script>');
  assert.ok(segs.every((s) => s.type === "text"));
  assert.ok(segs[0].text.includes("<img src=x"));
});
test("a phone number is not mistaken for a link", () => {
  assert.deepEqual(links("Call 8904490441 now"), []);
});
test("round trip: segments always reassemble the original text", () => {
  const input = "Mail a@b.co, visit http://x.org/a?b=1&c=2). Done! www.test.in";
  assert.equal(tokenize(input).map((s) => s.text).join(""), input);
});

test("second line of defence: only http(s) URLs are ever accepted as hrefs", () => {
  for (const evil of ["javascript:alert(1)", "data:text/html,x", "vbscript:x", "file:///etc/passwd", "ftp://x.com", "not a url", ""]) {
    assert.equal(safeHttpUrl(evil), null, evil);
  }
  assert.equal(safeHttpUrl("https://shellsorttechnologies.com"), "https://shellsorttechnologies.com/");
  assert.equal(safeHttpUrl("http://example.org/a"), "http://example.org/a");
});