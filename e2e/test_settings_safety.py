"""E2E — 설정 화면의 되돌릴 수 없는 동작 확인과 브라우저에 남는 사본, 대시보드 막대 폭.

Destructive-action confirmation, what the settings page leaves in the browser, and the frequent-issue bar width.
"""
import json
import re

import pytest

from e2e.conftest import acting_as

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
