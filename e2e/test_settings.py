"""E2E — 설정 페이지 테스트."""
import os

import pytest
from playwright.sync_api import expect

SETTINGS_URL = "/repos/owner%2Ftestrepo/settings"
SETTINGS_REPO = "owner/testrepo"

# OTP 자릿수 = **8** (#895 b2bdfe8, C12 보안 하드닝 — 6→8 로 brute-force 공간 100배).
# 🔴 앱 상수를 그대로 기대값으로 쓰면 안 된다 — 상수를 6 으로 줄여도 테스트가 따라가서
#    초록이 된다(자기참조 = 보안 회귀를 관측 못 하는 가드). 그래서 리터럴 8 을 못박고,
#    앱 상수가 8 에서 벗어나면 **그 사실 자체로** 실패하게 둔다(사람이 두 곳을 같이 보게).
# Do NOT derive the expectation from the app constant: lowering the constant would drag the
# test along and silently hide a security regression. Pin the literal and cross-check.
_EXPECTED_OTP_LENGTH = 8

# 프리셋 diff 미리보기 행수 — 전체 9필드 중 **무효(inert) 임계값 행은 생략**된다(#1041).
# 규칙(settings.html renderPresetDiff): approve_mode=='disabled' → approve/reject_threshold 생략,
#                                       auto_merge==false      → merge_threshold 생략.
#   minimal  = disabled + auto_merge false → 9 - 3 = 6
#   standard = auto     + auto_merge false → 9 - 1 = 8
#   strict   = auto     + auto_merge true  → 9
# Row counts for the preset diff preview: inert threshold rows are omitted (#1041).
_PRESET_DIFF_ROWS = {"minimal": 6, "standard": 8, "strict": 9}


def _reset_repo_config(repo_full_name=SETTINGS_REPO):
    """공유 E2E DB의 리포 설정을 기본 상태로 되돌린다."""
    from sqlalchemy import create_engine, text

    database_url = os.environ.get("DATABASE_URL", "")
    assert database_url.startswith("sqlite:///"), "E2E DATABASE_URL must be sqlite"

    engine = create_engine(database_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM repo_configs WHERE repo_full_name=:repo_full_name"),
                {"repo_full_name": repo_full_name},
            )
    finally:
        engine.dispose()


def _expand_advanced(page):
    """단순 모드를 강제로 'advanced' 로 전환한다 (멱등).

    Phase 2A Progressive 재설계 후 advanced-details <details> 아코디언은 제거되고,
    카드 평탄화 + .adv-only 클래스로 단순/고급 분리. 따라서 advanced 필드(approve_mode 3-way,
    threshold 슬라이더, Discord/Slack 등) 에 도달하려면 data-settings-mode='advanced' 만
    설정하면 된다 (별도 <details> 펼침 불필요).

    Phase 2A: advanced-details accordion removed; cards flattened with .adv-only.
    To reach advanced fields, only data-settings-mode='advanced' is needed.
    """
    page.evaluate(
        "document.body.setAttribute('data-settings-mode','advanced'); "
        "try{localStorage.setItem('scamanager_settings_mode','advanced')}catch(e){}"
    )
    page.wait_for_timeout(100)


def test_settings_page_loads(seeded_page, base_url):
    """설정 페이지가 정상적으로 로드되어야 한다.

    사이클 84 i18n 18 PR 후 default locale 영문 — 영문 기대값 (사이클 89 P0-2 학습).
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    assert seeded_page.title() == "Settings — owner/testrepo"


def test_preset_cards_exist(seeded_page, base_url):
    """프리셋 아코디언 카드 3개가 렌더링되어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    assert seeded_page.locator("#preset-minimal").count() == 1
    assert seeded_page.locator("#preset-standard").count() == 1
    assert seeded_page.locator("#preset-strict").count() == 1


def test_preset_cards_collapsed_by_default(seeded_page, base_url):
    """프리셋 카드는 초기에 모두 접혀 있어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    for preset_id in ["preset-minimal", "preset-standard", "preset-strict"]:
        is_open = seeded_page.evaluate(
            f"document.getElementById('{preset_id}').open"
        )
        assert not is_open, f"{preset_id} 는 초기에 접혀 있어야 합니다"


def test_preset_minimal_apply_button_applies_settings(seeded_page, base_url):
    """최소 프리셋 카드 펼침 → '이 프리셋 적용 →' 버튼 클릭 시 설정이 적용되어야 한다.

    P1 재설계(renderPresetDiff): 펼침 시 diff 미리보기만 렌더, 버튼 클릭으로 적용.
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    seeded_page.locator("#preset-minimal summary").click()
    seeded_page.wait_for_timeout(300)
    # 펼침 직후에는 아직 적용되지 않음 — diff 미리보기만 렌더
    # Immediately after expanding, it is not yet applied — only the diff preview is rendered.
    assert seeded_page.locator("#preset-diff-minimal tr").count() == _PRESET_DIFF_ROWS["minimal"]
    # Apply 버튼 클릭 → 적용
    seeded_page.locator("#preset-minimal .preset-apply-btn").click()
    seeded_page.wait_for_timeout(300)
    assert seeded_page.locator('input[name="pr_review_comment"]').is_checked()
    assert not seeded_page.locator('input[name="commit_comment"]').is_checked()
    assert seeded_page.input_value("#approveModeValue") == "disabled"
    assert seeded_page.locator("#pt-label-minimal").is_visible()


def test_preset_standard_apply_button_applies_settings(seeded_page, base_url):
    """표준 프리셋 카드 펼침 → Apply 버튼 클릭 시 설정이 적용되어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    seeded_page.locator("#preset-standard summary").click()
    seeded_page.wait_for_timeout(300)
    assert seeded_page.locator("#preset-diff-standard tr").count() == _PRESET_DIFF_ROWS["standard"]
    seeded_page.locator("#preset-standard .preset-apply-btn").click()
    seeded_page.wait_for_timeout(300)
    assert seeded_page.locator('input[name="pr_review_comment"]').is_checked()
    assert seeded_page.locator('input[name="commit_comment"]').is_checked()
    assert seeded_page.input_value("#approveModeValue") == "auto"
    assert not seeded_page.locator('input[name="auto_merge"]').is_checked()
    assert seeded_page.locator("#pt-label-standard").is_visible()


def test_preset_strict_apply_button_applies_settings(seeded_page, base_url):
    """엄격 프리셋 카드 펼침 → Apply 버튼 클릭 시 설정이 적용되어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    seeded_page.locator("#preset-strict summary").click()
    seeded_page.wait_for_timeout(300)
    assert seeded_page.locator("#preset-diff-strict tr").count() == _PRESET_DIFF_ROWS["strict"]
    seeded_page.locator("#preset-strict .preset-apply-btn").click()
    seeded_page.wait_for_timeout(300)
    assert seeded_page.locator('input[name="create_issue"]').is_checked()
    assert seeded_page.locator('input[name="auto_merge"]').is_checked()
    assert seeded_page.input_value("#approveModeValue") == "auto"
    assert seeded_page.input_value('input[name="approve_threshold"]') == "85"
    assert seeded_page.input_value('input[name="reject_threshold"]') == "60"
    assert seeded_page.locator("#pt-label-strict").is_visible()


def test_preset_accordion_closes_others(seeded_page, base_url):
    """한 프리셋 카드를 열면 다른 카드는 닫혀야 한다 (아코디언)."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    # 최소 먼저 펼침
    # Expand minimal preset first.
    seeded_page.locator("#preset-minimal summary").click()
    seeded_page.wait_for_timeout(200)
    assert seeded_page.evaluate("document.getElementById('preset-minimal').open")
    # 표준 펼침 → 최소가 닫혀야 함
    # Expand standard → minimal must collapse.
    seeded_page.locator("#preset-standard summary").click()
    seeded_page.wait_for_timeout(200)
    assert seeded_page.evaluate("document.getElementById('preset-standard').open")
    assert not seeded_page.evaluate("document.getElementById('preset-minimal').open")


def test_gate_mode_disabled_is_default(seeded_page, base_url):
    """초기 Gate 모드는 비활성 상태여야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    cls = seeded_page.get_attribute('[data-mode="disabled"]', "class") or ""
    assert "active" in cls


def test_gate_mode_auto_button_click(seeded_page, base_url):
    """자동 모드 버튼 클릭 시 active 클래스와 hidden input 값이 변경되어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    _expand_advanced(seeded_page)
    seeded_page.click('[data-mode="auto"]')
    # hidden input 값 확인 (현재 필드명: approveModeValue)
    assert seeded_page.input_value("#approveModeValue") == "auto"
    # active 클래스 확인
    cls = seeded_page.get_attribute('[data-mode="auto"]', "class") or ""
    assert "active" in cls
    # 다른 버튼에는 active 없어야 함
    # Other buttons must not have the active class.
    cls_disabled = seeded_page.get_attribute('[data-mode="disabled"]', "class") or ""
    assert "active" not in cls_disabled


def test_gate_mode_semi_auto_button_click(seeded_page, base_url):
    """반자동 모드 버튼 클릭이 동작해야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    _expand_advanced(seeded_page)
    seeded_page.click('[data-mode="semi-auto"]')
    assert seeded_page.input_value("#approveModeValue") == "semi-auto"
    cls = seeded_page.get_attribute('[data-mode="semi-auto"]', "class") or ""
    assert "active" in cls


def test_approve_slider_updates_number_input(seeded_page, base_url):
    """승인 임계값 슬라이더 조작 시 숫자 인풋이 업데이트되어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    # 고급 설정 아코디언 펼치기 (Gate 모드 버튼이 내부에 있어 기본 상태에서 invisible)
    # Expand the advanced settings accordion (Gate mode buttons are inside and invisible by default).
    _expand_advanced(seeded_page)
    # disabled 모드에서는 슬라이더가 숨겨져 있으므로 먼저 auto로 전환
    # In disabled mode the slider is hidden, so switch to auto first.
    seeded_page.click('[data-mode="auto"]')
    seeded_page.evaluate(
        """() => {
            const el = document.querySelector('input[name="approve_threshold"]');
            el.value = '85';
            el.dispatchEvent(new Event('input'));
        }"""
    )
    assert seeded_page.input_value("#approveVal") == "85"


def test_reject_slider_updates_number_input(seeded_page, base_url):
    """반려 임계값 슬라이더 조작 시 숫자 인풋이 업데이트되어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    _expand_advanced(seeded_page)
    seeded_page.click('[data-mode="auto"]')
    seeded_page.evaluate(
        """() => {
            const el = document.querySelector('input[name="reject_threshold"]');
            el.value = '30';
            el.dispatchEvent(new Event('input'));
        }"""
    )
    assert seeded_page.input_value("#rejectVal") == "30"


# ── Telegram 연결 카드 E2E 테스트 ──────────────────────────────────────
# ── Telegram connect card E2E tests ──────────────────────────────────────


def test_telegram_connect_section_visible(seeded_page, base_url):
    """카드 ⑤ 내 Telegram 연결 서브섹션이 설정 페이지에 렌더링되어야 한다.
    Telegram connection subsection must render inside card ⑤ of the settings page.
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    # Settings UI/UX 리디자인 (PR #89) 으로 id 가 -notify suffix 로 갱신됨
    # Settings UI/UX redesign (PR #89) renamed the section id with `-notify` suffix
    assert seeded_page.locator("#telegram-connect-section-notify").count() == 1
    assert seeded_page.locator("#telegram-connect-section-notify").is_visible()


def test_telegram_otp_button_visible_when_not_connected(seeded_page, base_url):
    """미연결 사용자에게는 '연결 코드 발급' 버튼이 표시되어야 한다.
    The 'Issue Code' button must be visible for a user without a linked Telegram account.

    E2E 시드 사용자는 telegram_user_id = NULL 이므로 미연결 상태.
    The E2E seeded user has telegram_user_id = NULL, so it is in the unlinked state.
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    btn = seeded_page.locator("#issueTelegramOtp")
    assert btn.count() == 1
    assert btn.is_visible()
    assert not btn.is_disabled()


def test_telegram_otp_issue_shows_six_digit_code(seeded_page, base_url):
    """'연결 코드 발급' 버튼 클릭 시 6자리 숫자 OTP가 화면에 표시되어야 한다.
    Clicking 'Issue Code' must display a 6-digit numeric OTP on screen.
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    # OTP 표시 영역은 초기에 숨겨져 있어야 한다 / OTP display must be hidden initially.
    assert seeded_page.evaluate(
        "document.getElementById('telegramOtpDisplay').style.display === 'none' || "
        "!document.getElementById('telegramOtpDisplay')"
    )
    seeded_page.locator("#issueTelegramOtp").click()
    # OTP API 응답 및 DOM 업데이트 대기 / Wait for OTP API response and DOM update.
    seeded_page.wait_for_selector("#telegramOtpDisplay", state="visible", timeout=5000)
    otp_text = seeded_page.locator("#telegramOtpCode").inner_text()
    assert len(otp_text) == _EXPECTED_OTP_LENGTH, f"OTP 길이 오류: {otp_text!r}"
    # 앱 상수와의 교차 확인 — 상수가 바뀌면 여기서 **먼저** 실패해 사람이 두 곳을 같이 본다.
    # Cross-check against the app constant so a change fails loudly instead of being followed.
    from src.api.users import _OTP_LENGTH  # noqa: PLC0415

    assert _OTP_LENGTH == _EXPECTED_OTP_LENGTH, (
        f"앱 OTP 자릿수가 {_OTP_LENGTH} 로 바뀌었다 — 보안 하드닝(#895) 회귀인지 확인 후 "
        f"_EXPECTED_OTP_LENGTH 도 함께 갱신할 것"
    )
    assert otp_text.isdigit(), f"OTP에 비숫자 문자 포함: {otp_text!r}"


def test_telegram_otp_button_disabled_while_timer_runs(seeded_page, base_url):
    """OTP 발급 후 타이머 실행 중에는 버튼이 비활성화되어야 한다.
    The issue button must be disabled while the countdown timer is running.
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    seeded_page.locator("#issueTelegramOtp").click()
    seeded_page.wait_for_selector("#telegramOtpDisplay", state="visible", timeout=5000)
    # 타이머 실행 중이므로 버튼은 비활성화 상태여야 한다
    # Button must be disabled while the timer is running.
    assert seeded_page.locator("#issueTelegramOtp").is_disabled()
    # 카운트다운 텍스트가 "4:" 또는 "5:" 로 시작해야 한다 (5분 이내)
    # Countdown text must start with "4:" or "5:" (within 5 minutes).
    countdown = seeded_page.locator("#telegramOtpCountdown").inner_text()
    assert countdown.startswith(("5:", "4:")), f"카운트다운 형식 오류: {countdown!r}"


def test_approve_threshold_hidden_when_disabled(seeded_page, base_url):
    """Approve 모드 비활성 시 임계값 슬라이더 영역이 숨겨져야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    _expand_advanced(seeded_page)
    seeded_page.click('[data-mode="disabled"]')
    is_hidden = seeded_page.evaluate(
        "document.getElementById('approveThresholds').classList.contains('is-hidden')"
    )
    assert is_hidden


def test_approve_threshold_visible_when_auto(seeded_page, base_url):
    """Approve 모드 자동 선택 시 임계값 슬라이더 영역이 표시되어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    _expand_advanced(seeded_page)
    seeded_page.click('[data-mode="auto"]')
    is_hidden = seeded_page.evaluate(
        "document.getElementById('approveThresholds').classList.contains('is-hidden')"
    )
    assert not is_hidden


def test_semi_auto_hint_visible_only_when_semi_auto(seeded_page, base_url):
    """반자동 모드 선택 시에만 반자동 안내 힌트(#semiAutoHint)가 노출되어야 한다.

    UI 리디자인(a1aedd1) 이후 Telegram Chat ID 는 ③ 알림 채널 카드로 이동했으므로
    telegramChatRow 대신 semiAutoHint 가시성으로 검증한다.
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    _expand_advanced(seeded_page)
    # 기본(disabled): semiAutoHint 숨김
    hidden_default = seeded_page.evaluate(
        "document.getElementById('semiAutoHint').classList.contains('is-hidden')"
    )
    assert hidden_default
    # semi-auto: semiAutoHint 노출
    seeded_page.click('[data-mode="semi-auto"]')
    hidden_semi = seeded_page.evaluate(
        "document.getElementById('semiAutoHint').classList.contains('is-hidden')"
    )
    assert not hidden_semi


def test_merge_threshold_hidden_when_auto_merge_off(seeded_page, base_url):
    """Auto Merge 비활성 시 Merge 임계값 영역이 숨겨져야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    # 초기에는 auto_merge 꺼져 있음
    is_hidden = seeded_page.evaluate(
        "document.getElementById('mergeThresholdRow').classList.contains('is-hidden')"
    )
    assert is_hidden


def test_settings_form_submit_redirects(seeded_page, base_url):
    """설정 저장 후 같은 설정 페이지로 리다이렉트되어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    _expand_advanced(seeded_page)
    seeded_page.click('[data-mode="auto"]')
    seeded_page.locator("#saveBtn").click()
    seeded_page.wait_for_load_state("networkidle", timeout=5000)
    assert "/settings" in seeded_page.url


def test_gate_mode_persists_after_save(seeded_page, base_url):
    """저장한 Gate 모드가 리로드 후에도 유지되어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    _expand_advanced(seeded_page)
    seeded_page.click('[data-mode="auto"]')
    seeded_page.locator("#saveBtn").click()
    seeded_page.wait_for_load_state("networkidle", timeout=5000)
    # 리로드 후 advanced 모드로 전환해야 approve_mode 버튼이 보임
    # After reload, switch to advanced mode so approve_mode button is visible
    _expand_advanced(seeded_page)
    cls = seeded_page.get_attribute('[data-mode="auto"]', "class") or ""
    assert "active" in cls


def test_preset_standard_persists_after_save(seeded_page, base_url):
    """표준 프리셋 Apply 버튼 클릭 후 저장하면 리로드 후에도 값이 유지되어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    seeded_page.locator("#preset-standard summary").click()
    seeded_page.wait_for_timeout(300)
    seeded_page.locator("#preset-standard .preset-apply-btn").click()
    seeded_page.wait_for_timeout(300)
    seeded_page.locator("#saveBtn").click()
    seeded_page.wait_for_load_state("networkidle", timeout=5000)
    # 저장 후 approve_mode=auto 확인
    cls = seeded_page.get_attribute('[data-mode="auto"]', "class") or ""
    assert "active" in cls


def test_single_column_layout_on_mobile(seeded_page, base_url):
    """375px 뷰포트에서 설정 그리드가 1컬럼이어야 한다."""
    seeded_page.set_viewport_size({"width": 375, "height": 812})
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    columns = seeded_page.evaluate(
        "getComputedStyle(document.querySelector('.settings-grid')).gridTemplateColumns"
    )
    # 1열이면 단일 값(예: "860px" 또는 "375px" 등 하나의 값)
    # Single column: one value (e.g. "860px" or "375px").
    assert columns.count(" ") == 0 or columns.strip().split() == [columns.strip().split()[0]]


# 🔴 **다수 자식** `.settings-grid` 를 찾는다 — 첫 인스턴스가 아니다 (#1587).
#    settings.html 의 세 grid 는 전부 직계 `.s-card` 가 1개라 CSS 규칙
#    `:has(> .s-card:only-child) { grid-template-columns: 1fr; }` 이 의도적으로 1열로 만든다.
#    `querySelector('.settings-grid')`(첫 인스턴스)로 재면, 나중에 다수 자식 grid 가
#    **첫 번째가 아닌 자리에** 생겨도 여전히 single-child 를 재게 된다.
#    `display` 가 grid 가 아닌 것(숨은 `adv-only`)은 제외한다 — 레이아웃 값이 뜻을 갖지 않는다.
# Find a MULTI-child grid, not the first one: a later multi-child grid could be added
# anywhere, and a hidden grid's computed columns are meaningless.
_MULTI_CHILD_GRID_COLUMNS_JS = """() => {
  const grids = Array.from(document.querySelectorAll('.settings-grid'));
  const multi = grids.find(g => {
    const cs = getComputedStyle(g);
    return cs.display === 'grid' && g.querySelectorAll(':scope > .s-card').length > 1;
  });
  return multi ? getComputedStyle(multi).gridTemplateColumns : null;
}"""


def test_two_column_layout_on_desktop(seeded_page, base_url):
    """1024px 뷰포트에서 **다수 자식** 설정 그리드가 2컬럼이어야 한다.

    🔴 옛 판은 `@pytest.mark.skip` 무조건 skip 이라 로컬·CI 어디서도 실행된 적이 없고,
    재활성화가 사람 기억에만 달려 있었다. 그 사유가 적어 둔 조건
    (「재활성화 시점 = 다수 자식 grid 인스턴스 도입 시」)을 **코드로 옮긴다** — 조건이
    생기는 순간 이 시험이 스스로 깨어난다 (#1587).

    지금은 세 grid 전부 직계 `.s-card` 가 1개라 조건이 없어 skip 된다. 그 skip 이
    무조건 skip 과 구별된다는 것은 아래 짝 시험이 증명한다.
    The reactivation condition lived only in prose; it is now the code's own predicate.
    """
    seeded_page.set_viewport_size({"width": 1024, "height": 768})
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    columns = seeded_page.evaluate(_MULTI_CHILD_GRID_COLUMNS_JS)
    if columns is None:
        pytest.skip(
            "다수 자식 `.settings-grid` 가 아직 없다 — 모든 인스턴스가 single-child 라 "
            "`:has(> .s-card:only-child)` 규칙이 의도적으로 1열로 만든다. "
            "그런 영역이 생기면 이 시험은 자동으로 실행된다."
        )
    # 2열: 값 사이에 공백이 있어야 함 (예: "430px 430px")
    # Two columns: values must be space-separated (e.g. "430px 430px").
    parts = columns.strip().split()
    assert len(parts) == 2, f"데스크탑에서 2열이어야 하는데 '{columns}' 반환됨"


def test_the_desktop_two_column_check_judges_when_a_multi_child_grid_exists(
    seeded_page, base_url
):
    """🔴 위 조건부 skip 이 **무조건 skip 과 구별되는지** 증명한다.

    조건을 만족시키면(다수 자식 grid 를 DOM 에 심으면) 셀렉터가 그것을 찾아 **판정한다**.
    이 짝이 없으면 「조건부로 바꿨다」는 주장이 공허하다 — 조건이 영영 거짓이어도
    아무도 모른다. 템플릿은 건드리지 않는다(시각 변경이 아니다).
    Without this pair, a conditional skip whose condition is never true is indistinguishable
    from an unconditional one.
    """
    seeded_page.set_viewport_size({"width": 1024, "height": 768})
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    assert seeded_page.evaluate(_MULTI_CHILD_GRID_COLUMNS_JS) is None, (
        "심기 전에 이미 다수 자식 grid 가 있다 — 그렇다면 위 시험이 skip 이 아니어야 한다"
    )
    seeded_page.evaluate("""() => {
      const g = document.createElement('div');
      g.className = 'settings-grid';
      g.innerHTML = '<div class="s-card"></div><div class="s-card"></div>';
      document.body.appendChild(g);
    }""")
    columns = seeded_page.evaluate(_MULTI_CHILD_GRID_COLUMNS_JS)
    assert columns is not None, "심은 다수 자식 grid 를 셀렉터가 못 찾았다 — 조건식이 틀렸다"
    parts = columns.strip().split()
    assert len(parts) == 2, f"다수 자식 grid 는 데스크탑에서 2열이어야 하는데 '{columns}' 반환됨"


# ── Settings 재설계 E2E 테스트 (2026-04-21) ──────────────────────────

def test_six_card_titles_present(seeded_page, base_url):
    """6 카드 의도 기반 제목이 모두 **렌더된 요소로** 존재해야 한다.

    🔴 이 테스트는 두 겹으로 고장나 있었다 (2026-08-05, R52):
    (1) 기본 locale 이 en 인데 한국어 리터럴을 기대했고,
    (2) 더 나쁘게 — `page.content()` 부분문자열 매칭이라 5개 단언 중 4개가
        **렌더된 제목이 아니라 템플릿에 남은 한국어 HTML 주석**(`<!-- ② PR 동작 규칙 …`)에
        매칭돼 통과했다. 즉 제목을 전부 지워도 초록인 **거짓 관측자**였다.
        '위험 구역'만 Jinja 주석(`{# #}`, 출력 제거)이라 매칭이 끊겨 유일하게 빨갛다.
    그래서 문자열만 영어로 바꾸는 수정은 같은 함정을 재생산한다 — 주석은 여전히 매칭된다.
    **렌더된 `.hdr-title` 요소의 textContent** 로 본다.

    This test was doubly broken: it expected Korean literals while the default locale
    is en, and — worse — 4 of 5 assertions matched Korean *HTML comments* in the
    template rather than rendered titles, so it stayed green even if every title were
    deleted. Assert on rendered `.hdr-title` elements instead.
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    titles = seeded_page.eval_on_selector_all(
        ".hdr-title", "els => els.map(e => e.textContent.trim())"
    )
    # Phase 2A Progressive 재설계 — 카드 평탄화 + W2 수신/발신 분리 + 의도 기반 명명
    # Phase 2A Progressive redesign — cards flattened + W2 inbound/outbound split
    for expected in (
        "PR Behavior Rules",
        "Outbound Channels",
        "Post-event automation",
        "Integration & Auth (Inbound)",
        "Danger zone",
    ):
        assert expected in titles, f"카드 제목 '{expected}' 누락 — 렌더된 제목: {titles}"
    # 구 카드명 잔존 부재 가드 / Old card names must not linger
    body = seeded_page.content()
    assert "분석 동작 규칙" not in body, "구 카드명 '분석 동작 규칙' 잔존"
    assert "Push / 배포 이벤트" not in body, "구 카드명 'Push / 배포 이벤트' 잔존"
    assert "알림 발신 채널" not in body, "구 카드명 '알림 발신 채널' 잔존"
    assert "통합 &amp; 연결" not in body, "구 카드명 '통합 & 연결' 잔존"


def test_preset_diff_preview_has_nine_rows(seeded_page, base_url):
    """프리셋 카드 펼침 시 9개 필드 diff 테이블이 렌더링되어야 한다.

    P1: renderPresetDiff() — 펼침 이벤트에 diff 테이블 채움 (자동 적용 아님).
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    seeded_page.locator("#preset-minimal summary").click()
    seeded_page.wait_for_timeout(300)
    rows = seeded_page.locator("#preset-diff-minimal tr").count()
    expected = _PRESET_DIFF_ROWS["minimal"]
    assert rows == expected, f"minimal 프리셋 diff 행 {expected}개 기대, 실제 {rows}"
    # 🔴 행수만 세면 생략 규칙(#1041)이 죽어도 다른 이유로 6 이 나오면 초록이다 — 규칙을 직접 단언.
    # Counting rows alone would stay green if the omission rule (#1041) died but some other
    # change produced 6 anyway. Assert the rule itself: inert thresholds must be absent.
    diff_text = seeded_page.locator("#preset-diff-minimal").inner_text()
    # 🔴 **대조군 먼저** — 존재해야 할 라벨이 실제로 잡히는지 확인하지 않으면, 아래 부재 단언은
    #    "라벨 문자열이 애초에 안 맞아서" 항상 통과하는 공허한 가드가 된다.
    #    (첫 판이 정확히 그랬다: `label[for=...]` 로 찾았는데 그런 요소가 리포에 0개라
    #     항상 키 이름으로 폴백해 매칭이 영영 실패 → 규칙을 지워도 초록. Grok claim-review 적발.)
    #    Positive control first: without it the absence assertions below pass vacuously.
    assert "Auto Merge" in diff_text, (
        f"대조군 실패 — 존재해야 할 라벨을 못 찾았다. 아래 부재 단언은 무의미하다. diff={diff_text!r}"
    )
    for inert_label in ("Approve Threshold", "Reject Threshold", "Merge Threshold"):
        assert inert_label not in diff_text, (
            f"minimal 은 '{inert_label}' 가 무효라 diff 에서 생략돼야 하는데 남아 있다"
        )


def test_preset_diff_marks_unchanged_fields_without_lowering_contrast(seeded_page, base_url):
    """현재값과 같은 필드는 약하게 표시하되, 글자 대비를 긎지 않는다.

    🔴 이 시험은 원래 `opacity:.45` 를 붙들고 있었다 — 그 값은 합성 후 대비가
    dark 2.52 · light 2.08 · pastel 2.18 · catppuccin 2.98 로 **네 테마 전부 AA
    미달**이다(#1639 W9 실측). 알파로 흐리면 대비는 항상 내려간다 — 구분은
    «약한 글자색» 으로 한다. 시험이 결함을 고정하면 수정이 red 로 돌아온다.

    Unchanged rows must be de-emphasised by color token, never by alpha.
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    seeded_page.locator("#preset-minimal summary").click()
    seeded_page.wait_for_timeout(300)
    res = seeded_page.evaluate(
        """() => {
            const rows = Array.from(
                document.querySelectorAll('#preset-diff-minimal tr'));
            return {
                same: rows.filter(r => r.classList.contains('pt-row-same')).length,
                faded: rows.filter(
                    r => parseFloat(getComputedStyle(r).opacity) < 0.99).length,
                total: rows.length,
            };
        }"""
    )
    # 기본 config 는 minimal 에 가까워 최소 3개 이상 불변 필드 존재
    assert res["same"] >= 3, f"변경 없는 행 3개 이상 기대, 실제 {res}"
    assert res["faded"] == 0, (
        f"행을 알파로 흐리게 하고 있다({res}) — 합성 대비가 AA 미달로 떨어진다")


def test_preset_diff_shows_the_current_value_as_text(seeded_page, base_url):
    """현재 값에 태그가 들어 있어도 미리보기 표는 글자로 보여 준다. / Markup in a current value stays text."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    seeded_page.evaluate("document.getElementById('approveModeValue').value = '<b id=\"injected\">x</b>'")
    seeded_page.locator("#preset-strict summary").click()
    table = seeded_page.locator("#preset-diff-strict")
    expect(table).to_contain_text('<b id="injected">x</b>')
    expect(table.locator("#injected")).to_have_count(0)


def test_p2_highlight_applied_on_apply(seeded_page, base_url):
    """프리셋 Apply 버튼 클릭 시 변경된 필드에 .preset-just-applied 클래스가 부착되어야 한다.

    P2: flashPresetChanges() + @keyframes preset-flash 2.5s.
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    # strict 프리셋 — 현재(기본)와 차이가 많아 하이라이트 대상 다수
    # strict preset — many differences from the current (default) state → many highlighted fields.
    seeded_page.locator("#preset-strict summary").click()
    seeded_page.wait_for_timeout(200)
    seeded_page.locator("#preset-strict .preset-apply-btn").click()
    # 클릭 직후 곧바로 클래스 존재 확인 (2.5초 타이머 전)
    # Verify class presence immediately after click (before the 2.5s timer fires).
    seeded_page.wait_for_timeout(100)
    highlighted = seeded_page.evaluate(
        "document.querySelectorAll('.preset-just-applied').length"
    )
    assert highlighted >= 1, f"preset-just-applied 클래스 1개 이상 기대, 실제 {highlighted}"


def test_railway_alerts_toggle_switch_visible(seeded_page, base_url):
    """railway_deploy_alerts 가 toggle-switch label 안에 있고 보여야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    is_in_toggle_switch = seeded_page.evaluate(
        """() => {
            const input = document.querySelector('input[name="railway_deploy_alerts"]');
            if (!input) return false;
            const parent = input.closest('label');
            return parent ? parent.classList.contains('toggle-switch') : false;
        }"""
    )
    assert is_in_toggle_switch, "railway_deploy_alerts 가 toggle-switch label 내부에 없음"


def test_railway_api_token_mask_toggle(seeded_page, base_url):
    """Railway API 토큰 👁️ mask-toggle 버튼으로 password ↔ text 전환."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    token_input = seeded_page.locator('input[name="railway_api_token"]')
    # 초기 password 타입
    assert token_input.get_attribute("type") == "password"
    # mask-toggle 버튼 클릭 → text 전환
    seeded_page.evaluate(
        """() => {
            const input = document.querySelector('input[name="railway_api_token"]');
            const btn = input.nextElementSibling;
            btn.click();
        }"""
    )
    seeded_page.wait_for_timeout(100)
    assert token_input.get_attribute("type") == "text"


def test_railway_api_token_in_main_form(seeded_page, base_url):
    """Railway API 토큰 input 이 form='settingsForm' 속성으로 메인 폼에 바인딩되어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    form_attr = seeded_page.get_attribute('input[name="railway_api_token"]', "form")
    assert form_attr == "settingsForm", f"railway_api_token form 속성이 'settingsForm' 이어야 하는데 {form_attr!r}"


def test_save_error_forces_advanced_mode(seeded_page, base_url):
    """?save_error=1 쿼리로 접근 시 자동으로 advanced 모드로 전환되어야 한다.

    Phase 2A Progressive 재설계: advanced-details 제거, save_error → data-settings-mode='advanced' 강제.
    Phase 2A Progressive: advanced-details removed; save_error forces data-settings-mode='advanced'.
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}?save_error=1")
    seeded_page.wait_for_timeout(300)
    mode = seeded_page.evaluate(
        "document.body.getAttribute('data-settings-mode')"
    )
    assert mode == "advanced", f"save_error=1 시 data-settings-mode='advanced' 기대, 실제 {mode!r}"


def test_save_success_keeps_simple_mode(seeded_page, base_url):
    """?saved=1 (성공) 쿼리로 접근 시 모드는 유지 (강제 전환 없음).

    Phase 2A: localStorage 또는 서버 신호 또는 simple default — saved 는 강제 전환 사유 아님.
    """
    _reset_repo_config()
    seeded_page.goto(f"{base_url}{SETTINGS_URL}?saved=1")
    seeded_page.wait_for_timeout(300)
    mode = seeded_page.evaluate(
        "document.body.getAttribute('data-settings-mode')"
    )
    # 기본값은 simple (localStorage 비어있고 서버 신호 없음 — 시드 리포는 기본 설정)
    # Default is simple when localStorage empty and server signals no advanced fields.
    assert mode == "simple", f"saved=1 시 simple 모드 유지 기대, 실제 {mode!r}"


def test_auto_merge_in_pr_card(seeded_page, base_url):
    """auto_merge 체크박스가 PR Behavior Rules 카드 안에 있어야 한다 (이벤트 후 자동화 카드 아님).

    Phase 2A Progressive 재설계: 카드명이 'PR 동작 규칙' / 'PR Behavior Rules'.
    사이클 84 i18n 18 PR 후 default locale 영문 — 영문 기대값 (사이클 89 P0-2 학습).
    """
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    card_title = seeded_page.evaluate(
        """() => {
            const input = document.querySelector('input[name="auto_merge"]');
            if (!input) return null;
            const card = input.closest('.s-card');
            if (!card) return null;
            const title = card.querySelector('.hdr-title');
            return title ? title.textContent.trim() : null;
        }"""
    )
    assert card_title == "PR Behavior Rules", (
        f"auto_merge 의 상위 카드 타이틀이 'PR Behavior Rules' 여야 하는데 '{card_title}' 임"
    )


def test_danger_zone_outside_main_form(seeded_page, base_url):
    """위험 구역(리포 삭제 form)이 메인 <form id='settingsForm'> 바깥에 있어야 한다."""
    seeded_page.goto(f"{base_url}{SETTINGS_URL}")
    outside = seeded_page.evaluate(
        """() => {
            const main = document.getElementById('settingsForm');
            if (!main) return false;
            const dangerBtn = document.querySelector('form[action$="/delete"] button[type="submit"]');
            if (!dangerBtn) return false;
            return !main.contains(dangerBtn);
        }"""
    )
    assert outside, "위험 구역 삭제 버튼이 메인 폼 바깥에 있어야 함"
