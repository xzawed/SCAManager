"""앱 안 이동 · 저장이 실패했을 때 사용자가 그것을 알 수 있는가 — 실제 브라우저로 잰다.
Whether a failed in-app navigation or save is visible to the user, measured in a real browser.
"""
from unittest.mock import patch

import pytest

_SETTINGS = "/repos/owner%2Ftestrepo/settings"
_POST = "**/repos/owner/testrepo/settings"  # 폼의 action 은 빗금을 바꾸지 않는다 / the action keeps the slash
_NOTICE = "#stayNotice"


def _hold_in(held):
    """응답하지 않고 붙들어 두는 처리기 — 보내는 중인 상태를 잰다. / Hold the route so the pending state can be measured."""
    def hold(route):
        held.append(route)
    return hold


def _submit_settings(page, base_url, handler):
    """설정 화면의 진짜 폼을 아래로 내려간 상태에서 보낸다 — 응답만 바꾼다."""
    page.goto(f"{base_url}{_SETTINGS}")
    page.wait_for_load_state("networkidle")
    page.route(_POST, lambda r: handler(r) if r.request.method == "POST" else r.continue_())
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.evaluate("document.getElementById('settingsForm').requestSubmit()")


@pytest.mark.parametrize("viewport", [(1280, 800), (375, 667)], ids=["데스크톱", "폰"])
@pytest.mark.parametrize("status", [500, 403])
def test_a_failed_save_says_so_where_the_user_is_looking(seeded_page, base_url, status, viewport):
    """🔴 저장이 오류를 받으면 안내가 보인다 — 화면이 그대로라 저장된 줄 알 수 있었다."""
    page = seeded_page
    page.set_viewport_size({"width": viewport[0], "height": viewport[1]})
    _submit_settings(page, base_url, lambda r: r.fulfill(status=status, content_type="application/json", body="{}"))
    page.wait_for_selector(_NOTICE, state="visible")
    assert str(status) in page.locator(_NOTICE).inner_text()
    got = page.evaluate("""() => { const r = document.getElementById('stayNotice').getBoundingClientRect(),
        n = document.querySelector('nav').getBoundingClientRect();
        const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return {left: r.left, right: r.right, top: r.top, bottom: r.bottom, nav: n.bottom, w: innerWidth, h: innerHeight,
                close: document.querySelector('#stayNotice button').getBoundingClientRect().width,
                onTop: !!top.closest('#stayNotice'), scrolled: scrollY > 0}; }""")
    assert got["scrolled"], "전제 — 아래로 내려간 상태여야 한다"
    assert got["onTop"] and got["top"] >= got["nav"] and got["bottom"] <= got["h"], got
    assert got["left"] >= 0 and got["right"] <= got["w"], got
    assert 24 <= got["close"] <= 60, f"닫기 버튼이 글 옆의 작은 버튼이 아니다: {got}"


@pytest.mark.parametrize("failure", ["500", "연결 실패"])
def test_the_save_button_stops_saying_saving_when_the_save_fails(seeded_page, base_url, failure):
    """🔴 실패한 뒤 저장 버튼은 «저장 중» 을 거두고 다시 눌린다 — 보내는 동안에는 «저장 중» 이고 눌리지 않는다."""
    page, held = seeded_page, []
    _submit_settings(page, base_url, _hold_in(held))
    page.wait_for_selector("#saveBtn .save-spinner", state="visible")
    assert page.locator("#saveBtn").is_disabled() and not page.locator("#saveBtn .save-label").is_visible()
    if failure == "연결 실패":
        held[0].abort()
    else:
        held[0].fulfill(status=500, body="")
    page.wait_for_selector(_NOTICE, state="visible")
    page.wait_for_selector("#saveBtn .save-spinner", state="hidden", timeout=3000)
    assert page.locator("#saveBtn .save-label").is_visible() and page.locator("#saveBtn").is_enabled()


def test_a_lost_connection_says_so_and_the_next_navigation_clears_it(seeded_page, base_url):
    page = seeded_page
    page.goto(f"{base_url}/")
    page.wait_for_load_state("networkidle")
    page.route("**/dashboard*", lambda r: r.abort())
    link = page.locator("nav a[href='/dashboard']").first
    link.click()
    page.wait_for_selector(_NOTICE, state="visible")
    first = page.locator(_NOTICE).inner_text()
    assert "500" not in first and page.url.rstrip("/") == base_url
    page.unroute("**/dashboard*")
    link.click()
    page.wait_for_url("**/dashboard*")
    assert not page.locator(_NOTICE).is_visible()


def test_the_notice_can_be_dismissed_and_goes_away_when_retrying(seeded_page, base_url):
    page, held = seeded_page, []
    _submit_settings(page, base_url, lambda r: r.fulfill(status=500, body=""))
    page.wait_for_selector(_NOTICE, state="visible")
    page.locator(f"{_NOTICE} button").click()
    page.wait_for_selector(_NOTICE, state="hidden")
    page.evaluate("document.getElementById('settingsForm').requestSubmit()")
    page.wait_for_selector(_NOTICE, state="visible")
    page.unroute(_POST)
    page.route(_POST, _hold_in(held))
    page.evaluate("document.getElementById('settingsForm').requestSubmit()")
    page.wait_for_selector(_NOTICE, state="hidden")
    page.wait_for_timeout(200)
    assert len(held) == 1, "전제 — 다시 보낸 요청이 응답을 기다린다"


def test_going_back_and_forward_does_not_bring_an_old_notice_back(seeded_page, base_url):
    """🔴 끝난 실패의 안내는 «뒤로» · «앞으로» 로 되살아나지 않는다 — htmx 가 떠나는 화면의 사본을 저장한다."""
    page = seeded_page
    page.goto(f"{base_url}/")
    page.wait_for_load_state("networkidle")
    link = page.locator("nav a[href='/dashboard']").first
    link.click()
    page.wait_for_url("**/dashboard*")
    page.wait_for_load_state("networkidle")
    page.route(f"{base_url}/", lambda r: r.abort())
    page.locator("nav a.nav-logo").click()
    page.wait_for_selector(_NOTICE, state="visible")
    page.unroute(f"{base_url}/")
    page.go_back()
    page.wait_for_url(f"{base_url}/")
    page.wait_for_timeout(500)
    assert not page.locator(_NOTICE).is_visible(), "떠난 화면의 안내가 앞 화면에 남았다"
    page.go_forward()
    page.wait_for_url("**/dashboard*")
    page.wait_for_timeout(500)
    assert not page.locator(_NOTICE).is_visible(), "새로 실패한 요청이 없는데 안내가 다시 떴다"


def _lose_the_connection(page, base_url):
    """메뉴 링크를 연결 실패로 끝내 안내를 띄운다."""
    page.route("**/dashboard*", lambda r: r.abort())
    page.locator("nav a[href='/dashboard']").first.click()
    page.wait_for_selector(_NOTICE, state="visible")
    page.unroute("**/dashboard*")
    assert page.url.rstrip("/") == base_url


def test_a_page_restored_by_the_browser_does_not_show_an_old_notice(seeded_page, base_url):
    """🔴 주소창으로 떠났다가 «뒤로» 오면 브라우저가 문서를 통째로 되살린다(bfcache) — 끝난 안내는 거둔다.

    하네스의 브라우저는 bfcache 가 꺼져 있어, 되살릴 때 브라우저가 내는 이벤트로 잰다.
    The harness browser disables bfcache, so the event the browser fires on restore is dispatched instead.
    """
    page = seeded_page
    page.goto(f"{base_url}/")
    page.wait_for_load_state("networkidle")
    _lose_the_connection(page, base_url)
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: false}))")
    assert page.locator(_NOTICE).is_visible(), "대조 — 되살린 화면이 아니면 그대로 둔다"
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")
    assert not page.locator(_NOTICE).is_visible()


def test_moving_to_an_entry_htmx_ignores_also_clears_the_notice(seeded_page, base_url):
    """🔴 기록의 상태가 비워진 화면(저장 토스트가 주소를 정리한 뒤 등)으로 «앞으로» 가면 htmx 는 아무 일도 하지 않는다."""
    page = seeded_page
    page.goto(f"{base_url}/")
    page.wait_for_load_state("networkidle")
    page.locator("nav a[href='/dashboard']").first.click()
    page.wait_for_url("**/dashboard*")
    page.wait_for_load_state("networkidle")
    page.evaluate("history.replaceState(null, '', location.href)")
    page.go_back()
    page.wait_for_url(f"{base_url}/")
    page.wait_for_load_state("networkidle")
    _lose_the_connection(page, base_url)
    page.go_forward()
    page.wait_for_url("**/dashboard*")
    page.wait_for_timeout(500)
    assert not page.locator(_NOTICE).is_visible()


def test_a_lost_connection_mentions_saving_only_when_something_was_sent(seeded_page, base_url):
    """🔴 링크만 눌렀을 때는 바꾼 것이 없다 — «저장되지 않았을 수 있다» 는 폼을 보냈을 때만 말한다."""
    page = seeded_page
    page.context.set_extra_http_headers({"Accept-Language": "en"})
    page.goto(f"{base_url}/")
    page.wait_for_load_state("networkidle")
    _lose_the_connection(page, base_url)
    link = page.locator(_NOTICE).inner_text()
    _submit_settings(page, base_url, lambda r: r.abort())
    page.wait_for_selector(_NOTICE, state="visible")
    form = page.locator(_NOTICE).inner_text()
    assert "connection" in link and "saved" not in link, link
    assert "connection" in form and "may not have been saved" in form, form


def test_a_link_to_a_failing_page_opens_the_server_error_page(seeded_page, base_url):
    """링크가 500 을 받으면 메뉴 있는 오류 화면으로 간다 — 글자 한 줄이 아니다. 서버를 진짜로 실패시킨다."""
    page = seeded_page
    page.goto(f"{base_url}/")
    page.wait_for_load_state("networkidle")
    with patch("src.ui.routes.dashboard.SessionLocal", side_effect=RuntimeError("e2e")):
        page.locator("nav a[href='/dashboard']").first.click()
        page.wait_for_selector(".error-page h1")
        assert page.locator(".error-page__code").inner_text() == "500"
        assert page.locator("nav").count() == 1
    page.locator(".error-page button").click()
    page.wait_for_selector(".error-page", state="detached")
    assert page.url.split("?")[0] == f"{base_url}/dashboard"


def test_a_failed_fragment_does_not_raise_the_notice(seeded_page, base_url):
    """화면 일부만 채우는 요청의 실패는 그 자리에서 알린다 — 이동 · 저장의 안내를 띄우지 않는다."""
    page, asked = seeded_page, []
    page.goto(f"{base_url}/")
    page.wait_for_load_state("networkidle")
    page.route("**/zz-fragment", lambda r: (asked.append(1), r.fulfill(status=500, body=""))[1])
    page.evaluate("""() => {
        document.querySelector('.container').insertAdjacentHTML('beforeend',
            '<div id="zz" hx-get="/zz-fragment" hx-trigger="load"></div>');
        htmx.process(document.getElementById('zz'));
    }""")
    page.wait_for_timeout(800)
    assert asked and not page.locator(_NOTICE).is_visible()


def test_opening_a_link_in_a_new_tab_does_not_start_the_progress_bar(seeded_page, base_url):
    """이 화면은 그대로인데 진행 막대가 끝없이 돌았다 / the page stays, so nothing would ever finish the bar."""
    page = seeded_page
    page.goto(f"{base_url}/")
    page.wait_for_load_state("networkidle")
    page.locator("nav a[href='/dashboard']").first.click(modifiers=["ControlOrMeta"])
    page.wait_for_timeout(300)
    assert page.url.rstrip("/") == base_url
    assert page.locator("#page-progress.is-loading").count() == 0


def test_a_plain_click_still_starts_the_progress_bar(seeded_page, base_url):
    """계기를 뒤집는다 — 막대가 아예 돌지 않으면 위 시험은 아무것도 재지 않는다."""
    page, held = seeded_page, []
    page.goto(f"{base_url}/")
    page.wait_for_load_state("networkidle")
    page.route("**/dashboard*", _hold_in(held))
    page.locator("nav a[href='/dashboard']").first.click()
    page.wait_for_selector("#page-progress.is-loading", state="attached", timeout=3000)
    held[0].abort()
