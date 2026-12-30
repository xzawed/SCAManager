"""새 저장소 등록이 GitHub 쪽에서 실패하면 까닭 안내가 화면에 뜬다 ([WBS] #2119 P2-7).

폼은 hx-boost 로 전송돼 오류 상태의 본문은 화면에 닿지 않는다 — 그래서 되돌림과 안내 표가 실제로 이어지는지를 브라우저로 잰다.
The form is boosted, so an error body never reaches the user; this checks that the redirect really shows the guidance.
"""
from __future__ import annotations

import httpx
from playwright.sync_api import expect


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
    toast = page.locator("#errorToast.show")
    expect(toast).to_be_visible()
    shown = toast.inner_text()
    assert shown in {get_text("add_repo.error_webhook_failed", loc) for loc in ("ko", "en", "ja")}
    assert page.locator("#stayNotice").is_hidden()
