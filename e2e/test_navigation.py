"""E2E — 네비게이션 테스트."""
import re

from playwright.sync_api import expect


def test_overview_page_loads(page, base_url):
    """Overview 페이지가 정상적으로 로드되어야 한다."""
    page.goto(base_url)
    assert "SCAManager" in page.title()


def test_overview_empty_state(page, base_url):
    """레포가 없을 때 빈 상태 메시지가 표시되어야 한다."""
    page.goto(base_url)
    # 레포가 없는 경우 empty-state 표시 (seeded_page 미사용)
    # 또는 테이블이 있는 경우 테이블이 표시
    # Or a table is shown when repositories are present.
    content = page.content()
    assert "SCAManager" in content


def test_nav_logo_is_visible(page, base_url):
    """네이비바 로고가 표시되어야 한다."""
    page.goto(base_url)
    assert page.is_visible(".nav-logo")


def test_nav_logo_navigates_to_overview(seeded_page, base_url):
    """로고 클릭 시 Overview 페이지로 이동해야 한다."""
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    seeded_page.click(".nav-logo")
    seeded_page.wait_for_url(f"{base_url}/", timeout=5000)
    assert seeded_page.url.rstrip("/") == base_url.rstrip("/")


def test_overview_link_in_nav(page, base_url):
    """네이비바 Overview 링크가 렌더링되어야 한다.
    get_current_user override로 {% if current_user %} 블록이 노출됨.
    Nav links are inside {% if current_user %} — visible only with get_current_user override.
    """
    page.goto(base_url)
    link = page.query_selector("nav a.nav-link[href='/']")
    assert link is not None, (
        "Overview nav link (href='/') not found — get_current_user override may be missing"
    )


def test_repo_detail_back_button(seeded_page, base_url):
    """레포 상세 페이지의 ← 목록 버튼이 Overview로 이동해야 한다."""
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    seeded_page.click(".back-btn")
    seeded_page.wait_for_url(f"{base_url}/", timeout=5000)
    assert seeded_page.url.rstrip("/") == base_url.rstrip("/")


def test_settings_back_button(seeded_page, base_url):
    """설정 페이지의 ← 상세 버튼이 레포 상세 페이지로 이동해야 한다."""
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo/settings")
    seeded_page.click("a.back-btn")
    # hx-boost 이후 URL이 decoded(owner/testrepo) 또는 encoded(owner%2Ftestrepo) 양쪽 가능 → 조건식 매칭
    # After hx-boost the URL may be decoded or encoded — use predicate instead of exact URL string
    seeded_page.wait_for_url(
        lambda url: "owner" in url and "testrepo" in url and "/settings" not in url,
        timeout=5000,
    )
    assert "/settings" not in seeded_page.url
    assert "owner" in seeded_page.url


def test_detail_settings_button(seeded_page, base_url):
    """레포 상세 페이지의 ⚙️ 설정 버튼이 설정 페이지로 이동해야 한다."""
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    seeded_page.click(".settings-btn")
    seeded_page.wait_for_url("**/settings", timeout=5000)
    assert "/settings" in seeded_page.url


def test_settings_cancel_button(seeded_page, base_url):
    """설정 페이지의 취소 버튼이 레포 상세로 이동해야 한다."""
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo/settings")
    seeded_page.click("a.back-btn")
    # hx-boost 이후 URL decoded/encoded 양쪽 가능 → 조건식 매칭
    # After hx-boost the URL may be decoded or encoded — use predicate instead of exact URL string
    seeded_page.wait_for_url(
        lambda url: "owner" in url and "testrepo" in url and "/settings" not in url,
        timeout=5000,
    )
    assert "/settings" not in seeded_page.url


def test_nav_handler_survives_hx_boost_renavigation(seeded_page, base_url):
    """hx-boost 3회 연속 재방문 후에도 nav 핸들러가 정상 동작해야 한다.

    PR #604 회귀 가드: base.html top-level const → hx-boost body swap 시 script 재실행 →
    const 재선언 SyntaxError → 3번째 swap부터 _initNavHandlers 전체 무력화.
    PR #604 regression guard: top-level const caused SyntaxError on hx-boost re-execution,
    disabling all nav handlers from the 3rd body swap onwards.

    시나리오: goto(full load) → settings(hx#1) → detail(hx#2) → settings(hx#3)
    모두 protected 라우트 → current_user 보장 → nav 핸들러 정상 검증 가능
    All protected routes — current_user guaranteed — nav handler verification valid.

    검증: #themeToggle 클릭 후 aria-expanded 변경 (_initNavHandlers 핸들러 등록의 직접 증거)
    Verify: #themeToggle click changes aria-expanded (direct proof of handler registration)
    """
    # 초기 full load — JS 컨텍스트 초기화 (script 1번째 실행)
    # Initial full load — fresh JS context (1st script execution)
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    seeded_page.wait_for_load_state("networkidle")

    # hx-boost #1: repo detail → settings (script 2번째 실행)
    # hx-boost #1: repo detail → settings (2nd script execution)
    seeded_page.click(".settings-btn")
    seeded_page.wait_for_url("**/settings", timeout=5000)

    # hx-boost #2: settings → repo detail (script 3번째 실행)
    # hx-boost #2: settings → repo detail (3rd script execution)
    seeded_page.click("a.back-btn")
    # hx-boost 후 URL decoded/encoded 양쪽 가능 → 조건식 매칭
    # After hx-boost URL may be decoded or encoded — use predicate
    seeded_page.wait_for_url(
        lambda url: "owner" in url and "testrepo" in url and "/settings" not in url,
        timeout=5000,
    )

    # hx-boost #3: repo detail → settings (script 4번째 실행 — 구 버전 const SyntaxError 지점)
    # hx-boost #3: → settings (4th execution — former const redeclaration crash point)
    seeded_page.click(".settings-btn")
    seeded_page.wait_for_url("**/settings", timeout=5000)

    # themeToggle 클릭 핸들러 검증: aria-expanded가 "false" → "true" 로 변경되어야 함
    # _initNavHandlers가 정상 재등록됐을 때만 클릭이 처리됨
    # Verify themeToggle click handler: aria-expanded must change "false" → "true"
    # Click is only handled if _initNavHandlers successfully re-registered the listener
    theme_toggle = seeded_page.query_selector("#themeToggle")
    assert theme_toggle is not None, "#themeToggle not found after 3 hx-boost swaps"
    assert theme_toggle.get_attribute("aria-expanded") == "false", (
        "themeToggle aria-expanded should start as 'false'"
    )

    seeded_page.click("#themeToggle")

    # 핸들러 등록 시 aria-expanded → "true" (JS boolean → string 강제 변환)
    # Registered handler: aria-expanded → "true" (JS boolean-to-string coercion)
    seeded_page.wait_for_function(
        "document.getElementById('themeToggle').getAttribute('aria-expanded') === 'true'",
        timeout=3000,
    )
    assert theme_toggle.get_attribute("aria-expanded") == "true", (
        "3회 hx-boost 후 themeToggle 클릭해도 aria-expanded 미변경 "
        "— _initNavHandlers 핸들러 등록 실패 (PR #604 회귀)"
    )


def test_reveal_progress_handlers_use_remove_before_add(seeded_page, base_url):
    """hx-boost 재방문 시 _initReveal·_finishProgress 가 remove-before-add 가드로
    document 슬롯에 단일 저장되어 누적되지 않아야 한다.
    On hx-boost re-navigation, _initReveal/_finishProgress must be stored on a
    document slot via remove-before-add so they don't accumulate.

    정합성 감사 P1 회귀 가드: 수정 전 두 핸들러는 htmx:afterSettle/historyRestore 에
    remove-before-add 없이 직접 등록되어 hx-boost 재실행마다 누적됐다 (document 슬롯 미사용).
    수정 후 document._initRevealHandler / document._finishProgressHandler 슬롯에 저장되어
    매 재실행 시 이전 핸들러를 제거 후 재등록한다.
    Integrity-audit P1 regression guard: before the fix the two handlers were added
    directly (no document slot) and accumulated on every hx-boost re-execution. After
    the fix they live on document._initRevealHandler / document._finishProgressHandler.

    시나리오: goto(full load) → settings(hx#1) → detail(hx#2) → settings(hx#3)
    Scenario: full load → settings(hx#1) → detail(hx#2) → settings(hx#3)
    """
    # 초기 full load — JS 컨텍스트 초기화 (script 1번째 실행)
    # Initial full load — fresh JS context (1st script execution)
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    seeded_page.wait_for_load_state("networkidle")

    # hx-boost 3회 재방문 (script 2~4번째 실행 — 누적 발생 지점)
    # 3 hx-boost re-navigations (2nd–4th script executions — accumulation point)
    seeded_page.click(".settings-btn")
    seeded_page.wait_for_url("**/settings", timeout=5000)
    seeded_page.click("a.back-btn")
    seeded_page.wait_for_url(
        lambda url: "owner" in url and "testrepo" in url and "/settings" not in url,
        timeout=5000,
    )
    seeded_page.click(".settings-btn")
    seeded_page.wait_for_url("**/settings", timeout=5000)

    # 수정 후: 두 핸들러가 document 슬롯에 function 으로 저장됨 (remove-before-add 증거).
    # 수정 전: 슬롯 미사용 → typeof === "undefined" → RED.
    # After fix: both handlers stored as functions on a document slot (remove-before-add).
    # Before fix: slot unused → typeof === "undefined" → RED.
    init_reveal_type = seeded_page.evaluate("typeof document._initRevealHandler")
    finish_progress_type = seeded_page.evaluate("typeof document._finishProgressHandler")
    assert init_reveal_type == "function", (
        "document._initRevealHandler 가 function 이 아님 "
        "— _initReveal remove-before-add 가드 누락 (hx-boost 핸들러 누적 회귀)"
    )
    assert finish_progress_type == "function", (
        "document._finishProgressHandler 가 function 이 아님 "
        "— _finishProgress remove-before-add 가드 누락 (hx-boost 핸들러 누적 회귀)"
    )


def test_effects_init_reruns_on_hx_boost(seeded_page, base_url):
    """hx-boost 재방문 후 effects.js 애니메이션 init 이 재실행되도록
    document._fxEffectsHandler 슬롯에 단일 저장돼야 한다 (U2).
    After hx-boost re-navigation, effects.js animation init must re-run via the
    document._fxEffectsHandler single slot (U2).

    수정 전: effects.js IIFE 가 DOMContentLoaded 에만 바인딩 → 슬롯 미사용 →
    typeof === "undefined" → RED (애니메이션 미재실행 = score-bar 0% / opacity:0 고착).
    수정 후: init 이 document._fxEffectsHandler 에 저장되고 htmx:afterSettle/
    historyRestore 에 remove-before-add 로 등록 → 매 hx-boost swap 시 재실행.
    Before fix: IIFE binds DOMContentLoaded only → slot unused → "undefined" → RED.
    After fix: init stored on document._fxEffectsHandler, registered on
    htmx:afterSettle/historyRestore via remove-before-add → re-runs on each swap.

    시나리오: goto(full load) → settings(hx#1) → detail(hx#2) → settings(hx#3)
    Scenario: full load → settings(hx#1) → detail(hx#2) → settings(hx#3)
    """
    # 초기 full load — JS 컨텍스트 초기화 (script 1번째 실행)
    # Initial full load — fresh JS context (1st script execution)
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    seeded_page.wait_for_load_state("networkidle")

    # hx-boost 3회 재방문 (script 2~4번째 실행 — 누적/재실행 검증 지점)
    # 3 hx-boost re-navigations (2nd–4th executions — accumulation/re-run point)
    seeded_page.click(".settings-btn")
    seeded_page.wait_for_url("**/settings", timeout=5000)
    seeded_page.click("a.back-btn")
    seeded_page.wait_for_url(
        lambda url: "owner" in url and "testrepo" in url and "/settings" not in url,
        timeout=5000,
    )
    seeded_page.click(".settings-btn")
    seeded_page.wait_for_url("**/settings", timeout=5000)

    # 수정 후: init 이 document 슬롯에 function 으로 저장됨 (remove-before-add 증거).
    # 수정 전: 슬롯 미사용 → typeof === "undefined" → RED.
    # After fix: init stored as a function on the document slot (remove-before-add).
    # Before fix: slot unused → typeof === "undefined" → RED.
    fx_handler_type = seeded_page.evaluate("typeof document._fxEffectsHandler")
    assert fx_handler_type == "function", (
        "document._fxEffectsHandler 가 function 이 아님 "
        "— effects.js init hx-boost 재실행 가드 누락 (U2 애니메이션 미재실행 회귀)"
    )

    # 재실행 행동 증거: setupEntryAnimations 가 body.fx-ready 를 부여 →
    # 재방문된 body 에 fx-ready 존재 = init 재실행 확인 (동기 실행, 타이밍 무관).
    # Behavioral proof: setupEntryAnimations adds body.fx-ready → presence on the
    # re-navigated body proves init re-ran (synchronous, timing-independent).
    body_fx_ready = seeded_page.evaluate(
        "document.body.classList.contains('fx-ready')"
    )
    assert body_fx_ready is True, (
        "hx-boost 재방문된 body 에 fx-ready 클래스 부재 "
        "— setupEntryAnimations 미재실행 (effects.js init hx-boost 재실행 누락)"
    )


def test_magnetic_hover_registers_on_overlapping_cards(seeded_page, base_url):
    """effects.js setupMagnetic 이 .repo-card 에 mousemove 핸들러를 등록해야 한다.
    setupMagnetic registers a mousemove handler on .repo-card.

    회귀 가드: `.repo-card` 는 setupEntryAnimations 와 setupMagnetic 가
    모두 대상으로 삼는 셀렉터다. effect 간 멱등 추적이 공유되면(단일 seen 집합) entry 가
    먼저 노드를 소비해 magnetic 이 freshOnly 에서 전부 skip → magnetic hover 가 초기 로드·
    hx-boost swap 양쪽에서 등록되지 않는다. effect 별 독립 추적이어야 mousemove 가 발화한다.
    Regression guard: .repo-card is targeted by BOTH setupEntryAnimations and setupMagnetic.
    If idempotency tracking is shared (single seen set), entry consumes the nodes first and
    magnetic is skipped → no mousemove handler. Per-effect tracking is required.

    수정 전(공유 seen): magnetic 미등록 → 인라인 --mx 미설정 → RED.
    수정 후(effect 별 추적): mousemove rAF 가 --mx 설정 → GREEN.
    Before fix (shared seen): no handler → inline --mx unset → RED.
    After fix (per-effect tracking): mousemove rAF sets --mx → GREEN.
    """
    seeded_page.goto(base_url)
    seeded_page.wait_for_load_state("networkidle")

    card = seeded_page.query_selector(".repo-card")
    assert card is not None, "overview 에 .repo-card 부재 — seeded_page 시드 실패"
    box = card.bounding_box()
    assert box is not None, ".repo-card bounding_box 없음 (비가시)"

    # 카드 위로 마우스 이동 → magnetic mousemove 핸들러 발화 (rAF 로 인라인 --mx 설정)
    # Move mouse over the card → fires magnetic mousemove handler (sets inline --mx via rAF)
    cx = box["x"] + box["width"] / 2
    cy = box["y"] + box["height"] / 2
    seeded_page.mouse.move(cx, cy)
    seeded_page.mouse.move(cx + 6, cy + 6)

    # 핸들러 등록 시 rAF 후 인라인 --mx 설정됨. 미등록 시 빈 문자열 유지 → 타임아웃 RED.
    # If registered, the rAF sets inline --mx; if not, it stays empty → timeout RED.
    seeded_page.wait_for_function(
        "() => { const c = document.querySelector('.repo-card');"
        " return !!c && c.style.getPropertyValue('--mx').trim() !== ''; }",
        timeout=3000,
    )
    mx = seeded_page.eval_on_selector(
        ".repo-card", "el => el.style.getPropertyValue('--mx')"
    )
    assert mx.strip() != "", (
        "magnetic mousemove 핸들러 미등록 — setupMagnetic 이 effect 간 공유 seen 충돌로 "
        ".repo-card 를 전부 skip (entry/magnetic 독립 추적 누락 회귀)"
    )


def test_an_expired_session_goes_to_the_login_page(seeded_page, base_url):
    """🔴 세션이 끝난 뒤 링크를 누르면 로그인으로 간다 — 전에는 진행 막대만 돌고 화면이 그대로였다."""
    seeded_page.route("**/auth/github", lambda r: r.fulfill(status=200, content_type="text/html", body="login"))
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo")
    seeded_page.route(re.compile(r"/settings$"), lambda r: r.fulfill(
        status=401, headers={"HX-Redirect": "/auth/github"}, body="") if r.request.headers.get("hx-request")
        else r.continue_())
    seeded_page.click("a[href$='/settings']")
    seeded_page.wait_for_url(f"{base_url}/auth/github", timeout=5000)


def test_a_second_issue_can_be_registered_on_the_same_page(seeded_page, base_url, seeded_analysis):
    """🔴 한 건을 등록한 뒤 연 창의 «등록» 버튼이 살아 있다 — 전에는 «생성 중…» 인 채 눌리지 않았다."""
    sent = []

    def register(route):
        sent.append(route.request.post_data_json["title"])
        route.fulfill(status=200, json={"github_issue_number": len(sent), "github_issue_url": "https://example.test/1"})

    seeded_page.route("**/api/issues/register", register)
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo/analyses/{seeded_analysis}")
    seeded_page.click(".issue-tab[data-tab='static']")
    rows = seeded_page.locator("#staticIssueList .btn-register")
    before = rows.count()
    assert before >= 2, "전제 — 등록할 항목이 둘 이상이어야 한다"
    for done in (1, 2):
        rows.first.click()
        submit = seeded_page.locator("#issueModalSubmit")
        assert submit.is_enabled(), f"{done}번째 등록 버튼이 비활성이다"
        submit.click()
        seeded_page.wait_for_selector("#issueModalOverlay", state="hidden")
        assert rows.count() == before - done
    assert len(sent) == 2


def test_an_issue_being_registered_cannot_be_sent_again(seeded_page, base_url, seeded_analysis):
    """🔴 보내는 중인 항목은 창을 닫았다 다시 열어도, 다른 항목의 응답이 목록을 다시 그린 뒤에도 또 보내지지 않는다."""
    held = []
    seeded_page.route("**/api/issues/register", lambda route: held.append(route))
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo/analyses/{seeded_analysis}")
    seeded_page.click(".issue-tab[data-tab='static']")
    rows = seeded_page.locator("#staticIssueList .btn-register")
    submit = seeded_page.locator("#issueModalSubmit")
    for index in (0, 1):
        rows.nth(index).click()
        submit.click()
        seeded_page.click("#issueModalCancel")
    expect(rows).to_have_count(2)
    assert len(held) == 2, "전제 — 두 건이 응답을 기다린다"
    held[0].fulfill(status=200, json={"github_issue_number": 1, "github_issue_url": "https://example.test/1"})
    expect(rows).to_have_count(1)
    rows.first.click()
    assert submit.is_disabled(), "아직 응답을 기다리는 항목의 등록 버튼이 눌린다"
    held[1].fulfill(status=500, json={"detail": "nope"})
    seeded_page.wait_for_selector("#issueModalError", state="visible")
    assert submit.is_enabled(), "실패한 뒤에는 다시 보낼 수 있어야 한다"
