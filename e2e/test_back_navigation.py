"""E2E — 앱 안에서 이동했다 «뒤로» 돌아온 화면 (회고 원장 #2027 O02).

1. 숫자가 세어지는 도중이나 화면에 들어오기 전에 떠났다 돌아와도 숫자 · 막대가 서버 값이다.
2. 돌아갈 화면을 서버에서 다시 받지 못하면 앞 화면을 남기지 않고 그 주소를 새로 연다.

Coming back with the Back button: numbers and bars equal the server's values, and a failed re-fetch opens the address.
"""
import json
import os

import pytest

from e2e.test_overview_score import _seed_score

SETTINGS_PATH = "/repos/owner%2Ftestrepo/settings"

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
    page.goto(f"{base_url}{SETTINGS_PATH}")
    page.locator("nav a[href='/']").first.click()
    page.wait_for_selector(".settings-wrap", state="detached")


@pytest.mark.parametrize("failure", ["server-error", "network-error"])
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
        if failure == "server-error":
            route.fulfill(status=502, body="bad gateway")
        else:
            route.abort()

    page.route(f"**{SETTINGS_PATH}", refuse_the_refetch)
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

    page.route(f"**{SETTINGS_PATH}", down)
    page.go_back()
    page.wait_for_selector("#down", timeout=10_000)
    page.wait_for_timeout(700)
    assert asked == ["refetch", "open"]
