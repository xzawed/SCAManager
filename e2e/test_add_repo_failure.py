"""저장소 등록이 GitHub 쪽에서 실패하면 까닭 안내가 화면에 뜬다 ([WBS] #2119 P2-7 · P2-63).

폼은 hx-boost 로 전송돼 오류 상태의 본문은 화면에 닿지 않는다 — 그래서 되돌림과 안내 표가 실제로 이어지는지를 브라우저로 잰다.
The form is boosted, so an error body never reaches the user; this checks that the redirect really shows the guidance.
"""
from __future__ import annotations

import re

import httpx
import pytest
from playwright.sync_api import expect

from e2e.test_navigation_failure import WATCH_ANNOUNCEMENT, assert_announced


def test_a_failed_registration_shows_guidance_on_the_page(seeded_page, base_url, monkeypatch):
    from src.i18n.loader import get_text  # noqa: PLC0415 — 서버 fixture 가 환경변수를 넣은 뒤에 부른다
    from src.ui.routes import add_repo  # noqa: PLC0415

    async def unreachable(*_args):
        raise httpx.ConnectError("unreachable")

    monkeypatch.setattr(add_repo, "create_webhook", unreachable)
    page = seeded_page
    page.route("**/api/github/repos", lambda route: route.fulfill(
        json=[{"full_name": "org/new", "private": False, "description": ""}]))
    page.goto(f"{base_url}/repos/add")
    page.locator('option[value="org/new"]').wait_for(state="attached")
    page.locator("select").first.select_option("org/new")
    page.locator('form[action="/repos/add"] [type="submit"]').click()
    notice = page.locator("#registerError .alert__body")
    expect(notice).to_be_visible()
    shown = notice.inner_text()
    assert shown in {get_text("add_repo.error_webhook_failed", loc) for loc in ("ko", "en", "ja")}
    assert page.locator("#stayNotice").is_hidden()


def test_a_failed_claim_shows_guidance_on_the_page(seeded_page, base_url, monkeypatch):
    """소유자 없는 저장소를 넘겨받다 GitHub 에 닿지 못해도 같은 자리에 안내가 뜬다. / Claiming fails with guidance too."""
    from src.database import WorkerSessionLocal  # noqa: PLC0415
    from src.i18n.loader import get_text  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415
    from src.ui.routes import add_repo  # noqa: PLC0415

    async def unreachable(*_args):
        raise httpx.ConnectError("unreachable")

    monkeypatch.setattr(add_repo, "list_user_repos", unreachable)
    page = seeded_page
    page.route("**/api/github/repos", lambda route: route.fulfill(
        json=[{"full_name": "org/ownerless", "private": False, "description": ""}]))
    with WorkerSessionLocal() as db:
        db.add(Repository(full_name="org/ownerless", user_id=None))
        db.commit()
    try:
        page.goto(f"{base_url}/repos/add")
        page.locator('option[value="org/ownerless"]').wait_for(state="attached")
        page.locator("select").first.select_option("org/ownerless")
        page.locator('form[action="/repos/add"] [type="submit"]').click()
        notice = page.locator("#registerError .alert__body")
        expect(notice).to_be_visible()
        assert notice.inner_text() in {get_text("add_repo.error_github_unavailable", loc) for loc in ("ko", "en", "ja")}
        assert page.locator("#stayNotice").is_hidden()
    finally:
        with WorkerSessionLocal() as db:
            db.query(Repository).filter_by(full_name="org/ownerless").delete()
            db.commit()


@pytest.mark.parametrize("code", ["Call 555-0100 to restore access", "constructor"])
def test_an_unknown_code_never_reaches_the_screen(seeded_page, base_url, code):
    """주소의 모르는 코드는 일반 문구가 된다 — 남이 만든 링크의 글이나 객체의 기본 속성을 띄우지 않는다.
    An unknown code becomes the generic text: neither a crafted link's words nor an inherited property may show."""
    from urllib.parse import quote  # noqa: PLC0415

    from src.i18n.loader import get_text  # noqa: PLC0415

    page = seeded_page
    page.goto(f"{base_url}/repos/add?error={quote(code)}")
    notice = page.locator("#registerError .alert__body")
    expect(notice).to_be_visible()
    assert notice.inner_text() in {get_text("add_repo.error_unknown", loc) for loc in ("ko", "en", "ja")}


def test_the_guidance_is_an_alert_that_stays_until_closed(seeded_page, base_url):
    """안내는 화면 읽기 프로그램에 알려지는 자리(role=alert)에 뜨고, 다 읽고 닫을 때까지 남는다.
    The guidance is announced (role=alert) and stays until the user closes it."""
    page = seeded_page
    page.clock.install()
    page.route("**/api/github/repos", lambda route: route.fulfill(json=[]))
    page.goto(f"{base_url}/repos/add?error=github_refused")
    notice = page.locator("#registerError")
    expect(notice.get_by_role("alert")).to_have_text(re.compile(r"\S"))
    expect(notice).to_be_in_viewport()
    page.clock.run_for(60_000)
    expect(notice).to_be_visible()
    notice.get_by_role("button").click()
    expect(notice).to_be_hidden()


def test_the_guidance_is_announced_and_closing_it_moves_the_focus_to_the_choice(seeded_page, base_url):
    """🔴 알림 자리가 먼저 열리고 글이 들어오며(그래야 읽힌다), 닫으면 초점이 저장소 선택 상자로 간다.
    The live region opens before its text arrives, and closing the box moves the focus to the repository choice."""
    page = seeded_page
    page.route("**/api/github/repos", lambda route: route.fulfill(json=[]))
    page.add_init_script(f"""
        new MutationObserver((_, o) => {{ if (document.querySelector('#registerError button')) {{
            o.disconnect(); ({WATCH_ANNOUNCEMENT})('#registerError'); }} }})
        .observe(document, {{childList: true, subtree: true}});""")
    page.goto(f"{base_url}/repos/add?error=github_refused")
    expect(page.locator("#registerError .alert__body")).to_be_visible()
    assert_announced(page)
    page.locator("#registerError button").press("Enter")
    expect(page.locator("#registerError")).to_be_hidden()
    assert page.evaluate("document.activeElement.id") == "repo_full_name"


def test_no_notice_without_a_failure(seeded_page, base_url):
    """대조 — 실패가 없으면 상자도 없다. / Control: no failure, no box."""
    seeded_page.route("**/api/github/repos", lambda route: route.fulfill(json=[]))
    seeded_page.goto(f"{base_url}/repos/add")
    expect(seeded_page.locator("#registerError")).to_be_hidden()


def test_a_retry_clears_the_earlier_guidance(seeded_page, base_url):
    """다시 보낸 요청이 서버에 닿지 못하면 새 안내만 남는다 — 앞선 실패의 까닭이 섞이지 않는다.
    When the retry never reaches the server, only its own notice shows, not the earlier reason."""
    page = seeded_page
    page.route("**/api/github/repos", lambda route: route.fulfill(
        json=[{"full_name": "org/new", "private": False, "description": ""}]))
    page.goto(f"{base_url}/repos/add?error=github_refused")
    expect(page.locator("#registerError")).to_be_visible()
    page.route("**/repos/add", lambda route: route.abort() if route.request.method == "POST" else route.continue_())
    page.locator('option[value="org/new"]').wait_for(state="attached")
    page.locator("select").first.select_option("org/new")
    page.locator('form[action="/repos/add"] [type="submit"]').click()
    expect(page.locator("#stayNotice")).to_be_visible()
    expect(page.locator("#registerError")).to_be_hidden()


def test_going_back_does_not_revive_the_guidance(seeded_page, base_url):
    """떠났다가 «뒤로» 로 돌아온 화면에 끝난 실패의 안내가 없다. / Back does not bring an old failure back."""
    page = seeded_page
    page.route("**/api/github/repos", lambda route: route.fulfill(json=[]))
    page.goto(f"{base_url}/repos/add?error=github_refused")
    expect(page.locator("#registerError")).to_be_visible()
    page.locator(".container a[href='/']").first.click()
    page.wait_for_url(f"{base_url}/")
    page.go_back()
    page.wait_for_url(f"{base_url}/repos/add")
    expect(page.locator('form[action="/repos/add"]')).to_be_visible()
    expect(page.locator("#registerError")).to_be_hidden()
