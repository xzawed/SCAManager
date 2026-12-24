"""E2E — 설정 화면의 되돌릴 수 없는 동작 확인과 브라우저에 남는 사본, «뒤로» 돌아온 화면, 대시보드 막대 폭.

Destructive-action confirmation, what pages leave in the browser, coming back with Back, and the frequent-issue bar width.
"""
import json
import os
import re

import pytest

from e2e.conftest import acting_as
from e2e.test_overview_score import _seed_score

SETTINGS_URL = "/repos/owner%2Ftestrepo/settings"
_HISTORY_KEY = "htmx-history-cache"

# (버튼, 보내는 주소의 끝, 확인 문구의 한 조각) / (button, action suffix, a piece of the message)
_DESTRUCTIVE = [
    pytest.param("form[action$='/delete'] button", "/delete", "permanently deleted", id="delete"),
    pytest.param("[data-reinstall-webhook]", "/reinstall-webhook", "existing webhook will be deleted", id="webhook"),
]


def _open_settings(page, base_url):
    page.goto(f"{base_url}{SETTINGS_URL}")
    page.evaluate("""() => {
        document.body.setAttribute('data-settings-mode', 'advanced');
        document.querySelectorAll('details').forEach(d => { d.open = true; });
    }""")


def _press(page, selector, *, accept):
    """버튼을 누르고 (확인 창 문구들, 나간 POST 주소들)을 돌려준다 — 요청은 서버에 닿기 전에 끊는다.
    Press the button; return the dialog messages and the POST urls, which never reach the server."""
    dialogs, posts = [], []

    def answer(dialog):
        dialogs.append(dialog.message)
        if accept:
            dialog.accept()
        else:
            dialog.dismiss()

    def intercept(route):
        if route.request.method == "POST":
            posts.append(route.request.url)
            route.fulfill(status=204)
        else:
            route.continue_()

    page.on("dialog", answer)
    page.route("**/repos/**", intercept)
    page.locator(selector).click()
    page.wait_for_timeout(600)
    return dialogs, posts


@pytest.mark.parametrize("htmx", [True, False], ids=["htmx", "htmx-not-loaded"])
@pytest.mark.parametrize("selector,suffix,message", _DESTRUCTIVE)
def test_dismissing_the_confirmation_sends_nothing(seeded_page, base_url, selector, suffix, message, htmx):
    """확인 창에서 «취소» 하면 요청이 하나도 나가지 않는다 — htmx 를 못 받았을 때도 / with or without htmx."""
    if not htmx:
        seeded_page.route("**/htmx*.js*", lambda route: route.abort())
    _open_settings(seeded_page, base_url)
    assert seeded_page.evaluate("() => typeof window.htmx !== 'undefined'") is htmx
    dialogs, posts = _press(seeded_page, selector, accept=False)
    assert len(dialogs) == 1
    assert message in dialogs[0]
    assert posts == []


@pytest.mark.parametrize("selector,suffix,message", _DESTRUCTIVE)
def test_accepting_the_confirmation_sends_one_request(seeded_page, base_url, selector, suffix, message):
    """부정 통제 — «확인» 하면 한 번 묻고 한 번 보낸다 / accepting asks once and sends once."""
    _open_settings(seeded_page, base_url)
    dialogs, posts = _press(seeded_page, selector, accept=True)
    assert len(dialogs) == 1
    assert [url.endswith(suffix) for url in posts] == [True]


@pytest.mark.parametrize("selector,suffix,message", _DESTRUCTIVE)
def test_the_confirmation_breaks_lines(seeded_page, base_url, selector, suffix, message):
    """문구의 줄바꿈은 줄바꿈으로 보인다 — `\\n` 글자가 아니다 / line breaks, not a literal backslash-n."""
    _open_settings(seeded_page, base_url)
    dialogs, _posts = _press(seeded_page, selector, accept=False)
    assert "\n" in dialogs[0]
    assert "\\" not in dialogs[0]


def _history_entries(page):
    return json.loads(page.evaluate(f"() => localStorage.getItem('{_HISTORY_KEY}')") or "[]")


def test_the_settings_page_is_not_kept_in_the_history_cache(seeded_page, base_url):
    """설정 화면은 boost 이동 뒤에도 브라우저 저장소에 남지 않는다 — 다른 화면은 남는다(계기 확인)."""
    page = seeded_page
    page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    page.locator("a[href*='/settings']").first.click()
    page.wait_for_selector(".settings-wrap")
    page.locator("nav a[href='/']").first.click()
    page.wait_for_selector(".settings-wrap", state="detached")
    page.wait_for_timeout(300)
    entries = _history_entries(page)
    assert entries, "이동 기록이 비었다 — 재지 못했다"
    assert [e["url"] for e in entries if "settings-wrap" in e["content"]] == []


def test_the_settings_page_comes_back_from_the_server(seeded_page, base_url):
    """뒤로 가기로 돌아오면 서버에서 다시 받아 그린다 / going back re-fetches the settings page."""
    page = seeded_page
    page.goto(f"{base_url}{SETTINGS_URL}")
    page.locator("nav a[href='/']").first.click()
    page.wait_for_selector(".settings-wrap", state="detached")
    page.go_back()
    page.wait_for_selector(".settings-wrap")
    assert page.locator("form[action$='/delete']").count() == 1


def test_the_landing_page_clears_the_history_cache(anonymous_page, base_url):
    """로그아웃하면 도착하는 첫 화면이 이동 기록을 지운다 — 테마 선택은 남는다."""
    page = anonymous_page
    page.goto(f"{base_url}/")
    page.evaluate(f"""() => {{
        localStorage.setItem('{_HISTORY_KEY}', '[{{"url":"/x","content":"kept"}}]');
        localStorage.setItem('sca-theme', 'pastel');
    }}""")
    page.goto(f"{base_url}/")
    assert page.evaluate(f"() => localStorage.getItem('{_HISTORY_KEY}')") is None
    assert page.evaluate("() => localStorage.getItem('sca-theme')") == "pastel"


def _browse_and_leave_a_copy(page, base_url):
    """화면을 옮겨 다녀 이동 기록에 사본을 하나 남긴다 / browse so that history keeps a copy."""
    page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    page.locator("nav a[href='/']").first.click()
    page.wait_for_url(f"{base_url}/")
    page.wait_for_timeout(300)
    assert _history_entries(page), "이동 기록이 비었다 — 재지 못했다"
    page.evaluate("() => localStorage.setItem('sca-theme', 'pastel')")


def test_another_account_does_not_get_the_history(seeded_page, base_url):
    """로그인 전 화면을 거치지 않고 계정이 바뀌어도 앞 계정의 이동 기록은 지워진다 — 테마 선택은 남는다."""
    _browse_and_leave_a_copy(seeded_page, base_url)
    with acting_as(9002):
        seeded_page.goto(f"{base_url}/dashboard")
    assert _history_entries(seeded_page) == []
    assert seeded_page.evaluate("() => localStorage.getItem('sca-theme')") == "pastel"


def test_history_without_an_owner_is_cleared_once(seeded_page, base_url):
    """누구 것인지 적히지 않은 이동 기록(전에 저장된 것)은 첫 화면에서 지워진다 / unowned history is cleared."""
    _browse_and_leave_a_copy(seeded_page, base_url)
    seeded_page.evaluate("() => localStorage.removeItem('sca-history-owner')")
    seeded_page.goto(f"{base_url}/dashboard")
    assert _history_entries(seeded_page) == []


def test_a_tab_left_open_by_another_account_adds_nothing(seeded_page, base_url):
    """앞 계정의 화면이 남은 탭에서 이동해도 그 사본이 새 계정의 기록에 들어가지 않는다 / a stale tab adds no copy."""
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    with acting_as(9002):
        other_tab = seeded_page.context.new_page()
        other_tab.goto(f"{base_url}/dashboard")
        seeded_page.locator("nav a[href='/']").first.click()
        seeded_page.wait_for_url(f"{base_url}/")
        seeded_page.wait_for_timeout(300)
        assert _history_entries(seeded_page) == []
        # 계기 확인 — 새 계정이 된 뒤의 이동은 다시 기록된다 / navigation as the new account is recorded again
        seeded_page.locator("nav a[href='/dashboard']").first.click()
        seeded_page.wait_for_url(f"{base_url}/dashboard")
        seeded_page.wait_for_timeout(300)
        assert _history_entries(seeded_page)


def test_going_back_to_a_missing_page_leaves_no_copy(seeded_page, base_url):
    """앞 계정의 탭에서 «뒤로» 간 주소가 새 계정에게 없는 화면이어도 사본이 남지 않는다 / Back onto a 404 leaves no copy."""
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    seeded_page.locator("nav a[href='/']").first.click()
    seeded_page.wait_for_url(f"{base_url}/")
    with acting_as(9002):
        other_tab = seeded_page.context.new_page()
        other_tab.goto(f"{base_url}/dashboard")
        with seeded_page.expect_response(lambda r: "testrepo" in r.url) as restored:
            seeded_page.go_back()
        assert restored.value.status == 404, "새 계정이 그 화면을 볼 수 있다 — 재지 못했다"
        seeded_page.wait_for_timeout(300)
        other_tab.goto(f"{base_url}/dashboard")
        assert _history_entries(other_tab) == []


def test_a_late_response_does_not_take_the_history_back(seeded_page, base_url):
    """새 계정의 화면이 뜬 뒤에 도착한 앞 계정의 응답은 이동 기록의 주인을 바꾸지 못한다 / a late response claims nothing."""
    held = []
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    seeded_page.route("**/dashboard", lambda route: held.append((route, route.fetch())))
    seeded_page.locator("nav a[href='/dashboard']").first.click(no_wait_after=True)
    for _ in range(100):
        if held:
            break
        seeded_page.wait_for_timeout(50)
    assert held, "응답을 붙잡지 못했다 — 재지 못했다"
    with acting_as(9002):
        other_tab = seeded_page.context.new_page()
        other_tab.goto(f"{base_url}/dashboard")
        route, response = held[0]
        route.fulfill(response=response)
        seeded_page.wait_for_url(f"{base_url}/dashboard")
        seeded_page.wait_for_timeout(300)
        # «뒤로» 앞에서 잰다 — 없는 화면은 새로 열리고, 오류 화면은 주인을 비운다 / before Back: the error page clears the owner
        assert other_tab.evaluate("() => localStorage.getItem('sca-history-owner')") == "9002"
        with seeded_page.expect_response(lambda r: "testrepo" in r.url) as restored:
            seeded_page.go_back()
        assert restored.value.status == 404, "새 계정이 그 화면을 볼 수 있다 — 재지 못했다"
        seeded_page.wait_for_timeout(300)
        assert _history_entries(other_tab) == []


def test_a_tab_left_open_after_signing_out_adds_nothing(seeded_page, base_url, monkeypatch):
    """로그아웃한 뒤 남아 있던 다른 탭에서 «뒤로» 가도 사본이 다시 생기지 않는다 / no copy after signing out elsewhere."""
    from src.auth.session import get_current_user  # noqa: PLC0415
    from src.main import app  # noqa: PLC0415

    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    seeded_page.locator("nav a[href='/']").first.click()
    seeded_page.wait_for_url(f"{base_url}/")
    monkeypatch.delitem(app.dependency_overrides, get_current_user)
    signed_out = seeded_page.context.new_page()
    signed_out.goto(f"{base_url}/")
    assert signed_out.locator("body[hx-boost]").count() == 0, "로그인 전 첫 화면이 아니다 — 재지 못했다"
    seeded_page.route("**/repos/**", lambda route: route.fulfill(status=401))
    with seeded_page.expect_response(lambda r: "testrepo" in r.url) as restored:
        seeded_page.go_back()
    assert restored.value.status == 401
    seeded_page.wait_for_timeout(300)
    assert _history_entries(signed_out) == []


def test_a_page_without_an_account_clears_the_history(anonymous_page, base_url):
    """누가 보는지 모르는 앱 화면(로그인 전 오류 화면)도 이동 기록을 지운다 / so does a page with no account."""
    anonymous_page.goto(f"{base_url}/")
    anonymous_page.evaluate(f"""() => {{
        localStorage.setItem('{_HISTORY_KEY}', '[{{"url":"/x","content":"kept"}}]');
        localStorage.setItem('sca-history-owner', '1');
    }}""")
    anonymous_page.goto(f"{base_url}/no-such-page")
    assert anonymous_page.locator("body[hx-boost='true']").count() == 1
    assert _history_entries(anonymous_page) == []


def test_the_same_account_keeps_its_history(seeded_page, base_url):
    """부정 통제 — 같은 계정이면 새로 열어도 이동 기록이 남는다 / the same account keeps its history."""
    _browse_and_leave_a_copy(seeded_page, base_url)
    seeded_page.goto(f"{base_url}/dashboard")
    assert _history_entries(seeded_page)


@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
def test_frequent_issue_bars_show_their_share(browser_instance, live_server, seeded_analysis, motion):
    """막대의 칠해진 폭 = 서버가 준 비율(`--bar-pct`) / the painted width equals the server's share."""
    ctx = browser_instance.new_context(base_url=live_server, viewport={"width": 1440, "height": 900}, reduced_motion=motion)
    replaced = []

    def lower(route):
        response = route.fetch()
        body, n = re.subn(r"--bar-pct: [\d.]+%", "--bar-pct: 40.0%", response.text(), count=1)
        replaced.append(n)
        route.fulfill(response=response, body=body)

    page = ctx.new_page()
    page.route("**/dashboard", lower)
    try:
        page.goto("/dashboard", wait_until="load")
        page.locator(".freq-row__bar-fill").first.scroll_into_view_if_needed()
        page.wait_for_timeout(2500)
        shares = page.evaluate("""() => [...document.querySelectorAll('.freq-row__bar-fill')].map(fill => [
            parseFloat(fill.style.getPropertyValue('--bar-pct')),
            100 * fill.getBoundingClientRect().width / fill.parentElement.getBoundingClientRect().width])""")
    finally:
        ctx.close()
    assert replaced == [1], f"비율을 바꾸지 못했다({replaced}) — 재지 못했다"
    assert shares[0][0] == 40.0
    assert [round(painted) for _share, painted in shares] == [round(share) for share, _painted in shares]


# ── «뒤로» 돌아온 화면 (회고 원장 #2027 O02) / coming back with the Back button ──

# 응답 HTML(스크립트가 손대기 전)과 지금 화면을 같은 선택자로 읽는다 — 숫자 글자 · 점수 막대 · 빈도 막대.
# 빈도 막대의 서버 값은 `--bar-pct` 이고 화면 값은 스크립트가 쓴 `width` 다.
# Reads the same targets from the response HTML and from the live page.
_READ_JS = """(html) => {
    const live = html === null;
    const root = live ? document : new DOMParser().parseFromString(html, 'text/html');
    const all = (sel, f) => Array.from(root.querySelectorAll(sel)).map(f);
    return {
        numbers: all('.kpi__value, .repo-card__score, .reason-row__count, .freq-row__count',
                     e => e.textContent.replace(/\\s+/g, ' ').trim()),
        scoreBars: all('.score-bar', e => parseFloat(e.style.getPropertyValue('--sb-pct'))),
        freqBars: all('.freq-row__bar-fill',
                      e => parseFloat(live ? e.style.width : e.style.getPropertyValue('--bar-pct'))),
    };
}"""

# 화면을 저장하기 직전(제품 코드의 처리보다 앞 — window 의 capture)의 값을 남긴다 / the values just before the save
_WATCH_JS = f"""() => {{
    const read = {_READ_JS};
    window.addEventListener('htmx:beforeHistorySave', () => {{ window.__left = window.__left || read(null); }}, true);
}}"""


@pytest.mark.parametrize("height", [200, 900], ids=["before-it-is-seen", "while-counting"])
@pytest.mark.parametrize("path,away", [("/", "/dashboard"), ("/dashboard", "/")], ids=["overview", "dashboard"])
def test_going_back_shows_the_server_values(seeded_page, seeded_analysis, live_server, path, away, height):
    """🔴 다 세기 전에 떠났다 «뒤로» 와도 숫자 · 막대가 0 이나 도중 값으로 굳지 않는다 / no frozen values."""
    page = seeded_page
    _seed_score(os.environ["DATABASE_URL"].replace("sqlite:///", ""), 85)
    page.set_viewport_size({"width": 1440, "height": height})
    response = page.goto(f"{live_server}{path}", wait_until="load")
    server = page.evaluate(_READ_JS, response.text())
    page.evaluate(_WATCH_JS)
    page.locator(f"nav a[href='{away}']").first.click()
    page.wait_for_url(f"{live_server}{away}")
    # 계기 확인 — 정말 다 세기 전에 떠났고, 돌아갈 화면이 브라우저 사본에서 온다
    # The page was left before it finished, and going back uses the stored copy.
    assert page.evaluate("() => window.__left") != server, "떠날 때 이미 서버 값이었다 — 재지 못했다"
    stored = json.loads(page.evaluate("() => localStorage.getItem('htmx-history-cache')") or "[]")
    assert path in [entry["url"] for entry in stored], "이동 기록에 그 화면이 없다 — 재지 못했다"

    page.go_back()
    page.wait_for_url(f"{live_server}{path}")
    page.evaluate("""async () => {
        const step = Math.max(150, Math.floor(innerHeight * 0.6));
        for (let y = 0; y < document.body.scrollHeight; y += step) {
            scrollTo(0, y); await new Promise(r => setTimeout(r, 60)); }
    }""")
    page.wait_for_timeout(1800)
    assert server["numbers"], "숫자를 0개 쟀다 — 재지 못했다"
    assert server["scoreBars"] or server["freqBars"], "막대를 0개 쟀다 — 재지 못했다"
    assert page.evaluate(_READ_JS, None) == server


def _leave_settings(page, base_url):
    """설정 화면을 열었다 개요로 이동한다 — 설정 화면은 사본을 남기지 않는다 / settings leaves no copy behind."""
    page.goto(f"{base_url}{SETTINGS_URL}")
    page.locator("nav a[href='/']").first.click()
    page.wait_for_selector(".settings-wrap", state="detached")


@pytest.mark.parametrize("failure", ["bad-gateway", "offline"])
def test_going_back_opens_the_page_when_the_refetch_fails(seeded_page, base_url, failure):
    """🔴 뒤에서 다시 받는 요청이 실패하면 그 주소를 새로 연다 — 앞 화면이 말없이 남지 않는다 / opens the address."""
    page = seeded_page
    _leave_settings(page, base_url)
    failed = []

    def refuse_the_refetch(route):
        if "hx-history-restore-request" not in route.request.headers:
            route.continue_()
            return
        failed.append(route.request.url)
        if failure == "bad-gateway":
            route.fulfill(status=502, body="bad gateway")
        else:
            route.abort()

    page.route(f"**{SETTINGS_URL}", refuse_the_refetch)
    page.go_back()
    page.wait_for_selector(".settings-wrap", timeout=10_000)
    assert len(failed) == 1, f"다시 받는 요청이 {len(failed)}번 실패했다 — 재지 못했다"


@pytest.mark.parametrize("another_click_fails", [False, True], ids=["one-click", "another-click-drops"])
def test_a_failed_refetch_does_not_cancel_a_newer_navigation(seeded_page, base_url, another_click_fails):
    """🔴 다시 받기가 실패로 끝나기 전에 다른 링크를 눌렀으면 그 이동이 이긴다 / the newer click wins.

    그 뒤에 누른 다른 링크가 네트워크에서 끊겨도 앞선 이동은 아직 가는 중이다.
    누른 링크의 주소는 응답이 와야 바뀌므로, 주소만 보면 아직 «뒤로» 온 화면이다.
    """
    page = seeded_page
    _leave_settings(page, base_url)
    refetch, opened, newer = [], [], []

    def hold_the_refetch(route):
        if "hx-history-restore-request" in route.request.headers:
            refetch.append(route)
        else:
            opened.append(route.request.url)
            route.continue_()

    def wait_for(held, what):
        for _ in range(50):
            if held:
                return held[0]
            page.wait_for_timeout(100)
        raise AssertionError(f"{what} 요청이 없다 — 재지 못했다")

    page.route(f"**{SETTINGS_URL}", hold_the_refetch)
    page.route("**/dashboard", lambda route: newer.append(route))
    page.go_back()
    late = wait_for(refetch, "다시 받는")
    page.locator("nav a[href='/dashboard']").first.click()
    click = wait_for(newer, "새 이동")
    if another_click_fails:
        page.route(f"{base_url}/", lambda route: route.abort())
        with page.expect_event("requestfailed", lambda r: r.url == f"{base_url}/"):
            page.locator("nav a.nav-link[href='/']").first.click()
        page.wait_for_timeout(200)
    late.fulfill(status=502, body="bad gateway")
    page.wait_for_timeout(500)
    click.continue_()
    page.wait_for_url(f"{base_url}/dashboard", timeout=10_000)
    assert opened == [], "새 이동을 두고 «뒤로» 온 주소를 열었다"


def test_a_navigation_begun_before_going_back_does_not_keep_the_old_page(seeded_page, base_url):
    """🔴 «뒤로» 가기 전에 누른 이동은 새 이동이 아니다 — 아직 끝나지 않았어도 «뒤로» 온 주소를 연다."""
    page = seeded_page
    _leave_settings(page, base_url)
    earlier, failed = [], []

    def refuse_the_refetch(route):
        if "hx-history-restore-request" in route.request.headers:
            failed.append(route.request.url)
            route.fulfill(status=502, body="bad gateway")
        else:
            route.continue_()

    page.route(f"**{SETTINGS_URL}", refuse_the_refetch)
    page.route("**/dashboard", lambda route: earlier.append(route))
    page.locator("nav a[href='/dashboard']").first.click()
    for _ in range(50):
        if earlier:
            break
        page.wait_for_timeout(100)
    assert earlier, "앞선 이동 요청이 없다 — 재지 못했다"
    page.go_back()
    page.wait_for_selector(".settings-wrap", timeout=10_000)
    assert len(failed) == 1, f"다시 받는 요청이 {len(failed)}번 실패했다 — 재지 못했다"


def test_going_back_shows_the_error_once_when_the_server_stays_down(seeded_page, base_url):
    """서버가 계속 실패하면 그 오류 화면에서 멈춘다 — 끝없이 다시 열지 않는다 / no reload loop."""
    page = seeded_page
    _leave_settings(page, base_url)
    asked = []

    def down(route):
        asked.append("refetch" if "hx-history-restore-request" in route.request.headers else "open")
        route.fulfill(status=502, content_type="text/html", body="<h1 id='down'>down</h1>")

    page.route(f"**{SETTINGS_URL}", down)
    page.go_back()
    page.wait_for_selector("#down", timeout=10_000)
    page.wait_for_timeout(700)
    assert asked == ["refetch", "open"]
