"""Real-browser UI tests. Optional: needs `pip install playwright` and `playwright install chromium`.
Run from the frontend folder:   python tests/e2e/run.py [--shots DIR]
"""
import argparse
import sys
import traceback
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).parent))
import fake_server  # noqa: E402

results: list[tuple[str, bool, str]] = []


def case(fn):
    def runner(ctx):
        try:
            fn(ctx)
            results.append((fn.__name__, True, ""))
        except Exception:
            results.append((fn.__name__, False, traceback.format_exc(limit=3)))
    runner.__name__ = fn.__name__
    return runner


class Ctx:
    def __init__(self, browser, base, state, shots):
        self.browser, self.base, self.state, self.shots = browser, base, state, shots

    def page(self, **kw):
        context = self.browser.new_context(**kw)
        page = context.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: page.errors.append(f"console.{m.type}: {m.text}") if m.type in ("error", "warning") else None)
        self.state.requests.clear()
        page.goto(self.base + "/index.html")
        return page

    def send(self, page, text):
        page.fill("#message", text)
        page.click("#send")


def user_bubbles(page): return page.locator(".msg--user")
def bot_bubbles(page): return page.locator(".msg--assistant:not(.typing)")


@case
def test_initial_render(c):
    p = c.page()
    expect(p.locator("h1")).to_have_text("Shellsort AI Assistant")
    expect(p.locator(".stages__item")).to_have_count(4)
    expect(p.locator(".msg--assistant")).to_have_count(1)             # the welcome message
    expect(p.locator(".chip")).to_have_count(3)
    expect(p.locator("#message")).to_be_focused()
    expect(p.locator(".brand__sub")).to_have_text("Explore Shellsort’s services and plan your next project")
    expect(p.locator(".notice")).to_contain_text("Your contact details are recorded only if you agree in the chat.")
    expect(p.locator(".notice")).to_contain_text("Estimates are samples, not quotations.")
    assert p.get_attribute("#log", "role") == "log"
    assert not p.errors, p.errors


@case
def test_send_reply_and_session_continuity(c):
    p = c.page()
    c.send(p, "hello there")
    expect(user_bubbles(p)).to_have_count(1)
    expect(bot_bubbles(p).last).to_contain_text("You said: hello there")
    c.send(p, "second message")
    expect(bot_bubbles(p).last).to_contain_text("You said: second message")
    reqs = c.state.requests
    assert reqs[0]["session_id"] is None and reqs[1]["session_id"] == "sess-" + reqs[1]["session_id"].split("-")[1], reqs
    assert reqs[1]["session_id"] is not None
    expect(p.locator("#message")).to_have_value("")
    assert not p.errors, p.errors


@case
def test_typing_indicator_and_button_state_while_waiting(c):
    p = c.page()
    c.send(p, "slow please")
    expect(p.locator(".typing")).to_be_visible()
    expect(p.locator("#send")).to_be_disabled()
    expect(p.locator("#send")).to_have_text("Sending…")
    expect(p.locator(".typing")).to_have_count(0, timeout=5000)
    expect(p.locator("#send")).to_be_enabled()


@case
def test_double_submit_sends_once(c):
    p = c.page()
    p.fill("#message", "slow once")
    p.click("#send"); p.keyboard.press("Enter")
    p.evaluate("document.getElementById('composer').requestSubmit()")
    expect(bot_bubbles(p).last).to_contain_text("slow once", timeout=5000)
    assert len([r for r in c.state.requests if r["message"] == "slow once"]) == 1


@case
def test_enter_sends_and_shift_enter_adds_a_newline(c):
    p = c.page()
    p.fill("#message", "line one")
    p.press("#message", "Shift+Enter")
    p.type("#message", "line two")
    assert p.input_value("#message") == "line one\nline two"
    assert c.state.requests == []
    with p.expect_request(lambda request: request.method == "POST" and request.url == c.base + "/api/chat") as sent:
        p.press("#message", "Enter")
    expect(user_bubbles(p)).to_have_count(1)
    assert sent.value.post_data_json["message"] == "line one\nline two"


@case
def test_empty_and_whitespace_messages_are_not_sent(c):
    p = c.page()
    p.click("#send"); p.fill("#message", "   \n  "); p.click("#send")
    p.wait_for_timeout(200)
    assert c.state.requests == [] and user_bubbles(p).count() == 0


@case
def test_starter_chip_sends_and_disappears(c):
    p = c.page()
    p.click(".chip >> nth=0")
    expect(user_bubbles(p)).to_have_count(1)
    expect(p.locator(".chip")).to_have_count(0)
    assert c.state.requests[0]["message"] == "What services do you offer?"


@case
def test_stage_indicator_follows_tools_and_never_goes_back(c):
    p = c.page()
    c.send(p, "what do you do")
    expect(p.locator('[data-stage="find"]')).to_have_attribute("aria-current", "step")
    c.send(p, "give me an estimate")
    expect(p.locator('[data-stage="estimate"]')).to_have_attribute("aria-current", "step")
    expect(p.locator('[data-stage="find"]')).to_have_class("stages__item is-visited")
    c.send(p, "tell me more")                                          # knowledge tool again
    expect(p.locator('[data-stage="estimate"]')).to_have_attribute("aria-current", "step")
    assert p.locator('[aria-current="step"]').count() == 1


@case
def test_a_declined_save_does_not_light_up_the_share_details_phase(c):
    p = c.page()
    c.send(p, "declined please")
    expect(bot_bubbles(p).last).to_contain_text("nothing was saved")
    assert p.locator('[aria-current="step"]').count() == 0
    c.send(p, "now a real lead")
    expect(p.locator('[data-stage="lead"]')).to_have_attribute("aria-current", "step")


@case
def test_failure_shows_error_and_retry_recovers_without_duplicating(c):
    p = c.page()
    c.send(p, "flaky one")
    expect(p.locator(".error")).to_be_visible()
    expect(p.locator(".error")).to_contain_text("busy")
    expect(user_bubbles(p)).to_have_count(1)
    p.click(".error button")
    expect(bot_bubbles(p).last).to_contain_text("You said: flaky one")
    expect(p.locator(".error")).to_be_hidden()
    expect(user_bubbles(p)).to_have_count(1)
    assert [r["message"] for r in c.state.requests] == ["flaky one", "flaky one"]


@case
def test_each_error_kind_has_a_clear_message(c):
    p = c.page()
    c.send(p, "limit please")
    expect(p.locator(".error")).to_contain_text("too quickly")
    c.send(p, "garbage please")
    expect(p.locator(".error")).to_contain_text("went wrong")
    c.send(p, "busy please")
    expect(p.locator(".error")).to_contain_text("busy")
    assert not [e for e in p.errors if "pageerror" in e], p.errors


@case
def test_hostile_reply_is_shown_as_text_and_never_executed(c):
    p = c.page()
    c.send(p, "xss test")
    expect(bot_bubbles(p).last).to_contain_text("<script>window.__xss=2</script>")
    expect(bot_bubbles(p).last).to_contain_text('<img src=x onerror="window.__xss=1">')
    p.wait_for_timeout(300)
    assert p.evaluate("typeof window.__xss") == "undefined"
    assert p.locator("#log img, #log script, #log b").count() == 0
    assert not [e for e in p.errors if "pageerror" in e], p.errors


@case
def test_links_are_safe_and_dangerous_ones_are_not_links(c):
    p = c.page()
    c.send(p, "links test")
    last = bot_bubbles(p).last
    expect(last.locator('a[href^="mailto:contact@shellsorttechnologies.com"]')).to_have_count(1)
    web = last.locator('a[href="https://shellsorttechnologies.com/"]')
    expect(web).to_have_count(1)
    assert web.get_attribute("target") == "_blank" and "noopener" in web.get_attribute("rel")
    hrefs = p.eval_on_selector_all("#log a", "els => els.map(e => e.getAttribute('href'))")
    assert not any(h.lower().startswith("javascript") for h in hrefs), hrefs


@case
def test_reload_restores_conversation_and_session(c):
    p = c.page()
    c.send(p, "remember me")
    expect(bot_bubbles(p).last).to_contain_text("remember me")
    p.reload()
    expect(user_bubbles(p)).to_have_count(1)
    expect(bot_bubbles(p).last).to_contain_text("remember me")
    c.send(p, "after reload")
    expect(bot_bubbles(p).last).to_contain_text("after reload")
    first_reply_session = f"sess-{c.state.sessions}"     # the id the server issued for this conversation
    assert c.state.requests[0]["session_id"] is None
    assert c.state.requests[-1]["session_id"] == first_reply_session    # the reloaded page resumed it


@case
def test_new_chat_clears_everything(c):
    p = c.page()
    c.send(p, "give me an estimate")
    expect(p.locator('[data-stage="estimate"]')).to_have_attribute("aria-current", "step")
    p.click("#reset")
    expect(user_bubbles(p)).to_have_count(0)
    expect(p.locator(".chip")).to_have_count(3)
    assert p.locator('[aria-current="step"]').count() == 0
    assert p.evaluate("sessionStorage.length") == 0
    c.state.requests.clear()
    c.send(p, "fresh start")
    expect(bot_bubbles(p).last).to_contain_text("fresh start")
    assert c.state.requests[0]["session_id"] is None


@case
def test_corrupt_storage_does_not_break_the_page(c):
    p = c.page()
    p.evaluate("sessionStorage.setItem('shellsort-chat-v1', '{\"messages\":[{\"role\":\"system\",\"text\":\"x\"}],\"sessionId\":\"s\"}')")
    p.reload()
    expect(p.locator(".chip")).to_have_count(3)
    assert not p.errors, p.errors


@case
def test_length_counter_and_limit(c):
    p = c.page()
    assert p.get_attribute("#message", "maxlength") == "2000"
    p.fill("#message", "x" * 1800)
    expect(p.locator(".composer__count")).to_have_text("1800 / 2000")
    p.fill("#message", "short")
    expect(p.locator(".composer__count")).to_have_text("")


@case
def test_long_reply_scrolls_to_the_latest_line(c):
    p = c.page(viewport={"width": 900, "height": 700})
    c.send(p, "long answer")
    expect(bot_bubbles(p).last).to_contain_text("Line 59")
    gap = lambda: p.evaluate("() => { const l = document.getElementById('log'); return l.scrollHeight - l.scrollTop - l.clientHeight; }")
    for _ in range(30):                                  # the scroll happens right after render: poll briefly instead of sleeping
        if gap() < 5:
            break
        p.wait_for_timeout(100)
    assert gap() < 5, f"log not scrolled to the bottom (gap {gap()}px)"


@case
def test_phone_layout_fits_and_does_not_autofocus(c):
    p = c.page(viewport={"width": 360, "height": 740}, is_mobile=True, has_touch=True)
    assert p.evaluate("document.activeElement === document.getElementById('message')") is False
    fits = lambda: p.evaluate("() => { const s = document.querySelector('.stages'); return s.scrollWidth <= s.clientWidth; }")
    assert fits(), "phase bar overflows at the start"
    c.send(p, "give me an estimate")
    expect(p.locator('[data-stage="estimate"]')).to_have_attribute("aria-current", "step")
    assert fits(), "phase bar overflows once a phase is current"
    assert p.locator('[data-stage="estimate"] .stages__label').is_visible()
    assert p.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "page scrolls sideways"
    # hidden labels must still be readable by assistive technology
    assert "Find a service" in p.locator('[data-stage="find"]').inner_text()


@case
def test_error_banner_never_hides_the_latest_message(c):
    p = c.page(viewport={"width": 390, "height": 700})
    c.send(p, "long answer")
    expect(bot_bubbles(p).last).to_contain_text("Line 59")
    c.send(p, "busy now")
    expect(p.locator(".error")).to_be_visible()
    last_visible = lambda: p.evaluate("""() => {
        const log = document.getElementById('log').getBoundingClientRect();
        const msgs = document.querySelectorAll('#log .msg:not(.typing)');
        const r = msgs[msgs.length - 1].getBoundingClientRect();
        return r.bottom <= log.bottom + 1;
    }""")
    for _ in range(30):                                   # give layout a moment to settle
        if last_visible(): break
        p.wait_for_timeout(100)
    assert last_visible(), "latest message is hidden behind the error banner"


@case
def test_growing_input_does_not_hide_the_latest_message(c):
    p = c.page(viewport={"width": 420, "height": 640})
    c.send(p, "long answer")
    expect(bot_bubbles(p).last).to_contain_text("Line 59")
    visible = lambda: p.evaluate("""() => {
        const log = document.getElementById('log').getBoundingClientRect();
        const msgs = document.querySelectorAll('#log .msg:not(.typing)');
        return msgs[msgs.length - 1].getBoundingClientRect().bottom <= log.bottom + 1;
    }""")
    for _ in range(30):
        if visible(): break
        p.wait_for_timeout(100)
    assert visible(), "precondition: latest message should be visible"
    p.fill("#message", "\n".join(f"my line {i}" for i in range(8)))      # the input grows, the log shrinks
    for _ in range(20):
        if visible(): break
        p.wait_for_timeout(100)
    assert visible(), "growing the input hid the latest message"


def _scroll_top(p):
    return p.evaluate("document.getElementById('log').scrollTop")


def _wait_until(p, predicate, tries=40):
    for _ in range(tries):
        if predicate():
            return True
        p.wait_for_timeout(50)
    return predicate()


def _wheel_up_over_log(p, amount):
    box = p.locator("#log").bounding_box()
    p.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    p.mouse.wheel(0, -amount)


def _grow_input(p):
    p.fill("#message", "\n".join(f"my line {i}" for i in range(8)))      # shrinks the log


@case
def test_scrolling_up_after_the_reply_settled_is_not_undone_by_a_resize(c):
    p = c.page(viewport={"width": 420, "height": 640})
    c.send(p, "long answer")
    expect(bot_bubbles(p).last).to_contain_text("Line 59")
    assert _wait_until(p, lambda: p.evaluate("() => { const l = document.getElementById('log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 5; }"))
    _wheel_up_over_log(p, 6000)
    assert _wait_until(p, lambda: _scroll_top(p) < 50), "precondition: wheel should reach the top"
    _grow_input(p)
    p.wait_for_timeout(300)
    assert _scroll_top(p) < 50, "reader was pulled away from where they were reading"


@case
def test_send_button_sits_beside_the_input(c):
    p = c.page(viewport={"width": 1000, "height": 800})
    a, b = p.locator("#message").bounding_box(), p.locator("#send").bounding_box()
    assert b["x"] > a["x"] + a["width"] - 1 and abs((a["y"] + a["height"]) - (b["y"] + b["height"])) < 4, (a, b)


@case
def test_keyboard_only_flow(c):
    p = c.page()
    p.keyboard.type("keyboard only")
    p.keyboard.press("Enter")
    expect(bot_bubbles(p).last).to_contain_text("keyboard only")
    names = p.eval_on_selector_all("button", "els => els.map(e => (e.innerText || e.getAttribute('aria-label') || '').trim())")
    assert all(names), f"button without an accessible name: {names}"
    assert p.get_attribute("textarea", "aria-label")


@case
def test_screenshots(c):
    if not c.shots:
        return
    c.shots.mkdir(parents=True, exist_ok=True)
    for name, kw in {
        "desktop": dict(viewport={"width": 1100, "height": 860}),
        "mobile": dict(viewport={"width": 390, "height": 780}, device_scale_factor=2),
        "dark": dict(viewport={"width": 1100, "height": 860}, color_scheme="dark"),
    }.items():
        p = c.page(**kw)
        p.screenshot(path=str(c.shots / f"{name}-empty.png"))
        c.send(p, "give me an estimate")
        expect(bot_bubbles(p).last).to_contain_text("Sample estimate")
        c.send(p, "links please")
        expect(bot_bubbles(p).last).to_contain_text("Email")
        p.screenshot(path=str(c.shots / f"{name}-chat.png"))
        c.send(p, "busy now")
        expect(p.locator(".error")).to_be_visible()
        p.screenshot(path=str(c.shots / f"{name}-error.png"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", type=Path)
    args = ap.parse_args()
    server, state, base = fake_server.start()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = Ctx(browser, base, state, args.shots)
        for fn in [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]:
            fn(ctx)
        browser.close()
    server.shutdown()
    width = max(len(n) for n, _, _ in results)
    for name, ok, err in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name:<{width}}" + ("" if ok else "\n" + err))
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
