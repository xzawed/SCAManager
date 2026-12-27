"""E2E 회귀 가드 — catppuccin 토큰 누락 + WCAG 2.5.5 모바일 클릭 영역.

7-에이전트 정합성 검증 (2026-05-02) P1 #5 후속.
도입 배경:
  - cleanup PR #169 — catppuccin(구 claude-dark) 테마가 settings 페이지 토큰 8종 (`--save-btn-bg`,
    `--grad-gate/merge/notify/hook`, `--title-gradient`, `--btn-gate-active-*`,
    `--hint-*`, `--hook-btn-*`) 미정의로 카드 헤더가 흰색/투명 깨졌던 사고.
  - UI 감사 Step A — WCAG 2.5.5 Target Size — 모바일 (≤768px) 인터랙티브 요소
    `.btn`/`.btn--sm`/`.nav-hamburger`/`.nav-logout-btn` min-height ≥40~44px 의무.
  - 2026-05-11 UI 리디자인: claude-dark → catppuccin, glass → pastel 로 테마 명칭 변경.

본 테스트는 두 영역의 회귀를 e2e 레벨에서 차단한다.
"""
# E2E regression guards — catppuccin token regression + WCAG 2.5.5 mobile click area.

import contextlib
import json
import os

import pytest

from e2e.conftest import (CONFIG_MODEL_ID, CONFIG_USER_ID, DELTA_DAYS,
                          DETAIL_AI_SUMMARY, DETAIL_FILE_FEEDBACK_PATH,
                          DETAIL_PR_NUMBER, EMPTY_USER_ID, NOANALYSIS_USER_ID,
                          SHRINK_USER_ID,
                          DELTA_REPO_SCORES, DELTA_SUGGESTION_COUNTS,
                          DELTA_USERS,
                          FRESH_FIRST_REPO, FRESH_LOGIN, FRESH_PROBLEM_FILE,
                          FRESH_SUGGESTION, FRESH_UNSCORED_REPO, FRESH_USER_ID,
                          SETTLED_FLAT_LOGIN, SETTLED_FLAT_USER_ID,
                          SETTLED_UP_LOGIN, SETTLED_UP_USER_ID,
                          BUSY_LOGIN, BUSY_REPO, BUSY_RETIRED_MODEL, BUSY_USER_ID,
                          INSIGHT_LANGUAGE, REPO_NARRATIVE_TEXT, SECURITY_LONG_SECRET_TYPE,
                          VARIANT_BREAKDOWN, VARIANT_FEEDBACKS,
                          acting_as, apply_theme, claude_api_call_count, delta_repo_name,
                          rls_catalog_double, repo_insight_call_held, repo_narrative_state,
                          stale_webhook_listing, unverified_trend_day,
                          expected_avg_delta, expected_cost_delta,
                          expected_score_delta, insight_call_held, insight_key_window,
                          keep_fresh_analysis_in_this_month)


# ── A. catppuccin 토큰 회귀 가드 (cleanup PR #169 사고 차단) ─────────────────


def _set_catppuccin(page) -> None:
    """헬퍼 — catppuccin 테마로 전환 후 적용 확인.

    드롭다운 → catppuccin 옵션 클릭 → body[data-theme=catppuccin] 단언.
    (2026-05-11 UI 리디자인 전 이름: claude-dark)
    """
    # Helper — switch to catppuccin theme and assert it applied (formerly claude-dark).
    page.click("#themeToggle")
    page.wait_for_selector(".theme-switcher.open", timeout=2000)
    # 🔴 항목 속성은 `data-theme-target` (#639) — 적용된 테마를 읽는 body[data-theme] 와 별개 축
    # Entry attribute is `data-theme-target` (#639); the applied theme is body[data-theme].
    page.click('.theme-option[data-theme-target="catppuccin"]')
    assert page.get_attribute("body", "data-theme") == "catppuccin"


def test_catppuccin_settings_tokens_defined(seeded_page, base_url):
    """catppuccin 테마에서 settings 페이지의 8 토큰 모두 정의되어 있어야 한다.

    회귀 사례: cleanup PR #169 이전 settings 페이지가 catppuccin(구 claude-dark) 토큰 미정의로
    `var(--save-btn-bg)` 등이 invalid → 카드 헤더 흰색 / 저장 버튼 투명 깨짐.
    """
    # Regression guard: cleanup PR #169 — catppuccin settings tokens were missing,
    # causing card headers / save button to render blank.
    seeded_page.goto(f"{base_url}/repos/owner/testrepo/settings")
    _set_catppuccin(seeded_page)

    # 토큰이 모두 정의되어 있어야 함 (빈 문자열이면 미정의 = invalid var())
    # All tokens must be defined (empty value = undefined = invalid).
    #
    # 🔴 이 목록은 «settings 가 실제로 읽는» 토큰만 담는다. `--save-btn-bg` 는 소비자가
    #    0곳인데 이 단언이 존재를 계약으로 붙들고 있어서 죽은 채로 남아 있었다(#1639 W19).
    #    되살리면 `tests/unit/ui/test_no_dead_design_tokens.py` 가 red 가 된다.
    #    같은 축의 단위 시험 3건을 고쳤는데 이 e2e 만 남아 CI 에서 red 가 났다 —
    #    「존재를 요구하는 계약」은 단위와 e2e **두 곳**에 흩어져 있다.
    required = [
        "--grad-gate",
        "--grad-merge",
        "--grad-notify",
        "--grad-hook",
        "--title-gradient",
        "--hint-bg",
        "--hook-btn-bg",
    ]
    # catppuccin 토큰은 body[data-theme="catppuccin"] 스코프 → document.body 에서 조회
    # catppuccin tokens scoped to body[data-theme=catppuccin] — query document.body.
    for token in required:
        value = seeded_page.evaluate(
            f"getComputedStyle(document.body).getPropertyValue('{token}').trim()"
        )
        assert value, f"catppuccin 테마에 {token} 미정의 (settings 페이지 깨짐 위험)"


def test_catppuccin_dashboard_renders_without_token_failure(page, base_url):
    """catppuccin 테마 적용 후 dashboard 페이지가 정상 렌더되고 body 배경이 투명이 아니어야 한다.

    회귀 사례: --bg-app 등 핵심 토큰 미정의 시 body 배경이 transparent → 시각 깨짐.
    """
    # Regression guard: missing --bg-app etc. would render body bg transparent.
    page.goto(f"{base_url}/dashboard")
    _set_catppuccin(page)

    # body 배경이 transparent / rgba(0,0,0,0) 가 아니어야 함
    # body bg must not be transparent / rgba(0,0,0,0).
    bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
    assert bg not in ("rgba(0, 0, 0, 0)", "transparent"), (
        f"catppuccin dashboard body 배경 투명 — 토큰 누락 의심: {bg}"
    )


def test_catppuccin_grade_aliases_defined(page, base_url):
    """catppuccin 테마에서 등급 색 alias (--grade-a/b/c/d/f) 가 모두 정의되어 있어야 한다.

    회귀 사례: 등급 색 미정의 시 overview 카드의 등급 뱃지가 색상 없이 렌더.
    """
    # Regression guard: missing --grade-* aliases would render overview grade badges colorless.
    page.goto(base_url)
    _set_catppuccin(page)

    # 등급 alias 도 body[data-theme="catppuccin"] 스코프
    # Grade aliases scoped to body[data-theme=catppuccin] too.
    for grade in ["a", "b", "c", "d", "f"]:
        token = f"--grade-{grade}"
        value = page.evaluate(
            f"getComputedStyle(document.body).getPropertyValue('{token}').trim()"
        )
        assert value, f"catppuccin 테마에 {token} 미정의"


# ── B. WCAG 2.5.5 모바일 클릭 영역 회귀 가드 (UI 감사 Step A) ─────────────────

_MOBILE_VIEWPORT = {"width": 375, "height": 812}  # iPhone X/11/12/13 sm
_DESKTOP_VIEWPORT = {"width": 1024, "height": 768}
# 대비·포커스 감사의 기본 뷰포트 — 리터럴로 흩어 두면 축을 바꿀 수 없다(회고 P2-60).
_WIDE_VIEWPORT = {"width": 1440, "height": 900}


def _min_height_px(page, selector: str) -> float:
    """헬퍼 — 셀렉터의 computed min-height 를 px 단위 float 반환.

    미존재 셀렉터 / 'auto'·'normal' 등 비px 값 = 둘 다 fail-fast (silent skip·0.0 금지, 사이클 158 회고 P2).
    """
    # Helper — return computed min-height in px; missing selector OR non-px value → fail-fast (no silent 0.0).
    # Playwright page.evaluate 는 단일 expression 또는 arrow function 만 허용
    # Playwright page.evaluate accepts a single expression OR an arrow function.
    raw = page.evaluate(
        f"() => {{"
        f"  const el = document.querySelector({selector!r});"
        f"  if (!el) return null;"
        f"  return getComputedStyle(el).minHeight;"
        f"}}"
    )
    if raw is None:
        # fail-fast — 셀렉터 미존재 = 페이지 구조 회귀 (silent skip 금지, 사이클 157 #9).
        # docstring 의 fail-fast 의도 정합. 호출처(.btn--sm) 는 overview 에 정적 존재 보장(L178).
        # Missing selector = structural regression — fail rather than silently skip.
        pytest.fail(f"셀렉터 '{selector}' 미존재 — 페이지 구조 회귀 (fail-fast)")
    if not raw.endswith("px"):
        # 비px(auto/normal) = WCAG 타깃 CSS 룰 미적용 회귀 — silent 0.0 대신 raw 값과 함께 fail-fast.
        # Non-px (auto/normal) = CSS rule not applied (regression) — fail-fast with raw value.
        pytest.fail(f"셀렉터 '{selector}' min-height='{raw}' (비px) — CSS 룰 미적용 회귀 (fail-fast)")
    return float(raw[:-2])


def _measure_injected_btn_min_height(page, btn_class: str) -> float:
    """헬퍼 — `<a class="{btn_class}">` 를 nav 외부에 동적 주입해 computed min-height 측정.

    overview 페이지가 `.btn--sm` 만 가지므로 정적 셀렉터로는 base `.btn` 규칙 측정 불가.
    DOM 주입 방식이 매체 쿼리 + 클래스 룰을 모두 적용한 결과를 안정적으로 노출한다.
    비px 값 = .btn CSS 룰 미적용 회귀 → fail-fast (silent 0.0 금지 — `_min_height_px` 와 일관, #740).
    """
    # Helper — inject a stub <a> with the desired class to measure CSS @media + class rule output.
    raw = page.evaluate(
        "(cls) => {"
        "  const el = document.createElement('a');"
        "  el.className = cls;"
        "  el.href = '#';"
        "  el.textContent = 'probe';"
        "  document.body.appendChild(el);"
        "  const h = getComputedStyle(el).minHeight;"
        "  el.remove();"
        "  return h;"
        "}",
        btn_class,
    )
    if not raw or not raw.endswith("px"):
        # 주입 요소 min-height 가 비px = .btn CSS 룰 미적용 회귀 — silent 0.0 대신 fail-fast (#740 일관).
        # Injected element non-px min-height = .btn CSS rule not applied — fail-fast (consistent with #740).
        pytest.fail(f"주입 '{btn_class}' min-height='{raw}' (비px) — .btn CSS 룰 미적용 회귀 (fail-fast)")
    return float(raw[:-2])


def test_mobile_btn_min_height_44(page, base_url):
    """모바일 viewport (375px) 에서 .btn 의 min-height 가 44px 이상이어야 한다 (WCAG 2.5.5).

    회귀 사례: @media (max-width: 768px) 분기에서 .btn min-height: 44px 누락 시
    iOS 사용자 클릭 영역 작아 mis-tap 빈발.
    """
    # WCAG 2.5.5 Target Size — .btn must be ≥44px on mobile.
    page.set_viewport_size(_MOBILE_VIEWPORT)
    page.goto(base_url)
    height = _measure_injected_btn_min_height(page, "btn btn-primary")
    assert height >= 44, f"모바일 .btn min-height = {height}px (≥44px 필요 — WCAG 2.5.5)"


def test_mobile_btn_sm_min_height_40(page, base_url):
    """모바일 viewport 에서 .btn--sm 의 min-height 가 40px 이상이어야 한다.

    .btn--sm 은 보조 액션 — WCAG 권장 최소(40px) 적용.
    """
    # WCAG 2.5.5 — .btn--sm minimum 40px on mobile (reduced for secondary actions).
    page.set_viewport_size(_MOBILE_VIEWPORT)
    page.goto(base_url)
    # overview 의 실제 .btn--sm 셀렉터 사용 — 정적 존재 보장
    # Use real .btn--sm selector on overview — guaranteed to exist.
    height = _min_height_px(page, "a.btn--sm")
    assert height >= 40, f"모바일 .btn--sm min-height = {height}px (≥40px 필요)"


def test_mobile_nav_hamburger_44x44(page, base_url):
    """모바일 viewport 에서 .nav-hamburger 가 ≥44x44 영역이어야 한다.

    회귀 사례: nav 햄버거 버튼이 모바일에서 24x24 정도면 mis-tap 빈발.
    """
    # WCAG 2.5.5 — .nav-hamburger must be ≥44x44 on mobile.
    page.set_viewport_size(_MOBILE_VIEWPORT)
    page.goto(base_url)
    raw_height = page.evaluate(
        "() => {"
        "  const el = document.querySelector('.nav-hamburger');"
        "  if (!el) return null;"
        "  const cs = getComputedStyle(el);"
        "  return [cs.minWidth, cs.minHeight];"
        "}"
    )
    if raw_height is None:
        # fail-fast — .nav-hamburger 는 e2e conftest 가 current_user 를 override(get_current_user)하므로
        # 항상 렌더(base.html:635 `{% if current_user %}`). 미존재 = 진짜 회귀 (사이클 157 #9).
        # The e2e conftest overrides get_current_user, so .nav-hamburger always renders; absence = regression.
        pytest.fail(".nav-hamburger 셀렉터 미존재 — current_user 인증 시 항상 렌더 (fail-fast)")
    min_w_str, min_h_str = raw_height
    assert min_w_str.endswith("px") and min_h_str.endswith("px"), (
        f".nav-hamburger min-w/h px 단위 아님 — minWidth={min_w_str}, minHeight={min_h_str}"
    )
    min_w, min_h = float(min_w_str[:-2]), float(min_h_str[:-2])
    assert min_w >= 44, f".nav-hamburger min-width = {min_w}px (≥44px 필요)"
    assert min_h >= 44, f".nav-hamburger min-height = {min_h}px (≥44px 필요)"


def test_desktop_btn_no_mobile_min_height(page, base_url):
    """데스크탑 viewport (1024px) 에서 .btn min-height 가 44px 미만이어야 한다.

    회귀 가드: 모바일 분기 (@media max-width: 768px) 가 데스크탑에 누수되지 않는지 확인.
    @media 가 잘못 작성되어 데스크탑에도 44px 가 적용되면 데스크탑 UI 가 어색해짐.
    """
    # Regression guard: ensure mobile @media rules don't leak into desktop viewport.
    page.set_viewport_size(_DESKTOP_VIEWPORT)
    page.goto(base_url)
    # DOM 주입 .btn 으로 데스크탑 분기에서 min-height 가 44px 미만임을 확인
    # Use DOM-injected .btn to verify desktop has no mobile-only min-height.
    height = _measure_injected_btn_min_height(page, "btn btn-primary")
    assert height < 44, (
        f"데스크탑 .btn min-height = {height}px — 모바일 분기 누수 의심"
        " (@media max-width:768px 가 데스크탑 적용 중)"
    )


# ── D. UI 감사 후속 — 가로 넘침 · accent 대비 · 테마 속성 일치 ─────────────
# UI audit follow-up: horizontal overflow, on-accent contrast, theme attribute agreement.

_NARROW_VIEWPORTS = [(320, 640), (375, 667)]

# 🔴 색 파서를 따로 둔다 — `color-mix()` 는 `color(srgb r g b)` 로 직렬화되고 그 성분은
#    0~1 실수다. `rgb()` 의 0~255 와 같은 자로 읽으면 거의 «검정» 으로 재서, 실제로는
#    통과하는 색을 미달로, 미달인 색을 통과로 보고할 수 있다. 이 리포는
#    `settings.html::--text-desc` 가 `color-mix` 를 쓴다.
# color-mix() serializes as `color(srgb r g b)` whose components are 0..1, not 0..255.
_PARSE_COLOR_JS = r"""
  const parse = c => { c=(c||'').trim(); if(!c) return null;
  // 토큰 값(`getPropertyValue`)은 저자가 쓴 «16진» 그대로 온다 — computed 색만 다루면
  // 토큰과 대조할 수 없다. 실제로 이 갈래가 없어 관측 0건이 났었다.
  // Token values come back as authored hex; without this branch nothing matches.
  const h=c.match(/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/);
  if (h) { let x=h[1]; if(x.length===3) x=x.split('').map(d=>d+d).join('');
    return {r:parseInt(x.slice(0,2),16), g:parseInt(x.slice(2,4),16),
            b:parseInt(x.slice(4,6),16), a:1}; }
  const m=c.match(/[-\d.]+(?:e[-+]?\d+)?/g); if(!m) return null;
  if (/^color\(/.test(c)) {
    if (!/^color\(\s*srgb[\s(]/.test(c)) return null;   // display-p3 등은 못 잰다 → null
    const n = /\//.test(c) && m.length>=4 ? m.slice(-4) : m.slice(-3).concat([1]);
    return {r:+n[0]*255, g:+n[1]*255, b:+n[2]*255, a:+n[3]};
  }
  return {r:+m[0],g:+m[1],b:+m[2],a:m.length>3?+m[3]:1}; };
"""

# 대비 계산 — 알파를 조상 위로 합성한 «칠해지는» 색으로 잰다.
# Contrast helper: composite alpha up the ancestor chain to the painted color.
_CONTRAST_JS = r"""
(sel) => {
""" + _PARSE_COLOR_JS + r"""
  const el = document.querySelector(sel);
  if (!el) return {found: false};
  const over = (f,b) => { const a=f.a+b.a*(1-f.a); if(!a) return {r:0,g:0,b:0,a:0};
    return {r:(f.r*f.a+b.r*b.a*(1-f.a))/a, g:(f.g*f.a+b.g*b.a*(1-f.a))/a,
            b:(f.b*f.a+b.b*b.a*(1-f.a))/a, a}; };
  const paintedBg = n => { let acc={r:255,g:255,b:255,a:1}; const chain=[];
    for(let x=n;x;x=x.parentElement) chain.push(x);
    for(let i=chain.length-1;i>=0;i--){ const cs=getComputedStyle(chain[i]);
      const c=parse(cs.backgroundColor); if(c&&c.a>0) acc=over(c,acc);
      const bi=cs.backgroundImage;
      if(bi&&bi!=='none'){ const g=(bi.match(/rgba?\([^)]+\)/g)||[]).map(parse).filter(Boolean);
        if(g.length) acc=over({...g[0],a:1},acc); }        // 그라디언트 첫 정지점으로 근사
    } return acc; };
  const lum = c => { const f=v=>{v/=255; return v<=0.03928?v/12.92:Math.pow((v+0.055)/1.055,2.4);};
    return 0.2126*f(c.r)+0.7152*f(c.g)+0.0722*f(c.b); };
  const cs = getComputedStyle(el);
  const bg = paintedBg(el);
  const fg = over(parse(cs.webkitTextFillColor || cs.color), bg);
  const l1 = lum(fg), l2 = lum(bg);
  return {found: true, ratio: (Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05),
          size: parseFloat(cs.fontSize), color: cs.color,
          // 🔴 이 계기는 background-color 만 읽는다. 그라디언트가 칠해지면 잰 값이
          //    실제와 다르므로, 조용한 초록 대신 그 사실을 돌려보내 red 로 만든다.
          // This instrument reads background-color only; report a painted gradient so the
          // test fails loudly instead of passing on a number it cannot compute.
          bgImage: (cs.backgroundImage || 'none')};
}
"""


@pytest.mark.parametrize("width,height", _NARROW_VIEWPORTS)
@pytest.mark.parametrize("path", ["/", "/dashboard"])
def test_no_horizontal_overflow_on_narrow_viewports(page, base_url, width, height, path):
    """🔴 좁은 화면에서 문서가 가로로 스크롤되면 안 된다.

    실측(수정 전): 화면과 무관하게 `scrollWidth = 409px` 로 고정돼 375px 에서 34px,
    320px 에서 89px 이 잘렸다. 원인은 `flex-wrap: nowrap` 인 nav 행의 min-content 폭.
    기존 모바일 가드는 버튼 높이만 재고 **문서 넘침을 재지 않아** 이 결함을 못 봤다.

    🔴 두 경로를 다 본다. `/` 만 보면 nav 만 덮고, 대시보드 계열의 두 번째 원인
    (세그먼트 토글 `.dash-mode-toggle`, 실측 폭 362px)은 회귀해도 초록이다 —
    가드를 만든 직후 실제로 그랬다.
    Both paths: `/` alone covers only the nav and leaves the dashboard's segmented
    toggle — the second, independent cause — silently unguarded.
    """
    page.set_viewport_size({"width": width, "height": height})
    page.goto(f"{base_url}{path}")
    page.wait_for_timeout(400)
    over = page.evaluate(
        "() => document.documentElement.scrollWidth"
        " - document.documentElement.clientWidth")
    assert over <= 1, (
        f"{path} 가 {width}px 에서 {over}px 가로로 넘친다 — "
        "화면 밖으로 밀린 내용이 생긴다"
    )


# 폰과 데스크톱 사이 — nav 가 문서를 가로로 밀지 않는가.
# 768px 규칙은 nav 링크만 햄버거로 접고, 480px 규칙이 접던 것(테마·언어 이름 · 사용자 이름 · 펼침 표시)은
# 481px 부터 다시 보였다. 라벨을 다 편 nav 의 최소 폭(실측 588~652px — ja · catppuccin 이 가장 넓다)이 뷰포트보다
# 넓어 481~652px 의 모든 화면이 가로로 넘쳤다(481px 에서 107~171px). 769px 부터는 nav 링크와 140px 까지 자라는
# 사용자 이름이 돌아와, 긴 GitHub 프로필 이름(실측 «Christopher Montgomery» +27px)이나 자리를 차지하는 스크롤바
# (Windows 크롬 15px)에서 또 넘쳤고, 일본어 nav 링크는 넘치는 대신 여러 줄로 꺾였다. 위 시험은 320 · 375px 만 쟀다.
# 🔴 최악 조건에서 잰다 — 이름은 상한(140px)을 넘는 길이, 스크롤바가 자리를 차지하는 브라우저(Playwright 는 기본으로
#    스크롤바를 숨긴다), 세 언어 × 네 테마. 넘침 · 꺾인 글자 · 겹친 항목을 따로 본다.
# 🔴 한 폭 구간 안에서는 같은 규칙이 걸려 nav 내용이 같으므로 넘침은 그 구간의 가장 좁은 폭에서 가장 크다. 그래서
#    폭을 촘촘히 쓸지 않고 페이지 CSS 에서 폭 분기를 읽어 구간마다 가장 좁은 폭만 잰다 — 분기가 새로 생기면 그
#    구간도 저절로 잰다. 읽지 못한 폭 조건(calc · 방향 · 모르는 꼴)이나 컨테이너 질의(꼴과 상관없이), 규칙을 못 읽은
#    시트가 하나라도 있으면 red 다. 생성한 시트(adoptedStyleSheets)도 읽는다.
# 🔴 보지 않는 것: JS 가 폭을 보고 바꾸는 코드 · 높이 분기(360px 고정).
# Between phone and desktop, in the worst case (a name past the 140px cap, scrollbars that take space, three
# languages x four themes): read every width breakpoint from the page CSS and measure the narrowest width of each
# band. Any width condition the reader cannot parse, any container query and any unreadable sheet fail the test.
_CSS_BAND_STARTS_JS = r"""() => {
    const starts = new Set(), unparsed = [];
    let unread = 0;
    // em · rem 은 미디어 쿼리에서 초기 글자 크기(16px) 기준이다 — 빌드한 tailwind 가 rem 분기를 쓴다.
    const px = (n, u) => Number(n) * (u === 'px' ? 1 : 16);
    // 조건이 참인 쪽의 경계 → 다음 구간이 시작하는 폭. `<=` · max 는 N+1, `<` 는 N, `>=` · min 은 N, `>` 는 N+1.
    const add = (op, v) => starts.add(op === '<=' || op === '>' ? Math.floor(v) + 1 : Math.ceil(v));
    const flip = {'<=': '>=', '<': '>', '>=': '<=', '>': '<'};
    const N = String.raw`(\d+(?:\.\d+)?)(px|r?em)\b`, OP = '(<=|<|>=|>)';
    const read = text => {
        let rest = (text || '').replace(/\s+/g, ' ');
        const take = (re, fn) => { rest = rest.replace(re, (...m) => { fn(m); return ' '; }); };
        take(new RegExp(N + ' ?' + OP + ' ?width ?' + OP + ' ?' + N, 'g'),
             m => { add(flip[m[3]], px(m[1], m[2])); add(m[4], px(m[5], m[6])); });
        take(new RegExp('(max|min)-width: ?' + N, 'g'), m => add(m[1] === 'max' ? '<=' : '>=', px(m[2], m[3])));
        take(new RegExp(String.raw`\bwidth ?` + OP + ' ?' + N, 'g'), m => add(m[1], px(m[2], m[3])));
        take(new RegExp(N + ' ?' + OP + String.raw` ?width\b`, 'g'), m => add(flip[m[3]], px(m[1], m[2])));
        // 방향(orientation)은 폭과 높이를 견주는 조건이다 — 높이를 고정하면 폭 분기가 된다.
        if (/width|aspect-ratio|orientation/.test(rest)) unparsed.push(text);
    };
    const walk = rules => {
        for (const r of rules) {
            if (r instanceof CSSImportRule) {
                read(r.media.mediaText);
                if (r.styleSheet) sheet(r.styleSheet);
                continue;
            }
            if (r instanceof CSSMediaRule) read(r.media.mediaText);
            // 컨테이너 질의는 꼴과 상관없이 못 읽는다 — 크기 축(inline-size · orientation …)을 다 셀 수 없다.
            else if (typeof CSSContainerRule !== 'undefined' && r instanceof CSSContainerRule)
                unparsed.push('@container ' + r.conditionText);
            if (r.cssRules) walk(r.cssRules);
        }
    };
    const sheet = s => {
        read(s.media && s.media.mediaText);
        try { walk(s.cssRules); } catch (e) { unread += 1; }
    };
    for (const s of [...document.styleSheets, ...(document.adoptedStyleSheets || [])]) sheet(s);
    return {starts: [...starts].sort((a, b) => a - b), unparsed, unread};
}"""
# nav 안 칠해진 요소의 양끝(끝 정렬이면 왼쪽으로 넘치고, 그 넘침은 스크롤되지 않는다) · 문서 넘침 · 스크롤바 폭 ·
# 테마 라벨(숨겨져도 글자는 남는다 — 테마가 바뀌었는가) · nav 항목(display: contents 는 그 자식이 항목이다)마다 세 가지:
#   꺾임 — 항목 안 글자가 두 줄 이상인가. 글자 노드가 여럿이어도 항목 단위로 센다(아이콘 + 라벨).
#   삐져나옴 — 글자가 제 항목 상자 밖에 칠해지는가. 넘침을 자르는 상자(그 항목까지)로 자른 범위로 잰다 —
#     말줄임 이름은 잘려서 들어가고, 자르지 않고 줄기만 하는 항목은 글자가 이웃 위에 칠해진다.
#   겹침 — 항목 상자끼리 겹치는가.
# 🔴 폭을 바꾼 뒤 그 폭이 걸릴 때까지 프레임을 기다리고 두 프레임 더 기다린다 — 바로 재면 앞 구간의 스타일을
#    읽는 일이 있었다(모션 감소 컨텍스트, 적대 패스 실측). 걸린 폭을 돌려줘 시험이 요청한 폭과 대조한다.
# Per nav item: wrapped lines, text painted outside its own box (clipped by its overflow ancestors), and box
# overlaps. Wait for the requested width to land, then two more frames.
_NAV_FIT_JS = """async want => {
    const frame = () => new Promise(r => requestAnimationFrame(() => r()));
    for (let i = 0; i < 30 && window.innerWidth !== want; i++) await frame();
    await frame(); await frame();
    const doc = document.documentElement, vw = doc.clientWidth, nav = document.querySelector('nav');
    let left = 0, right = 0, painted = 0;
    for (const el of nav ? nav.querySelectorAll('*') : []) {
        if (!el.checkVisibility()) continue;
        painted += 1;
        const b = el.getBoundingClientRect();
        left = Math.min(left, b.left);
        right = Math.max(right, b.right);
    }
    const items = [];
    const collect = parent => {
        for (const c of parent.children) {
            if (getComputedStyle(c).display === 'contents') collect(c);
            else if (c.checkVisibility()) items.push(c);
        }
    };
    if (nav) collect(nav);
    // 항목 안 글자 조각마다 칠해진 가로 범위 — 글자에서 그 항목까지, 넘침을 자르는 상자의 안쪽으로 자른다.
    const ink = item => {
        const out = [], walker = document.createTreeWalker(item, NodeFilter.SHOW_TEXT);
        for (let n = walker.nextNode(); n; n = walker.nextNode()) {
            if (!n.data.trim() || !n.parentElement.checkVisibility()) continue;
            let lo = -Infinity, hi = Infinity;
            for (let a = n.parentElement; a; a = a === item ? null : a.parentElement) {
                if (getComputedStyle(a).overflowX === 'visible') continue;
                const b = a.getBoundingClientRect();
                lo = Math.max(lo, b.left + a.clientLeft);
                hi = Math.min(hi, b.left + a.clientLeft + a.clientWidth);
            }
            const range = document.createRange();
            range.selectNodeContents(n);
            for (const q of range.getClientRects()) {
                const l = Math.max(q.left, lo), r = Math.min(q.right, hi);
                if (r > l) out.push({l, r, mid: (q.top + q.bottom) / 2, h: q.height, text: n.data.trim()});
            }
        }
        return out;
    };
    const wrapped = [], spills = [], boxes = [];
    for (const c of items) {
        const box = c.getBoundingClientRect(), name = c.className || c.tagName, pieces = ink(c);
        if (box.width > 0) boxes.push([box, name]);
        if (!pieces.length) continue;
        const label = pieces[0].text.slice(0, 16);
        // 같은 줄의 조각은 글꼴이 달라도 세로 가운데가 거의 같다 — 글자 높이의 절반 넘게 떨어지면 다음 줄이다.
        const mids = pieces.map(q => q.mid).sort((a, b) => a - b), h = Math.min(...pieces.map(q => q.h));
        const lines = 1 + mids.filter((m, i) => i > 0 && m - mids[i - 1] > h / 2).length;
        if (lines > 1) wrapped.push(`«${label}» ${lines}줄`);
        const out = Math.max(box.left - Math.min(...pieces.map(q => q.l)),
                             Math.max(...pieces.map(q => q.r)) - box.right);
        if (out > 1) spills.push(`«${label}» ${name} 밖 ${Math.round(out)}px`);
    }
    boxes.sort((a, b) => a[0].left - b[0].left);
    const overlaps = [];
    for (let i = 1; i < boxes.length; i++) {
        const gap = boxes[i][0].left - boxes[i - 1][0].right;
        if (gap < -1) overlaps.push(`${boxes[i - 1][1]}↔${boxes[i][1]} ${Math.round(gap)}px`);
    }
    return {over: doc.scrollWidth - vw, navOver: Math.round(right - vw), navLeft: Math.round(-left),
            painted, wrapped, spills, overlaps,
            width: window.innerWidth, scrollbar: window.innerWidth - vw,
            scrollable: doc.scrollHeight > window.innerHeight + 1,
            label: ((document.getElementById('themeName') || {}).textContent || '').trim()};
}"""
# 상한(140px)을 넘는 GitHub 프로필 이름 — 이름이 길수록 nav 자리는 좁아지기만 한다.
# A GitHub profile name past the 140px cap; a longer name only ever takes more nav room.
_NAV_LONG_NAME = "Christopher Montgomery-Wellington"


@pytest.fixture(scope="module")
def scrollbar_browser(browser_instance):
    """스크롤바가 자리를 차지하는 Chromium — Playwright 는 기본으로 `--hide-scrollbars` 를 건다.

    A Chromium whose scrollbars take layout space (Playwright hides them by default).
    """
    browser = browser_instance.browser_type.launch(
        headless=True, ignore_default_args=["--hide-scrollbars"])
    yield browser
    browser.close()


@pytest.mark.parametrize("lang", ["en", "ko", "ja"])
def test_nav_fits_the_narrowest_width_of_every_css_band(scrollbar_browser, base_url, lang):
    """🔴 폭 구간마다 가장 좁은 폭에서 nav 가 화면 안에 한 줄로, 삐져나온 글자 · 겹침 없이 들어가는가 — 최악 조건 · 네 테마."""
    context = scrollbar_browser.new_context(base_url=base_url)
    context.add_cookies([{"name": "preferred_language", "value": lang, "url": base_url}])
    page = context.new_page()
    js_errors: list[str] = []
    page.on("pageerror", lambda err: js_errors.append(str(err)))
    try:
        with acting_as(EMPTY_USER_ID, login="e2e-longname", display_name=_NAV_LONG_NAME):
            page.set_viewport_size({"width": 1280, "height": 360})
            page.goto(f"{base_url}/dashboard")
            assert page.evaluate("() => document.documentElement.lang") == lang, (
                f"{lang} 화면을 열지 못했다 — 그 언어의 라벨을 잰 것이 아니다")
            bands = page.evaluate(_CSS_BAND_STARTS_JS)
            assert not bands["unparsed"], (
                f"폭 조건을 못 읽었다 — 그 분기의 구간은 재지 않는다: {bands['unparsed']}")
            assert not bands["unread"], (
                f"규칙을 못 읽은 시트가 {bands['unread']}개 — 그 시트의 폭 분기는 재지 않는다")
            widths = sorted({320, *(w for w in bands["starts"] if 320 < w < 1280)})
            assert {481, 769} <= set(widths), (
                f"CSS 에서 읽은 구간 시작 {bands['starts']} 에 480 · 768px 분기가 없다 — 읽기가 죽었다")
            failures, labels, with_bar = [], set(), 0
            for theme in ("dark", "light", "pastel", "catppuccin"):
                apply_theme(page, theme)
                for width in widths:
                    page.set_viewport_size({"width": width, "height": 360})
                    res = page.evaluate(_NAV_FIT_JS, width)
                    assert res["width"] == width, (
                        f"{width}px 를 요청했는데 {res['width']}px 에서 쟀다 — 바뀐 폭을 재지 못했다")
                    assert res["painted"], f"{width}px nav 에 칠해진 요소가 없다 — 재지 못했다"
                    if res["scrollable"]:
                        assert res["scrollbar"] >= 10, (
                            f"{width}px 세로로 넘치는데 스크롤바 폭이 {res['scrollbar']}px — 자리를 차지하는 "
                            "스크롤바로 재지 못했다")
                        with_bar += 1
                    labels.add(res["label"])
                    if (res["over"] > 1 or res["navOver"] > 1 or res["navLeft"] > 1 or res["wrapped"]
                            or res["spills"] or res["overlaps"]):
                        failures.append(f"{theme} {width}px: 문서 {res['over']}px · nav 왼쪽 {res['navLeft']}px · "
                                        f"오른쪽 {res['navOver']}px · 꺾임 {res['wrapped']} · "
                                        f"삐져나옴 {res['spills']} · 겹침 {res['overlaps']}")
    finally:
        context.close()
    assert not js_errors, f"JS 런타임 오류: {js_errors[:3]}"
    assert len(labels) == 4, f"네 테마의 라벨이 {sorted(labels)} — 테마가 바뀌지 않았다"
    assert with_bar, "어느 폭에서도 스크롤바가 생기지 않았다 — 자리를 차지하는 스크롤바로 잰 적이 없다"
    assert not failures, (
        f"[{lang}] 폭 구간의 가장 좁은 폭에서 nav 가 화면을 넘거나 꺾이거나 삐져나오거나 겹친다(잰 폭 {widths}):\n  "
        + "\n  ".join(failures))


# 노치 · 펀치홀 기기 — nav(열린 모바일 메뉴 포함)와 본문이 화면의 안전 영역 안에 칠해지는가.
# `padding` 네 값은 위 · 오른쪽 · 아래 · 왼쪽 순서다. nav 는 오른쪽 자리에 왼쪽 inset 을 넣어, 한쪽에만 inset 이
# 있는 기기(가로로 든 폰의 펀치홀 등)에서 여백이 반대쪽에 붙고 로고는 inset 밑에 있었다(기본 · 768px · 480px 세 곳).
# 화면 끝에서 끝까지 펼치는 모바일 메뉴는 좌우가 16px 고정이라 링크가 inset 밑에 깔렸다.
# 🔴 nav 는 칠해진 글자(넘침을 자르는 조상으로 자른 범위)와 누르는 컨트롤(a · button) 상자로 잰다 — 메뉴 패널 같은
#    배경 상자는 화면 끝까지 칠해도 된다. 본문은 자식이 안쪽에서 스크롤될 수 있어 내용 상자(테두리 · 여백 안쪽)로 잰다.
# 🔴 inset 은 CDP 로 심고 env() 로 다시 읽는다 — 못 심었으면 «안전 영역 안» 은 공허한 초록이다. inset 이 그 폭의
#    기본 여백보다 작으면 max() 가 기본 여백을 골라 쏠림이 안 보인다 — 그것도 red 다.
# 🔴 여백 규칙은 폭 분기마다 따로 있다 — nav 시험과 같이 CSS 폭 분기를 읽어 구간마다 가장 좁은 폭을 잰다. 햄버거가
#    보이는 폭에서는 메뉴를 열고 한 번 더 잰다.
# Notch / cutout devices: with a one-sided inset planted through CDP and read back through env(), the nav's painted
# text and controls (the open mobile menu too) and the body's content box stay inside the safe area at the narrowest
# width of every CSS band.
_SAFE_AREA_INSET = 32
_SAFE_AREA_JS = """async want => {
    const frame = () => new Promise(r => requestAnimationFrame(() => r()));
    for (let i = 0; i < 30 && window.innerWidth !== want; i++) await frame();
    await frame(); await frame();
    const env = side => {
        const probe = document.createElement('div');
        probe.style.cssText = `position:absolute;height:0;width:env(safe-area-inset-${side}, 0px)`;
        document.body.appendChild(probe);
        const w = probe.getBoundingClientRect().width;
        probe.remove();
        return w;
    };
    const pads = el => {
        const s = getComputedStyle(el);
        return [parseFloat(s.paddingLeft), parseFloat(s.paddingRight)];
    };
    const doc = document.documentElement, nav = document.querySelector('nav');
    let left = Infinity, right = -Infinity, painted = 0;
    const take = (l, r) => {
        if (r <= l) return;
        painted += 1;
        left = Math.min(left, l);
        right = Math.max(right, r);
    };
    if (nav) {
        const walker = document.createTreeWalker(nav, NodeFilter.SHOW_TEXT);
        for (let n = walker.nextNode(); n; n = walker.nextNode()) {
            if (!n.data.trim() || !n.parentElement.checkVisibility()) continue;
            let lo = -Infinity, hi = Infinity;
            for (let a = n.parentElement; a && a !== nav; a = a.parentElement) {
                if (getComputedStyle(a).overflowX === 'visible') continue;
                const b = a.getBoundingClientRect();
                lo = Math.max(lo, b.left + a.clientLeft);
                hi = Math.min(hi, b.left + a.clientLeft + a.clientWidth);
            }
            const range = document.createRange();
            range.selectNodeContents(n);
            for (const q of range.getClientRects()) take(Math.max(q.left, lo), Math.min(q.right, hi));
        }
        for (const el of nav.querySelectorAll('a, button')) {
            if (!el.checkVisibility()) continue;
            const b = el.getBoundingClientRect();
            take(b.left, b.right);
        }
    }
    const menu = document.querySelector('.nav-links.open'), main = document.querySelector('.container');
    let body = null;
    if (main) {
        const b = main.getBoundingClientRect(), s = getComputedStyle(main), [pl, pr] = pads(main);
        body = [b.left + parseFloat(s.borderLeftWidth) + pl, b.right - parseFloat(s.borderRightWidth) - pr];
    }
    const burger = document.getElementById('navHamburger');
    return {width: window.innerWidth, vw: doc.clientWidth, over: doc.scrollWidth - doc.clientWidth,
            inset: {left: env('left'), right: env('right')}, painted, nav: [left, right], body,
            burger: !!burger && burger.checkVisibility(), menu: !!menu && menu.checkVisibility(),
            pads: {nav: nav ? pads(nav) : [0, 0], body: main ? pads(main) : [0, 0],
                   menu: menu ? pads(menu) : null}};
}"""


@pytest.mark.parametrize("side", ["left", "right"])
def test_nav_and_body_stay_inside_a_one_sided_safe_area(page, base_url, side):
    """🔴 한쪽에만 inset 이 있으면 그쪽 여백이 inset 만큼 벌어져야 한다 — 반대쪽이 아니라."""
    page.set_viewport_size({"width": 1280, "height": 640})
    page.goto(f"{base_url}/dashboard")
    bands = page.evaluate(_CSS_BAND_STARTS_JS)
    assert not bands["unparsed"] and not bands["unread"], f"폭 조건이나 시트를 못 읽었다 — 그 구간은 재지 않는다: {bands}"
    widths = sorted({320, *(w for w in bands["starts"] if 320 < w < 1280)})
    assert {481, 769} <= set(widths), f"CSS 에서 읽은 구간 시작 {bands['starts']} 에 480 · 768px 분기가 없다"
    want = {"left": 0, "right": 0, side: _SAFE_AREA_INSET}
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setSafeAreaInsetsOverride", {"insets": {"top": 0, "bottom": 0, **want}})
    failures, opened = [], 0

    def check(width: int, res: dict, where: str) -> None:
        assert res["width"] == width, f"{width}px 를 요청했는데 {res['width']}px 에서 쟀다"
        assert res["inset"] == want, f"{width}px: inset {want} 를 심었는데 env() 가 {res['inset']} — 못 심었다"
        assert res["painted"] and res["body"], f"{width}px: nav 나 본문을 못 찾았다 — 재지 못했다"
        for name, pad in res["pads"].items():
            assert pad is None or _SAFE_AREA_INSET > min(pad) + 1, (
                f"{width}px {name}: 좌우 여백 {pad} 이 둘 다 inset {_SAFE_AREA_INSET}px 이상 — 쏠림이 안 보인다"
                "(기본 여백이 inset 보다 크거나, 한쪽 inset 이 양쪽에 붙었다)")
        lo, hi = want["left"], res["vw"] - want["right"]
        for name, (a, b) in ((where, res["nav"]), ("본문", res["body"])):
            if a < lo - 1 or b > hi + 1:
                failures.append(f"{width}px {name}: {a:.0f}~{b:.0f}px — 안전 영역 {lo}~{hi}px 밖")
        if res["over"] > 1:
            failures.append(f"{width}px {where}: 문서가 {res['over']}px 가로로 넘친다")

    for width in widths:
        page.set_viewport_size({"width": width, "height": 640})
        res = page.evaluate(_SAFE_AREA_JS, width)
        check(width, res, "nav")
        if res["burger"]:
            page.click("#navHamburger")
            menu = page.evaluate(_SAFE_AREA_JS, width)
            assert menu["menu"], f"{width}px: 햄버거를 눌렀는데 메뉴가 안 열렸다 — 재지 못했다"
            check(width, menu, "열린 메뉴")
            opened += 1
            page.click("#navHamburger")
    assert opened, f"햄버거가 보이는 폭이 없었다(잰 폭 {widths}) — 열린 메뉴를 재지 못했다"
    assert not failures, (f"[{side} inset {_SAFE_AREA_INSET}px] 안전 영역 밖에 칠해진다(잰 폭 {widths}):\n  "
                          + "\n  ".join(failures))


# 열린 모바일 메뉴 — 패널이 뒤의 페이지를 가리는가.
# 패널은 nav 의 반투명 바탕(--bg-nav, 알파 0.72~0.82)을 썼는데, 화면 끝까지 펼친 fixed 패널은 nav 의 블러 밖이라
# 아래 페이지 제목이 그대로 비쳐 링크 글자와 겹쳤다. 불투명 바탕으로 바꿨다(사용자 결정).
# 🔴 «불투명» 은 계산값이 아니라 칠해진 픽셀로 잰다 — 메뉴를 연 채 패널을 찍고, 뒤 내용을 숨긴 뒤 다시 찍어 두 장이
#    같아야 한다. 숨기기가 화면을 실제로 바꿨는지는 패널 밖을 찍어 확인한다(안 바뀌었으면 재지 못한 것이다).
# The open mobile menu must hide the page behind it: identical panel pixels with and without the content behind.
_MENU_PANEL_BOX_JS = """() => {
    const panel = document.querySelector('.nav-links.open');
    if (!panel || !panel.checkVisibility()) return null;
    const r = panel.getBoundingClientRect();
    return {x: Math.ceil(r.left), y: Math.ceil(r.top), width: Math.floor(r.width), height: Math.floor(r.height) - 1};
}"""


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_open_mobile_menu_hides_the_page_behind_it(page, base_url, theme):
    """🔴 열린 모바일 메뉴 패널의 픽셀은 뒤의 페이지와 무관해야 한다 — 비치면 링크 글자가 제목과 겹친다.

    폰 폭(375px)과 481~768px 띠(600px), 그리고 링크에 마우스를 올린 상태에서 잰다 — 한 폭 · 쉬는 상태만 재면 그
    띠나 hover 에서만 반투명으로 덮여도 초록이었다(적대 패스).
    """
    for width in (375, 600):
        page.set_viewport_size({"width": width, "height": 667})
        page.goto(f"{base_url}/dashboard")
        apply_theme(page, theme)
        # 전환은 끄고(중간색 방지), 움직이는 배경 장식만 멈춘다 — 모든 animation 을 끄면 `.reveal` 이 못 드러난다.
        page.add_style_tag(content="*,*::before,*::after{transition:none !important}"
                                   ".atmosphere,.atmosphere *{animation:none !important}")
        _reveal_all(page)
        _open_mobile_nav(page)
        for state in ("쉬는", "hover"):
            if state == "hover":
                page.add_style_tag(content=".container,.atmosphere{visibility:visible !important}")
                page.hover(".nav-links.open a.nav-link")
            box = page.evaluate(_MENU_PANEL_BOX_JS)
            assert box and box["width"] > 0 and box["height"] > 0, (
                f"{width}px {state}: 열린 메뉴 패널을 못 찾았다 — 재지 못했다: {box}")
            below = {"x": 0, "y": box["y"] + box["height"] + 8, "width": width, "height": 120}
            panel_before, page_before = page.screenshot(clip=box), page.screenshot(clip=below)
            page.add_style_tag(content=".container,.atmosphere{visibility:hidden !important}")
            page.wait_for_timeout(100)
            panel_after, page_after = page.screenshot(clip=box), page.screenshot(clip=below)
            assert page_before != page_after, (
                f"{width}px {state}: 뒤 내용을 숨겼는데 패널 밖 화면이 그대로다 — 뒤가 바뀌지 않아 재지 못했다")
            assert panel_before == panel_after, (
                f"[{theme}] {width}px {state}: 열린 모바일 메뉴 패널에 뒤의 페이지가 비친다 — 패널 바탕이 불투명하지 않다")


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_primary_button_label_meets_aa(page, base_url, theme):
    """🔴 채워진 기본 버튼의 «라벨» 이 네 테마 모두에서 AA(4.5:1)를 넘어야 한다.

    실측(수정 전): `base.html` 이 `color: #fff` 를 하드코딩해 `components.css` 의
    `var(--accent-text-on)` 을 덮었다 — dark 3.45 · catppuccin 2.03.
    catppuccin 은 토큰에 이미 어두운 글자색이 있었는데도 적용되지 않았다.
    버튼 «면» 은 3:1 이면 되지만 라벨은 본문 텍스트라 4.5 가 적용된다.
    """
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(base_url)
    apply_theme(page, theme)
    page.wait_for_timeout(250)
    page.evaluate("""
      () => { const b = document.createElement('button');
              b.className = 'btn btn-primary'; b.id = 'aa-probe';
              b.textContent = 'Save settings';
              document.querySelector('.container, body').appendChild(b); }
    """)
    page.wait_for_timeout(150)
    res = page.evaluate(_CONTRAST_JS, "#aa-probe")
    assert res["found"], "주입한 .btn-primary 를 찾지 못했다"
    # 🔴 계기의 사각지대를 red 로 바꾼다 — 그라디언트가 칠해지면 아래 비율은 거짓이다.
    assert res["bgImage"] == "none", (
        f"[{theme}] 버튼이 그라디언트({res['bgImage'][:48]})로 칠해진다 — "
        "이 시험은 단색만 계산하므로 비율을 신뢰할 수 없다. 계기를 먼저 고칠 것"
    )
    assert res["ratio"] >= 4.5, (
        f"[{theme}] 기본 버튼 라벨 대비 {res['ratio']:.2f} "
        f"({res['size']:.0f}px, color={res['color']}) — 4.5 필요"
    )


def test_html_and_body_theme_attributes_agree(page, base_url):
    """🔴 저장된 테마로 자연스럽게 로드했을 때 html 과 body 의 data-theme 이 같아야 한다.

    실측(수정 전): `tweaks.js` 가 DOMContentLoaded 에서 뒤늦게 `html[data-theme]` 를
    자기 기본값 dark 로 덮어, `sca-theme=light` 인데도 html=dark · body=light 로 갈렸다.
    🔴 이 축은 «프로브가 applyTheme() 를 직접 부르면» 가려진다 — 부르지 않고 잰다.
    Load naturally (never call applyTheme here) or the defect is masked.
    """
    page.goto(base_url)
    page.evaluate("() => localStorage.setItem('sca-theme', 'light')")
    page.goto(base_url)
    page.wait_for_timeout(700)
    pair = page.evaluate("""
      () => ({html: document.documentElement.getAttribute('data-theme'),
              body: document.body.getAttribute('data-theme')})
    """)
    assert pair["html"] == pair["body"], (
        f"html={pair['html']} · body={pair['body']} 로 갈렸다 — "
        "테마를 늦게 덮어쓰는 코드가 있다"
    )
    assert pair["body"] == "light", f"저장된 테마가 반영되지 않았다: {pair}"


@pytest.mark.parametrize("mode", ["overview", "insight", "security", "usage"])
def test_active_mode_segment_is_visible_on_narrow(page, base_url, mode):
    """🔴 좁은 화면에서 «지금 보고 있는» 모드 세그먼트가 토글 안에 보여야 한다.

    세그먼트 토글을 `overflow-x: auto` 로 만들어 문서 넘침을 없앤 뒤 생긴 2차 결함:
    스크롤 위치가 0 이라 뒤쪽 모드(security·usage)를 열면 활성 항목이 잘려 보이지 않았다
    (실측 320px: security 32px · usage 117px 만큼 오른쪽으로 벗어남).
    「어느 모드인지」를 알려주는 유일한 표시라 안 보이면 길을 잃는다.
    After making the toggle scrollable, the active segment for later modes sat outside
    the visible strip — the only indicator of the current mode.
    """
    page.set_viewport_size({"width": 320, "height": 640})
    page.goto(f"{base_url}/dashboard?mode={mode}")
    page.wait_for_timeout(600)
    res = page.evaluate("""
      () => {
        const t = document.querySelector('.dash-mode-toggle');
        if (!t) return {skip: true};
        const a = t.querySelector('a.active');
        if (!a) return {skip: true};
        const tr = t.getBoundingClientRect(), ar = a.getBoundingClientRect();
        return {skip: false, text: (a.textContent || '').trim(),
                offRight: Math.round(ar.right - tr.right),
                offLeft: Math.round(tr.left - ar.left)};
      }
    """)
    if res.get("skip"):
        pytest.fail("활성 세그먼트를 찾지 못했다 — 이 시험의 전제가 깨졌다")
    assert res["offRight"] <= 1 and res["offLeft"] <= 1, (
        f"[{mode}] 활성 세그먼트 '{res['text']}' 가 토글 밖으로 나갔다 "
        f"(오른쪽 {res['offRight']}px · 왼쪽 {res['offLeft']}px)"
    )


# ── E. 보조·3차 글자색이 «칠해지는» 바탕에서 AA 를 넘는가 (#1609 가 미룬 일) ────────
# Secondary/faint text tokens must clear AA against the color actually painted behind them.

# 🔴 선택자 목록을 쓰지 않는다 — 목록은 늙고, 새로 생긴 사용처를 못 본다.
#    대신 «그 테마에서 --text-2/--text-3 이 실제로 해석된 값» 과 같은 색으로 칠해진
#    글자를 런타임에 골라낸다. 토큰을 새로 쓰는 화면이 생기면 자동으로 범위에 들어온다.
# No selector list: elements are selected at runtime by matching the theme's resolved
# --text-2 / --text-3 values, so new usages are covered automatically.
_TOKEN_TEXT_AUDIT_JS = r"""
() => {
""" + _PARSE_COLOR_JS + r"""
  const over = (f,b) => { const a=f.a+b.a*(1-f.a); if(!a) return {r:0,g:0,b:0,a:0};
    return {r:(f.r*f.a+b.r*b.a*(1-f.a))/a, g:(f.g*f.a+b.g*b.a*(1-f.a))/a,
            b:(f.b*f.a+b.b*b.a*(1-f.a))/a, a}; };
  const stops = bi => (bi.match(/rgba?\([^)]+\)/g)||[]).map(parse).filter(Boolean);
  // 조상 그라디언트는 stop 마다 바탕 후보를 만든다 — 글자가 어느 지점에 앉을지 모른다.
  const paintedBgs = n => { let accs=[{r:255,g:255,b:255,a:1}];
    const chain=[]; for(let x=n;x;x=x.parentElement) chain.push(x);
    for(let i=chain.length-1;i>=0;i--){ const cs=getComputedStyle(chain[i]);
      const bc=parse(cs.backgroundColor); if(bc&&bc.a>0) accs=accs.map(a=>over(bc,a));
      const bi=cs.backgroundImage;
      const clip=(cs.backgroundClip||'')+(cs.webkitBackgroundClip||'');
      if(bi&&bi!=='none'&&!clip.includes('text')){ const g=stops(bi);
        if(g.length) accs=accs.flatMap(a=>g.map(s=>over(s,a))); }
      if(accs.length>24) accs=accs.slice(0,24);
    } return accs; };
  const lum = c => { const f=v=>{v/=255; return v<=0.03928?v/12.92:Math.pow((v+0.055)/1.055,2.4);};
    return 0.2126*f(c.r)+0.7152*f(c.g)+0.0722*f(c.b); };
  const ratio = (a,b) => { const l1=lum(a), l2=lum(b);
    return (Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05); };

  // 🔴 조상 `opacity` 를 곱한다. 이 가드는 `opacity===0` 만 걸렀고 0<o<1 을 무시해
  //    `opacity:.8` 로 흐려진 글자를 «실제보다 진하게» 재고 있었다(실측 4.31 을 5.4 로).
  //    Ancestor opacity was ignored, so dimmed text measured stronger than it renders.
  const opacityFrom = n => { let a=1;
    for(let x=n;x;x=x.parentElement){ const o=parseFloat(getComputedStyle(x).opacity);
      if(!isNaN(o)) a*=o; }
    return a; };
  const bodyCs = getComputedStyle(document.body);
  const want = {};
  // 🔴 관측 대상 토큰 이름은 «한 곳» 에만 둔다. 아래 `seen` 을 따로 리터럴로 적었더니
  //    이 목록을 바꾼 파생 가드에서 `seen[name]` 이 undefined 가 됐다(합계가 NaN).
  //    Keep the token list in one place; a duplicated `seen` literal went stale immediately.
  for (const name of ['--text-2','--text-3']) {
    const c = parse(bodyCs.getPropertyValue(name));
    if (!c) return {error: `${name} 을 읽지 못했다: ${bodyCs.getPropertyValue(name)}`};
    want[name] = c;
  }
  const same = (a,b) => Math.round(a.r)===Math.round(b.r)
                     && Math.round(a.g)===Math.round(b.g)
                     && Math.round(a.b)===Math.round(b.b);

  const bad = [], seen = {};
  for (const name of Object.keys(want)) seen[name] = 0;   // 목록은 위 한 곳에서만 온다
  for (const el of document.querySelectorAll('body *')) {
    const own = Array.from(el.childNodes)
      .filter(n=>n.nodeType===3 && n.textContent.trim()).map(n=>n.textContent.trim()).join(' ');
    if (!own) continue;
    // 이모지·기호만인 요소는 자기 색으로 그려진다 — 1.4.3 대상이 아니다.
    if (!/[\p{L}\p{N}]/u.test(own)) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility==='hidden' || cs.display==='none' || +cs.opacity===0) continue;
    const r = el.getBoundingClientRect();
    if (r.width<1 || r.height<1) continue;
    // 🔴 «상자가 있다» 와 «칠해진다» 는 다르다. 닫힌 `<details>` 의 내용은 상자를 그대로
    //    갖고 자기 `display/visibility/opacity` 도 정상이라 위 네 줄을 전부 통과한다 —
    //    브라우저는 그것을 칠하지 않는다(`content-visibility` 는 자식 계산값에 안 나온다).
    //    실측(2026-09-13, `_reveal_all` 이후): 설정 화면에서 감사가 센 37건 중 **21건**이
    //    접힌 프리셋 아코디언의 diff 표였다. 다른 네 화면은 0건.
    //    → 관측 수가 부풀고, 거기서 나온 «미달» 은 아무도 못 보는 글자의 미달이다.
    if (el.checkVisibility && !el.checkVisibility({opacityProperty: true, visibilityProperty: true})) continue;
    const fg = parse(cs.webkitTextFillColor || cs.color);
    if (!fg || fg.a===0) continue;
    const token = Object.keys(want).find(k => same(fg, want[k]));
    if (!token) continue;
    const oa = opacityFrom(el);
    if (oa <= 0.005) continue;
    fg.a *= oa;
    seen[token]++;
    const size = parseFloat(cs.fontSize), weight = parseInt(cs.fontWeight,10)||400;
    // WCAG 1.4.3 large text = 18pt(24px), or 14pt(18.5px) bold.
    const need = (size>=24 || (size>=18.5 && weight>=700)) ? 3 : 4.5;
    let worst = Infinity, worstBg = null;
    for (const b of paintedBgs(el)) {
      const v = ratio(over(fg,b), b);
      if (v < worst) { worst = v; worstBg = b; }
    }
    if (worst < need) bad.push({token, ratio: +worst.toFixed(2), need, size,
      text: own.slice(0,40), cls: (typeof el.className==='string'?el.className:''),
      bg: `rgb(${Math.round(worstBg.r)},${Math.round(worstBg.g)},${Math.round(worstBg.b)})`});
  }
  return {bad, seen};
}
"""

# 두 토큰이 실제로 쓰이는 화면들. 각각이 서로 다른 바탕(카드·표·nav 알약·KPI)을 만든다.
# 🔴 대시보드는 «한 화면» 이 아니다 — `?mode=` 마다 다른 DOM 이다. 실측(400조합)에서
#    기본 모드 외 4개는 이 목록에 없어 «한 번도» 대비 관측을 받지 않았다.
#    그런데 라우트 커버리지 가드는 초록이었다: `/dashboard` 가 라우트로는 덮였고,
#    타깃 크기 축이 넣은 `?mode=` 리터럴까지 합쳐 세었기 때문이다.
#    `tests/unit/ui/test_a11y_route_coverage.py::test_the_contrast_sweep_opens_every_dashboard_mode`
#    가 이 목록을 템플릿의 분기와 대조한다 — 새 모드가 생기면 red 다.
_TOKEN_TEXT_PATHS = ["/", "/dashboard", "/repos/owner/testrepo", "/repos/owner/testrepo/insights",
                     "/repos/add",
                     "/dashboard?mode=insight", "/dashboard?mode=security",
                     "/dashboard?mode=usage", "/dashboard?mode=repos"]


def _derive_audit(js: str, *subs: tuple[str, str]) -> str:
    """감사 JS 를 파생한다 — 기준 문자열이 정확히 1회가 아니면 **즉시 실패**한다.

    🔴 `str.replace` 는 못 찾아도 조용히 원본을 돌려준다. 그러면 파생 감사가 원본
    토큰을 재면서 「관측 0건」으로 초록이 될 수 있다 — 파생 시점에 red 로 만든다.
    """
    for old, new in subs:
        if js.count(old) != 1:
            raise RuntimeError(
                f"감사 JS 파생 실패 — 기준 문자열이 {js.count(old)}회 (1회여야 한다): {old[:48]!r}")
        js = js.replace(old, new)
    return js


# ── E-0. «모든» 글자 — 토큰 이름으로 고르지 않는다 (2026-09-16 회고 P1-6) ──────────
#
# 위 감사는 «해석된 토큰 값과 같은 색» 인 글자만 고른다. 그래서 `--text-2`·`--text-3`
# (와 파생 감사의 `--accent-text` 등) 밖의 색으로 칠해진 글자는 **원리적으로** 관측 밖이었다.
# 실측(2026-10-15, 12화면 × 4테마): 리터럴 `#fff` 를 `--danger` 면에 얹은 `.repos-rec-*`
# 뱃지(dark 2.77 · catppuccin 2.32) · pastel `--warning` 글자(2.79) · light 아바타 이니셜(4.23)이
# 이 스윕을 전부 통과했다. 토큰 필터만 걷어 «모든» 글자를 잰다.
# 🔴 토큰별 `seen` 은 그대로 센다 — 기존 바닥(«--text-2/3 를 하나라도 봤는가»)이 같은 값을 쓴다.
#    토큰이 아닌 글자는 `seen['*']` 다.
# 🔴 비활성 컨트롤(`:disabled`·`aria-disabled="true"`)과 그 안의 글자는 1.4.3 의 예외다
#    («inactive user interface component»). 첫 판은 `/repos/add` 의 «저장소를 고르기 전»
#    제출 버튼을 네 테마 전부 2.29 로 셌다 — 그 값도 틀렸다(`opacity` 는 면과 글자를 함께
#    흐리는데 이 계기는 글자만 흐린다).
# Every painted glyph, not only the ones whose colour matches a watched token.
_ALL_TEXT_AUDIT_JS = _derive_audit(
    _TOKEN_TEXT_AUDIT_JS,
    ("    const token = Object.keys(want).find(k => same(fg, want[k]));\n"
     "    if (!token) continue;",
     "    const token = Object.keys(want).find(k => same(fg, want[k])) || '*';"),
    ("  for (const name of Object.keys(want)) seen[name] = 0;   // 목록은 위 한 곳에서만 온다",
     "  for (const name of Object.keys(want)) seen[name] = 0;   // 목록은 위 한 곳에서만 온다\n"
     "  seen['*'] = 0;"),
    (r"    if (!/[\p{L}\p{N}]/u.test(own)) continue;",
     r"    if (!/[\p{L}\p{N}]/u.test(own)) continue;"
     "\n    if (el.closest(':disabled, [aria-disabled=\"true\"]')) continue;"),
)


def _settle_animations(page) -> None:
    """🔴 «끝난 화면» 을 잰다 — 등장 애니메이션이 도는 중에 재면 `opacity` 가 0.9x 라
    실제보다 흐리게 나온다(실측 `.reveal` 0.936 → 거짓 미달 1.97).
    무한 반복(배경 orb)은 영영 안 끝나므로 제외한다.
    Measure the settled frame: entrance animations mid-flight report a dimmer opacity.
    """
    page.evaluate("""() => Promise.all(document.getAnimations()
        .filter(a => { try { return a.effect.getTiming().iterations !== Infinity; }
                       catch (e) { return false; } })
        .map(a => a.finished.catch(() => {})))""")


def _reveal_all(page) -> None:
    """🔴 화면 «전체» 를 드러낸 뒤 잰다 — 안 그러면 첫 화면 아래는 관측되지 않는다.

    `base.html::_revealIO` 가 `.card`·`.s-card`·`.kpi-card`·`.reveal` 에 `.reveal` 을 붙이고,
    `.visible` 은 **뷰포트에 들어올 때만** 붙인다. `.reveal { opacity: 0 }` 이므로 스크롤하지
    않으면 첫 화면 아래 글자는 전부 `opacity:0` 이고, 대비 감사는 그것을 「보이지 않음」으로
    걸러 «안 쟀는데 통과» 를 만든다.

    🔴 `_settle_animations` 로는 못 고친다. `.visible` 이 붙기 «전» 에는 Animation 객체가
    아예 없어서 기다릴 대상이 0개다 — 그 헬퍼는 이 경우 no-op 다.

    실측(2026-09-09, 400조합): 스크롤을 넣자 관측 글자가 늘고 invisible 로 걸린 수가
    5212 → 2281 로 줄었다. 그리고 결론이 «양방향» 으로 바뀌었다 — 페이드 도중에 재던
    `.mono` 2.52 는 정착값 7.05 로 사라졌고(거짓), 첫 화면 아래 있던 `.field-tag`
    pastel 2.79 같은 진짜 미달이 새로 드러났다.

    🔴 훑은 뒤 남은 것은 하나씩 화면 가운데로 끌어와 **`.visible` 이 붙을 때까지** 프레임마다
    본다. 고정 시간을 기다리면 안 된다 — 관찰자 판정은 렌더링 갱신에서만 나오고, headless 의
    갱신 간격(실측 중앙 80ms · 최대 234ms, 배경 blur 원 때문)이 그 시간보다 길면 요소가 화면에
    있던 순간이 한 번도 판정되지 않는다(실측: 90ms 고정 대기 100회 중 1회 투명 고착).
    3초·2프레임이 지나도 안 붙으면 스크롤로는 못 드러나는 요소(문서 끝 40px 안 등)다 —
    억지로 드러내지 않고 남겨 둬야 시험이 그것을 잡는다.

    🔴 끝에서 «드러나지 않은 것» 을 판정한다(`_assert_reveals_accounted`) — 훑는 곳이 곧 판정하는 곳이고,
    끄는 스위치는 없다. 판정을 공용 측정 헬퍼 셋에만 두었던 첫 판은, 이 함수로 훑고 글자를 재는 시험 27개
    (관리자 세 화면 · 비로그인 랜딩 포함)를 비켜 갔다. «여는 동작 전» 의 중간 스윕도 판정한다 — 그 상태는
    그 화면의 기본 상태라 경로 스윕이 이미 판정을 통과한다(판정을 켠 채 폰 폭 메뉴 · 상호작용 상태 65건 통과).

    Scroll first: reveal-on-intersect content is invisible (and unmeasurable) until it enters
    the viewport, and `_settle_animations` cannot help because no Animation exists yet. Then
    wait for the observer itself, frame by frame: a fixed sleep can pass with no rendering
    update at all on a slow headless runner. Every sweep ends by accounting for what stayed hidden.
    """
    page.evaluate("""async () => {
        const frame = () => new Promise(r => requestAnimationFrame(() => r()));
        const pending = e => {
            const r = e.getBoundingClientRect();
            return r.width > 0 && r.height > 0 && !e.classList.contains('visible')
                   && parseFloat(getComputedStyle(e).opacity) < 0.99; };
        const step = Math.max(200, Math.floor(window.innerHeight * 0.8));
        for (let y = 0; y < document.body.scrollHeight; y += step) {
            window.scrollTo(0, y);
            await new Promise(r => setTimeout(r, 110));
        }
        for (const el of Array.from(document.querySelectorAll('.reveal')).filter(pending)) {
            el.scrollIntoView({block: 'center'});
            const t0 = performance.now();
            let frames = 0;
            while (pending(el) && (frames < 2 || performance.now() - t0 < 3000)) {
                await frame();
                frames++;
            }
        }
        window.scrollTo(0, 0);
        await frame();
        await frame();
    }""")
    _settle_animations(page)
    _assert_reveals_accounted(page, page.evaluate("""() => location.pathname + location.search + ' ['
        + (document.documentElement.dataset.theme || document.body.dataset.theme || '-') + ']'"""))


def unrevealed_counts(page) -> dict:
    """`.reveal` 중 아직 안 드러난 것을 **두 부류로 나눠** 센다.

    - `stuck`: 화면에 자리를 차지하는데도 `opacity < 0.99` — 스윕이 «놓친» 것이다.
    - `hiddenByMode`: 상자가 0인 것(모드 토글의 `display:none` 등). 이건 스윕 잘못이
      아니라 «다른 상태에서 재야 할» 표면이다(설정 advanced 등).

    🔴 둘을 합쳐 세면 고칠 수 없는 수가 섞여 시험이 영영 red 이거나, 반대로 뭉뚱그려
    통과시키게 된다. 나눠 세고 각각 다른 곳에서 책임진다.
    """
    return page.evaluate("""() => {
        const out = {stuck: 0, hiddenByMode: 0, total: 0};
        for (const e of document.querySelectorAll('.reveal')) {
            out.total++;
            if (parseFloat(getComputedStyle(e).opacity) >= 0.99) continue;
            const r = e.getBoundingClientRect();
            if (r.width < 1 || r.height < 1) out.hiddenByMode++;
            else out.stuck++;
        }
        return out;
    }""")


# 🔴 W16 — 스윕 뒤에도 안 드러난 `.reveal` 은 «다른 상태의 몫» 이어야 하고, 그 상태를 여는 스윕이 있어야 한다.
#    {그 상태에서 숨는 자리의 셀렉터: 그 상태를 여는 시험}. 2026-11-04 인구조사(57면 — 넓은 화면·폰 폭·상호작용
#    상태): 안 드러난 24개가 전부 설정 «단순» 모드의 `.adv-only` 였고 상세 모드 화면에서는 0 이었다.
#    여기 없는 자리에 `.reveal` 이 숨으면 `_reveal_all` 이 red — 그 상태를 여는 스윕을 만들고 이 표에 올린다.
# Every `.reveal` still hidden after the sweep must belong to a known state that some sweep opens.
_REVEAL_STATE_OWNERS = {
    'body[data-settings-mode="simple"] .adv-only': "test_token_text_meets_aa_in_settings_advanced",
}

_UNREVEALED_JS = r"""(owners) => {
  const out = [];
  for (const e of document.querySelectorAll('.reveal')) {
    if (parseFloat(getComputedStyle(e).opacity) >= 0.99) continue;
    const r = e.getBoundingClientRect();
    // 🔴 «상자가 있다» ≠ «칠해진다» — 닫힌 <details> 안은 상자가 있어도 안 칠해진다(브라우저에게 묻는다).
    //    opacity 는 묻지 않는다 — 지금 재는 것이 바로 opacity 가 덜 오른 요소다.
    const painted = r.width >= 1 && r.height >= 1
        && e.checkVisibility({visibilityProperty: true, contentVisibilityAuto: true});
    const owner = owners.find(sel => Array.from(document.querySelectorAll(sel)).some(h => h.contains(e)));
    out.push({el: e.tagName.toLowerCase() + (e.id ? '#' + e.id : '')
                  + Array.from(e.classList).map(c => '.' + c).join(''),
              painted, owner: owner || null,
              text: (e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40)});
  }
  return out;
}"""


def _assert_reveals_accounted(page, where: str) -> None:
    """스윕 뒤 안 드러난 `.reveal` 을 판정한다 — 칠해지는 자리에 남은 것은 0, 안 칠해지는 것은 아는 상태의 몫.

    🔴 자리를 차지한 채 opacity<0.99 면 «재지 못한 글자» 다 — 감사는 그것을 «보이지 않음» 으로
       건너뛴다(안 쟀음 ≠ 통과). 그래서 `_reveal_all` 이 훑을 때마다 끝에서 이것을 부른다.
    🔴 상자 0 인 것의 주인을 모르면 그 글자는 어느 스윕도 안 잰다(W16 — 세기만 하고 매핑하지 않았다).
    """
    rows = page.evaluate(_UNREVEALED_JS, list(_REVEAL_STATE_OWNERS))
    stuck = [r for r in rows if r["painted"]]
    orphan = [r for r in rows if not r["painted"] and not r["owner"]]
    assert not stuck, (
        f"{where}: 스윕 뒤에도 자리를 차지한 채 opacity<0.99 인 `.reveal` {len(stuck)}개 — 그 글자는 "
        "어떤 감사에도 안 잡힌다: " + ", ".join(f"{r['el']} «{r['text']}»" for r in stuck[:6]))
    assert not orphan, (
        f"{where}: 아는 상태 밖에서 숨은 `.reveal` {len(orphan)}개 — 그 상태를 여는 스윕을 만들고 "
        "`_REVEAL_STATE_OWNERS` 에 올린다: " + ", ".join(f"{r['el']} «{r['text']}»" for r in orphan[:6]))


def test_every_reveal_state_names_a_sweep_that_exists():
    """`_REVEAL_STATE_OWNERS` 의 주인은 이 모듈의 시험이다 — 이름만 남은 주인은 그 상태를 아무도 안 연다."""
    assert _REVEAL_STATE_OWNERS, "주인 표가 비었다 — 단순 모드의 `.adv-only` 도 주인이 있어야 한다"
    missing = [name for name in _REVEAL_STATE_OWNERS.values()
               if not (name.startswith("test_") and callable(globals().get(name)))]
    assert not missing, f"주인으로 적힌 시험이 이 모듈에 없다: {missing}"


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
@pytest.mark.parametrize("path", _TOKEN_TEXT_PATHS)
def test_token_text_meets_aa_against_painted_background(seeded_page, base_url, theme, path):
    """🔴 `--text-2`·`--text-3` 로 칠해진 글자는 «실제로 칠해진» 바탕에서 AA 를 넘어야 한다.

    실측(수정 전, 10화면 x 4테마): `--text-3` 을 쓰는 글자 59건 중 dark·light·pastel 은
    59건 전부, catppuccin 은 48건이 미달이었다(최저 2.40 — pastel body 그라디언트의
    어두운 stop 위).

    🔴 단위 가드(`tests/unit/ui/test_secondary_text_contrast.py`)는 `tokens.css` 의
    표면 토큰만 본다. 그것만으로는 «컴포넌트가 자기 워시를 깔고 그 위에 글자를 얹는» 경우를
    못 본다 — 실제로 nav 의 두 버튼이 그래서 토큰을 올린 뒤에도 4.44 로 남아 있었고,
    이 시험만이 그것을 잡았다. 두 가드는 서로를 대신하지 못한다.
    The unit guard only sees surface tokens; components that paint their own wash under the
    text are invisible to it. Two nav buttons did exactly that and only this test caught them.
    """
    _assert_token_text_aa(seeded_page, base_url, theme, path)


# 🔴 «크롬» 은 **최상위 레이아웃**만이다. 첫 판(#1666)은 `nav` 를 통째로 크롬으로 봤는데,
#    `.dash-mode-toggle` 이 `<nav>` 다(`dashboard.html:431`) — 페이지 «내용» 인데 크롬으로
#    분류됐다. 그 정의로 24px 축을 재보니 `/dashboard`·`?mode=insight` 의 «고유» 가 0이었다
#    (즉 그대로 옮겼으면 그 축의 단언이 성립하지 못했다). 실측 후 좁혔다:
#    최상위 크롬 기준으로 세 축 모두 어느 경로에서나 고유가 3건 이상이다.
_CHROME_SEL = "body > nav, body > header, body > footer"

_CHROME_SPLIT_JS = r"""
(payload) => {
  const [sel, chromeSel, minBox, colorNames] = payload;
  let want = null;
  if (colorNames) {
    const probe = document.createElement('span');
    document.body.appendChild(probe);
    want = colorNames.map(n => { probe.style.color = 'var(' + n + ')';
                                 return getComputedStyle(probe).color; });
    probe.remove();
  }
  const eff = n => { let a = 1;
    for (let x = n; x; x = x.parentElement) {
      const o = parseFloat(getComputedStyle(x).opacity); if (!isNaN(o)) a *= o; }
    return a; };
  let chrome = 0, own = 0; const samples = [];
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width < minBox || r.height < minBox) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || +cs.opacity === 0) continue;
    if (el.checkVisibility && !el.checkVisibility({opacityProperty: true,
                                                   visibilityProperty: true})) continue;
    if (eff(el) <= 0.005) continue;
    if (want) {
      const t = Array.from(el.childNodes).filter(n => n.nodeType === 3 && n.textContent.trim());
      if (!t.length) continue;
      if (!want.includes(cs.color)) continue;
    }
    if (el.closest(chromeSel)) { chrome++; continue; }
    own++;
    if (samples.length < 4) samples.push((el.className || '').toString().slice(0, 24));
  }
  return {chrome: chrome, own: own, samples: samples};
}
"""


def _assert_body_contributed(page, *, axis, where, selector, min_box=1, colors=None) -> None:
    """🔴 «이 화면 고유» 가 하나라도 관측됐는가 — 크롬만 세고 통과하지 않게.

    실측(2026-09-13, 최상위 크롬 기준): 어느 축·경로에서도 고유는 3건 이상이다
    (글자 최소 4 · 24px 최소 4 · 포커스 최소 3). 크롬만으로는 글자 6~15 · 컨트롤 5~14 가
    그냥 잡히므로 「0보다 크다」류 바닥은 **본문이 통째로 사라져도 초록**이었다.

    red 로 만드는 뮤테이션: 본문 컨테이너에 `display:none` 을 주입하면 종전 바닥은
    초록인데 이 단언은 red 다(실측).
    """
    res = page.evaluate(_CHROME_SPLIT_JS, [selector, _CHROME_SEL, min_box, colors])
    assert res["own"] > 0, (
        f"[{axis}] {where}: 관측 {res['chrome']}건이 **전부 최상위 nav·헤더**다 — "
        "이 화면 고유의 것은 하나도 재지 못했다. 「안 쟀음」과 「통과」는 다르다")


# ── E-1. hover 축 — 마우스를 올린 상태의 글자 (2026-09-16 회고 P1-27·P1-28) ─────────
#
# 🔴 hover 는 «순간 상태» 라 면제되지 않는다 — WCAG 1.4.3 에 그런 예외가 없다. 이 스윕에
#    hover 축이 없어서, 행에 마우스를 올리면 catppuccin 등급 F 칩이 3.41 · light 점수 숫자가
#    4.13 으로 떨어지는 것을 아무도 못 봤다(실측 2026-10-16, 13화면 × 4테마 = 84건 · 12부류).
#
# 두 상태를 잰다. hover 는 «조상으로 닫혀» 있다(어떤 요소가 hover 면 그 조상도 전부 hover) —
# 두 상태 모두 글자마다 «자기 조상 사슬» 은 실제로 있을 수 있는 상태다.
#   1. `hover` — 포인터가 그 글자 위에 있다(글자와 조상 전부 hover).
#   2. `hover·컨트롤 쉼` — 포인터가 행·카드 안이지만 링크·버튼 «밖» 이다. 컨트롤은 쉬는 색 그대로
#      hover 된 행 위에 앉는다 — 1 만 재면 이 짝(쉬는 링크 × hover 된 행)을 못 본다.
# 🔴 못 보는 것: 컨트롤 «밖» 의 비-컨트롤 요소가 제 `:hover` 규칙을 갖고, hover 된 조상 안에서
#    «쉬는» 상태(두 상태 모두 그것을 hover 로 잰다). 컨트롤 «안» 의 요소는 2번 상태가 쉼으로 잰다.
# 🔴 «기하» 는 모른다 — 포인터가 닿을 수 없게 완전히 가려진 요소(예: 버튼·덮개가 덮은 형제)도
#    hover 로 세므로, «두 상태 모두» 실제로는 없는 조합을 잴 수 있다(Grok `e16815a1` 2·3차 반례).
#    그 방향은 거짓 red(과잉 보고)다. 가려진 요소가 «쉬는» 짝을 못 재는 것은 위 한계와 같은 부류다.
# Hover is not exempt from 1.4.3. Two hover states are measured; without full occlusion every
# glyph's own ancestor chain is a reachable hover state. Occlusion can add impossible patterns to
# either state (spurious failures); what it hides falls in the resting non-control gap above.
_HOVER_MARK_JS = r"""
(controlSel) => {
  for (const el of document.querySelectorAll('[data-hv-all], [data-hv-rest]')) {
    el.removeAttribute('data-hv-all'); el.removeAttribute('data-hv-rest'); }
  // 포인터가 «닿을 수 있는» 요소(pointer-events 가 none 이 아닌 것)를 씨앗으로, 그 조상까지 닫는다.
  // 🔴 조상은 pointer-events 와 무관하게 hover 된다 — 자손이 포인터 아래면 조상도 `:hover` 다.
  //    닿는 요소만 표시하면 none 인 조상 아래 auto 자손이 «조상 없이» hover 돼, 실제로는 없는
  //    상태를 잰다.
  // 🔴 2번 상태(컨트롤 쉼)는 «컨트롤 밖» 씨앗만으로 따로 닫는다. 전체 집합에서 컨트롤만 빼면,
  //    닿는 자손이 컨트롤 안에만 있는 none 부모가 «켜진 채 컨트롤은 꺼진» 불가능한 조합이 된다
  //    — 그 부모는 컨트롤이 포인터 아래일 때만 hover 다(Grok `e16815a1` 반례).
  const all = new Set(), rest = new Set();
  const closeUp = (seed, set) => {
    for (let x = seed; x && x !== document.body && !set.has(x); x = x.parentElement) set.add(x);
  };
  for (const el of document.querySelectorAll('body *')) {
    if (getComputedStyle(el).pointerEvents === 'none') continue;
    closeUp(el, all);
    if (!el.closest(controlSel)) closeUp(el, rest);
  }
  for (const el of all) el.setAttribute('data-hv-all', '');
  for (const el of rest) el.setAttribute('data-hv-rest', '');
  return {all: all.size, rest: rest.size};
}
"""

# (상태 이름, hover 를 걸 요소) — 나머지 표시 요소는 그 상태에서 «쉰다».
_HOVER_STATES = (("hover", "[data-hv-all]"), ("hover·컨트롤 쉼", "[data-hv-rest]"))

_HOVER_APPLIED_JS = r"""
(sel) => {
  const marked = Array.from(document.querySelectorAll('[data-hv-all]'));
  const want = new Set(document.querySelectorAll(sel));
  let on = 0, stray = 0;
  for (const el of marked) {
    const h = el.matches(':hover');
    if (want.has(el)) { if (h) on++; } else if (h) stray++;
  }
  return {want: want.size, on, stray};
}
"""


def _audit_text_under_hover(page) -> list[tuple[str, dict]]:
    """두 hover 상태에서 `_ALL_TEXT_AUDIT_JS` 를 돌린다 → [(상태, 결과)]. 끝나면 강제를 푼다.

    🔴 `:hover` 가 «실제로» 걸렸는지 상태마다 되짚는다 — CDP 호출이 조용히 실패하면(노드 소실·
    도메인 미활성) 아무것도 hover 되지 않은 화면을 «hover 통과» 로 세게 된다. 쉬어야 할 컨트롤이
    hover 돼 있어도 red 다(그러면 2번 상태는 1번의 사본이다).
    """
    # 🔴 «진짜» 포인터를 화면 밖으로 치운다 — 앞 단계가 마우스로 눌렀다면 그 컨트롤이 실제로
    #    hover 라 2번 상태가 거짓이 된다. 실측: (-1,-1) 이면 hover 사슬이 빈다((0,0) 은 nav 위다).
    page.mouse.move(-1, -1)
    marks = page.evaluate(_HOVER_MARK_JS, _FOCUSABLE_SEL)
    assert marks["all"] > 0 and marks["rest"] > 0, f"hover 할 요소를 표시하지 못했다: {marks}"
    cdp = page.context.new_cdp_session(page)
    out = []
    try:
        cdp.send("DOM.enable")
        cdp.send("CSS.enable")
        root = cdp.send("DOM.getDocument", {"depth": -1, "pierce": True})["root"]["nodeId"]

        def node_ids(sel):
            return cdp.send("DOM.querySelectorAll", {"nodeId": root, "selector": sel})["nodeIds"]

        def force(ids, on):
            for nid in ids:
                try:
                    cdp.send("CSS.forcePseudoState", {
                        "nodeId": nid, "forcedPseudoClasses": ["hover"] if nid in on else []})
                except Exception:  # noqa: BLE001 — 사라진 노드는 건너뛴다(아래 되짚기가 센다)
                    pass

        every = node_ids("[data-hv-all]")
        for state, sel in _HOVER_STATES:
            force(every, set(node_ids(sel)))
            page.wait_for_timeout(60)
            got = page.evaluate(_HOVER_APPLIED_JS, sel)
            assert got["want"] and got["on"] == got["want"] and not got["stray"], (
                f"{state}: :hover 를 {got['want']}개에 걸었는데 {got['on']}개만 걸렸고 "
                f"쉬어야 할 {got['stray']}개가 hover 다 — 이 상태는 재지 못한 것이다")
            out.append((state, page.evaluate(_ALL_TEXT_AUDIT_JS)))
        force(every, set())
    finally:
        cdp.detach()
    return out


def _assert_token_text_aa(page, base_url, theme, path, viewport=None, prepare=None):
    """한 화면·한 테마에서 «모든» 글자의 AA 를 잰다(`_ALL_TEXT_AUDIT_JS`) — 세 시험이 공유한다.

    이름은 토큰 감사 시절 그대로다 — 토큰별 수(`--text-2/3`)는 «하나라도 봤는가» 바닥으로 남았다.

    🔴 화면 목록이 parametrize 상수인 시험과, 화면 경로가 **픽스처에서 와야 하는** 시험
    (분석 상세는 `seeded_analysis` 의 id 가 필요하다)이 같은 측정을 써야 한다. 본문을
    복사하면 한쪽만 고쳐지는 순간 두 화면의 판정이 갈린다.

    🔴 `viewport` 를 «인자» 로 연 이유 — 이 헬퍼가 뷰포트를 데스크탑으로 하드코딩하고
    있어서, 호출자가 모바일 크기를 넣어도 덮였다. 그래서 모바일에만 존재하는 표면
    (`.nav-links.open` 오버레이)의 글자 대비는 원리적으로 **한 번도** 관측되지 않았다.
    기본값은 그대로 데스크탑이라 기존 두 시험의 판정은 바뀌지 않는다.

    `prepare` 는 테마 적용 «후» · 측정 «전» 에 부르는 훅이다(예: 햄버거 열기).

    🔴 쉬는 상태 뒤에 hover 두 상태도 잰다(E-1 `_audit_text_under_hover`) — 이 헬퍼를 쓰는
    시험(경로 스윕·분석 상세·모바일 오버레이·클릭해야 열리는 면)은 전부 hover 축을 갖는다.

    The viewport was hardcoded to desktop, so mobile-only surfaces were never observed.
    """
    page.set_viewport_size(viewport or _WIDE_VIEWPORT)
    page.goto(f"{base_url}{path}")
    apply_theme(page, theme)
    # 🔴 테마 전환에 transition 이 걸려 있다 — 끄지 않으면 «중간색» 을 잰다(전 테마의
    #    글자색 위에 다음 테마의 바탕이 겹친 값이 나온다).
    page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    page.wait_for_timeout(400)
    _reveal_all(page)
    if prepare is not None:
        prepare(page)
        # 🔴 여는 단계가 «새 내용» 을 표시하면 그 조상이 아직 `.reveal`(opacity 0) 일 수
        #    있다 — reveal 은 여는 «전» 에 한 번 돌았을 뿐이다. 실측: CI 에서
        #    `#telegramOtpDisplay` 가 그 상태로 「브라우저가 안 칠한다」로 잡혔다
        #    (로컬은 카드가 이미 드러나 있어 재현되지 않았다). 연 «뒤» 다시 돌린다.
        _reveal_all(page)
    res = page.evaluate(_ALL_TEXT_AUDIT_JS)

    assert not res.get("error"), res.get("error")
    seen = res["seen"]
    # 🔴 아무것도 못 골랐으면 «통과» 가 아니라 red 다 — 토큰 이름이 바뀌었거나
    #    테마가 적용되지 않은 것이고, 그때 이 시험은 아무 것도 재지 않는다.
    _assert_body_contributed(page, axis=theme, where=path, selector="body *",
                             colors=["--text-2", "--text-3", "--accent-text"])
    assert seen["--text-2"] + seen["--text-3"] > 0, (
        f"[{theme}] {path} 에서 --text-2/--text-3 로 칠해진 글자를 하나도 찾지 못했다 — "
        "재지 못한 것이지 통과한 것이 아니다"
    )
    bad = [dict(b, state="쉼") for b in res["bad"]]
    # 🔴 같은 화면을 hover 두 상태로 다시 잰다(E-1). 쉬는 상태가 미달이어도 멈추지 않고 함께
    #    모은다 — 먼저 단언하면 첫 미달이 hover 쪽 형제를 가린다(K13-a 에서 실제로 그랬다).
    for state, hres in _audit_text_under_hover(page):
        assert not hres.get("error"), hres.get("error")
        bad += [dict(b, state=state) for b in hres["bad"]]
    assert not bad, (
        f"[{theme}] {path} — 글자 {len(bad)}건이 AA 미달 "
        f"(관측 {sum(seen.values())}건 · 그중 --text-2/3 {seen['--text-2']}+{seen['--text-3']}):\n  "
        + "\n  ".join(
            f"[{b['state']}] {b['token']} {b['ratio']} < {b['need']} @{b['size']:.0f}px "
            f"bg={b['bg']} cls={b['cls']!r} {b['text']!r}"
            for b in bad[:12]
        )
    )


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_on_the_analysis_detail_screen(
        seeded_page, base_url, seeded_analysis, theme):
    """🔴 분석 상세는 경로에 id 가 들어가 parametrize 상수로 못 적어 스윕 밖이었다.

    그 결과 이 화면은 픽셀 접근성 관측을 **한 번도** 받지 않았고, 실제로 심각도 칩이
    리터럴 hex 라 24조합 중 16건이 AA 미달인 채로 남아 있었다(#1633 에서 고쳤다).
    「목록에 못 적는 화면」이 조용히 빠지는 것이 이 스윕의 구조적 구멍이었다.

    The analysis-detail path needs a fixture-provided id, so it could not be a parametrize
    constant — and that is exactly why it was never swept.
    """
    _assert_token_text_aa(seeded_page, base_url, theme,
                          f"/repos/owner%2Ftestrepo/analyses/{seeded_analysis}")


# 오버레이가 «실제로» 열렸고 그 안의 글자가 감사 대상 토큰으로 칠해졌는지 세는 계기.
# 0 이면 위 감사는 오버레이를 한 글자도 보지 못한 것이고, 그때 초록은 「통과」가 아니다.
_OVERLAY_OBSERVED_JS = r"""
() => {
  const box = document.querySelector('.nav-links');
  if (!box) return {error: '.nav-links 미존재'};
  const cs = getComputedStyle(box);
  if (!box.classList.contains('open')) return {error: '햄버거를 눌렀는데 .open 이 없다'};
  if (cs.display === 'none') return {error: '.open 인데 display:none — 오버레이가 안 보인다'};
  if (box.checkVisibility && !box.checkVisibility({opacityProperty: true, visibilityProperty: true}))
    return {error: '.open 인데 브라우저가 «칠하지 않는다» — 상자만 있고 화면엔 없다'};
  // 🔴 토큰 «원시값»(hex)과 computed `color`(rgb 형식)를 문자열로 견주면 언제나 다르다.
  //    그 비교는 항상 0 을 돌려주고, 그러면 이 계기는 「못 쟀다」를 「없다」로 바꾼다.
  //    브라우저에게 var() 를 «해석시켜» 같은 표기로 만든 뒤 견준다.
  const probe = document.createElement('span');
  probe.style.color = 'var(--text-2)';
  document.body.appendChild(probe);
  const want = getComputedStyle(probe).color;
  probe.remove();
  const links = Array.from(box.querySelectorAll('a.nav-link'));
  const painted = links.filter(a => getComputedStyle(a).color === want);
  const r = box.getBoundingClientRect();
  return {links: links.length, painted: painted.length,
          width: Math.round(r.width), height: Math.round(r.height),
          position: cs.position};
}
"""


def _open_mobile_nav(page) -> None:
    """햄버거를 눌러 `.nav-links.open` 오버레이를 띄운다."""
    page.click(".nav-hamburger")
    page.wait_for_selector(".nav-links.open", state="visible", timeout=5000)
    _settle_animations(page)


def _assert_overlay_was_measured(page) -> None:
    """🔴 측정이 «끝난 뒤» 상태로 오버레이가 실제 대상이었는지 되짚는다.

    이 확인을 여는 쪽(`_open_mobile_nav`)에 두었더니, 호출부에서 `prepare=` 를 지우는
    뮤테이션이 **초록으로 남았다** — 검사가 열기와 함께 사라져 오버레이를 한 번도 열지
    않은 채 통과했다. 검사는 지워지는 쪽이 아니라 «남는 쪽» 에 둔다.

    Keeping this inside the opener made a `prepare=`-removal mutation survive green.
    """
    res = page.evaluate(_OVERLAY_OBSERVED_JS)
    assert not res.get("error"), (
        f"{res['error']} — 오버레이를 열지 않은 채 AA 감사가 통과했다(측정 대상 밖)")
    # 「열었다」가 아니라 「감사가 볼 글자가 있다」를 잰다. 오버레이가 열려도 그 안의
    # 글자가 --text-2 가 아니면 AA 감사는 이 면을 한 글자도 재지 않는다.
    assert res["painted"] > 0, (
        f"오버레이가 열렸으나 --text-2 로 칠해진 링크가 0개다 "
        f"(링크 {res['links']}개, {res['width']}x{res['height']}, {res['position']}) — "
        "재지 못한 것이지 통과한 것이 아니다")
    assert res["position"] == "fixed", (
        f"오버레이가 fixed 가 아니다({res['position']}) — 모바일 @media 가 안 걸렸다")


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_in_the_mobile_nav_overlay(seeded_page, base_url, theme):
    """🔴 모바일에만 «존재하는» 표면 — 데스크탑 스윕은 이 면을 볼 수 없다.

    `@media (max-width: 768px)` 에서 `.nav-links` 는 `display:none` 이 되고, 햄버거를
    누른 `.open` 상태에서만 `position:fixed` 오버레이로 나타난다. 그 오버레이는
    `background: var(--bg-nav)` — **알파 0.72~0.82 의 반투명** 면이다. 1440 에서는 이
    요소가 아예 다른 레이아웃(가로 flex 바)이라, 지금까지의 AA 스윕은 이 면의 글자
    대비를 «한 번도» 관측하지 못했다.

    헬퍼가 뷰포트를 데스크탑으로 하드코딩하고 있었던 것이 그 원인이다 — 호출자가
    모바일 크기를 넣어도 덮였다. 「덜 잰 축」이 아니라 «못 재는 축» 이었다.

    A fixed translucent overlay that only exists under 768px was structurally unobservable.
    """
    _assert_token_text_aa(seeded_page, base_url, theme, "/dashboard",
                          viewport=_MOBILE_VIEWPORT, prepare=_open_mobile_nav)
    _assert_overlay_was_measured(seeded_page)


# ── E-2. 설정 «advanced» 모드 — simple 에서 숨는 표면 ─────────────────────────
# `.adv-only` 22요소가 기본(simple) 모드에서 `display:none` 이라, 이 상태를 열지 않으면
# 어떤 스윕도 그 글자를 본 적이 없다. 실측으로 그 안에 `.field-tag` pastel 2.79 가 있었다.

def _open_settings_advanced(page) -> None:
    """설정을 advanced 모드로 — `.adv-only` 가 실제로 드러날 때까지 기다린다."""
    page.click('[data-settings-mode-btn="advanced"]')
    page.wait_for_selector(".adv-only", state="visible", timeout=5000)


def _assert_advanced_was_measured(page) -> None:
    """🔴 측정이 «끝난 뒤» 상태로 advanced 가 실제 대상이었는지 되짚는다.

    이 확인을 여는 쪽에 두면 호출부에서 `prepare=` 를 지우는 뮤테이션이 초록으로 남는다
    (모바일 오버레이에서 실증한 형태). 검사는 지워지는 쪽이 아니라 «남는 쪽» 에 둔다.
    """
    res = page.evaluate("""() => {
        const vis = Array.from(document.querySelectorAll('.adv-only'))
            .filter(e => { const r = e.getBoundingClientRect();
                           return r.width > 0 && r.height > 0; });
        const mode = (document.body.getAttribute('data-settings-mode')
                      || document.querySelector('main')?.getAttribute('data-settings-mode'));
        return {visible: vis.length, total: document.querySelectorAll('.adv-only').length, mode};
    }""")
    assert res["mode"] == "advanced", (
        f"설정이 advanced 모드가 아니다(mode={res['mode']!r}) — 이 상태를 열지 않았다")
    assert res["visible"] > 0, (
        f"advanced 인데 보이는 `.adv-only` 가 0개다 (총 {res['total']}) — "
        "재지 못한 것이지 통과한 것이 아니다")


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_in_settings_advanced(seeded_page, base_url, theme):
    """🔴 설정 advanced 는 기본 모드에서 `display:none` 이라 스윕 밖이었다.

    실측(2026-09-09): 그 안의 `.field-tag` 가 `color: var(--accent)` 라 pastel **2.79**,
    light 4.20 이었다. `--accent-text` 로 바꾸면 같은 틴트 면에서 4.93~5.52 로 통과한다.
    「목록에 못 적는 상태」가 조용히 빠지는 것이 이 스윕의 구조적 구멍이었다.

    🔴 이 시험이 «잡지 못하는» 것 — 두 감사는 «특정 토큰 값과 같은 색» 의 글자만 고른다
    (`--text-2`·`--text-3`·`--accent-text`). 그래서 `.field-tag` 를 `--accent` 로 되돌리는
    뮤테이션은 **여기서 초록으로 통과한다** — 그 색이 세 토큰 중 어디에도 해당하지 않아
    관측 대상에서 빠지기 때문이다(실증). 그 축은 정적 열거 가드
    (`tests/unit/ui/test_accent_as_text_closure.py`)가 잡는다. 이 시험이 지키는 것은
    「advanced 상태를 연다」와 「그 상태의 토큰 글자가 AA 를 넘는다」이다.

    The advanced settings pane is display:none by default, so it was never swept. Note the
    audits are token-scoped, so a color that matches none of the three tokens is not observed.
    """
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo/settings")
    apply_theme(seeded_page, theme)
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    seeded_page.wait_for_timeout(350)
    _open_settings_advanced(seeded_page)
    # 🔴 이 시험은 `_REVEAL_STATE_OWNERS` 의 주인이다 — 단순 모드에서 숨은 `.adv-only` 가 여기서 «전부»
    #    드러나야 한다. 상세 모드에선 그 셀렉터(`[data-settings-mode="simple"]`)가 아무것도 안 고르므로,
    #    이 스윕 끝의 판정(`_reveal_all`)이 덜 드러난 카드를 주인 없는 것으로 잡는다.
    _reveal_all(seeded_page)

    # 🔴 «두 감사를 다» 돌린다. 처음엔 토큰 글자(--text-2/3)만 보게 썼는데, 이 화면에서
    #    고친 것은 «accent 를 글자로 쓰는 태그»(`.field-tag`) 였다 — 그 축을 안 보고 있었다.
    #    뮤테이션(`.field-tag` 를 --accent 로 되돌림)이 green 으로 통과해 드러났다.
    #    admin 시험이 같은 교훈을 이미 담고 있었는데 그 관용구를 안 쓴 것이 원인이다.
    total, bad = 0, []
    for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                      (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
        res = seeded_page.evaluate(js)
        assert not res.get("error"), res.get("error")
        total += sum(res["seen"][n] for n in names)
        bad += res["bad"]

    _assert_advanced_was_measured(seeded_page)
    assert total > 0, (
        f"[{theme}] 설정 advanced 에서 토큰 글자를 하나도 찾지 못했다 — "
        "재지 못한 것이지 통과한 것이 아니다")
    assert not bad, (
        f"[{theme}] 설정 advanced 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
        + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                      for b in bad[:10]))


# ── F. accent 를 «글자» 로 쓰는 곳 (--accent-text) ────────────────────────────
# Accent used AS text — the inverse of --accent-text-on.

# E 절과 같은 방식으로 «해석된 토큰 값» 과 같은 색인 글자를 런타임에 고른다.
_ACCENT_TEXT_AUDIT_JS = _TOKEN_TEXT_AUDIT_JS.replace(
    "for (const name of ['--text-2','--text-3'])", "for (const name of ['--accent-text'])")

_ACCENT_TEXT_PATHS = ["/repos/owner/testrepo", "/repos/owner/testrepo/settings",
                      "/repos/owner/testrepo/insights"]


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_accent_used_as_text_meets_aa(seeded_page, base_url, theme):
    """🔴 `--accent-text` 로 칠해진 글자가 «칠해진» 바탕에서 AA 를 넘어야 한다.

    실측(수정 전, `--accent` 를 그대로 글자로 쓸 때): nav 뱃지 light 3.94 · pastel 2.64,
    본문 링크 pastel 3.24, 인라인 `<code>` pastel 1.86, `.hook-btn` pastel 2.07.
    dark·catppuccin 은 accent 가 어두운 바탕 위라 원래 통과한다 — 그래도 네 테마를 다 도는
    이유는, 밝은 테마용으로 고른 색이 어두운 테마를 깨뜨리지 않았는지 재기 위해서다.

    🔴 accent «면» 색은 이 수정에서 바뀌지 않는다(단위 가드가 그것을 따로 지킨다).
    """
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    total = 0
    bad = []
    for path in _ACCENT_TEXT_PATHS:
        seeded_page.goto(f"{base_url}{path}")
        apply_theme(seeded_page, theme)
        seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
        seeded_page.wait_for_timeout(400)
        _reveal_all(seeded_page)
        res = seeded_page.evaluate(_ACCENT_TEXT_AUDIT_JS)
        assert not res.get("error"), res.get("error")
        total += res["seen"]["--accent-text"]
        bad += [dict(b, path=path) for b in res["bad"]]

    # 🔴 관측 0건이면 통과가 아니라 red 다 — 토큰 이름이 바뀌었거나 배선이 끊긴 것이다.
    assert total > 0, (
        f"[{theme}] --accent-text 로 칠해진 글자를 하나도 찾지 못했다 — "
        "재지 못한 것이지 통과한 것이 아니다"
    )
    assert not bad, (
        f"[{theme}] accent 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
        + "\n  ".join(
            f"{b['ratio']} < {b['need']} @{b['size']:.0f}px bg={b['bg']} "
            f"cls={b['cls']!r} {b['text']!r} ({b['path']})"
            for b in bad[:10]
        )
    )


# ── G. 랜딩이 «앱에서 고른 테마» 를 따르는가 ──────────────────────────────────
# Does the landing page honour the theme the user picked in the app?


def test_landing_honours_the_stored_theme(anonymous_page, base_url):
    """🔴 앱에서 고른 테마가 랜딩에도 적용돼야 한다.

    실측(수정 전): `base.html` 은 `localStorage['sca-theme']` 에 쓰는데
    `landing.html` 은 **`'scam-theme'`** 을 읽었다. 그 키는 리포 어디에서도
    **쓰이지 않는다** — 항상 null 이라 랜딩은 늘 기본값 dark 로 떨어졌다.
    저장값 light 로 확인: `body[data-theme]` 가 `dark` 였다.

    🔴 이 화면은 로그인 상태에서는 렌더되지 않아(`overview` 가 대시보드를 준다)
    `anonymous_page` 없이는 도달할 수 없다 — 그래서 여태 검증된 적이 없다.
    """
    anonymous_page.goto(base_url)
    anonymous_page.evaluate("() => localStorage.setItem('sca-theme', 'light')")
    anonymous_page.reload()
    anonymous_page.wait_for_timeout(400)
    applied = anonymous_page.get_attribute("body", "data-theme")
    stored = anonymous_page.evaluate("() => localStorage.getItem('sca-theme')")
    assert stored == "light", f"저장 자체가 안 됐다 — 이 시험의 전제가 깨졌다 ({stored})"
    assert applied == "light", (
        f"랜딩이 저장된 테마를 무시했다 — body[data-theme]={applied!r}. "
        "앱과 랜딩이 서로 다른 localStorage 키를 읽고 있지 않은지 볼 것"
    )


# ── H. /admin/* 3화면 — 여태 e2e 로 도달할 수 없던 표면 ────────────────────────
# The three admin screens: unreachable from e2e until now.

# 🔴 admin 세션 쿠키·외부 이동 검사는 «관용구» 라 conftest 에 둔다 — 한 파일에만
#    있으면 다음 프로브가 같은 실수를 반복한다(#1639 W10).


_ADMIN_PATHS = ["/admin/tenants", "/admin/rls-audit", "/admin/operations"]


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_admin_screens_render_and_meet_aa(admin_page, base_url, theme,
                                          assert_still_on_our_app):
    """🔴 admin 3화면의 `--accent-text`·`--text-2/3` 글자가 «둘 다» AA 를 넘어야 한다.

    실측(수정 전, 이 화면들이 처음 측정됐다): `.admin-link`·`.admin-ops-link` 가
    accent 를 글자로 써서 pastel 3.24 · `.badge--success` 2.68 ·
    `.admin-ops-card-hint` 가 `opacity:0.8` 로 흐려져 light 4.31.
    셋 다 이미 다른 화면에서 고친 부류인데 `admin.css` 에만 남아 있었다.
    """
    admin_page.set_viewport_size(_WIDE_VIEWPORT)
    total, bad = 0, []
    for path in _ADMIN_PATHS:
        resp = admin_page.goto(f"{base_url}{path}")
        # 🔴 호스트·상태·우리 마크업을 «셋 다» 본다 — 403/503 오류 페이지도 localhost 라
        #    호스트만 보면 fail-open 이다. 그 판정은 conftest 의 공용 관용구에 있다.
        assert_still_on_our_app(admin_page, path, resp)
        apply_theme(admin_page, theme)
        admin_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
        admin_page.wait_for_timeout(350)
        _reveal_all(admin_page)
        # 🔴 «두 감사를 다» 돌린다. 처음엔 토큰 글자(--text-2/3)만 봤는데, 이 화면에서
        #    고친 것은 «accent 를 글자로 쓰는 링크» 였다 — 그 축을 안 보고 있었다.
        #    뮤테이션(`.admin-link` 를 --accent 로 되돌림)이 green 으로 통과해 드러났다.
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = admin_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += [dict(b, path=path) for b in res["bad"]]
        # hover 축(E-1) — 표 행 hover 가 반투명 면을 겹쳐 칠하는 곳이다.
        for state, hres in _audit_text_under_hover(admin_page):
            assert not hres.get("error"), hres.get("error")
            bad += [dict(b, path=f"{path} [{state}]") for b in hres["bad"]]
    assert total > 0, (
        f"[{theme}] admin 화면에서 토큰 글자를 하나도 찾지 못했다 — "
        "재지 못한 것이지 통과한 것이 아니다"
    )
    assert not bad, (
        f"[{theme}] admin 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
        + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r} ({b['path']})"
                      for b in bad[:10])
    )


# ── I. 랜딩(비로그인) 대비 — `.reveal` 때문에 스크롤해야 잴 수 있다 ─────────────
# Landing contrast: content is revealed on scroll, so the page must be scrolled first.

@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_landing_text_meets_aa(anonymous_page, base_url, theme):
    """🔴 랜딩의 `--text-2/3`·`--accent-text` 글자가 AA 를 넘어야 한다.

    실측(수정 전, 이 화면이 처음 측정됐다): `.stat-label` 이 3.71(네 테마 전부) ·
    `.hero-badge` 가 1.82(light·pastel). 랜딩은 카드가 아니라 «페이지 바탕» 위라
    3차 층이 버티지 못하고, 뱃지는 «면» 전용 토큰(`--accent-hover`)을 글자로 썼다.

    🔴 `.reveal { opacity: 0 }` 이라 스크롤로 드러내지 않으면 4테마 전부 2행만 수집된다
    — 그때는 «통과» 가 아니라 재지 못한 것이다(아래 관측 하한이 그것을 red 로 만든다).
    """
    anonymous_page.set_viewport_size(_WIDE_VIEWPORT)
    anonymous_page.goto(base_url)
    anonymous_page.evaluate("(t) => document.body.setAttribute('data-theme', t)", theme)
    anonymous_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    # 공용 스윕으로 훑는다 — 자체 루프(30ms 고정 대기)는 관찰자 판정을 못 기다렸고, 드러나지 않은 것을
    # 판정하지도 않았다(`_reveal_all` 이 끝에서 판정한다).
    _reveal_all(anonymous_page)
    anonymous_page.wait_for_timeout(300)

    total, bad = 0, []
    for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                      (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
        res = anonymous_page.evaluate(js)
        assert not res.get("error"), res.get("error")
        total += sum(res["seen"][n] for n in names)
        bad += res["bad"]
    # hover 축(E-1) — 랜딩의 `.btn--ghost`(GitHub 링크)는 로그인 화면에 없다.
    for state, hres in _audit_text_under_hover(anonymous_page):
        assert not hres.get("error"), hres.get("error")
        bad += [dict(b, text=f"[{state}] {b['text']}") for b in hres["bad"]]
    # 🔴 관측 하한 — `.reveal` 이 숨은 채로 재면 «통과» 로 보인다.
    assert total >= 6, (
        f"[{theme}] 랜딩에서 토큰 글자를 {total}건만 찾았다 — "
        "`.reveal` 이 드러나지 않은 채로 잰 것이다(재지 못한 것이지 통과가 아니다)"
    )
    assert not bad, (
        f"[{theme}] 랜딩 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
        + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                      for b in bad[:8])
    )


# ── J. 포커스 — Tab 으로 «실제로» 옮겨 다니며 잰다 (WCAG 2.1.1 · 2.4.7 · 1.4.11) ──────────
# Focus: walk every screen with real Tab presses and measure each stop.
#
# 🔴 옛 스윕은 포커스를 «옮기지 않았다»(회고 2026-09-16 P1-61). CDP `CSS.forcePseudoState` 로
#    `:focus` 를 «포커스 가능한 마크업»(셀렉터 목록)에 한꺼번에 걸었다. 그래서
#      · 집합이 항진명제였다 — 포커스를 못 받는 컨트롤(onclick 만 있는 행)은 애초에 집합 밖이라
#        «표시가 없다» 도 «닿지 못한다» 도 볼 수 없었다(#1776 이 고친 P1-59 가 바로 그 자리).
#      · 크롬 전용 API 라 Firefox·WebKit 에서는 원리적으로 못 돌았다(P2-57).
#      · 0×0·투명 입력(토글 스위치)은 상자 필터에 걸려 조용히 빠졌다 — 그 표시는 형제에 그려진다.
#    이제 Tab 을 눌러 «탭 정지점» 을 브라우저에게서 받고 그 자리마다 표시를 잰다. 그리고 포커스
#    가능성과 «무관한» 신호(제 손가락 커서 · onclick · hx-* · 상호작용 role)로 고른 요소가
#    정지점에 닿는지 따로 잰다 — 집합이 자기 자신을 증명하지 않게.
# 🔴 테마는 정지점마다 페이지 안에서 속성(`html[data-theme]`·`body[data-theme]`)만 바꿔 잰다 —
#    `applyTheme` 을 네 번 부르면 차트가 매번 다시 그려진다. 대신 «네 테마가 같은 화면» 이 되지
#    않았는지를 팔레트 지문으로 단언한다(`apply_theme` 이 지키는 것과 같은 축).

_FOCUSABLE_SEL = ("a[href], button, input:not([type=hidden]), select, textarea,"
                  ' [tabindex]:not([tabindex="-1"]), [role="button"], [role="tab"]')

# 🔴 표시는 요소 자신에만 있지 않다 — range 손잡이는 «의사요소» 다.
#    이 목록이 없으면 손잡이에 링을 준 슬라이더가 「표시 없음」으로 잘못 잡힌다.
_INDICATOR_PSEUDOS = ("::-webkit-slider-thumb", "::before", "::after")

_FOCUS_THEMES = ("dark", "light", "pastel", "catppuccin")
# 뷰포트도 «축» 이다 — 리터럴 하나로 고정하면 모바일 전용 표면은 원리적으로 안 보인다(P2-60).
_FOCUS_VIEWPORTS = {"wide": _WIDE_VIEWPORT, "mobile": _MOBILE_VIEWPORT}
# 한 화면의 Tab 상한 — 넘으면 «한 바퀴를 못 돌았다»(포커스 함정) 로 red 다.
_MAX_TAB_STOPS = 400
# 포커스 가능성과 무관하게 «누를 수 있어 보이는» role
_INTERACTIVE_ROLES = ("button", "link", "tab", "menuitem", "menuitemradio", "menuitemcheckbox",
                      "switch", "checkbox", "radio", "option", "treeitem")

_FOCUS_LIB_JS = _PARSE_COLOR_JS + r"""
  const over = (f,b) => { const a=f.a+b.a*(1-f.a); if(!a) return {r:0,g:0,b:0,a:0};
    return {r:(f.r*f.a+b.r*b.a*(1-f.a))/a, g:(f.g*f.a+b.g*b.a*(1-f.a))/a,
            b:(f.b*f.a+b.b*b.a*(1-f.a))/a, a}; };
  const lum = c => { const f=v=>{v/=255; return v<=0.03928?v/12.92:Math.pow((v+0.055)/1.055,2.4);};
    return 0.2126*f(c.r)+0.7152*f(c.g)+0.0722*f(c.b); };
  const ratio = (x,y) => { const a=lum(x), b=lum(y);
    return (Math.max(a,b)+0.05)/(Math.min(a,b)+0.05); };
  const ground = n => { let acc={r:255,g:255,b:255,a:1}; const chain=[];
    for(let x=n;x;x=x.parentElement) chain.push(x);
    for(let i=chain.length-1;i>=0;i--){ const cs=getComputedStyle(chain[i]);
      const c=parse(cs.backgroundColor); if(c&&c.a>0) acc=over(c,acc);
      const bi=cs.backgroundImage;
      if(bi&&bi!=='none'){ const g=(bi.match(/rgba?\([^)]+\)|#[0-9a-fA-F]{3,8}/g)||[])
        .map(parse).filter(Boolean);
        g.forEach(s => { if(s.a>0) acc=over(s,acc); }); }
    } return acc; };
  const shadowLayers = v => { const out=[]; let d=0, cur='';
    for(const ch of v){ if(ch==='(') d++; else if(ch===')') d--;
      if(ch===',' && d===0){ out.push(cur); cur=''; } else cur+=ch; }
    if(cur.trim()) out.push(cur); return out; };
  const firstColor = s => { const m=s.match(/rgba?\([^)]*\)|#[0-9a-fA-F]{3,8}|color\([^)]*\)/);
    return m ? parse(m[0]) : null; };
  const setTheme = t => { document.documentElement.setAttribute('data-theme', t);
    document.body.dataset.theme = t; };
  const outlineOf = s => s.outlineStyle + ' ' + s.outlineWidth + ' ' + s.outlineColor;
  // 포커스 «전» 상태 — 대리 요소는 이것과 «달라진 것» 만 표시로 친다.
  const snap = (el, pseudos) => { const cs = getComputedStyle(el);
    const rec = {boxShadow: cs.boxShadow, borderTopColor: cs.borderTopColor, outline: outlineOf(cs)};
    pseudos.forEach(ps => { const p = getComputedStyle(el, ps);
      rec['shadow' + ps] = p ? p.boxShadow : 'none';
      rec['outline' + ps] = p ? outlineOf(p) : 'none'; });
    return rec; };
  const opacityOf = el => { let op = 1; for (let x = el; x; x = x.parentElement) {
      const o = parseFloat(getComputedStyle(x).opacity); if (!isNaN(o)) op *= o; }
    return op; };
  // «칠해지는가» — 상자 · display/visibility · 브라우저의 checkVisibility · 누적 불투명도.
  // 🔴 닫힌 `<details>` 안은 상자도 계산값도 정상인데 칠해지지 않는다(설정 화면 실측 3/16).
  // 🔴 흐린 컨트롤(`opacity:.55`)도 «보인다» — 옛 스윕은 0.99 미만을 건너뛰어 그 링을 한 번도
  //    재지 않았다. 문턱은 «실제로 안 보임» 이고, 흐림은 아래 대비 계산에 곱해 넣는다.
  const painted = el => {
    const r = el.getBoundingClientRect();
    if (r.width < 6 || r.height < 6) return false;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none') return false;
    if (el.checkVisibility && !el.checkVisibility({opacityProperty: true, visibilityProperty: true}))
      return false;
    return opacityOf(el) >= 0.05; };
  // 🔴 표시의 «기하» 에 따라 무엇과 재는지가 다르다(Understanding 1.4.11):
  //    바깥에 그려지는 표시(outline · 비-inset 그림자)는 요소가 «앉은» 바탕(부모)과,
  //    테두리로 그려지는 표시는 안팎 «둘 다» 와 3:1. 좋은 쪽(max)을 취하면 Figure 9
  //    (면과는 대비되지만 페이지와 1:1 인 바깥 링)가 통과한다(Grok claim-review).
  // own=true 면 요소 자신의 outline 은 «있기만 하면» 표시, 대리(own=false)는 포커스 «전» 과
  // 달라진 것만 표시다 — 원래 있던 테두리는 표시가 아니다.
  const candidates = (el, base, pseudos, own) => {
    const cs = getComputedStyle(el); const out = [];
    const gnd = ground(el); const gndOut = el.parentElement ? ground(el.parentElement) : gnd;
    const outsideR = c => ratio(over(c, gndOut), gndOut);
    const insideR = c => ratio(over(c, gnd), gnd);
    const borderR = c => Math.min(insideR(c), outsideR(c));
    // 요소의 누적 opacity 는 그 요소가 그리는 링·그림자·테두리에도 곱해진다.
    const op = opacityOf(el);
    const dim = c => c ? Object.assign({}, c, {a: c.a * op}) : c;
    const consider = (colorStr, kind, how) => { const c = dim(parse(colorStr));
      if (!c || c.a <= 0) return; out.push({kind, ratio: how(c), color: colorStr}); };
    const ringOn = s => parseFloat(s.outlineWidth) > 0 && !['none','hidden'].includes(s.outlineStyle);
    if (ringOn(cs) && (own || outlineOf(cs) !== base.outline))
      consider(cs.outlineColor, 'outline', outsideR);
    if (cs.boxShadow !== base.boxShadow && cs.boxShadow !== 'none')
      shadowLayers(cs.boxShadow).forEach(l => { const c = dim(firstColor(l));
        if (c && c.a > 0) out.push({kind: 'box-shadow',
          ratio: /\binset\b/.test(l) ? insideR(c) : outsideR(c), color: l.trim().slice(0,40)}); });
    if (cs.borderTopColor !== base.borderTopColor) consider(cs.borderTopColor, 'border', borderR);
    pseudos.forEach(ps => { const p = getComputedStyle(el, ps); if (!p) return;
      if (ringOn(p) && (own || outlineOf(p) !== base['outline' + ps]))
        consider(p.outlineColor, 'outline' + ps, outsideR);
      if (p.boxShadow && p.boxShadow !== 'none' && p.boxShadow !== base['shadow' + ps]) {
        const c = dim(firstColor(p.boxShadow));
        if (c && c.a > 0) out.push({kind: 'box-shadow' + ps,
          ratio: /\binset\b/.test(p.boxShadow) ? insideR(c) : outsideR(c),
          color: p.boxShadow.slice(0,40)}); }
    });
    return out; };
  const describe = el => {
    const cls = (typeof el.className === 'string' && el.className.trim())
      ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : '';
    return (el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + cls).slice(0, 60); };
"""

# 포커스 «전» 의 계산값을 요소마다 · 테마마다 떠 둔다(WeakMap). 팔레트 지문 수를 돌려준다.
_FOCUS_BASE_JS = r"""
(payload) => {
""" + _FOCUS_LIB_JS + r"""
  const [themes, pseudos] = payload;
  if (document.activeElement && document.activeElement !== document.body)
    document.activeElement.blur();
  document.querySelectorAll('[data-tab-stop]').forEach(e => e.removeAttribute('data-tab-stop'));
  const html = document.documentElement, body = document.body;
  const orig = [html.getAttribute('data-theme'), body.dataset.theme];
  const els = Array.from(document.querySelectorAll('body *'));
  const map = new WeakMap(); const prints = new Set();
  for (const t of themes) {
    setTheme(t);
    const rs = getComputedStyle(html);
    prints.add(['--focus-ring', '--bg-base', '--bg-card', '--accent']
      .map(n => rs.getPropertyValue(n).trim()).join('|'));
    for (const el of els) { if (!map.has(el)) map.set(el, {}); map.get(el)[t] = snap(el, pseudos); }
  }
  html.setAttribute('data-theme', orig[0]); body.dataset.theme = orig[1];
  window.__focusBase = map;
  // 🔴 순차 탐색의 시작점을 문서 맨 앞에 둔다 — 크롬은 `blur()` 한 요소 자리를 시작점으로
  //    기억해서, 자동 포커스가 있는 화면은 중간부터 돌기 시작해 앞쪽 정지점을 놓친다.
  const start = document.createElement('span'); start.tabIndex = -1;
  body.prepend(start); start.focus(); start.remove();
  return {elements: els.length, palettes: prints.size};
}
"""

# 지금 포커스를 가진 요소 하나를 잰다 — 처음 보면 번호를 붙이고, 이미 본 것이면 한 바퀴다.
_FOCUS_STOP_JS = r"""
(payload) => {
""" + _FOCUS_LIB_JS + r"""
  const [themes, pseudos, chromeSel, n] = payload;
  const el = document.activeElement;
  // body·html 은 tabindex 가 있을 때만 정지점이다 — 없으면 «문서 밖» 이다
  // (tabindex 가 붙은 html 을 문서 밖으로 읽어 일찍 멈췄다 — Grok `2f798ea9`).
  if (!el || ((el === document.body || el === document.documentElement)
              && !el.hasAttribute('tabindex'))) return {key: null};
  if (el.hasAttribute('data-tab-stop')) return {key: el.getAttribute('data-tab-stop'), repeat: true};
  el.setAttribute('data-tab-stop', String(n));
  const out = {key: String(n), id: describe(el), chrome: !!el.closest(chromeSel),
               range: el.tagName === 'INPUT' && el.type === 'range', themes: {}};
  // range 는 링이 UA 섀도 의사요소에 있어 계산값으로 못 잰다 — 픽셀 시험이 맡는다.
  if (out.range) return out;
  const map = window.__focusBase;
  // 보이는 정지점은 자기 자신을, 안 보이는(0×0·투명) 정지점은 «대리» 를 잰다 —
  // 라벨 · 다음 형제 · 부모 중 칠해지는 것(토글 스위치의 링은 형제 트랙에 그려진다).
  const own = painted(el);
  const hosts = own ? [el]
    : [...(el.labels || []), el.nextElementSibling, el.parentElement].filter(h => h && painted(h));
  out.proxy = own ? '' : hosts.map(describe).join(' | ');
  if (!hosts.length) { out.invisible = true; return out; }
  const missing = hosts.filter(h => !map || !map.get(h)).map(describe);
  if (missing.length) { out.noBase = missing; return out; }
  const html = document.documentElement, body = document.body;
  const orig = [html.getAttribute('data-theme'), body.dataset.theme];
  for (const t of themes) {
    setTheme(t);
    const cands = hosts.flatMap(h => candidates(h, map.get(h)[t], pseudos, h === el));
    out.themes[t] = cands.length ? cands.reduce((a, b) => b.ratio > a.ratio ? b : a) : null;
  }
  html.setAttribute('data-theme', orig[0]); body.dataset.theme = orig[1];
  return out;
}
"""

# «누를 수 있어 보이는데» 탭 정지점에 닿지 않는 요소 — 포커스 가능성과 무관한 신호로 고른다.
# 🔴 커서는 상속된다 — 버튼 안의 span 도 손가락이다. «부모와 다른» 손가락만 제 것으로 센다.
_FOCUS_REACH_AUDIT_JS = r"""
(payload) => {
""" + _FOCUS_LIB_JS + r"""
  const [roles] = payload;
  const hx = ['hx-get', 'hx-post', 'hx-put', 'hx-patch', 'hx-delete'];
  const out = {candidates: 0, unreachable: []};
  document.querySelectorAll('body *').forEach(el => {
    if (!painted(el)) return;
    const cs = getComputedStyle(el);
    const parentCursor = el.parentElement ? getComputedStyle(el.parentElement).cursor : '';
    const ownPointer = cs.cursor === 'pointer' && parentCursor !== 'pointer';
    const why = [ownPointer && 'cursor', el.hasAttribute('onclick') && 'onclick',
                 hx.some(a => el.hasAttribute(a)) && 'hx',
                 roles.includes(el.getAttribute('role') || '') && 'role'].filter(Boolean);
    if (!why.length) return;
    if (el.matches(':disabled, [aria-disabled="true"]') || el.closest('[inert]')) return;
    out.candidates++;
    if (el.closest('[data-tab-stop]') || el.querySelector('[data-tab-stop]')) return;
    // 라벨(또는 라벨 안의 장식 — 토글 트랙)은 그 라벨의 컨트롤이 정지점이면 닿는다.
    const label = el.closest('label');
    if (label && label.control && label.control.hasAttribute('data-tab-stop')) return;
    // 복합 위젯(roving tabindex)은 정지점 하나 + 화살표다 — 묶음 안에 정지점이 있으면 닿는다.
    const group = el.closest('[role=tablist],[role=menu],[role=menubar],[role=listbox],'
                             + '[role=radiogroup],[role=tree],[role=grid]');
    if (group && group.querySelector('[data-tab-stop]')) return;
    // 같은 묶음(같은 이름 · 같은 form 소유자)의 라디오도 정지점 하나 + 화살표다
    // (다른 form 의 같은 이름은 다른 묶음이다 — Grok `9bcfddb9`).
    const radio = el.tagName === 'LABEL' ? el.control : el;
    if (radio && radio.type === 'radio' && radio.name && Array.from(
          document.getElementsByName(radio.name)).some(r => r.form === radio.form
                                                       && r.hasAttribute('data-tab-stop'))) return;
    out.unreachable.push(describe(el) + ' (' + why.join('+') + ')');
  });
  return out;
}
"""


#    🔴 목록은 «화면» 이 아니라 «상태» 다. 설정 화면은 게이트가 닫힌 리포만 있어서,
#    `approve_mode='semi-auto'` 라야 보이는 임계값 입력 3개가 한 번도 포커스 관측을
#    받지 않았다 — 그중 `#rejectVal`(`.num-input.danger`)이 1.19:1 로 미달이었다.
#    `/` 와 `?mode=` 분기도 같은 이유로 넣는다(실측: 그쪽은 미달 0).
_FOCUS_PATHS = ["/dashboard", "/repos/owner/testrepo",
                "/repos/owner/testrepo/settings", "/repos/owner/testrepo/insights",
                "/repos/add", "/",
                "/dashboard?mode=repos", "/dashboard?mode=security",
                "/repos/owner%2Fgatedrepo/settings",
                "/repos/owner%2Funclaimedrepo/settings"]


def _walk_tab_stops(page, path: str, failures: list[str]) -> list[dict]:
    """Tab 을 눌러 한 바퀴 — 정지점마다 `_FOCUS_STOP_JS` 결과. 한 바퀴를 못 돌면 실패에 적는다."""
    page.evaluate("() => window.scrollTo(0, 0)")
    stops: list[dict] = []
    idle = 0
    for i in range(_MAX_TAB_STOPS):
        page.keyboard.press("Tab")
        res = page.evaluate(_FOCUS_STOP_JS, [list(_FOCUS_THEMES), list(_INDICATOR_PSEUDOS),
                                             _CHROME_SEL, i])
        if res["key"] is None:
            # 시작점이 문서 맨 앞이므로, 정지점을 받은 뒤 문서 밖으로 나가면 한 바퀴다.
            idle += 1
            if stops or idle >= 3:
                return stops
            continue
        if res.get("repeat"):
            return stops
        stops.append(res)
    failures.append(f"{path}: Tab {_MAX_TAB_STOPS}번 안에 한 바퀴를 못 돌았다 — 포커스 함정인지 볼 것")
    return stops


@pytest.mark.parametrize("viewport", sorted(_FOCUS_VIEWPORTS))
def test_every_tab_stop_shows_an_indicator_that_meets_3to1(
        seeded_page, base_url, seeded_analysis, gated_settings_repo, unclaimed_repo, viewport):
    """🔴 Tab 으로 닿는 곳마다 «표시가 있어야» 하고 그 표시는 3:1 이상이어야 한다 — 그리고
    누를 수 있어 보이는 것은 전부 Tab 으로 닿아야 한다.

    실측(옛 스윕이 잡은 것): `#scoreMin`·`#scoreMax` 는 Tab 으로 도달해도 표시가 «전혀» 없었다
    (픽셀 5092 중 0) · pastel 링이 페이지 바탕에서 2.77~2.88 · `#rejectVal` 1.19:1.
    새 스윕이 «더» 보는 것: 탭 순서 자체(포커스가 실제로 가는 곳) · 0×0 입력의 형제 표시 ·
    포커스를 못 받는 «누를 수 있어 보이는» 요소 · 모바일 뷰포트.

    🔴 이 스윕이 포커스 표시의 **유일한 실효 관측자**다. 단위 가드
    (`tests/unit/ui/test_focus_indicator.py`)는 «파일에 대체 표시가 있는가» 를 본다.

    🔴 두 픽스처(`gated_settings_repo`·`unclaimed_repo`)를 여기서 요청하므로 시드가 이 파일
    앞쪽으로 당겨진다 — 뒤의 below-the-fold 스윕이 `/dashboard` 에서 `active_repos.total` 을 더
    큰 값으로 본다(건수를 단언하지 않아 통과는 유지된다. Grok `01a09491`).

    Walk each screen with real Tab presses: every stop needs a 3:1 indicator, and everything that
    looks pressable must be a stop. Runs per viewport; themes are swapped in-page per stop.
    """
    page = seeded_page
    page.set_viewport_size(_FOCUS_VIEWPORTS[viewport])
    total, ranges, failures = 0, 0, []
    # 🔴 분석 상세는 경로에 id 가 들어가 상수 목록에 못 적는다 — 그래서 옛 스윕 밖이었다.
    for path in [*_FOCUS_PATHS, f"/repos/owner%2Ftestrepo/analyses/{seeded_analysis}"]:
        page.goto(f"{base_url}{path}")
        # 🔴 설정 화면의 임계값 입력은 «고급 모드» 안이라, 열지 않으면 칠해지지 않는다.
        page.evaluate(
            "() => { document.body.setAttribute('data-settings-mode', 'advanced');"
            " document.querySelectorAll('details').forEach(d => d.open = true); }")
        page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
        page.wait_for_timeout(300)
        _reveal_all(page)
        base = page.evaluate(_FOCUS_BASE_JS, [list(_FOCUS_THEMES), list(_INDICATOR_PSEUDOS)])
        assert base["elements"], f"[{viewport}] {path}: 요소를 하나도 못 찾았다 — 화면이 비었다"
        assert base["palettes"] == len(_FOCUS_THEMES), (
            f"[{viewport}] {path}: 테마 {len(_FOCUS_THEMES)}개가 팔레트 {base['palettes']}개로만 "
            "칠해진다 — 같은 화면을 여러 번 잰다(테마 이름·속성 이름이 바뀌었는지 볼 것)")
        stops = _walk_tab_stops(page, path, failures)
        # 🔴 0 이면 «건너뛰기» 가 아니라 red 다 — 어느 화면이든 nav 만으로 정지점이 생긴다.
        if not stops:
            failures.append(f"{path}: 탭 정지점을 하나도 못 받았다 — 화면이 안 떴다")
            continue
        # 🔴 nav·헤더만 재고 통과하지 않게 — 이 화면 «고유» 의 정지점이 하나는 있어야 한다.
        if all(s["chrome"] for s in stops):
            failures.append(f"{path}: 정지점 {len(stops)}개가 전부 최상위 nav·헤더다 — "
                            "이 화면 고유의 것은 하나도 재지 못했다")
        total += len(stops)
        for s in stops:
            where = f"{path} · {s['id']}" + (f" (대리 {s['proxy']})" if s.get("proxy") else "")
            if s["range"]:
                ranges += 1
            elif s.get("invisible"):
                failures.append(f"{where}: 포커스가 «보이지 않는» 요소로 간다 — 표시가 그려질 자리가 없다")
            elif s.get("noBase"):
                failures.append(f"{where}: 포커스 전 상태를 못 떴다({s['noBase']}) — 안 잰 것은 통과가 아니다")
            else:
                for theme, best in s["themes"].items():
                    if best is None:
                        failures.append(f"[{theme}] {where}: 포커스 표시가 «전혀» 없다 (2.4.7)")
                    elif best["ratio"] < 3.0:
                        failures.append(f"[{theme}] {where}: {best['ratio']:.2f} < 3 "
                                        f"{best['kind']} {best['color']} (1.4.11)")
        reach = page.evaluate(_FOCUS_REACH_AUDIT_JS, [list(_INTERACTIVE_ROLES)])
        failures += [f"{path}: «누를 수 있어 보이는데» Tab 으로 안 닿는다 — {u} (2.1.1)"
                     for u in reach["unreachable"]]

    # 🔴 관측 하한 — 하나도 못 걸면 «통과» 가 아니라 재지 못한 것이다.
    assert total >= 40, f"[{viewport}] 탭 정지점을 {total}건만 관측했다 — 재지 못한 것이지 통과가 아니다"
    # 🔴 range 를 «실제로» 만났는지 — 0 이면 전용 픽셀 시험이 겨냥할 대상이 사라졌다는 뜻이다.
    assert ranges >= 2, (
        f"[{viewport}] range 입력을 {ranges}건만 만났다 — "
        "test_range_slider_focus_actually_paints 가 겨냥하는 대상이 바뀌었는지 볼 것")
    assert not failures, (
        f"[{viewport}] 포커스 결함 {len(failures)}건 (정지점 {total}건):\n  "
        + "\n  ".join(failures[:15]))


# ── K. 차트 격자선 — canvas 는 무효 색을 «조용히» 버린다 ──────────────────────
# Chart gridlines: canvas silently discards an invalid color and keeps the previous one.

_CANVAS_COLOR_JS = r"""
(names) => {
  const probe = document.createElement('canvas').getContext('2d');
  const cs = getComputedStyle(document.body);
  const out = {};
  names.forEach(n => {
    const v = cs.getPropertyValue(n).trim();
    probe.strokeStyle = '#010203';
    let ok = false;
    try { probe.strokeStyle = v; ok = probe.strokeStyle !== '#010203'; } catch (e) { ok = false; }
    out[n] = {value: v, valid: ok, resolved: probe.strokeStyle};
  });
  out._charts = [];
  document.querySelectorAll('canvas').forEach(cv => {
    const ch = (window.Chart && window.Chart.getChart) ? window.Chart.getChart(cv) : null;
    if (!ch || !ch.options || !ch.options.scales) return;
    Object.keys(ch.options.scales).forEach(k => {
      const g = ch.options.scales[k].grid;
      if (!g || g.color == null) return;
      const v = String(g.color);
      probe.strokeStyle = '#010203';
      let ok = false;
      try { probe.strokeStyle = v; ok = probe.strokeStyle !== '#010203'; } catch (e) { ok = false; }
      out._charts.push({id: cv.id, axis: k, value: v, valid: ok});
    });
  });
  return out;
}
"""

_CHART_COLOR_TOKENS = ["--chart-grid", "--border-subtle", "--accent", "--text-2"]


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_chart_colors_are_valid_canvas_colors(seeded_page, base_url, theme):
    """🔴 차트에 넘기는 색은 canvas 가 «받아들이는» 형식이어야 한다.

    실측(수정 전): 격자선 색이 `border + '44'` 였다. 그 이어붙이기는 토큰이 16진일 때만
    유효한데 dark 는 `rgba(255,255,255,0.06)` 이라 결과가 파싱 불가 문자열이 된다.
    canvas 는 예외를 내지 않고 «직전 strokeStyle» 을 그대로 쓴다 — 실측 결과
    `repoTrendChart` 의 격자선 3/3 이 «불투명 검정»(0,0,0,255)으로 칠해졌다.

    여기서는 브라우저의 canvas 파서에 직접 세워 보고 되읽는다 — 계산이 아니라 관측이다.
    """
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}/repos/owner/testrepo")
    apply_theme(seeded_page, theme)
    seeded_page.wait_for_timeout(400)
    res = seeded_page.evaluate(_CANVAS_COLOR_JS, _CHART_COLOR_TOKENS)

    empty = [n for n in _CHART_COLOR_TOKENS if not res[n]["value"]]
    assert not empty, (
        f"[{theme}] 차트가 읽는 토큰이 비었다: {empty} — "
        "빈 값은 Chart.js 기본색으로 조용히 대체된다"
    )
    bad = [f"{n}={res[n]['value']!r}" for n in _CHART_COLOR_TOKENS if not res[n]["valid"]]
    assert not bad, (
        f"[{theme}] canvas 가 받지 못하는 색 형식: {bad} — "
        "무효 색은 예외 없이 «직전 색» 으로 칠해진다"
    )
    live_bad = [c for c in res["_charts"] if not c["valid"]]
    assert not live_bad, (
        f"[{theme}] 살아 있는 차트의 격자색이 무효다: "
        + ", ".join(f"#{c['id']}.{c['axis']}={c['value']!r}" for c in live_bad[:6])
    )


# ── L. range 슬라이더 — 표시가 «UA 섀도 의사요소» 에 있어 계산으로는 안 보인다 ──
# Range sliders: the indicator lives on a UA shadow pseudo-element, invisible to
# getComputedStyle — so this axis is measured in pixels instead.

_RANGE_SLIDERS = [
    ("/repos/owner/testrepo", "#scoreMin"),
    ("/repos/owner/testrepo", "#scoreMax"),
    ("/repos/owner/testrepo/settings", ".approve-range"),
    ("/repos/owner/testrepo/settings", ".reject-range"),
]


def _clip_bytes(page, sel: str) -> bytes:
    """요소 둘레를 잘라 찍는다 — 스크롤하지 않으므로 뷰포트 좌표 = 페이지 좌표."""
    r = page.evaluate(
        "(s) => { const e = document.querySelector(s); const b = e.getBoundingClientRect();"
        " return {x: b.left - 14, y: b.top - 14, width: b.width + 28, height: b.height + 28}; }",
        sel)
    return page.screenshot(clip=r)


@pytest.mark.parametrize("path,sel", _RANGE_SLIDERS)
def test_range_slider_focus_actually_paints(seeded_page, base_url, path, sel):
    """🔴 슬라이더에 포커스가 가면 «픽셀이 바뀌어야» 한다.

    실측(수정 전): Tab 으로 도달해도 5092px 중 **0px** 이 바뀌었다 — 네 테마 전부.
    `.dual-slider-track input[type=range] { outline: none }`(특이도 0,2,1)가 전역
    `*:focus-visible`(0,1,0)를 이기는데 대체가 없었다. WCAG 2.4.7 Focus Visible(Level AA).

    🔴 이 시험이 증명하는 것은 «무언가 칠해진다» 까지다. 그 표시가 3:1 인지는
    `tests/unit/ui/test_focus_indicator.py::test_range_slider_has_a_thumb_focus_ring`
    (링이 `--focus-ring` 을 지나는가)와 `--focus-ring` 토큰 대비 시험이 함께 맡는다 —
    실측상 settings 슬라이더는 일반 `input:focus` 규칙에서 15% 글로를 이미 받고 있어,
    「픽셀이 바뀐다」만으로는 약한 표시를 통과시킨다.

    🔴 이 축은 «계산» 으로 못 잰다. 고친 링은 `::-webkit-slider-thumb` 에 있고,
    `getComputedStyle(el, '::-webkit-slider-thumb')` 은 UA 섀도 의사요소를 돌려주지
    않아 요소 자신의 값(=outline none)을 준다 — 계산 기반 가드는 여기서 fail-open 이다.

    🔴 자기검사를 함께 돌린다 — 같은 자리에 빨강 링을 «강제» 했을 때도 픽셀이 안 바뀌면
    그것은 앱의 결함이 아니라 계기의 고장이다. 실제로 한 번 그랬다(`animation:none` 을
    전역 주입하면 스크린샷이 갱신을 멈춘다).
    """
    page = seeded_page
    # 높은 뷰포트 — 스크롤하지 않아야 clip 좌표계가 문제되지 않는다
    page.set_viewport_size({"width": 1440, "height": 2400})
    page.goto(f"{base_url}{path}")
    # 🔴 settings 는 «간단 모드» 가 기본이라 임계값 슬라이더가 0×0 이다 — 그대로 재면
    #    「화면에서 못 찾음」으로 red 가 나고, 정작 재려던 것은 못 잰다.
    page.evaluate("() => { document.body.setAttribute('data-settings-mode', 'advanced');"
                  " document.querySelectorAll('details').forEach(d => d.open = true);"
                  " document.querySelectorAll('.is-hidden')"
                  ".forEach(e => e.classList.remove('is-hidden')); }")
    page.add_style_tag(content="*,*::before,*::after{transition:none !important}"
                               ".atmosphere__orb{display:none !important}")
    page.wait_for_timeout(600)
    _settle_animations(page)

    visible = page.evaluate(
        "(s) => { const e = document.querySelector(s); if (!e) return false;"
        " e.scrollIntoView({block: 'center'});"
        " const b = e.getBoundingClientRect();"
        " return b.width >= 6 && b.height >= 6 && b.top >= 0"
        "        && b.bottom <= window.innerHeight; }", sel)
    page.wait_for_timeout(250)
    assert visible, (
        f"{sel} 를 화면 안에서 찾지 못했다 — 재지 못한 것이지 통과가 아니다"
    )

    before = _clip_bytes(page, sel)

    # A. 자기검사 — 계기가 링을 «볼 수 있는가»
    # 🔴 자기검사도 «손잡이» 에 얹는다. 입력 요소에 얹으면 손잡이 링이 잘려 안 보여도
    #    자기검사만 초록이 되어, 정작 재려는 자리를 못 본 채 통과할 수 있다(Grok 지적).
    # 🔴 두 엔진의 손잡이에 «따로» 건다 — 한 선택자 목록에 합치면 규칙 전체가 버려지고,
    #    webkit 만 걸면 Firefox 에서 자기검사가 늘 실패한다(이 계기는 엔진 무관이어야 한다).
    ring = "{outline:3px solid #ff0000 !important;outline-offset:2px !important}"
    handle = page.add_style_tag(
        content=f"{sel}::-webkit-slider-thumb{ring}{sel}::-moz-range-thumb{ring}")
    page.wait_for_timeout(250)
    sanity = _clip_bytes(page, sel)
    page.evaluate("(el) => el.remove()", handle)
    page.wait_for_timeout(250)
    assert sanity != before, (
        f"자기검사 실패 — {sel} 자리에 빨강 링을 강제해도 픽셀이 안 바뀐다. "
        "계기가 고장난 것이므로 이 시험의 초록·빨강 모두 믿을 수 없다"
    )
    # 🔴 강제 스타일을 뗀 «뒤» 다시 기준을 잡는다 — 자리가 1px 만 움직여도 그림 크기가
    #    달라져 바이트 비교가 무의미해진다(실측: 이 자리에서 한 번 그랬다).
    before = _clip_bytes(page, sel)

    # B. 실제 포커스 — 키보드로 들어온다. `:focus-visible` 은 키보드 상호작용이어야 서고,
    #    CDP 강제(`CSS.forcePseudoState`)는 크롬 전용이라 쓰지 않는다(회고 P2-57).
    page.focus(sel)
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    state = page.evaluate(
        "(s) => { const e = document.querySelector(s);"
        " return {here: document.activeElement === e, visible: e.matches(':focus-visible')}; }", sel)
    assert state["here"], f"Shift+Tab → Tab 으로 {sel} 에 돌아오지 못했다 — 탭 순서가 바뀌었는지 볼 것"
    assert state["visible"], f"{sel} 이 키보드 포커스인데 `:focus-visible` 이 아니다"
    page.wait_for_timeout(300)
    after = _clip_bytes(page, sel)

    assert after != before, (
        f"{sel} 에 포커스가 가도 «픽셀이 하나도» 바뀌지 않는다 — 표시가 없다 "
        "(WCAG 2.4.7 Level AA). `outline:none` 을 쓴 규칙에 대체 표시가 붙었는지 볼 것"
    )


# ── I. 스윕이 «첫 화면만» 재고 있지 않은지 ────────────────────────────────────

@pytest.mark.parametrize("path", ["/repos/owner%2Ftestrepo/settings", "/dashboard"])
def test_the_aa_sweep_measures_below_the_fold_too(seeded_page, base_url, path):
    """🔴 대비 감사가 첫 화면 아래를 «보지 못한» 채 초록이면 안 된다.

    `.reveal { opacity: 0 }` + IntersectionObserver 구조라, 스크롤하지 않으면 첫 화면
    아래 글자는 전부 opacity 0 이고 감사는 그것을 「보이지 않음」으로 «건너뛴다».
    건너뛴 것은 통과가 아니다 — 이 시험이 그 차이를 잰다.

    🔴 `_settle_animations` 는 이 축을 못 막는다. `.visible` 이 붙기 전에는 기다릴
    Animation 이 0개라 그 헬퍼가 no-op 이기 때문이다.

    Without scrolling, reveal-on-intersect content stays at opacity 0 and is skipped.
    """
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}{path}")
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    _settle_animations(seeded_page)
    seeded_page.wait_for_timeout(300)

    # 🔴 대조군 — 이 화면에 애초에 `.reveal` 이 없으면 이 시험은 아무것도 재지 않는다.
    total = seeded_page.evaluate("() => document.querySelectorAll('.reveal').length")
    assert total > 0, f"{path} 에 `.reveal` 요소가 0개다 — 이 시험이 재는 대상이 없다"

    before = unrevealed_counts(seeded_page)
    _reveal_all(seeded_page)
    after = unrevealed_counts(seeded_page)

    # 🔴 계기 자기검증 — 스크롤 «전» 에 안 드러난 것이 하나도 없으면 이 시험은 아무것도
    #    증명하지 않는다(화면이 짧아 전부 첫 화면에 들어온 경우). 그때는 대상 화면을 바꾼다.
    assert before["stuck"] > 0, (
        f"{path}: 스크롤 전에도 가려진 `.reveal` 이 0개다 — 이 시험이 재는 대상이 없다 "
        f"(total={before['total']})")
    assert after["stuck"] == 0, (
        f"{path}: 스윕이 끝난 뒤에도 자리를 차지한 `.reveal` {after['stuck']}/{total} 개가 "
        "opacity<0.99 다 — 그 글자들의 대비는 어떤 조합에서도 관측되지 않는다(안 쟀음 ≠ 통과)")


# 관찰자 콜백을 1.2초 늦춘다 — 렌더링 갱신이 늦는 러너를 결정적으로 만든다. 지연은 고정 대기
# helper 의 전체 실행(약 1초)보다 길고 `_reveal_all` 의 상한(3초)보다는 충분히 짧다.
# Delay observer callbacks by 1.2 s: longer than a fixed-wait sweep, well under the 3 s cap.
_DELAYED_OBSERVER_JS = """(() => {
  const Native = window.IntersectionObserver;
  window.__delayedObserverCallbacks = 0;
  function Delayed(cb, opts) {
    return new Native(function (entries, obs) {
      window.__delayedObserverCallbacks++;
      setTimeout(() => cb.call(obs, entries, obs), 1200);
    }, opts);
  }
  Delayed.prototype = Native.prototype;
  window.IntersectionObserver = Delayed;
})()"""


def test_the_sweep_waits_for_the_observer_not_the_clock(seeded_page, base_url):
    """🔴 `_reveal_all` 은 시간이 아니라 «관찰자가 드러냈는가» 를 기다린다.

    관찰자 판정은 렌더링 갱신에서만 나오고, headless 의 갱신 간격(실측 중앙 80ms · 최대
    234ms)은 고정 대기(90·110ms)와 같은 크기다. 고정 대기 helper 는 그래서 위 시험을 CI 에서
    가끔 떨어뜨렸다(`.reveal 1/7`). 콜백을 늦춰 그 상황을 결정적으로 만든다.
    반대쪽도 잰다 — 문서 끝 40px 안의 요소는 스크롤로 «못» 드러난다(관찰자 `rootMargin`
    아래 -40px). helper 가 그것까지 드러내면 진짜 갇힌 내용을 숨긴다.

    Delayed callbacks must still be revealed; an element no scroll can reveal must stay hidden.
    """
    page = seeded_page
    page.add_init_script(_DELAYED_OBSERVER_JS)
    page.set_viewport_size(_WIDE_VIEWPORT)
    page.goto(f"{base_url}/repos/owner%2Ftestrepo/settings")
    page.evaluate("""() => {
        const d = document.createElement('div');
        d.className = 'reveal'; d.id = 'unrevealablePlant';
        d.style.cssText = 'position:absolute;left:0;top:0;width:240px;height:16px;';
        document.body.appendChild(d);
        const off = d.getBoundingClientRect().top + window.scrollY;
        d.style.top = (document.documentElement.scrollHeight - 16 - off) + 'px'; }""")
    gap_js = ("() => { const h = document.documentElement.scrollHeight;"
              " if (h <= window.innerHeight) return -1;"
              " return h - (document.getElementById('unrevealablePlant')"
              ".getBoundingClientRect().top + window.scrollY); }")
    # 🔴 계기 자기검증 — 문서가 화면보다 길고 심은 요소가 문서 끝 40px 안에 있어야, 어떤
    #    스크롤에서도 관찰 영역 밖이라 반대쪽 단언이 뜻을 갖는다. helper 가 도는 사이 문서가
    #    자라면 그 전제가 깨지므로 뒤에서 한 번 더 본다.
    assert 0 < page.evaluate(gap_js) < 40, "심은 요소가 문서 끝 40px 안에 놓이지 않았다"

    # 🔴 스윕 끝 판정의 양성 대조군 — 자리를 차지한 채 갇힌 이 요소를 «멈춤 1개» 로 잡아 red 를 내야 한다
    #    (다른 화면의 초록이 «판정이 아무것도 못 본다» 가 아니라는 근거). 판정은 훑기·정착이 끝난 뒤라
    #    아래 단언은 그대로 스윕 뒤 상태를 잰다.
    with pytest.raises(AssertionError,
                       match=r"자리를 차지한 채 opacity<0\.99 인 `\.reveal` 1개 .*div#unrevealablePlant\.reveal"):
        _reveal_all(page)

    assert 0 < page.evaluate(gap_js) < 40, (
        "helper 가 도는 사이 문서가 자라 심은 요소가 끝 40px 밖으로 밀렸다 — 재지 못한 것이다")
    assert page.evaluate("() => window.__delayedObserverCallbacks") > 0, (
        "관찰자 콜백 지연이 걸리지 않았다 — 재지 못한 것이지 통과가 아니다")
    left = page.evaluate("""() => Array.from(document.querySelectorAll('.reveal')).filter(e => {
        const r = e.getBoundingClientRect();
        return e.id !== 'unrevealablePlant' && r.width > 0 && r.height > 0
               && parseFloat(getComputedStyle(e).opacity) < 0.99; })
        .map(e => e.id || e.className)""")
    assert left == [], (
        f"관찰자 콜백이 늦자 {left} 가 투명한 채 남았다 — `_reveal_all` 이 관찰자가 아니라 "
        "시간을 기다린다(렌더링이 느린 러너에서 그 글자들은 안 재진다)")
    plant = page.evaluate("() => parseFloat(getComputedStyle("
                          "document.getElementById('unrevealablePlant')).opacity)")
    assert plant < 0.99, (
        "스크롤로 못 드러나는 요소(문서 끝 40px)까지 드러났다 — 관찰자를 건너뛰는 helper 는 "
        "진짜 갇힌 내용을 숨긴다")


def test_the_sweep_accounts_hidden_reveals_by_their_owner(seeded_page, base_url):
    """🔴 스윕 끝 판정의 «숨김» 갈래 대조군 — 주인 밖에서 숨은 `.reveal` 은 red, 주인 상태 안에서 숨은 것은 통과.

    위 시험의 대조군은 «멈춤» 갈래만 잰다. 이 시험이 없을 때는 주인 판정(`assert not orphan`)을 지우거나
    주인 셀렉터를 `body` 로 넓혀도 전부 초록이었다 — 그러면 숨은 패널 안 카드가 아무 스윕에도 안 재진다.
    The hidden branch of the sweep's accounting: an unowned hidden `.reveal` fails, an owned one passes.
    """
    page = seeded_page
    page.set_viewport_size(_WIDE_VIEWPORT)
    page.goto(f"{base_url}/repos/owner%2Ftestrepo/settings?mode=simple")
    owned_sel = next(iter(_REVEAL_STATE_OWNERS))
    assert page.evaluate("(sel) => document.querySelectorAll(sel).length", owned_sel) > 0, (
        f"`{owned_sel}` 이 아무것도 안 고른다 — 단순 모드가 안 걸려 대조군이 뜻을 잃었다")
    page.evaluate("""() => { const d = document.createElement('div');
        d.className = 'reveal'; d.id = 'orphanPlant'; d.textContent = 'e2e orphan';
        d.style.display = 'none'; document.body.appendChild(d); }""")
    with pytest.raises(AssertionError,
                       match=r"아는 상태 밖에서 숨은 `\.reveal` 1개 .*div#orphanPlant\.reveal"):
        _reveal_all(page)
    # 같은 요소를 단순 모드에서 숨는 `.adv-only` 안으로 옮기면 그 상태의 몫이라 판정을 통과한다.
    page.evaluate("""(sel) => { const d = document.getElementById('orphanPlant'); d.style.display = '';
        document.querySelector(sel).appendChild(d); }""", owned_sel)
    _reveal_all(page)


# ── J. WCAG 2.5.8 타깃 크기 (24×24) — 모바일 ─────────────────────────────────

_TARGET_MIN = 24


# 🔴 규범 예외를 «코드로» 적는다. 손으로 셀렉터를 빼면 그 자리는 영영 안 재진다.
#   - 문장 안 링크: 「문장 안에 있거나 line-height 로 크기가 묶인 타깃」(SC 2.5.8 예외).
#     flex 아이템은 blockify 돼 line-height 에 묶이지 «않으므로» 예외가 아니다 — 실측으로
#     `.admin-link` 는 `display:block` · 부모 `flex` 였다.
#   - range 입력: 타깃은 thumb 이고 입력 상자가 아니다(#1627 이 thumb 을 24 로 만들었다).
# 🔴 컨트롤 목록은 «한 곳» 에만 둔다 — 감사 JS 와 «크롬 밖» 판정이 같은 집합을
#    봐야 한다. 둘로 적으면 한쪽만 바뀌는 순간 두 판정이 갈린다(이 파일의 반복 교훈).
# 🔴 `[role=menuitem]` 은 `role="menuitemradio"` 에 맞지 않는다 — 머리글의 테마·언어 항목 7개가
#    이 스윕 밖이었다(#1746 P2-69). 접두사로 menuitem·menuitemradio·menuitemcheckbox 를 함께 본다.
_TARGET_CTRL_SEL = ("button, a[href], input:not([type=hidden]), select, textarea,"
                    " [role=button], [role^=menuitem]")

_TARGET_AUDIT_JS = r"""
(MIN) => {
  const CTRL = '__CTRL__';
  // 🔴 «고급 전용 컨트롤을 실제로 셌는가» 는 감사 «안에서» 세야 한다. 밖에서 «상자가
  //    있는가» 만 보면, 그 컨트롤이 면제로 빠져도(0×0·range·문장 안 링크) 되짚기는
  //    초록으로 남는다 — 감싼 상자는 여전히 보이기 때문이다(Grok `01a0945f`).
  const out = {seen: 0, advSeen: 0, small: [],
               exempt: {range: 0, inlineInSentence: 0, zeroBox: 0}};
  for (const el of document.querySelectorAll(CTRL)) {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) { out.exempt.zeroBox++; continue; }
    // 🔴 상자가 있어도 «칠해지지» 않으면 사용자는 못 누른다 — 닫힌 `<details>` 의 내용이
    //    그렇다(자기 display/visibility 는 정상, 상자도 그대로). 실측(설정, 375px):
    //    잰 16건 중 3건이 그 부류였다. 면제로 «세어» 남긴다.
    if (el.checkVisibility && !el.checkVisibility(
        {opacityProperty: true, visibilityProperty: true})) { out.exempt.zeroBox++; continue; }
    if (el.tagName === 'INPUT' && el.getAttribute('type') === 'range') {
      out.exempt.range++; continue; }
    const cs = getComputedStyle(el);
    if (el.tagName === 'A' && cs.display === 'inline') {
      const p = el.parentElement;
      const flow = p && Array.from(p.childNodes)
        .some(n => n.nodeType === 3 && n.textContent.trim());
      if (flow) { out.exempt.inlineInSentence++; continue; }
    }
    out.seen++;
    if (el.closest('.adv-only')) out.advSeen++;
    if (r.width < MIN || r.height < MIN)
      out.small.push({sel: (el.className && typeof el.className === 'string'
                            ? '.' + el.className.trim().split(/\s+/)[0] : el.tagName.toLowerCase()),
                      w: Math.round(r.width), h: Math.round(r.height),
                      display: cs.display,
                      text: (el.textContent || '').trim().slice(0, 20)});
  }
  return out;
}
"""

if "__CTRL__" not in _TARGET_AUDIT_JS:
    raise RuntimeError("타깃 감사에 `__CTRL__` 자리표시자가 없다 — 주입이 죽었다")
_TARGET_AUDIT_JS = _TARGET_AUDIT_JS.replace("__CTRL__", _TARGET_CTRL_SEL)

# 🔴 대시보드는 «한 화면» 이 아니다 — `?mode=` 분기마다 다른 DOM 이다. 첫 판은 이 목록에
#    `?mode=insight` 가 없어서, 프로브가 거기서 잡은 15~20px 링크를 가드가 못 봤다
#    (Grok `01a0899b`). 화면이 아니라 «상태» 를 적는다.
#    🔴 «화면» 만이 아니라 «설정 상태» 도 목록이다. 같은 설정 URL 이라도 게이트가 닫힌
#    리포와 열린 리포는 컨트롤 수가 다르고(실측 35 vs 38), 미청구 리포는 저장 버튼이 없다.
#    `/` 와 `/dashboard`(overview)는 아예 목록 밖이라 24px 축을 한 번도 받지 않았다.
_TARGET_PATHS = ["/admin/tenants", "/admin/rls-audit", "/admin/operations",
                 "/repos/owner%2Ftestrepo/insights", "/repos/owner%2Ftestrepo/settings",
                 "/dashboard?mode=insight", "/dashboard?mode=security", "/dashboard?mode=repos",
                 "/", "/dashboard",
                 "/repos/owner%2Fgatedrepo/settings", "/repos/owner%2Funclaimedrepo/settings"]


def _assert_advanced_controls_were_measured(page, audit) -> None:
    """🔴 «고급 컨트롤을 실제로 «쟀는가»» 를 측정이 끝난 뒤 되짚는다.

    세 단계로 좁힌다 — 전부 Grok `01a0945f` 가 앞 판의 구멍을 지적해 생겼다:
      ① 상태: 모드가 `advanced` 다(접힌 `<details>` 는 본문의 «하나씩 열기» 루프가 맡는다 —
         상호배타 아코디언이라 «전부 열림» 은 애초에 불가능한 상태다).
      ② 결속: **감사가 센 컨트롤 중** `.adv-only` 안의 것이 1개 이상(`audit["advSeen"]`).
         밖에서 «감싼 상자가 보이는가» 만 보면, 그 안의 컨트롤이 면제(0×0·range·문장 안
         링크)로 빠져도 초록이 된다.
      ③ 이름: 모드 토글이 있는데 `.adv-only` 가 0이면 클래스 이름이 바뀐 것이다 —
         조용히 «해당 없음» 으로 빠지지 않게 red.

    red 로 만드는 뮤테이션(실측): 본문에서 모드를 여는 `evaluate` 를 지우면
    `/repos/owner%2Ftestrepo/settings` 가 `mode='simple'` 로 red.
    🔴 단, `owner/gatedrepo` 는 설정 때문에 **처음부터 advanced** 로 뜬다
    (`settings.py::_detect_initial_mode`) — 그 경로에서는 그 뮤테이션이 초록이다. 이
    되짚기가 보는 것은 «내가 열었는가» 가 아니라 «지금 열려 있는가» 이고, 그것이 옳다.
    """
    res = page.evaluate("""() => ({
        btns: document.querySelectorAll('[data-settings-mode-btn]').length,
        mode: document.body.dataset.settingsMode || null,
        advTotal: document.querySelectorAll('.adv-only').length,
    })""")
    if not res["btns"] and not res["advTotal"]:
        return  # 고급 모드라는 개념이 없는 화면 — 이 축은 해당 없음
    assert res["advTotal"], (
        "모드 토글은 있는데 `.adv-only` 가 0개다 — 클래스 이름이 바뀌었으면 이 축은 "
        "조용히 «해당 없음» 이 되어 사라진다")
    assert res["btns"], (
        "`.adv-only` 표면은 있는데 모드 토글이 없다 — 그 컨트롤을 열 수단이 사라졌다")
    assert res["mode"] == "advanced", (
        f"설정 화면 모드가 {res['mode']!r} — 고급 컨트롤이 0×0 으로 «면제» 되어 "
        "재지 않은 채 초록이 된다(실측: 열지 않으면 14건, 열면 35건)")
    assert audit["advSeen"] > 0, (
        f"감사가 «잰» {audit['seen']}건 중 `.adv-only` 안의 것이 0 — 고급 컨트롤은 "
        "여전히 관측 밖이다(면제로 빠졌는지 볼 것)")


@pytest.mark.parametrize("path", _TARGET_PATHS)
def test_every_control_meets_the_24px_target_on_mobile(
        admin_page, base_url, gated_settings_repo, unclaimed_repo, path):
    """🔴 375px 에서 컨트롤이 24×24 미만이면 손가락으로 정확히 누를 수 없다 (SC 2.5.8 AA).

    실측(수정 전): `.admin-link`·`.admin-ops-link` 22px · `.ri-back-link` 21px ·
    `.mask-toggle` 36×23 — 전부 1~3px 모자랐다.

    🔴 예외는 «세어» 남긴다. 문장 안 링크와 range 입력은 규범상 제외지만, 그 수가 0이 되면
    판정이 조용히 넓어진 것이므로 그것도 알아야 한다.

    🔴 두 픽스처는 세션 스코프라 **첫 파라미터(`/admin/tenants`)에서 시드된다** — 종전에는
    이 파일 뒤쪽에서야 만들어지던 리포가 이제 여기서 생겨, 그 사이의 AA 스윕
    (`/dashboard`·`?mode=repos`·overview)이 리포 카드 한 장과 `active_repos.total` 2→3 을
    더 본다. 건수를 단언하는 시험이 없어 통과는 유지되지만 «부작용 없음» 은 사실이 아니다
    (Grok `01a0945f` 가 내 주장을 REFUTED).

    Controls below 24x24 cannot be hit reliably; exemptions are counted, not hidden.
    """
    admin_page.set_viewport_size(_MOBILE_VIEWPORT)
    resp = admin_page.goto(f"{base_url}{path}")
    assert "localhost" in admin_page.url, (
        f"{path} 가 렌더되지 않고 {admin_page.url[:60]} 로 이동했다 — 남의 페이지를 잰다")
    assert resp is not None and resp.status == 200, f"{path} status={resp and resp.status}"
    # 🔴 설정 화면은 «간단 모드» 가 기본이라 고급 카드의 컨트롤 20여 개가 0×0 이고,
    #    감사는 그것을 `zeroBox` 로 «면제» 한다 — 열지 않으면 절반을 영영 안 잰다
    #    (실측 14 → 35). 사용자가 여는 방식 그대로 연다: 모드 토글 + `<details>`.
    #    🔴 `.is-hidden` 은 벗기지 않는다 — 설정으로 닫힌 행은 «설정이 열린 리포»
    #    (`owner/gatedrepo`, `auto_merge=True`)가 열어서 잰다. 클래스를 손으로 벗기면
    #    실제로는 공존하지 않는 배치를 재게 된다(Grok `01a09457`).
    admin_page.evaluate("() => { document.body.setAttribute('data-settings-mode', 'advanced');"
                        " document.querySelectorAll('details').forEach(d => d.open = true); }")
    # 🔴 머리글 메뉴 항목은 닫힌 드롭다운 안이라 0×0 «면제» 로 빠진다 — 셀렉터를 고쳐도 열지
    #    않으면 여전히 안 잰다. 진짜 토글로 연다(두 토글은 클릭 전파를 막아 서로를 닫지 않는다).
    admin_page.evaluate("() => ['themeToggle', 'langToggle'].forEach(id => {"
                        " const b = document.getElementById(id); if (b) b.click(); })")
    _reveal_all(admin_page)

    res = admin_page.evaluate(_TARGET_AUDIT_JS, _TARGET_MIN)
    menu_seen = admin_page.evaluate(
        "() => [...document.querySelectorAll('[role^=menuitem]')].filter(e => {"
        " const r = e.getBoundingClientRect(); return r.width >= 1 && r.height >= 1"
        " && (!e.checkVisibility || e.checkVisibility({opacityProperty: true, visibilityProperty: true})); })"
        ".length")
    assert menu_seen >= 7, (
        f"{path}: 머리글 메뉴 항목을 {menu_seen}개만 쟀다(테마 4 + 언어 3) — 메뉴가 안 열렸으면 "
        "그 항목은 0×0 면제로 빠진 것이지 통과한 것이 아니다")
    small, seen, adv_seen = list(res["small"]), res["seen"], res["advSeen"]

    # 🔴 «전부 열기» 로는 부족하다 — `.preset-details` 3개는 `ontoggle` 로 서로를 닫는
    #    **상호배타 아코디언**이라 동시에 열리지 않는다. 실측: 한 번에 열면 첫 패널만
    #    열려 나머지 두 패널의 «적용» 버튼은 0×0 → `zeroBox` 면제 → 영영 관측 밖.
    #    그래서 하나씩 열어 각 상태를 재고 결과를 합친다.
    #    Exclusive accordions cannot all be open; measure one panel at a time and union.
    panels = admin_page.evaluate("() => document.querySelectorAll('details').length")
    unopened = []
    for i in range(panels):
        opened = admin_page.evaluate(
            "(i) => { const ds = [...document.querySelectorAll('details')];"
            " ds.forEach((d, j) => { d.open = (j === i); });"
            " return !!(ds[i] && ds[i].open); }", i)
        if not opened:
            unopened.append(i)
            continue
        r = admin_page.evaluate(_TARGET_AUDIT_JS, _TARGET_MIN)
        small += r["small"]
        seen, adv_seen = max(seen, r["seen"]), max(adv_seen, r["advSeen"])
    assert not unopened, (
        f"{path}: `<details>` 패널 {unopened} 를 열지 못했다 — 그 안의 컨트롤은 "
        "재지 못한 것이지 통과한 것이 아니다")

    _assert_advanced_controls_were_measured(admin_page, {"seen": seen, "advSeen": adv_seen})
    # 🔴 `seen > 0` 은 nav 의 버튼·링크만으로 만족된다(실측: 크롬만 5~14건).
    _assert_body_contributed(admin_page, axis="24px", where=path,
                             selector=_TARGET_CTRL_SEL, min_box=1)
    assert seen > 0, (
        f"{path} 에서 컨트롤을 하나도 재지 못했다 — 재지 못한 것이지 통과한 것이 아니다")
    assert not small, (
        f"{path}: {_TARGET_MIN}px 미만 컨트롤 {len(small)}건 "
        f"(관측 {seen} · 예외 {res['exempt']}):\n  "
        + "\n  ".join(f"{s['sel']} {s['w']}x{s['h']} display={s['display']} {s['text']!r}"
                      for s in small[:10]))


# ── K. 상호작용 «상태» — 클릭해야 나타나는 표면 (#1639 W9) ────────────────────
#
# 🔴 이 상태들은 열지 않으면 어떤 픽셀 감사도 그 면을 보지 못한다. 모바일 nav 오버레이
#    (#1637)와 설정 advanced(#1641)가 같은 부류였고, 둘 다 열자마자 진짜 미달이 나왔다.
#    목록은 `tests/unit/ui/test_a11y_route_coverage.py::interactive_states` 가 소스에서
#    파생해 대조한다 — 새 상태가 생기면 그 가드가 먼저 red 다.
#
# 🔴 «트리거» 가 아니라 «상태» 를 잰다. 이슈 모달의 등록 버튼은 분석에 이슈가 있어야
#    렌더되는데 e2e 시드에는 없다(그 축은 #1639 W12). 마크업은 서버가 렌더하므로
#    상태 클래스를 직접 바꿔 «칠해진 상태» 를 관측한다 — 트리거 경로는 주장하지 않는다.

# 프로덕션 `openModal` 이 채우는 것과 «같은» 필드를 채운다 — 빈 모달은 다른 화면이다.
_FILL_ISSUE_MODAL = """() => {
    document.getElementById('issueTitle').value = 'e2e: SQL 인젝션 가능성 / possible SQL injection';
    document.getElementById('issueBody').value = 'e2e 본문 / body - src/app.py:12';
    document.getElementById('issueLabels').value = 'bug, security';
    /* +error */
    document.getElementById('issueModalOverlay').classList.remove('hidden');
}"""

_STATE_OPENERS = {
    "#themeDropdown": ("/dashboard", "() => document.getElementById('themeToggle').click()"),
    "#langDropdown": ("/dashboard", "() => document.getElementById('langToggle').click()"),
    # 저장이 500 을 받았을 때 htmx 가 내는 이벤트로 연다 — 글은 base.html 의 처리기가 채운다.
    "#stayNotice": ("/repos/owner%2Ftestrepo/settings", "() => document.body.dispatchEvent(new CustomEvent("
                    "'htmx:responseError', {bubbles: true, detail: {boosted: true, xhr: {status: 500}}}))"),
    ".save-bar": ("/repos/owner%2Ftestrepo/settings",
                  "() => document.querySelector('.save-bar').classList.add('visible')"),
    # 🔴 «빈» 모달을 열면 프로덕션에 없는 화면을 재게 된다 — `openModal` 은
    #    세 입력을 채운 뒤 연다(`analysis_detail.html::function openModal`).
    #    글자가 없는 상자를 열어 초록을 받는 것은 관측이 아니다(Grok `01a08bb5`).
    # 🔴 «진짜 트리거» 로 연다 — 클래스를 손으로 벗기면 「버튼을 누르면 열린다」를
    #    증명하지 못한다. 탭은 클릭 핸들러가 `hidden` 을 벗기는 구조라 클릭이 곧 관측이다
    #    (`analysis_detail.html::document.querySelectorAll('.issue-tab')`).
    #    이 면이 «빈 컨테이너» 였던 이유는 도달성이 아니라 시드에 정적 이슈가 없어서였다
    #    (#1639 W12) — `e2e/conftest.py::seed_result` 가 이제 두 건을 넣는다.
    "#tabStatic": ("/repos/owner%2Ftestrepo/analyses/__ID__",
                   # 🔴 속성값에 따옴표를 쓰지 않는다 — 이 문자열은 JS 소스로 넘어가는데
                   #    작은따옴표를 중첩하면 `SyntaxError: missing ) after argument list`
                   #    가 나고, 스윕은 그것을 «대비 미달» 로 보고한다(실측: 네 테마 전부
                   #    거짓 red). CSS 속성 선택자는 식별자면 따옴표가 필요 없다.
                   "() => document.querySelector('.issue-tab[data-tab=static]').click()"),
    "#issueModalOverlay": ("/repos/owner%2Ftestrepo/analyses/__ID__", _FILL_ISSUE_MODAL),
    "#issueModalError": ("/repos/owner%2Ftestrepo/analyses/__ID__",
                         _FILL_ISSUE_MODAL.replace("/* +error */", """
        const e = document.getElementById('issueModalError');
        e.classList.remove('hidden');
        e.textContent = 'e2e: 이슈 생성에 실패했습니다 / issue creation failed';""")),
    "#issueToast": ("/repos/owner%2Ftestrepo/analyses/__ID__",
                    "() => { const t = document.getElementById('issueToast');"
                    " t.classList.remove('hidden');"
                    " t.textContent = 'e2e: 이슈가 생성되었습니다 / issue created'; }"),
    # 프로덕션(`repo_detail.html::state.datePreset`)은 열면서 두 날짜를 채운다.
    ".custom-date-wrap": ("/repos/owner%2Ftestrepo", """() => {
        document.getElementById('dateFrom').value = '2026-01-01';
        document.getElementById('dateTo').value = '2026-09-01';
        document.querySelector('.custom-date-wrap').classList.add('visible');
    }"""),
    # 🔴 인라인 `display:none` 축 — CSS 클래스가 없어 (a)~(c) 어디에도 안 걸렸다.
    #    `settings.html::document.getElementById('telegramOtpDisplay').style.display = ''`
    "#telegramOtpDisplay": ("/repos/owner%2Ftestrepo/settings", """() => {
        document.getElementById('telegramOtpCode').textContent = '482915';
        document.getElementById('telegramOtpDisplay').style.display = '';
    }"""),
    # `settings.html::lbl.style.display = (k === name) ? 'block' : 'none'`
    # 프리셋 카드는 접힌 `<details>` 안이라 카드를 먼저 편다.
    "#pt-label-minimal": ("/repos/owner%2Ftestrepo/settings", """() => {
        document.getElementById('preset-minimal').open = true;
        document.getElementById('pt-label-minimal').style.display = 'block';
    }"""),
    "#pt-label-standard": ("/repos/owner%2Ftestrepo/settings", """() => {
        document.getElementById('preset-standard').open = true;
        document.getElementById('pt-label-standard').style.display = 'block';
    }"""),
    "#pt-label-strict": ("/repos/owner%2Ftestrepo/settings", """() => {
        document.getElementById('preset-strict').open = true;
        document.getElementById('pt-label-strict').style.display = 'block';
    }"""),
    # 🔴 설정의 «접힌 두 면» — 네이티브 `<details>` 라 닫히면 브라우저가 내용을 칠하지
    #    않는다(#1663 이후 감사가 그 글자를 건너뛴다 = 진짜로 관측 밖). 파괴적 동작
    #    안내와 웹훅 재등록 안내가 그 안이다. 키는 파생이 내는 «내용» 셀렉터와 같아야
    #    한다(`test_a11y_route_coverage` 의 양방향 등식). `<details>` 자신은 닫혀도
    #    summary 때문에 보이므로 되짚기가 열림/닫힘을 못 가른다.
    ".danger-summary-wrap > :not(summary)": ("/repos/owner%2Ftestrepo/settings", """() => {
        document.body.setAttribute('data-settings-mode', 'advanced');
        document.querySelector('.danger-summary-wrap > summary').click();
    }"""),
    ".setup-actions > :not(summary)": ("/repos/owner%2Ftestrepo/settings", """() => {
        document.body.setAttribute('data-settings-mode', 'advanced');
        document.querySelector('.setup-actions > summary').click();
    }"""),
    # `add_repo.html::toast.classList.add('show')` — 등록 실패 경로의 토스트.
    ".toast": ("/repos/add", """() => {
        const t = document.getElementById('errorToast');
        t.textContent = 'e2e: 이미 등록된 리포지터리입니다 / already registered';
        t.classList.add('show');
    }"""),
}

_STATE_VISIBLE_JS = r"""
(sel) => {
  const el = document.querySelector(sel);
  if (!el) return {error: sel + ' 미존재'};
  const cs = getComputedStyle(el), r = el.getBoundingClientRect();
  // 🔴 상자만 보면 «열렸다» 를 못 가른다 — 닫힌 `<details>` 의 자식도 상자를 그대로
  //    갖는다(실측: 위험 구역 43px · 셋업 243px 가 닫힌 채로도 잡혔다). 그래서 여는
  //    단계를 지우는 뮤테이션이 초록이었다. 브라우저에게 «칠하는가» 를 묻는다.
  // 🔴 안 칠해지면 «누가 가리는지» 까지 돌려준다 — CI 에서만 나는 차이를 로그 한 줄로
  //    좁히기 위해서다(로컬은 칠해지고 CI 는 아닌 사례를 실제로 만났다).
  let hider = null;
  if (el.checkVisibility && !el.checkVisibility({opacityProperty: true,
                                                 visibilityProperty: true})) {
    for (let x = el; x; x = x.parentElement) {
      if (x.checkVisibility && x.checkVisibility({opacityProperty: true,
                                                  visibilityProperty: true})) break;
      const xs = getComputedStyle(x);
      hider = {tag: x.tagName, cls: (x.className || '').toString().slice(0, 30),
               id: x.id || null, display: xs.display, visibility: xs.visibility,
               cv: xs.contentVisibility, open: x.tagName === 'DETAILS' ? x.open : null};
    }
  }
  return {display: cs.display, opacity: +cs.opacity, hider: hider,
          painted: el.checkVisibility ? el.checkVisibility({opacityProperty: true, visibilityProperty: true}) : true,
          w: Math.round(r.width), h: Math.round(r.height),
          texts: Array.from(el.querySelectorAll('*'))
            .filter(n => Array.from(n.childNodes).some(
                c => c.nodeType === 3 && c.textContent.trim())).length};
}
"""


@pytest.mark.parametrize("selector", sorted(_STATE_OPENERS))
@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_in_interactive_states(seeded_page, base_url, seeded_analysis,
                                                   theme, selector):
    """🔴 클릭해야 나타나는 면의 글자도 AA 를 넘어야 한다.

    Interaction-only surfaces are unobservable unless a sweep opens them.
    """
    path, opener = _STATE_OPENERS[selector]
    path = path.replace("__ID__", str(seeded_analysis))
    _assert_token_text_aa(seeded_page, base_url, theme, path,
                          prepare=lambda p: p.evaluate(opener))

    # 🔴 측정이 «끝난 뒤» 상태로 되짚는다 — 여는 쪽에 두면 `prepare=` 를 지우는
    #    뮤테이션이 초록으로 남는다(모바일 오버레이에서 실증한 형태).
    res = seeded_page.evaluate(_STATE_VISIBLE_JS, selector)
    assert not res.get("error"), res["error"]
    assert res["display"] != "none" and res["opacity"] > 0.5, (
        f"{selector} 가 열리지 않았다({res}) — 재지 못한 것이지 통과한 것이 아니다")
    assert res["w"] > 0 and res["h"] > 0, f"{selector} 의 상자가 0이다({res})"
    assert res["painted"], (
        f"{selector} 의 상자는 있는데 브라우저가 «칠하지 않는다»({res}) — 닫힌 "
        "`<details>` 의 자식이 그렇다. 상자만 보면 여는 단계를 지워도 초록이다")


# ── E-3. 설정 «게이트» 블록 — 기본 설정에서 `is-hidden` 인 표면 (#1639 W12-b) ──
#
# `settings.html` 은 네 블록을 설정값으로 숨긴다:
#   `{% if not config.auto_merge %}is-hidden{% endif %}`      ×2 (임계값 행·이슈 토글)
#   `{% if config.approve_mode == 'disabled' %}is-hidden{% endif %}`  (승인 임계값)
#   `{% if config.approve_mode != 'semi-auto' %}is-hidden{% endif %}` (semi-auto 힌트)
#
# 🔴 기본값이 `auto_merge=False`·`approve_mode="disabled"` 라 네 블록 전부 `display:none`
#    으로 렌더된다. 그 안에는 range 슬라이더·숫자 입력·임계값 라벨이 있는데, 어떤 스윕도
#    그 글자를 «본 적이 없다». 도달성 문제가 아니라 **설정값** 문제다.
#
# 🔴 그리고 이 자리는 「참 팔이 새 클래스를 내놓는가」로는 못 찾는다 — 참 팔이 내놓는 것은
#    공유 클래스 `is-hidden` 이고, 봐야 할 UI 는 **거짓 팔**이다(Grok `01a090cd`).
#    양쪽 팔을 다 봐야 이 부류가 보인다.

_GATE_BLOCK_IDS = ("#mergeThresholdRow", "#approveThresholds",
                   "#semiAutoHint", "#mergeIssueRow")


def _assert_gate_blocks_were_measured(page) -> None:
    """🔴 측정이 «끝난 뒤» 네 블록이 실제로 보였는지 되짚는다.

    여는 쪽이 아니라 남는 쪽에 둔다 — 호출부에서 준비 단계를 지우는 뮤테이션이
    초록으로 남지 않게(설정 advanced 시험과 같은 관용구).
    """
    res = page.evaluate("""(ids) => {
        const out = {};
        for (const id of ids) {
            const el = document.querySelector(id);
            if (!el) { out[id] = 'missing'; continue; }
            const r = el.getBoundingClientRect();
            out[id] = (r.width > 0 && r.height > 0) ? 'visible' : 'hidden';
        }
        return out;
    }""", list(_GATE_BLOCK_IDS))
    hidden = {k: v for k, v in res.items() if v != "visible"}
    assert not hidden, (
        f"게이트 블록이 열리지 않았다: {hidden} — 시드 설정"
        "(`auto_merge=True`·`approve_mode='semi-auto'`)이 닿지 않았다. "
        "재지 못한 것이지 통과한 것이 아니다."
    )


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_in_settings_gate_blocks(
        seeded_page, base_url, gated_settings_repo, theme):
    """🔴 설정 게이트 블록은 기본 설정에서 `display:none` 이라 스윕 밖이었다.

    red 로 만드는 뮤테이션 두 가지 — 축이 다르다:
      · 시드의 `auto_merge` 를 끄면 **픽스처 단언**이 먼저 잡는다(ERROR). 시드가 닿지
        않았다는 뜻이고, 그 자리에서 멈추는 것이 맞다.
      · 템플릿이 설정과 무관하게 `class="is-hidden"` 을 박으면 시드는 멀쩡한데 화면이
        안 열린다 — 그때 `_assert_gate_blocks_were_measured` 가 FAILED 로 잡는다(실증).
    """
    from urllib.parse import quote

    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}/repos/{quote(gated_settings_repo, safe='')}/settings")
    assert "localhost" in seeded_page.url, (
        f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
    apply_theme(seeded_page, theme)
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    seeded_page.wait_for_timeout(350)
    _reveal_all(seeded_page)

    total, bad = 0, []
    for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                      (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
        res = seeded_page.evaluate(js)
        assert not res.get("error"), res.get("error")
        total += sum(res["seen"][n] for n in names)
        bad += res["bad"]

    _assert_gate_blocks_were_measured(seeded_page)
    assert total > 0, (
        f"[{theme}] 게이트 블록이 열린 설정 화면에서 토큰 글자를 하나도 찾지 못했다 — "
        "재지 못한 것이지 통과한 것이 아니다")
    assert not bad, (
        f"[{theme}] 게이트 블록 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
        + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                      for b in bad[:10]))


# ── E-4. «없을 때» 의 화면 — 부재 팔 (#1639 W12-b 2차) ───────────────────────
#
# 🔴 정밀 검증에서 내 지표가 틀렸다는 것이 드러났다. 「참 팔을 못 봄」만 세면
#    `{% if X %}있음{% else %}없음{% endif %}` 의 **«없음» 쪽이 통째로 빠진다** —
#    분기 프로브(`e2e/branchprobe.py`) 실측: 관측 안 된 «팔» 163/410 중 **46건이 «거짓 팔»**
#    이었고, 그쪽이 대부분
#    사람이 «데이터가 없을 때» 보는 화면이다.
#
# 이 시험이 여는 것:
#   `analysis_detail.html:26·:33`  점수 NULL → `—` 와 등급 없는 히어로
#   `analysis_detail.html:378·:381` 줄번호·경로 없는 이슈 행
#   `dashboard.html:504·:585·:599·:777` 분석이 하나도 없는 리포의 repos 리포트

# 부재를 «무엇으로» 확인하는가: `.analysis-hero__score-num` 이 `—` 인가(점수 NULL) ·
# `.issue__path` 가 0개인가(위치 없는 이슈). 아래 단언이 그 둘을 직접 읽는다 —
# 같은 목록을 상수로 또 두면 쓰이지 않는 전역이 되고, 실제로 CodeQL
# `py/unused-global-variable`(alert #616)을 자초했다.


def _assert_absence_was_rendered(page) -> None:
    """🔴 부재 팔이 «실제로» 그려졌는지 측정 후에 되짚는다."""
    res = page.evaluate("""() => {
        const num = document.querySelector('.analysis-hero__score-num');
        const paths = document.querySelectorAll('.issue__path');
        const issues = document.querySelectorAll('.issue');
        return {score: num ? num.textContent.trim() : null,
                issues: issues.length, paths: paths.length};
    }""")
    assert res["score"] is not None, "히어로 점수 자리를 못 찾았다 — 화면이 바뀌었다"
    assert res["score"] in ("—", "-"), (
        f"점수가 {res['score']!r} — NULL 시드가 닿지 않았다. 부재 팔을 재지 못했다")
    assert res["issues"] > 0, "이슈 행이 0개 — 위치 없는 이슈 시드가 닿지 않았다"
    assert res["paths"] == 0, (
        f"`.issue__path` 가 {res['paths']}개 — 위치 «없는» 이슈여야 하는데 경로가 그려졌다")


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_when_data_is_absent(
        seeded_page, base_url, absence_analysis, theme):
    """🔴 점수도 위치도 «없는» 분석 상세에서 글자가 AA 를 넘는가.

    red 로 만드는 뮤테이션: 시드의 `score` 에 값을 넣으면 `—` 가 사라져
    `_assert_absence_was_rendered` 가 red.
    """
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}/repos/owner%2Fgatedrepo/analyses/{absence_analysis}")
    assert "localhost" in seeded_page.url, (
        f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
    apply_theme(seeded_page, theme)
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    seeded_page.wait_for_timeout(350)
    _reveal_all(seeded_page)

    total, bad = 0, []
    for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                      (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
        res = seeded_page.evaluate(js)
        assert not res.get("error"), res.get("error")
        total += sum(res["seen"][n] for n in names)
        bad += res["bad"]

    _assert_absence_was_rendered(seeded_page)
    assert total > 0, (
        f"[{theme}] 부재 화면에서 토큰 글자를 하나도 찾지 못했다 — "
        "재지 못한 것이지 통과한 것이 아니다")
    assert not bad, (
        f"[{theme}] 부재 화면 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
        + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                      for b in bad[:10]))


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_for_a_repo_with_no_analyses(
        seeded_page, base_url, gated_settings_repo, theme):
    """🔴 분석이 하나도 없는 리포의 repos 리포트 — «아직 아무것도 없다» 화면.

    red 로 만드는 뮤테이션: `gatedrepo` 에 분석을 시드하면 평균 점수가 생겨
    부재 팔이 닫히고 되짚기 단언이 red.
    """
    from urllib.parse import quote

    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(
        f"{base_url}/dashboard?mode=repos&repo={quote(gated_settings_repo, safe='')}")
    assert "localhost" in seeded_page.url, (
        f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
    apply_theme(seeded_page, theme)
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    seeded_page.wait_for_timeout(350)
    _reveal_all(seeded_page)

    total, bad = 0, []
    for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                      (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
        res = seeded_page.evaluate(js)
        assert not res.get("error"), res.get("error")
        total += sum(res["seen"][n] for n in names)
        bad += res["bad"]

    assert total > 0, (
        f"[{theme}] 분석 없는 리포 화면에서 토큰 글자를 하나도 찾지 못했다 — "
        "재지 못한 것이지 통과한 것이 아니다")
    assert not bad, (
        f"[{theme}] 분석 없는 리포 화면 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
        + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                      for b in bad[:10]))


# ── E-5. 보안 모드의 «데이터 있는» 상태 — 4카드 그리드 (#1639 W12-b 3차) ──────
#
# `?mode=security` 는 세 갈래다 — kill-switch · `total_alerts == 0` 빈 상태 · 4카드 그리드.
# e2e 는 알림이 0건이라 **언제나 빈 상태만** 그렸다. 카드 수치·분류 집계·대기 목록은
# 한 번도 관측되지 않았다. 빈 상태 분기는 단위 i18n 렌더 시험이 따로 덮는다
# (`tests/unit/templates/test_dashboard_i18n_render.py`).
#
# 🔴 이 자리를 고르는 데 Grok `01a092f6` 이 기여했다 — 내 초안은 insight 모드를 함께
#    넣으려 했는데, 그쪽은 `ANTHROPIC_API_KEY` + 캐시 행 + 로케일 일치가 모두 필요하고
#    기존 `test_dashboard_insight.py` 가 «status div 가 그려질 것» 을 단언한다. 분리했다.


def _assert_security_grid_was_rendered(page) -> None:
    """🔴 측정이 «끝난 뒤» 그리드가 실제로 그려졌는지 되짚는다.

    red 로 만드는 뮤테이션: 시드를 0건으로 되돌리면 빈 상태가 그려져 red.
    """
    res = page.evaluate("""() => {
        const grid = document.querySelector('.dash-insight-grid');
        const status = document.querySelector('.dash-insight-status');
        return {grid: !!grid,
                cards: grid ? grid.children.length : 0,
                status: status ? status.textContent.trim().slice(0, 40) : null};
    }""")
    assert res["grid"], (
        f"보안 그리드가 없다 — 빈 상태/kill-switch 가 그려졌다(status={res['status']!r}). "
        "재지 못한 것이지 통과한 것이 아니다")
    assert res["cards"] > 0, "그리드는 있는데 카드가 0개 — 빈 상자를 쟀다"


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_in_security_mode_with_alerts(
        seeded_page, base_url, security_alerts, theme):
    """🔴 보안 모드가 «알림이 있을 때» 그리는 4카드 그리드에서 글자가 AA 를 넘는가."""
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}/dashboard?mode=security")
    assert "localhost" in seeded_page.url, (
        f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
    apply_theme(seeded_page, theme)
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    seeded_page.wait_for_timeout(350)
    _reveal_all(seeded_page)

    total, bad = 0, []
    for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                      (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
        res = seeded_page.evaluate(js)
        assert not res.get("error"), res.get("error")
        total += sum(res["seen"][n] for n in names)
        bad += res["bad"]

    _assert_security_grid_was_rendered(seeded_page)
    assert total > 0, (
        f"[{theme}] 보안 그리드에서 토큰 글자를 하나도 찾지 못했다 — "
        "재지 못한 것이지 통과한 것이 아니다")
    assert not bad, (
        f"[{theme}] 보안 그리드 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
        + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                      for b in bad[:10]))


# 칠해진 카드만 센다 — 화면 밖 카드. 긴 id 는 «그 글자» 를 잰다: li 의 textContent 는 숨긴 자손의 글자도
# 담으므로, 글자 노드를 골라 글리프 상자가 있고 칠해지는지 · 카드 안쪽 상자와 그 사이에서 넘침을 자르는
# 조상 상자 안에 있는지(좌우 양쪽 · 자르는 축의 위아래)를 본다.
# Painted cards only. For the long id, measure its own glyphs: painted at all, and inside the card's content
# box and every clipping ancestor up to the card, on both sides (and vertically where it clips).
_SECURITY_NARROW_JS = """(longId) => {
    const doc = document.documentElement, vw = doc.clientWidth, outside = [];
    for (const c of document.querySelectorAll('.dash-insight-grid > .dash-insight-card')) {
        if (!c.checkVisibility()) continue;
        const r = c.getBoundingClientRect();
        if (r.left < -1 || r.right > vw + 1) outside.push(`${Math.round(r.left)}..${Math.round(r.right)}`);
    }
    let node = null;
    for (const li of document.querySelectorAll('.dash-insight-list li')) {
        const walker = document.createTreeWalker(li, NodeFilter.SHOW_TEXT);
        for (let n = walker.nextNode(); n && !node; n = walker.nextNode()) {
            if (n.data.includes(longId)) node = n;
        }
        if (node) break;
    }
    const res = {over: doc.scrollWidth - vw, outside, found: !!node, painted: false, spill: null};
    if (!node) return res;
    const holder = node.parentElement, at = node.data.indexOf(longId), range = document.createRange();
    range.setStart(node, at);
    range.setEnd(node, at + longId.length);
    const rects = [...range.getClientRects()].filter(q => q.width > 0 && q.height > 0);
    res.painted = rects.length > 0 && holder.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
    let spill = null;
    for (let a = holder; a; a = a.parentElement) {
        const cs = getComputedStyle(a), b = a.getBoundingClientRect();
        const card = a.classList.contains('dash-insight-card');
        const padL = card ? parseFloat(cs.paddingLeft) : 0, padR = card ? parseFloat(cs.paddingRight) : 0;
        const left = b.left + parseFloat(cs.borderLeftWidth) + padL;
        const right = b.right - parseFloat(cs.borderRightWidth) - padR;
        const top = b.top + parseFloat(cs.borderTopWidth), bottom = b.bottom - parseFloat(cs.borderBottomWidth);
        const clipX = card || cs.overflowX !== 'visible', clipY = cs.overflowY !== 'visible';
        for (const q of rects) {
            const d = [];
            if (clipX) d.push(left - q.left, q.right - right);
            if (clipY) d.push(top - q.top, q.bottom - bottom);
            for (const v of d) spill = spill === null ? v : Math.max(spill, v);
        }
        if (card) break;
    }
    res.spill = spill;
    return res;
}"""


@pytest.mark.parametrize("width,height", _NARROW_VIEWPORTS)
def test_security_grid_fits_narrow_viewports_with_long_rule_ids(
        seeded_page, base_url, security_alerts, width, height):
    """🔴 폰 폭 보안 그리드가 운영이 쓰는 긴 규칙 id 를 견디는가.

    대기 목록은 GitHub 의 secret type 을 그대로 적는다(`_alert_metadata`). 끊을 자리가 없는 50자 id 가
    한 칸 그리드의 열을 그 길이만큼 넓혀 문서가 가로로 넘쳤다(실측 320px 120px · 375px 65px).
    따로 본다 — 문서 넘침 · 화면 밖 카드 · id 글자가 칠해지는가(폰에서만 숨겨도 red) · 그 글자가 카드 안쪽과
    자르는 조상 상자 안에 있는가(왼쪽으로 밀어 자르거나 줄 수로 잘라도 red).
    """
    seeded_page.set_viewport_size({"width": width, "height": height})
    seeded_page.goto(f"{base_url}/dashboard?mode=security")
    _reveal_all(seeded_page)
    res = seeded_page.evaluate(_SECURITY_NARROW_JS, SECURITY_LONG_SECRET_TYPE)
    _assert_security_grid_was_rendered(seeded_page)
    assert res["found"], (
        f"대기 목록에 `{SECURITY_LONG_SECRET_TYPE}` 글자가 없다 — 재지 못한 것이지 통과한 것이 아니다")
    assert res["painted"], (
        f"{width}px 에서 `{SECURITY_LONG_SECRET_TYPE}` 가 칠해지지 않는다 — 숨긴 것은 고친 것이 아니다")
    assert res["over"] <= 1 and not res["outside"] and res["spill"] <= 1, (
        f"{width}px 보안 그리드가 넘친다 — 문서 {res['over']}px · 화면 밖 카드 {res['outside']} · "
        f"긴 id 가 카드 안쪽이나 자르는 상자 밖으로 {res['spill']:.0f}px 나갔다")


# ── E-6. overview 의 «머지 이력이 있을 때» — 실패 사유 목록 + auto-merge KPI ──
#
# e2e 는 `merge_attempts` 행을 한 번도 만들지 않아 overview 는 언제나 「비교 없음」 팔만
# 그렸다. 닫혀 있던 곳: `.reason-list`(`dashboard.html:1234`) · auto-merge KPI 의
# `--text-3` PR 카운트(`:1107`) · delta ▲▼(`:1035`·`:1037`·`:1127`·`:1129`).
#
# 🔴 같은 화면의 나머지(추세 차트·자주 발생 이슈·리포 카드)는 **이미 그려지고 있었다** —
#    다만 «파일 순서» 덕이었다. 세션이 SQLite 하나를 공유하고 `test_overview_score.py`·
#    `test_performance.py`·`test_state_indication.py` 가 알파벳 순으로 먼저 분석을 심는다.
#    실측(프로브): 새 DB + `seeded_page` 만이면 grade·trend·freq·repo_cards 가 전부 0이고,
#    `test_performance.py` 를 앞세우면 전부 1이 된다. Grok `01a09345` 가 「그 파일이 유일한
#    원인」이라는 내 주장을 WEAKENED 로 깎았다(첫 삽입은 `test_overview_score.py:24-56`,
#    `frequent_issues` 만이 `_seed_analysis` 의 `result.issues` 에 유일하게 의존).
#    그래서 이 시험은 우연에 기대지 않고 픽스처로 못박는다 — 파일 하나를 지우거나
#    `-k` 로 걸러도 여기서 재는 화면은 그대로다.


def _assert_merge_history_was_rendered(page) -> None:
    """🔴 측정이 «끝난 뒤» 머지 이력 화면이 실제로 «재졌는지» 되짚는다.

    존재만 확인하면 부족하다 — 감사 JS 는 색·유효 opacity 로 거른다. 그래서 세 가지를
    같은 방법으로 되짚는다: ① 목록이 열렸는가 ② 그 글자가 감사가 세는 토큰 색인가
    ③ 조상 opacity 를 곱한 값이 1인가(`.card`→`.reveal{opacity:0}` 이면 감사는 건너뛴다).

    red 로 만드는 뮤테이션(전건 실측):
      A. 시드를 no-op 으로 → 목록 0줄.
      B. 사유 메타 색을 토큰 밖으로 → 색 단언.
      C. 본문의 `_reveal_all` 호출 삭제 → 유효 opacity 단언(첫 화면 KPI 글자만으로도
         `total > 0` 은 만족되므로 그 단언은 이 축을 못 막는다 — Grok `01a09378`).
    """
    res = page.evaluate("""() => {
        // 감사 JS 와 같은 방식으로 조상 opacity 를 곱한다.
        const eff = n => { let a = 1;
            for (let x = n; x; x = x.parentElement) {
                const o = parseFloat(getComputedStyle(x).opacity);
                if (!isNaN(o)) a *= o; }
            return a; };
        // 🔴 «감사가 세는 색인가» 를 감사와 같은 방법으로 잰다 — body 기준 `--text-3`
        //    한 값. 색이 토큰을 벗어나면 스윕은 그 글자를 조용히 건너뛴다.
        const probe = document.createElement('span');
        probe.style.color = 'var(--text-3)';
        document.body.appendChild(probe);
        const t3 = getComputedStyle(probe).color;
        probe.remove();
        const rows = document.querySelectorAll('.reason-list .reason-row').length;
        const meta = document.querySelector('.reason-list .reason-row__reason span:last-child');
        // 🔴 delta 칩은 «어느 카드의» 것인지까지 가른다. 페이지 전역으로 ▲▼ 를 세면
        //    분석 건수·활성 리포 같은 다른 카드의 칩이 대신 통과시킨다(Grok `01a09378`).
        let prSpan = null, amDelta = null, avgDelta = null;
        for (const kpi of document.querySelectorAll('.kpi')) {
            const label = kpi.querySelector('.kpi__label');
            const chip = kpi.querySelector('.kpi__delta');
            const cls = chip ? chip.className : '';
            const pr = label ? Array.from(label.querySelectorAll('span'))
                .find(e => /\\d+\\s*\\/\\s*\\d+\\s*PR/.test(e.textContent)) : null;
            if (pr) { prSpan = pr; amDelta = cls; }
            else if (label && label.querySelector('.grade')) { avgDelta = cls; }
        }
        return {rows: rows,
                t3: t3,
                metaColor: meta ? getComputedStyle(meta).color : null,
                metaOpacity: meta ? +eff(meta).toFixed(3) : null,
                prColor: prSpan ? getComputedStyle(prSpan).color : null,
                amDelta: amDelta, avgDelta: avgDelta};
    }""")
    assert res["rows"] >= 2, (
        f"실패 사유 줄이 {res['rows']}개 — `.reason-list` 가 안 열렸다(merge_failures 가 빈 목록). "
        "재지 못한 것이지 통과한 것이 아니다")
    assert res["prColor"] is not None, (
        "auto-merge KPI 의 «N/M PR» 카운트가 없다 — `distinct_prs` 팔이 닫힌 채다. "
        "그 글자가 `--text-3` 이라 이 스윕이 재려던 대상이다")
    assert res["metaColor"] == res["t3"] and res["prColor"] == res["t3"], (
        f"새로 연 글자가 `--text-3`({res['t3']}) 이 아니다 — "
        f"사유 메타={res['metaColor']} · PR 카운트={res['prColor']}. "
        "이 스윕은 그 두 토큰만 세므로, 색이 벗어나면 열어도 «안 재고» 초록이 된다")
    assert res["metaOpacity"] is not None and res["metaOpacity"] >= 0.99, (
        f"사유 메타의 유효 opacity 가 {res['metaOpacity']} — 감사는 이 글자를 «건너뛴다» "
        "(`.card` 가 `.reveal{opacity:0}` 인 채다). 스윕이 안 열린 것을 재고 초록이 된다")
    # 🔴 이 두 칩은 «열렸는지» 만 본다. 색(`--grade-a`/`--grade-f`)은 이 스윕의 관측
    #    대상이 아니고(감사는 `--text-2`·`--text-3`·`--accent-text` 만 센다),
    #    그 조합의 AA 는 `tests/unit/ui/test_grade_badge_contrast.py` 가 맡는다.
    assert res["avgDelta"] and "kpi__delta--up" in res["avgDelta"].split(), (
        f"평균 점수 카드의 delta 가 {res['avgDelta']!r} — ▲ 팔(직전 창 비교)이 안 열렸다")
    assert res["amDelta"] and "kpi__delta--down" in res["amDelta"].split(), (
        f"auto-merge 카드의 delta 가 {res['amDelta']!r} — ▼ 팔(직전 창 비교)이 안 열렸다")


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_for_overview_with_merge_history(
        seeded_page, base_url, merge_history, theme):
    """🔴 overview 가 «머지 이력이 있을 때» 그리는 글자가 AA 를 넘는가."""
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}/dashboard")
    assert "localhost" in seeded_page.url, (
        f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
    apply_theme(seeded_page, theme)
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    seeded_page.wait_for_timeout(350)
    _reveal_all(seeded_page)

    total, bad = 0, []
    for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                      (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
        res = seeded_page.evaluate(js)
        assert not res.get("error"), res.get("error")
        total += sum(res["seen"][n] for n in names)
        bad += res["bad"]

    _assert_merge_history_was_rendered(seeded_page)
    assert total > 0, (
        f"[{theme}] 머지 이력 화면에서 토큰 글자를 하나도 찾지 못했다 — "
        "재지 못한 것이지 통과한 것이 아니다")
    assert not bad, (
        f"[{theme}] 머지 이력 화면 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
        + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                      for b in bad[:10]))


# ── E-7. «소유자 미등록» 저장소 — 설정 화면의 팔 넷 + `/` 의 경고 배너 ────────
#
# `repo_is_claimed = repo.user_id is not None`(`settings.py:243`) 한 플래그가 설정 화면의
# 팔 셋을 동시에 뒤집는다: 자격증명 가림(`renderable_secrets`) · 안내 힌트(`:1024`) ·
# 저장 버튼 숨김(`:1204` 거짓 팔). 네 번째는 `railway_webhook_unclaimed`(`:1327-1335`) 로,
# **토큰이 설정돼 있을 때만** 열린다. e2e 의 두 리포는 전부 청구돼 있어 이 상태는 한 번도
# 렌더된 적이 없었다.
#
# 🔴 이 시드는 `/` 에 «미청구» 배너(`overview.html:210-215`)도 띄운다. 그 배너 글자는
#    `--text-1` 이고 바탕은 `color-mix(in srgb, var(--warning) 12%, transparent)` 다 —
#    **이 스윕의 토큰 목록에도, 다른 어떤 가드의 바탕 목록에도 없던 조합**이다.
#    그래서 아래 두 번째 시험이 배너 «안» 만 `--text-1` 로 잰다(감사 JS 는 같은 것을 쓰고
#    토큰 이름과 순회 범위만 바꾼다 — `_ACCENT_TEXT_AUDIT_JS` 와 같은 관용구).

_TOKEN_LIST_LINE = "for (const name of ['--text-2','--text-3'])"
_TOKEN_VALUE_LINE = "    const c = parse(bodyCs.getPropertyValue(name));"
_SCAN_LINE = "document.querySelectorAll('body *')"

# 🔴 «해석된» 토큰 값을 쓴다. `getPropertyValue` 는 저자가 쓴 정의를 그대로 준다 —
#    `--text-desc: color-mix(in srgb, ...)` 는 그 문자열에서 숫자 하나(55)만 긁혀
#    **엉뚱한 색**이 되고, 그러면 아무 글자와도 안 맞아 «관측 0건인데 초록» 이 된다.
#    프로브 요소에 `color: var(--토큰)` 을 얹어 브라우저가 계산하게 시킨다.
#    🔴 정의 «여부» 는 프로브로 못 가른다. 토큰이 없으면 `color: var(--없는것)` 은
#    computed-value 단계에서 무효가 되어 선언이 통째로 버려지고 프로브는 **부모 색을
#    상속**한다 — 그러면 그 상속색이 「토큰」 행세를 하며 무관한 글자를 세게 된다
#    (Grok `01a09432` CONFIRMED). `--text-desc` 는 `settings.html:11` 에만 있으므로
#    다른 화면에서 이 감사를 재사용하면 바로 그 상태가 된다. 원시 값이 비면 error 로 죽인다.
_RESOLVED_TOKEN_VALUE = (
    "    const _raw = bodyCs.getPropertyValue(name).trim();"
    "\n    if (!_raw) return {error: `${name} 이 이 화면에 정의돼 있지 않다 —"
    " 프로브가 상속색을 받아 «아무 글자나» 토큰으로 오인한다`};"
    "\n    const _p = document.createElement('span'); _p.style.color = 'var(' + name + ')';"
    " document.body.appendChild(_p); const _v = getComputedStyle(_p).color; _p.remove();"
    "\n    const c = parse(_v);")


# `.field-hint`·`.preset-desc`·`.preset-hint`·`.t-desc` 가 쓰는 설정 화면 전용 토큰.
# 실측 18~19건 — 이 축이 없던 동안 그 글자들의 대비는 아무도 재지 않았다
# (단위 `test_settings_desc_readability.py` 는 «규칙이 이 토큰을 쓰는가» 만 본다).
_DESC_TEXT_AUDIT_JS = _derive_audit(
    _TOKEN_TEXT_AUDIT_JS,
    (_TOKEN_LIST_LINE, "for (const name of ['--text-desc'])"),
    (_TOKEN_VALUE_LINE, _RESOLVED_TOKEN_VALUE))

_BANNER_TEXT1_AUDIT_JS = _derive_audit(
    _TOKEN_TEXT_AUDIT_JS,
    (_TOKEN_LIST_LINE, "for (const name of ['--text-1'])"),
    (_TOKEN_VALUE_LINE, _RESOLVED_TOKEN_VALUE),
    (_SCAN_LINE, "document.querySelectorAll('.ov-unclaimed-banner, .ov-unclaimed-banner *')"))


def _assert_unclaimed_settings_was_rendered(page, expected_hints: dict) -> None:
    """🔴 측정이 «끝난 뒤» 미청구 팔 넷이 실제로 그려졌는지 되짚는다.

    red 로 만드는 뮤테이션: 시드에서 `user_id` 를 채우면 넷이 한꺼번에 닫히고,
    토큰만 비우면 railway 팔이 «미설정» 문구로 바뀐다(둘 다 red).
    """
    res = page.evaluate("""() => {
        const eff = n => { let a = 1;
            for (let x = n; x; x = x.parentElement) {
                const o = parseFloat(getComputedStyle(x).opacity);
                if (!isNaN(o)) a *= o; }
            return a; };
        const probe = document.createElement('span');
        document.body.appendChild(probe);
        const val = n => { probe.style.color = 'var(' + n + ')';
                           return getComputedStyle(probe).color; };
        // 설정 화면의 안내 글자는 `--text-desc`(color-mix) 다 — `--text-2/3` 이 아니다.
        const tokens = [val('--text-desc')];
        probe.remove();
        const hint = document.querySelector('.field-hint[role="status"]');
        return {
            renderedUnclaimed: document.querySelectorAll('input[name="rendered_unclaimed"]').length,
            hintText: hint ? hint.textContent.trim() : null,
            hintColor: hint ? getComputedStyle(hint).color : null,
            hintOpacity: hint ? +eff(hint).toFixed(3) : null,
            tokens: tokens,
            saveBtn: document.querySelectorAll('#saveBtn').length,
            railwayUrlInput: document.querySelectorAll('#railway-webhook-url').length,
            // 🔴 «설정돼 있는데 가려진다» 를 확인한다 — 시드는 `notify_chat_id` 를 채웠다.
            filledSecrets: Array.from(document.querySelectorAll('input[name^="notify_"]'))
                .filter(e => e.value).map(e => e.name),
            hints: Array.from(document.querySelectorAll('.field-hint'))
                .map(e => e.textContent.trim()),
        };
    }""")
    assert res["renderedUnclaimed"] == 1, (
        f"`rendered_unclaimed` 히든 입력이 {res['renderedUnclaimed']}개 — "
        "미청구 팔이 안 열렸다(리포가 청구된 상태다). 재지 못한 것이지 통과가 아니다")
    assert res["hintText"], "`.field-hint[role=status]` 안내가 없다 — 미청구 팔이 닫힌 채다"
    assert res["saveBtn"] == 0, (
        "저장 버튼이 있다 — 미청구 저장소의 POST 는 403 이라 버튼이 없어야 한다"
        "(`settings.html:1204` 거짓 팔)")
    assert res["railwayUrlInput"] == 0, (
        "미청구 저장소에 railway webhook URL 이 노출됐다 — 세션 없는 엔드포인트의 "
        "인증 수단이 평문으로 나가면 안 된다")
    assert not res["filledSecrets"], (
        f"미청구인데 자격증명 값이 렌더됐다: {res['filledSecrets']} — "
        "`renderable_secrets(..., claimed=False)` 가 가려야 한다")
    # 🔴 부분문자열이 아니라 **정본 문자열 자체**와 대조한다(카탈로그에서 읽어 온다).
    assert expected_hints["unclaimed"] in res["hints"], (
        "railway «청구 필요» 안내가 화면에 없다 — 토큰이 없어 «미설정» 팔로 갔을 수 있다")
    assert expected_hints["pending"] not in res["hints"], (
        "railway «미설정(pending)» 안내가 떴다 — 토큰이 설정돼 있으므로 거짓 안내다")
    assert res["hintColor"] in res["tokens"], (
        f"안내 글자가 {res['hintColor']} — `--text-desc` {res['tokens']} 가 아니라서 "
        "이 스윕이 세지 않는다. 열어도 «안 재고» 초록이 된다")
    assert res["hintOpacity"] is not None and res["hintOpacity"] >= 0.99, (
        f"안내 글자의 유효 opacity 가 {res['hintOpacity']} — 감사가 건너뛴다")


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_for_an_unclaimed_repo_settings(
        seeded_page, base_url, unclaimed_repo, theme):
    """🔴 «소유자 미등록» 설정 화면의 글자가 AA 를 넘는가."""
    from urllib.parse import quote  # noqa: PLC0415

    from src.i18n.loader import get_text  # noqa: PLC0415

    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}/repos/{quote(unclaimed_repo, safe='')}/settings")
    assert "localhost" in seeded_page.url, (
        f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
    apply_theme(seeded_page, theme)
    # 🔴 설정은 «간단 모드» 가 기본이라 고급 카드가 접혀 있다 — railway 블록이 그 안이다.
    seeded_page.evaluate("() => { document.body.setAttribute('data-settings-mode', 'advanced');"
                         " document.querySelectorAll('details').forEach(d => d.open = true); }")
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    seeded_page.wait_for_timeout(350)
    _reveal_all(seeded_page)

    total, bad, desc_seen = 0, [], 0
    for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                      (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",)),
                      (_DESC_TEXT_AUDIT_JS, ("--text-desc",))):
        res = seeded_page.evaluate(js)
        assert not res.get("error"), res.get("error")
        seen = sum(res["seen"][n] for n in names)
        if names == ("--text-desc",):
            desc_seen = seen
        total += seen
        bad += res["bad"]

    # 🔴 `--text-desc` 는 이번에 «처음» 재는 축이다 — 0건이면 파생이 깨진 것이지 통과가 아니다.
    assert desc_seen > 0, (
        f"[{theme}] `--text-desc` 글자를 하나도 찾지 못했다 — 설정 화면의 안내·설명 글자가 "
        "전부 그 토큰인데 0건이면 계기가 고장난 것이다(파생 감사의 토큰 해석 확인)")

    # 화면이 쓰는 로케일 그대로 정본 문자열을 뽑는다 — 'en' 을 손으로 적지 않는다.
    locale = seeded_page.evaluate("() => document.documentElement.lang") or "ko"
    _assert_unclaimed_settings_was_rendered(seeded_page, {
        "unclaimed": get_text("settings_page.inbound.railway_webhook_unclaimed", locale),
        "pending": get_text("settings_page.inbound.railway_webhook_pending", locale),
    })
    assert total > 0, (
        f"[{theme}] 미청구 설정 화면에서 토큰 글자를 하나도 찾지 못했다 — "
        "재지 못한 것이지 통과한 것이 아니다")
    assert not bad, (
        f"[{theme}] 미청구 설정 화면 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
        + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                      for b in bad[:10]))


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_the_unclaimed_banner_text_meets_aa_on_its_warning_wash(
        seeded_page, base_url, unclaimed_repo, theme):
    """🔴 `/` 의 «미청구» 배너 — `--text-1` 글자가 «경고 워시» 위에서 AA 를 넘는가.

    이 조합은 어느 가드의 바탕 목록에도 없었다. 배너는 자기 바탕을
    `color-mix(in srgb, var(--warning) 12%, transparent)` 로 깔고(`overview.html:55`)
    그 위에 `--text-1` 을 얹는다 — 앞선 두 스윕은 `--text-2`·`--text-3`·`--accent-text`
    만 세므로 이 글자는 열려 있어도 관측 밖이었다.

    red 로 만드는 뮤테이션: 배너 바탕을 `var(--warning)` 100% 로 바꾸면
    (진한 주황 위 밝은 글자) 네 테마 중 여럿이 미달로 잡힌다.
    """
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}/")
    assert "localhost" in seeded_page.url, (
        f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
    apply_theme(seeded_page, theme)
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    seeded_page.wait_for_timeout(350)
    _reveal_all(seeded_page)

    banners = seeded_page.evaluate(
        "() => document.querySelectorAll('.ov-unclaimed-banner').length")
    assert banners == 1, (
        f"미청구 배너가 {banners}개 — 시드가 열지 못했다(`unclaimed_count` 가 0이다). "
        "재지 못한 것이지 통과한 것이 아니다")

    res = seeded_page.evaluate(_BANNER_TEXT1_AUDIT_JS)
    assert not res.get("error"), res.get("error")
    seen = res["seen"]["--text-1"]
    assert seen > 0, (
        f"[{theme}] 배너 안에서 `--text-1` 글자를 하나도 찾지 못했다 — "
        "이 시험이 재는 대상이 없다(배너 글자색이 토큰을 벗어났는지 볼 것)")
    assert not res["bad"], (
        f"[{theme}] 미청구 배너 글자 {len(res['bad'])}건이 AA 미달 (관측 {seen}건):\n  "
        + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                      for b in res["bad"][:10]))


# ── E-8. insight 모드의 «성공» 4카드 그리드 (#1639 — 마지막 미개방 모드) ─────
#
# `?mode=insight` 는 e2e 에서 언제나 상태 안내(`no_api_key`)만 그렸다. 4카드 그리드는
# **한 번도 렌더된 적이 없다** — 카드 제목·목록·지표 라벨/값/델타가 통째로 관측 밖이었다.
#
# 🔴 여는 방법이 «싸지 않다»(#1639 핸드오프가 미리 경고했다):
#   ① API 키 검사가 **캐시보다 먼저** 온다(`dashboard_service.py:1022-1024`) — 캐시 행만
#      넣어서는 아무것도 안 열린다.
#   ② 캐시 키는 `(user_id, days, language, repo_id IS NULL)` + `expires_at` 다.
#      로케일이 어긋나면 캐시가 빗나가 API 호출로 흘러간다 → 쿠키로 못박는다.
#   ③ 키를 세션 전역으로 켜면 리포 인사이트까지 깨어나 실패 호출·비용 행을 쓴다
#      (Grok `01a095b6`) → `insight_success` 픽스처가 **이 시험 동안만** 켠다.


def _assert_insight_grid_was_rendered(page) -> None:
    """🔴 측정이 «끝난 뒤» 성공 그리드가 실제로 그려졌는지 되짚는다.

    red 로 만드는 뮤테이션: 캐시 시드를 빼거나 언어를 어긋나게 하면 상태 안내(`api_error`)가
    그려져 red. 키를 안 켜면 `no_api_key` 로 red.
    """
    res = page.evaluate("""() => {
        const grid = document.querySelector('.dash-insight-grid');
        const status = document.querySelector('.dash-insight-status');
        return {grid: !!grid,
                cards: grid ? grid.querySelectorAll('.dash-insight-card').length : 0,
                listItems: document.querySelectorAll('.dash-insight-list li').length,
                metrics: document.querySelectorAll('.dash-insight-metric').length,
                deltas: document.querySelectorAll('.dash-insight-metric-delta').length,
                status: status ? status.textContent.trim().slice(0, 60) : null};
    }""")
    assert res["grid"] and res["cards"] == 4, (
        f"4카드 그리드가 없다(cards={res['cards']}, status={res['status']!r}) — "
        "캐시가 빗나갔거나 키가 안 켜졌다. 재지 못한 것이지 통과한 것이 아니다")
    assert res["status"] is None, (
        f"상태 안내가 함께 떴다: {res['status']!r} — 성공 화면이 아니다")
    # 🔴 «칸만 열리고 내용이 비면» 잴 글자가 없다 — 시드가 채운 항목 수를 되짚는다.
    assert res["listItems"] >= 6 and res["metrics"] >= 3, (
        f"카드가 비었다(목록 {res['listItems']} · 지표 {res['metrics']}) — 빈 상자를 쟀다")
    assert res["deltas"] >= 2, (
        f"델타 칩이 {res['deltas']}개 — `{{% if m.delta %}}` 팔이 안 열렸다"
        "(시드의 `delta: None` 항목이 그 거짓 팔도 함께 연다)")


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_in_insight_success_grid(
        seeded_page, base_url, insight_success, theme):
    """🔴 insight 모드가 «성공» 일 때 그리는 4카드 글자가 AA 를 넘는가."""
    seeded_page.context.add_cookies([
        {"name": "preferred_language", "value": INSIGHT_LANGUAGE,
         "url": base_url},
    ])
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}/dashboard?mode=insight")
    assert "localhost" in seeded_page.url, (
        f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
    apply_theme(seeded_page, theme)
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    seeded_page.wait_for_timeout(350)
    _reveal_all(seeded_page)

    total, bad = 0, []
    for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                      (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
        res = seeded_page.evaluate(js)
        assert not res.get("error"), res.get("error")
        total += sum(res["seen"][n] for n in names)
        bad += res["bad"]

    _assert_insight_grid_was_rendered(seeded_page)
    assert total > 0, (
        f"[{theme}] insight 그리드에서 토큰 글자를 하나도 찾지 못했다 — "
        "재지 못한 것이지 통과한 것이 아니다")
    assert not bad, (
        f"[{theme}] insight 그리드 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
        + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                      for b in bad[:10]))


# ── E-9. analysis_detail 의 «한 번도 안 그려진» 팔들 (#1639 · 분기 프로브 좌표) ────────
#
# 분기 프로브(`e2e/branchprobe.py`) 전체 e2e 실측(2026-09-13)에서 **양쪽 팔 모두 미관측**으로 나온 노드 중
# `analysis_detail.html` 몫: `:239·240·241`(AI 상태 세 갈래) · `:276`(점수 막대
# high/mid/low) · `:333`(카테고리 피드백) · `:409`(result 없는 레거시 행, **양쪽 팔**).
# 전부 result JSON 이 정하므로 시드만으로 열린다.

_VARIANT_STATUS_KEY = {
    "no_api_key": "analysis_detail.ai_defaults.no_api_key",
    "api_error": "analysis_detail.ai_defaults.api_error",
    "empty_diff": "analysis_detail.ai_defaults.empty_diff",
    "parse_error": "analysis_detail.ai_defaults.parse_error",
    "disabled": "analysis_detail.ai_defaults.disabled",
    "other": "analysis_detail.ai_defaults.other",
}
_LEGACY_KEY = "analysis_detail.empty.legacy_no_result_part1"
_NO_RESULT_KEY = "analysis_detail.empty.no_result"
# 🔴 픽스처가 한 종류를 **빼면** 루프가 그 팔을 아예 안 돈다 — 그때 대조군은 저절로
#    통과하므로 시험은 초록인데 팔은 죽어 있다(Grok `01a0998d` 반례 #5). 그래서 이름
#    집합을 못박고 양방향으로 대조한다.
_EXPECTED_VARIANT_KINDS = frozenset(
    set(_VARIANT_STATUS_KEY) | {"legacy", "legacy_scored"})
# 템플릿(`:268`)의 루프 상수 — 여기 적은 값이 화면의 막대 폭을 정한다. 템플릿이 바뀌면
# 이 시험이 red 가 되는 것이 맞다(막대의 «뜻» 이 바뀐 것이므로).
_BREAKDOWN_MAX = (("code_quality", 25), ("security", 20), ("commit_message", 15),
                  ("ai_review", 25), ("test_coverage", 15))

# 🔴 `querySelectorAll` 은 «누가 그렸는지» 도 «보이는지» 도 안 본다. 그래서
#    ① 문구는 그 팔이 만드는 **요소 안** 에서만 찾고(`.ad-ai-card`·`.ad-empty`),
#    ② 막대는 **보이는 것만** 세고 인라인 폭을 함께 읽는다(시드 대조용).
_VARIANT_PROBE_JS = r"""() => {
    // 🔴 막대는 `checkVisibility` 만 본다 — 값이 0 인 항목은 폭 0% 라 상자 너비도 0 이지만
    //    `low` 클래스는 실제로 계산돼 붙는다(그 팔이 돈 증거다). 글자는 상자까지 본다.
    const shown = el => el.checkVisibility({opacityProperty: true, visibilityProperty: true});
    const vis = el => shown(el) && el.getBoundingClientRect().width > 0;
    const txt = sel => [...document.querySelectorAll(sel)].filter(vis)
                         .map(el => el.innerText).join('\n');
    return {
        aiCard: txt('.ad-ai-card'),
        empty: txt('.ad-empty'),
        feedback: [...document.querySelectorAll('.ad-feedback-item .ad-feedback-text')]
                    .filter(vis).map(el => el.innerText.trim()).filter(Boolean),
        bars: [...document.querySelectorAll('.ad-bar-fill')].filter(shown).map(el => ({
            cls: [...el.classList].filter(c => c !== 'ad-bar-fill'),
            pct: parseFloat(el.style.width),
        })),
    };
}"""


def _band(pct: float) -> str:
    """템플릿(`:276`)이 폭에서 고르는 대역 — `{% if pct >= 75 %}high{% elif >= 50 %}mid{%…"""
    return "high" if pct >= 75 else "mid" if pct >= 50 else "low"


def _expected_bars() -> list[tuple[float, str]]:
    """시드한 breakdown 이 만들어야 할 (폭, 대역) 목록 — 화면과 정렬해 대조한다."""
    out = []
    for key, mx in _BREAKDOWN_MAX:
        pct = VARIANT_BREAKDOWN.get(key, 0) / mx * 100
        out.append((round(pct, 2), _band(pct)))
    return sorted(out)


# 🔴 시드가 «팔을 열 수 있는 값» 인지부터 못박는다. 아래 판정은 기대값을 **시드에서
#    파생**하므로, 시드만 바꾸면 기대값이 따라 움직여 조용히 공허해진다 — 실측(뮤테이션):
#    security 12→19 로 바꾸면 `mid` 대역이 사라지는데도 초록이었고, 피드백을 하나 지워도
#    초록이었다. 이 두 줄이 그 둘을 red 로 만든다.
assert {b for _, b in _expected_bars()} == {"high", "mid", "low"}, (
    f"시드한 breakdown 이 세 대역을 못 연다 {_expected_bars()} — `:276` 의 세 팔이 한 "
    "화면에서 동시에 나야 한다")
assert len(VARIANT_FEEDBACKS) >= 2, (
    f"시드한 카테고리 피드백이 {len(VARIANT_FEEDBACKS)}건 — `:333` 의 «참» 팔을 여러 번, "
    "«거짓» 팔을 나머지 항목에서 열려면 둘 이상이어야 한다")


def _variant_arm_failures(probe, kind, texts) -> list[str]:
    r"""이 화면이 `kind` 의 «팔» 을 실제로 그렸는가 — 어긋난 것들을 돌려준다(빈 목록=그렸다).

    🔴 계기를 믿기 전에 뒤집는다(verify.md 4). 소스를 열기 전에 적은 두 목록:
      claimed = 계기의 «이름» 이 포함한다고 적은 것 = {그 변종 **전용** 안내 문구가
                **AI 상태 카드 안** 에, **시드한 breakdown 이 정하는** 폭·대역의 막대가
                그대로, **시드한 피드백 문자열** 이 그대로, 레거시 **양쪽** 팔이 서로 다른 문구}
      cheap   = 첫 출력만 보고 적은 «가장 싼 과정» = 「분석 상세가 200 으로 떴다」 =
                {페이지 제목, 카드 골격, 막대가 있다, 피드백 항목이 «2건 이상» 있다,
                 `.ad-empty` 가 있다, 본문 어딘가에 그 문자열이 있다}
    - claimed\cheap(반드시 잡혀야) = 전용 문구가 **그 팔이 만든 요소 안** · (폭, 대역) 목록이
      **시드와 정확히** 일치 · 피드백 문자열 집합이 **시드와 정확히** 일치 · 레거시 두 행이
      **다른** 문구.
    - cheap\claimed(반드시 무시돼야) = `.ad-empty` 존재 · 막대 존재 · 피드백 «개수» ·
      본문 어딘가의 문자열 · 다른 변종의 문구.

    🔴 Grok `01a0998d` 이 두 판을 연달아 깼다. 1차: 본문 전체 `innerText` + 클래스 개수 →
       문구를 다른 카드에 심고 막대에 `class="high mid low"` 를 박으면 초록. 2차: 개수만
       보는 판정 → 더미 `.ad-feedback-item` 2개·가짜 막대 3개를 박으면 초록. 그래서 개수를
       버리고 **DB 를 거쳐야 나오는 값**(시드한 폭·시드한 문자열)과 대조한다.
    🔴 **여기까지가 DOM 의 한계다.** 같은 문자열을 «다른 줄의 같은 조건» 이 찍으면 화면은
       구별되지 않는다 — 「그 노드가 돌았는가」의 심판은 분기 프로브(`e2e/branchprobe.py`)이지
       이 시험이 아니다. 이 시험의 몫은 **그 화면 상태를 계속 도달 가능하게** 두고 거기
       글자의 대비를 재는 것이다.
    """
    bad: list[str] = []
    if kind in ("legacy", "legacy_scored"):
        want, deny = (("legacy", "no_result") if kind == "legacy"
                      else ("no_result", "legacy"))
        if texts[want] not in probe["empty"]:
            bad.append(f"`.ad-empty` 안에 {want} 문구가 없다 — `:409` 의 해당 팔이 안 열렸다")
        if texts[deny] in probe["empty"]:
            bad.append(f"`.ad-empty` 안에 {deny} 문구가 **함께** 떴다 — 두 팔이 갈라지지 "
                       "않는다(조건 없이 늘 찍는 구현과 구별 불가)")
        return bad
    if texts[kind] not in probe["aiCard"]:
        bad.append(f"AI 상태 카드 «안» 에 {kind} 전용 문구가 없다 — `:237~241` 해당 팔")
    others = [k for k in _VARIANT_STATUS_KEY if k != kind and texts[k] in probe["aiCard"]]
    if others:
        bad.append(f"AI 상태 카드에 다른 변종 문구가 함께 떴다 {others}")
    seen_bars = sorted((round(b["pct"], 2), b["cls"][0] if len(b["cls"]) == 1 else b["cls"])
                       for b in probe["bars"])
    if seen_bars != _expected_bars():
        bad.append(f"막대 (폭, 대역) 이 시드와 다르다\n      화면={seen_bars}\n      "
                   f"시드={_expected_bars()} — `:276` 의 삼항이 그 폭으로 돌지 않았다")
    if sorted(probe["feedback"]) != sorted(VARIANT_FEEDBACKS.values()):
        bad.append(f"카테고리 피드백 문자열이 시드와 다르다 {probe['feedback']} — `:333` 팔")
    return bad


def _variant_texts(page):
    """화면이 쓰는 로케일 그대로 정본 문자열을 뽑는다 — 언어를 손으로 적지 않는다."""
    from src.i18n.loader import get_text  # noqa: PLC0415

    locale = page.evaluate("() => document.documentElement.lang") or "ko"
    texts = {k: get_text(key, locale) for k, key in _VARIANT_STATUS_KEY.items()}
    texts["legacy"] = get_text(_LEGACY_KEY, locale)
    texts["no_result"] = get_text(_NO_RESULT_KEY, locale)
    assert all(texts.values()), f"정본 문자열을 못 뽑았다 {texts} — 로케일 {locale!r}"
    # 🔴 하나가 다른 하나의 부분문자열이면 위의 «함께 뜨면 red» 대조가 조용히
    #    공허해진다 — 모든 쌍을 본다(로컬이 바뀌어도 따라온다).
    from itertools import permutations  # noqa: PLC0415

    clash = [(a, b) for a, b in permutations(texts, 2) if texts[a] in texts[b]]
    assert not clash, f"정본 문구가 서로를 포함한다 {clash} — 교차 대조가 공허해진다"
    return texts


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_on_analysis_detail_variants(
        seeded_page, base_url, analysis_variants, seeded_analysis, theme):
    """🔴 AI 상태 안내·점수 막대·피드백·레거시 두 화면의 글자가 AA 를 넘는가.

    마지막에 **손대지 않은 기존 성공 분석**을 같은 계기로 재고, 다섯 판정이 **전부 어긋나야**
    통과한다 — 「분석 상세가 뜨기만 하면 초록」인 계기였다면 여기서 잡힌다.
    """
    assert set(analysis_variants) == set(_EXPECTED_VARIANT_KINDS), (
        f"픽스처가 낸 변종 {sorted(analysis_variants)} != 기대 "
        f"{sorted(_EXPECTED_VARIANT_KINDS)} — 한 종류가 빠지면 그 팔은 «재지 않은» 것이지 "
        "통과한 것이 아니다")
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    for kind, analysis_id in sorted(analysis_variants.items()):
        seeded_page.goto(f"{base_url}/repos/owner%2Fgatedrepo/analyses/{analysis_id}")
        assert "localhost" in seeded_page.url, (
            f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
        apply_theme(seeded_page, theme)
        seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
        seeded_page.wait_for_timeout(300)
        _reveal_all(seeded_page)

        total, bad = 0, []
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = seeded_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += res["bad"]

        texts = _variant_texts(seeded_page)
        missing = _variant_arm_failures(seeded_page.evaluate(_VARIANT_PROBE_JS), kind, texts)
        assert not missing, f"[{theme}] {kind} 변종 화면:\n  " + "\n  ".join(missing)
        _assert_body_contributed(seeded_page, axis=theme, where=f"variant:{kind}",
                                 selector="body *",
                                 colors=["--text-2", "--text-3", "--accent-text"])
        assert total > 0, (
            f"[{theme}] {kind} 화면에서 토큰 글자를 하나도 찾지 못했다 — "
            "재지 못한 것이지 통과한 것이 아니다")
        assert not bad, (
            f"[{theme}] {kind} 화면 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
            + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                          for b in bad[:10]))

    # 🔴 반드시 «무시돼야» 하는 쪽 — 기존 성공 분석에는 이 팔들이 하나도 없다.
    seeded_page.goto(f"{base_url}/repos/owner%2Ftestrepo/analyses/{seeded_analysis}")
    apply_theme(seeded_page, theme)
    _reveal_all(seeded_page)
    control = seeded_page.evaluate(_VARIANT_PROBE_JS)
    control_texts = _variant_texts(seeded_page)
    for kind in sorted(_EXPECTED_VARIANT_KINDS):
        assert _variant_arm_failures(control, kind, control_texts), (
            f"[{theme}] 손대지 않은 성공 분석 화면이 {kind} 팔을 «그렸다» 고 판정됐다 — "
            "계기가 「분석 상세가 뜨기만 하면 초록」으로 무너져 있다")


# ── E-10. `?mode=insight` 의 «한 번도 안 그려진» 상태 갈래 (#1639 · 분기 프로브 좌표) ──
#
# `dashboard.html:979`(`no_data`) · `:983`(`disabled`) 는 양쪽 팔 모두 미관측이었다.
# e2e 는 키가 비어 있어 **언제나 `no_api_key`**(:977)에서 사슬이 끝났고, 성공 캐시를
# 심은 #1662 는 첫 갈래에서 끝났다. 그래서 그 뒤의 세 갈래가 통째로 관측 밖이었다.
#
# 🔴 세 갈래를 여는 방법이 서로 다르다:
#   ① `disabled` — `INSIGHT_DISABLED=1`. 킬스위치는 **매 호출 `os.environ` 을 읽고**
#      (`feature_kill_switch.py`), e2e 서버는 **같은 프로세스의 스레드**라 시험이 켜면
#      다음 요청부터 먹는다. 키 검사보다 **앞**이라 키가 없어도 열린다.
#   ② `no_data` — 분석이 0건인 사용자. 신선한 «no_data 캐시» 를 심는 길은 **없다**:
#      `record_error` 가 error 를 `expires_at=now` 로 적어 절대 신선하지 않다. 앱이
#      못 내는 상태를 심는 것은 팔을 «연» 것이 아니다.
#   ③ `else`(load_failed) — 키는 있고 캐시는 비었고 호출은 실패. `?refresh=1` 로
#      캐시를 무효화하면 루프백(`127.0.0.1:1`)으로 나가 즉시 실패한다 →`api_error`.
#      이 방문 하나가 `:979` 와 `:983` 의 **거짓** 팔을 함께 연다.
#
# 🔴 ③ 은 `claude_api_calls` 에 **토큰 0** 행을 하나 남긴다(연결 자체가 실패하면 값이
#    갱신되지 않는다 — `dashboard_service.py` 의 `_tokens` 주석). 비용 KPI 의 값은
#    0.0 그대로이고 delta 는 이전 창이 비어 있어 여전히 None 이다.

_INSIGHT_STATE_KEY = {
    "disabled": "dashboard.insight.disabled",
    "no_data": "dashboard.insight.no_data",
    "no_api_key": "dashboard.insight.no_api_key",
}
_INSIGHT_FAILED_KEY = "dashboard.insight.load_failed"

_INSIGHT_STATUS_JS = r"""() => {
    const box = document.querySelector('.dash-insight-status');
    return {
        text: box ? box.innerText.trim() : null,
        shown: !!box && box.checkVisibility({opacityProperty: true, visibilityProperty: true}),
        grid: !!document.querySelector('.dash-insight-grid'),
    };
}"""


def _insight_texts(page, days):
    """화면이 쓰는 로케일 그대로 정본 문구를 뽑는다 — 언어를 손으로 적지 않는다."""
    from src.i18n.loader import get_text  # noqa: PLC0415

    locale = page.evaluate("() => document.documentElement.lang") or "ko"
    texts = {k: get_text(key, locale) for k, key in _INSIGHT_STATE_KEY.items()}
    texts["no_data"] = texts["no_data"].replace("{days}", str(days))
    # 🔴 `{% else %}` 는 상태 «이름» 을 문장에 끼워 넣는다. 연결이 실패하면 그 이름은
    #    `api_error` 다(`dashboard_service.py:1078-1080`). 이름까지 채워 **완전 일치**로
    #    비교한다 — 접두만 보면 감싸기를 못 가른다.
    texts["failed"] = get_text(_INSIGHT_FAILED_KEY, locale).replace("{status}", "api_error")
    assert all(texts.values()), f"정본 문구를 못 뽑았다 {texts} — 로케일 {locale!r}"
    assert "{" not in "".join(texts.values()), f"채우지 못한 자리표시자가 남았다 {texts}"
    assert len(set(texts.values())) == len(texts), f"정본 문구가 겹친다 {texts}"
    return texts


def _insight_state_failures(probe, want, texts) -> list[str]:
    r"""이 화면이 `want` 상태의 «팔» 을 실제로 그렸는가 — 어긋난 것들을 돌려준다.

    🔴 계기를 믿기 전에 뒤집는다(verify.md 4). 소스를 열기 전에 적은 두 목록:
      claimed = {그 상태의 **정본 문구**가 `.dash-insight-status` 안에 보이게 있다 ·
                 4카드 그리드는 없다 · 다른 상태의 문구는 없다}
      cheap   = {`?mode=insight` 가 200 으로 떴다 · 상태 상자가 하나 있다 · 그 안에 글자가
                 있다} — 오늘의 `no_api_key` 가 이미 전부 만족한다.
    - claimed\cheap(반드시 잡혀야) = **그 상태의** 정본 문구.
    - cheap\claimed(반드시 무시돼야) = 상태 상자의 존재 · 글자가 있다 · 200 이다.
    그래서 마지막에 **손대지 않은 평범한 방문**(키 없음·킬스위치 없음 = `no_api_key`)을
    같은 계기로 재고, 세 판정이 **전부** 어긋나야 통과한다.
    """
    bad: list[str] = []
    if not probe["shown"]:
        bad.append("`.dash-insight-status` 가 보이지 않는다 — 상태 갈래 자체가 안 그려졌다")
        return bad
    if probe["grid"]:
        bad.append("4카드 그리드가 함께 떴다 — 첫 갈래(success)로 갔다")
    text = (probe["text"] or "").strip()
    if text != texts[want]:
        why = ""
        if want != "failed" and texts[want] in text:
            why = (" — 그 문장이 **다른 문장 안에** 들어 있다. `{% else %}` 가 상태 이름을 "
                   "끼워 넣은 모습이다(서비스가 status 에 토큰 대신 문장을 넣으면 그 팔은 "
                   "죽은 채로 이 글자가 나온다)")
        bad.append(f"{want} 정본 문구와 «일치» 하지 않는다 {text[:70]!r}{why}")
    return bad


def _open_insight(page, base_url, theme):
    page.goto(f"{base_url}/dashboard?mode=insight")
    assert "localhost" in page.url, f"{page.url[:60]} 로 나갔다 — 남의 페이지를 잰다"
    apply_theme(page, theme)
    page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    page.wait_for_timeout(200)
    _reveal_all(page)


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_in_insight_status_states(
        seeded_page, base_url, seeded_analysis, empty_user, theme):
    """🔴 insight 의 «비활성 · 데이터 없음 · 불러오기 실패» 안내 글자가 AA 를 넘는가."""
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    texts = None

    def measure(where):
        _reveal_all(seeded_page)   # 감사를 돌리는 자리가 스스로 스크롤한다(첫 화면 아래도 잰다)
        total, bad = 0, []
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = seeded_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += res["bad"]
        assert total > 0, (
            f"[{theme}] {where} 에서 토큰 글자를 하나도 찾지 못했다 — "
            "재지 못한 것이지 통과한 것이 아니다")
        assert not bad, (
            f"[{theme}] {where} 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
            + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                          for b in bad[:10]))

    # ① disabled — 킬스위치. 키 검사보다 앞이라 키 없이도 열린다.
    prev = os.environ.get("INSIGHT_DISABLED")
    os.environ["INSIGHT_DISABLED"] = "1"
    try:
        _open_insight(seeded_page, base_url, theme)
        texts = _insight_texts(seeded_page, days=7)
        missing = _insight_state_failures(
            seeded_page.evaluate(_INSIGHT_STATUS_JS), "disabled", texts)
        assert not missing, f"[{theme}] disabled:\n  " + "\n  ".join(missing)
        measure("insight/disabled")
    finally:
        if prev is None:
            os.environ.pop("INSIGHT_DISABLED", None)
        else:
            os.environ["INSIGHT_DISABLED"] = prev

    # ② no_data — 리포도 분석도 없는 사용자. 캐시로는 위조할 수 없는 상태다.
    with insight_key_window(), acting_as(empty_user, login="e2e-empty"):
        _open_insight(seeded_page, base_url, theme)
        missing = _insight_state_failures(
            seeded_page.evaluate(_INSIGHT_STATUS_JS), "no_data", texts)
        assert not missing, f"[{theme}] no_data:\n  " + "\n  ".join(missing)
        measure("insight/no_data")

    # ③ load_failed — 키는 있고 캐시는 비웠고 호출은 루프백으로 나가 실패한다.
    with insight_key_window():
        seeded_page.goto(f"{base_url}/dashboard?mode=insight&refresh=1")
        # 캐시 미스면 페이지는 자리만 그리고 실패 상자는 조각 요청(루프백 호출 · SDK 재시도)이 끝난 뒤 들어온다(원장 #1706 안 C).
        # On a miss the page draws a placeholder; the failure box arrives when the fragment request settles.
        seeded_page.wait_for_function("() => !document.querySelector('#dashInsight[aria-busy]')", timeout=30000)
        apply_theme(seeded_page, theme)
        seeded_page.add_style_tag(
            content="*,*::before,*::after{transition:none !important}")
        seeded_page.wait_for_timeout(200)
        _reveal_all(seeded_page)
        missing = _insight_state_failures(
            seeded_page.evaluate(_INSIGHT_STATUS_JS), "failed", texts)
        assert not missing, f"[{theme}] load_failed:\n  " + "\n  ".join(missing)
        measure("insight/load_failed")

    # 🔴 반드시 «무시돼야» 하는 쪽 — 손대지 않은 평범한 방문은 `no_api_key` 다.
    _open_insight(seeded_page, base_url, theme)
    control = seeded_page.evaluate(_INSIGHT_STATUS_JS)
    assert not _insight_state_failures(control, "no_api_key", texts), (
        f"[{theme}] 평범한 방문이 `no_api_key` 가 아니다 {control['text']!r} — "
        "앞 창들이 되돌려지지 않았다(전역 상태 누수)")
    for want in ("disabled", "no_data", "failed"):
        assert _insight_state_failures(control, want, texts), (
            f"[{theme}] 손대지 않은 방문이 {want} 팔을 «그렸다» 고 판정됐다 — "
            "계기가 「상태 상자가 있으면 초록」으로 무너져 있다")


# ── E-11. 대시보드 delta 팔 (#1639 · dashboard.html 564·1036·1153·1155) ──────────
#
# 다섯 노드 전부 «부호» 를 묻는 elif 사슬이라 **양수 · 음수 · 정확히 0** 세 상태가 필요하다
# (뒤 elif 의 «거짓» 팔은 앞 조건이 모두 거짓일 때만 도달 = delta == 0). e2e 는 이전 창에
# 데이터가 없어 delta 가 **언제나 None** 이었고, 그래서 바깥 «비교 대상 없음» 만 그렸다.
#
# 🔴 점수 창은 `?days=N`, 비용 창은 **고정 30일** 이다(`_kpi_cost`). 한 시각으로 둘을
#    채울 수 없어 방문을 전부 `?days=30` 으로 한다 — 그러면 두 창이 겹친다
#    (Grok `01a09a74` 가 이 함정을 짚었다).
# 🔴 비용 카드의 클래스는 **뒤집혀 있다** — 비용이 오르면 `kpi__delta--down`(나쁨) 이다.
#    그래서 부호를 클래스가 아니라 **시드한 금액**과 대조한다.

_DELTA_ROW_JS = r"""() => Object.fromEntries(
    [...document.querySelectorAll('.repos-warning-item')].map(el => {
        const link = el.querySelector('.repos-warning-link');
        const score = el.querySelector('.repos-warning-score');
        const t = score ? score.innerText : '';
        return [link ? link.innerText.trim() : '?', {
            up: t.includes('▲'), down: t.includes('▼'), text: t.trim(),
            shown: !!score && score.checkVisibility(
                {opacityProperty: true, visibilityProperty: true}),
        }];
    }))"""

_DELTA_KPI_JS = r"""(labels) => Object.fromEntries(labels.map(([key, label]) => {
    const card = [...document.querySelectorAll('.kpi')].find(
        // 🔴 라벨은 CSS 로 대문자 변환된다 — innerText 는 «그려진» 글자를 준다.
        c => (c.querySelector('.kpi__label')?.innerText || '')
               .toLowerCase().includes(label.toLowerCase()));
    const d = card ? card.querySelector('.kpi__delta') : null;
    return [key, {
        card: !!card,
        delta: d ? {
            cls: [...d.classList].filter(c => c.startsWith('kpi__delta--')),
            text: d.innerText.trim(),
            shown: d.checkVisibility({opacityProperty: true, visibilityProperty: true}),
        } : null,
    }];
}))"""


def _signs(values) -> set[int]:
    return {0 if v == 0 else (1 if v > 0 else -1) for v in values}


# 🔴 시드가 «세 부호» 를 실제로 만드는지부터 못박는다. 아래 판정은 기대값을 **시드에서
#    파생**하므로, 시드만 바꾸면 기대값이 따라 움직여 조용히 공허해진다 — 실측(뮤테이션):
#    `up` 리포를 (20,40)→(40,20) 으로 뒤집어도, `flat` 을 (35,35)→(35,36) 으로 바꿔도,
#    비용의 이전 창을 0 으로 만들어도 전부 초록이었다. 이 네 줄이 그 셋을 red 로 만든다.
assert _signs(expected_score_delta("mixed", s) for s in DELTA_REPO_SCORES["mixed"]) == {1, -1, 0}, (
    "mixed 의 리포 delta 가 «양수·음수·정확히 0» 을 다 덮지 않는다 — `:564` 의 네 팔이 "
    "한 화면에서 다 열리려면 셋이 다 있어야 한다")
assert (expected_avg_delta("mixed") or 0) < 0, (
    f"mixed 의 전역 평균 delta 가 {expected_avg_delta('mixed')} — `:1036` 의 «참» 팔은 "
    "음수여야 열린다")
assert expected_avg_delta("up") == 0, (
    f"up 의 전역 평균 delta 가 {expected_avg_delta('up')} — `:1036` 의 «거짓» 팔은 "
    "**정확히 0** 일 때만 도달한다(양수면 앞 `:1034` 에서 멈춘다)")
assert expected_avg_delta("down") is None, (
    "down 은 분석이 없어야 «비교 대상 없음» 갈래를 함께 확인할 수 있다")
assert _signs(expected_cost_delta(k) for k in DELTA_USERS) == {1, -1, 0}, (
    "비용 delta 가 «양수·음수·정확히 0» 을 다 덮지 않는다 — `:1153`·`:1155` 의 네 팔이 "
    "다 열리지 않는다")


def _delta_row_failures(rows, kind) -> list[str]:
    r"""`?mode=repos` 의 경고 리포 행들이 **시드한 부호대로** 그려졌는가.

    🔴 계기를 믿기 전에 뒤집는다(verify.md 4). 소스를 열기 전에 적은 두 목록:
      claimed = {리포마다 **그 리포의** 방향 표시(▲ / ▼ / 없음)와 **시드한 절대값**이
                 같은 행에 보이게 있다}
      cheap   = {`?mode=repos` 가 200 으로 떴다 · 경고 리포 행이 있다 · 어떤 화살표가
                 어딘가 있다 · 점수 숫자가 있다}
    - claimed\cheap(반드시 잡혀야) = **리포별로** 옳은 방향 + 시드가 정하는 절대값.
    - cheap\claimed(반드시 무시돼야) = 행의 존재 · 화살표의 존재 · 숫자의 존재.
    그래서 방향을 «어딘가 ▲ 가 있다» 로 세지 않고 **행 단위로** 맞춘다. 세 행이 한 화면에
    같이 있어 서로가 서로의 대조군이다(▲ 행과 ▼ 행과 표시 없는 행).

    🔴 **여기 못 가르는 것이 하나 있다**(Grok `01a09a8b`). 삼항을 `{% if r.score_delta %}`
       처럼 «0 이 아닐 때만» 로 감싸면 `:564:2` 의 **거짓** 팔(= delta 가 정확히 0)은 아예
       평가되지 않는데, 화면은 **완전히 같다** — 0 일 때 화살표가 없는 것도, 그 옆의 `0`
       이 사슬 «밖» 에서 찍히는 것도 그대로다. DOM 으로 그 둘을 가르는 방법은 없다.
       「그 노드가 돌았는가」의 심판은 **분기 프로브**(`e2e/branchprobe.py`)다. 이 시험의 몫은
       그 세 상태를 **계속 도달 가능하게** 두고 거기 글자의 대비를 재는 것이다.
    """
    bad: list[str] = []
    for suffix in DELTA_REPO_SCORES[kind]:
        name = delta_repo_name(kind, suffix)
        row = rows.get(name)
        if row is None:
            bad.append(f"{name} 행이 경고 리포 목록에 없다 (본 행: {sorted(rows)})")
            continue
        if not row["shown"]:
            bad.append(f"{name} 행의 점수 칸이 보이지 않는다")
        want = expected_score_delta(kind, suffix)
        up, down = want > 0, want < 0
        if (row["up"], row["down"]) != (up, down):
            bad.append(f"{name}: 방향 표시가 다르다 (▲={row['up']} ▼={row['down']}, "
                       f"시드 delta={want}) — `:564` 의 삼항이 그 부호로 돌지 않았다")
        if f"{abs(want):g}" not in row["text"].replace(".0", ""):
            bad.append(f"{name}: 변화량 {abs(want):g} 가 행에 없다 {row['text']!r}")
    return bad


def _delta_kpi_failures(cards, kind, texts) -> list[str]:
    r"""KPI 카드의 delta 가 **시드가 정하는 부호·수치**로 그려졌는가.

    claimed = {평균점수 카드와 비용 카드 각각이 시드가 정하는 부호의 클래스와 금액을 낸다}
    cheap   = {KPI 카드가 있다 · delta 줄이 하나 있다}
    - claimed\cheap = 부호별 클래스 + **시드한 금액 문자열**.
    - cheap\claimed = 카드/줄의 존재.
    🔴 비용 카드의 클래스는 뒤집혀 있다(오르면 `--down`). 그래서 금액까지 함께 본다.
    """
    bad: list[str] = []
    want_avg, want_cost = expected_avg_delta(kind), expected_cost_delta(kind)
    for key, want, inverted in (("avg", want_avg, False), ("cost", want_cost, True)):
        slot = cards.get(key) or {"card": False, "delta": None}
        if not slot["card"]:
            # 🔴 «카드가 없다» 와 «delta 줄이 없다» 는 다른 병이다 — 뭉뚱그리면 모드가
            #    엉뚱한 곳으로 갔을 때 «이전 창이 비었다» 로 오진한다(실측으로 겪었다).
            bad.append(f"{key}: KPI 카드 자체가 화면에 없다 — overview 모드가 아니다")
            continue
        card = slot["delta"]
        if want is None:
            # 🔴 delta 가 None 이어도 줄은 **뜬다** — 바깥 else 가 «비교 대상 없음» 을
            #    같은 `--flat` 클래스로 그린다(`dashboard.html:1042`). 「줄이 없어야
            #    한다」로 적었다가 틀렸다. 그래서 그 **문구**로 가른다.
            if card is None:
                bad.append(f"{key}: «비교 대상 없음» 줄조차 없다 — 카드 구조가 바뀌었다")
            elif texts["no_comparison"] not in card["text"]:
                bad.append(f"{key}: 비교 대상이 없어야 하는데 {card['text']!r} 가 떴다")
            continue
        if card is None:
            bad.append(f"{key}: delta 줄이 없다 — 이전 창이 비어 바깥 else 로 갔다")
            continue
        if not card["shown"]:
            bad.append(f"{key}: delta 줄이 보이지 않는다")
        if want > 0:
            mod = "kpi__delta--down" if inverted else "kpi__delta--up"
        elif want < 0:
            mod = "kpi__delta--up" if inverted else "kpi__delta--down"
        else:
            mod = "kpi__delta--flat"
        if mod not in card["cls"]:
            bad.append(f"{key}: 클래스가 {card['cls']} — 시드 delta={want} 면 {mod} 여야 한다")
        if want == 0:
            if texts["no_change"] not in card["text"]:
                bad.append(f"{key}: «변화 없음» 문구가 없다 {card['text']!r}")
            if texts["no_comparison"] in card["text"]:
                bad.append(f"{key}: «비교 대상 없음» 이 떴다 — 이전 창이 비었다는 뜻이고 "
                           "그것은 «정확히 0» 이 아니다(둘 다 `--flat` 이라 클래스로는 "
                           "못 가른다)")
        else:
            shown = f"{abs(want):.4f}" if key == "cost" else f"{abs(want):g}"
            if shown not in card["text"]:
                bad.append(f"{key}: 시드가 정하는 값 {shown} 이 줄에 없다 {card['text']!r}")
    return bad


def _delta_texts(page):
    from src.i18n.loader import get_text  # noqa: PLC0415

    locale = page.evaluate("() => document.documentElement.lang") or "ko"
    out = {"no_change": get_text("dashboard.delta.no_change", locale),
           "no_comparison": get_text("dashboard.delta.no_comparison", locale),
           "avg_label": get_text("dashboard.kpi.avg_score", locale),
           "cost_label": get_text("dashboard.kpi.monthly_cost", locale)}
    assert all(out.values()), f"정본 문구를 못 뽑았다 {out} — 로케일 {locale!r}"
    # 🔴 «변화 없음» 과 «비교 대상 없음» 이 서로를 포함하면 위의 가름이 공허해진다.
    assert out["no_change"] not in out["no_comparison"], out
    assert out["no_comparison"] not in out["no_change"], out
    return out


def _kpi_cards(page, texts):
    return page.evaluate(_DELTA_KPI_JS,
                         [["avg", texts["avg_label"]], ["cost", texts["cost_label"]]])


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_on_dashboard_delta_arms(
        seeded_page, base_url, delta_users, theme):
    """🔴 «올랐다 · 내렸다 · 그대로» 세 표시의 글자가 4테마에서 AA 를 넘는가."""
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)

    def visit(kind, mode):
        # 🔴 모드를 **언제나** 적는다 — 대시보드는 앞 방문의 모드를 localStorage 에
        #    남기고, `?mode=` 가 없으면 그것을 따라간다. 「그냥 /dashboard」 로 열면
        #    앞의 `repos` 가 따라와 KPI 카드가 아예 없는 화면을 재게 된다(실측).
        seeded_page.goto(f"{base_url}/dashboard?days={DELTA_DAYS}&mode={mode}")
        assert "localhost" in seeded_page.url, (
            f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
        apply_theme(seeded_page, theme)
        seeded_page.add_style_tag(
            content="*,*::before,*::after{transition:none !important}")
        seeded_page.wait_for_timeout(200)
        _reveal_all(seeded_page)

    def measure(where):
        _reveal_all(seeded_page)
        total, bad = 0, []
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = seeded_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += res["bad"]
        assert total > 0, (
            f"[{theme}] {where} 에서 토큰 글자를 하나도 찾지 못했다 — "
            "재지 못한 것이지 통과한 것이 아니다")
        assert not bad, (
            f"[{theme}] {where} 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
            + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                          for b in bad[:10]))

    # ① mixed 의 `?mode=repos` — ▲ · ▼ · 표시 없음이 **한 화면에** 같이 있다.
    with acting_as(delta_users["mixed"], login="e2e-delta-mixed"):
        visit("mixed", "repos")
        missing = _delta_row_failures(seeded_page.evaluate(_DELTA_ROW_JS), "mixed")
        assert not missing, f"[{theme}] repos 모드:\n  " + "\n  ".join(missing)
        measure("delta/repos")

        # ② 같은 사용자의 KPI — 평균은 내렸고(음수) 비용은 그대로(정확히 0).
        visit("mixed", "overview")
        texts = _delta_texts(seeded_page)
        missing = _delta_kpi_failures(_kpi_cards(seeded_page, texts), "mixed", texts)
        assert not missing, f"[{theme}] mixed KPI:\n  " + "\n  ".join(missing)
        measure("delta/kpi-mixed")

    # ③ up — 평균은 정확히 0, 비용은 올랐다.
    with acting_as(delta_users["up"], login="e2e-delta-up"):
        visit("up", "overview")
        missing = _delta_kpi_failures(_kpi_cards(seeded_page, texts), "up", texts)
        assert not missing, f"[{theme}] up KPI:\n  " + "\n  ".join(missing)
        measure("delta/kpi-up")

    # ④ down — 비용이 내렸다(평균은 분석이 없어 비교 대상 자체가 없다).
    with acting_as(delta_users["down"], login="e2e-delta-down"):
        visit("down", "overview")
        missing = _delta_kpi_failures(_kpi_cards(seeded_page, texts), "down", texts)
        assert not missing, f"[{theme}] down KPI:\n  " + "\n  ".join(missing)
        measure("delta/kpi-down")

    # 🔴 반드시 «무시돼야» 하는 쪽 — 손대지 않은 사용자 1 은 이 부호들을 갖지 않는다.
    visit("user1", "overview")
    control = _kpi_cards(seeded_page, texts)
    for kind in DELTA_USERS:
        assert _delta_kpi_failures(control, kind, texts), (
            f"[{theme}] 손대지 않은 사용자 1 의 KPI 가 {kind} 의 부호를 «그렸다» 고 "
            "판정됐다 — 계기가 「delta 줄이 있으면 초록」으로 무너져 있다")


# ── E-12. 점수 정합도 표 + 랜딩 오류 배너 (#1639 · 남은 «전무» 노드) ────────────

_CALIB_ROW_JS = r"""() => {
    const rows = [...document.querySelectorAll('.cal-bar')].map(b => b.closest('tbody tr'))
        .filter(Boolean);
    return rows.map(tr => {
        const td = [...tr.children].map(c => c.innerText.trim());
        return {cells: td, shown: tr.checkVisibility(
            {opacityProperty: true, visibilityProperty: true})};
    });
}"""


def _calibration_failures(rows, expected) -> list[str]:
    r"""정합도 표가 **시드한 구간만** 그렸는가.

    🔴 계기를 믿기 전에 뒤집는다(verify.md 4). 소스를 열기 전에 적은 두 목록:
      claimed = {시드한 구간이 **그 건수·비율 그대로** 한 줄씩 · 시드 안 한 구간은 **없음**}
      cheap   = {`/` 가 200 으로 떴다 · 표가 있다 · 줄이 하나 이상 있다}
    - claimed\cheap(반드시 잡혀야) = 구간 «집합» 이 정확히 일치 + 시드가 정하는 건수·비율.
    - cheap\claimed(반드시 무시돼야) = 표의 존재 · 줄의 존재.
    빈 구간이 함께 그려지면 red 다 — 「줄이 있으면 초록」과 갈라지는 지점이다.

    🔴 **여기 못 가르는 것이 하나 있다**(Grok `01a09aeb`). 라우트에서 빈 구간을 **미리
       걸러내면**(`{k: v for k, v in calibration.items() if v["count"] > 0}`) 루프가 빈
       구간을 아예 안 보므로 `:366` 의 «거짓» 팔이 돌지 않는데, 화면은 **완전히 같다** —
       그 팔은 원래 아무것도 안 그리기 때문이다. 「아무것도 안 그리는 팔」은 DOM 으로
       판정할 수 없다(#1671 의 `:564:2` 와 같은 모양이다). 그 심판은 **분기 프로브**
       (`e2e/branchprobe.py`)다.
    """
    bad: list[str] = []
    seen = {}
    for row in rows:
        if not row["shown"]:
            bad.append(f"정합도 줄이 보이지 않는다 {row['cells']}")
        if len(row["cells"]) < 3:
            bad.append(f"정합도 줄의 칸이 {len(row['cells'])}개 {row['cells']}")
            continue
        seen[row["cells"][0]] = (row["cells"][1], row["cells"][2])
    if set(seen) != set(expected):
        bad.append(f"그려진 구간이 {sorted(seen)} — 시드는 {sorted(expected)} 다. "
                   "빈 구간이 함께 떴다면 `:366` 의 «참» 팔이 조건 없이 도는 것이다")
        return bad
    for name, want in expected.items():
        count_txt, ratio_txt = seen[name]
        if count_txt != str(want["count"]):
            bad.append(f"{name}: 건수가 {count_txt!r} — 시드는 {want['count']}")
        want_ratio = f"{want['up_ratio'] * 100:.1f}%"
        if ratio_txt != want_ratio:
            bad.append(f"{name}: 비율이 {ratio_txt!r} — 시드는 {want_ratio}")
    return bad


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_in_calibration_table(
        seeded_page, base_url, calibration_feedback, theme):
    """🔴 점수 정합도 표의 글자가 AA 를 넘는가 — 값이 **있을 때**의 화면이다."""
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}/")
    assert "localhost" in seeded_page.url, (
        f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
    apply_theme(seeded_page, theme)
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    seeded_page.wait_for_timeout(200)
    _reveal_all(seeded_page)

    missing = _calibration_failures(seeded_page.evaluate(_CALIB_ROW_JS),
                                    calibration_feedback)
    assert not missing, f"[{theme}] 정합도 표:\n  " + "\n  ".join(missing)

    total, bad = 0, []
    for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                      (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
        res = seeded_page.evaluate(js)
        assert not res.get("error"), res.get("error")
        total += sum(res["seen"][n] for n in names)
        bad += res["bad"]
    _assert_body_contributed(seeded_page, axis=theme, where="overview/calibration",
                             selector="body *",
                             colors=["--text-2", "--text-3", "--accent-text"])
    assert total > 0, (
        f"[{theme}] 정합도 화면에서 토큰 글자를 하나도 찾지 못했다 — "
        "재지 못한 것이지 통과한 것이 아니다")
    assert not bad, (
        f"[{theme}] 정합도 화면 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
        + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                      for b in bad[:10]))


# ── 랜딩(비로그인)의 OAuth 오류 배너 두 갈래 (landing.html:432) ────────────────
#
# 🔴 라우트는 `?error=` 를 허용 목록(`oauth_failed` · `auth_failed`)으로 거른다.
#    `oauth_failed` 는 전용 문구, 나머지는 일반 문구다. e2e 는 오류 파라미터를
#    한 번도 붙인 적이 없어 배너 자체가 미관측이었다.
_LANDING_ERROR_KEY = {"oauth_failed": "landing.error_oauth_failed",
                      "auth_failed": "landing.error_generic"}

_LANDING_BANNER_JS = r"""() => {
    const b = document.querySelector('.auth-error-banner');
    return b ? {text: b.innerText.trim(), shown: b.checkVisibility(
        {opacityProperty: true, visibilityProperty: true})} : null;
}"""


def _landing_texts(page):
    from src.i18n.loader import get_text  # noqa: PLC0415

    locale = page.evaluate("() => document.documentElement.lang") or "ko"
    out = {k: get_text(key, locale) for k, key in _LANDING_ERROR_KEY.items()}
    assert all(out.values()), f"정본 문구를 못 뽑았다 {out} — 로케일 {locale!r}"
    assert out["oauth_failed"] not in out["auth_failed"], out
    assert out["auth_failed"] not in out["oauth_failed"], out
    return out


def _landing_banner_failures(probe, want, texts) -> list[str]:
    r"""배너가 **그 갈래의** 문구를 냈는가.

    claimed = {그 오류의 정본 문구가 배너 «안» 에 보이게} · cheap = {랜딩이 떴다 · 배너가 있다}.
    - claimed\cheap(반드시 잡혀야) = 그 갈래 전용 문구.
    - cheap\claimed(반드시 무시돼야) = 배너의 존재 · 랜딩이 200 이다.
    """
    if probe is None:
        return ["오류 배너가 없다 — `?error=` 가 허용 목록에서 걸러졌거나 랜딩이 아니다"]
    bad: list[str] = []
    if not probe["shown"]:
        bad.append("오류 배너가 보이지 않는다")
    if texts[want] not in probe["text"]:
        bad.append(f"{want} 문구가 배너에 없다 {probe['text'][:70]!r}")
    other = next(k for k in _LANDING_ERROR_KEY if k != want)
    if texts[other] in probe["text"]:
        bad.append(f"{other} 문구가 함께 떴다 — 두 갈래가 갈라지지 않는다")
    return bad


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_on_landing_error_banner(anonymous_page, base_url, theme):
    """🔴 비로그인 랜딩의 OAuth 오류 배너 두 갈래 글자가 AA 를 넘는가."""
    anonymous_page.set_viewport_size(_WIDE_VIEWPORT)
    texts = None
    for want in _LANDING_ERROR_KEY:
        anonymous_page.goto(f"{base_url}/?error={want}")
        assert "localhost" in anonymous_page.url, (
            f"{anonymous_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
        apply_theme(anonymous_page, theme)
        anonymous_page.add_style_tag(
            content="*,*::before,*::after{transition:none !important}")
        anonymous_page.wait_for_timeout(200)
        _reveal_all(anonymous_page)
        texts = texts or _landing_texts(anonymous_page)
        missing = _landing_banner_failures(
            anonymous_page.evaluate(_LANDING_BANNER_JS), want, texts)
        assert not missing, f"[{theme}] {want}:\n  " + "\n  ".join(missing)

        total, bad = 0, []
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = anonymous_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += res["bad"]
        assert total > 0, (
            f"[{theme}] 랜딩({want})에서 토큰 글자를 하나도 찾지 못했다 — "
            "재지 못한 것이지 통과한 것이 아니다")
        assert not bad, (
            f"[{theme}] 랜딩({want}) 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
            + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                          for b in bad[:10]))

    # 🔴 반드시 «무시돼야» 하는 쪽 — 오류 파라미터가 없으면 배너 자체가 없다.
    anonymous_page.goto(f"{base_url}/")
    apply_theme(anonymous_page, theme)
    _reveal_all(anonymous_page)
    control = anonymous_page.evaluate(_LANDING_BANNER_JS)
    for want in _LANDING_ERROR_KEY:
        assert _landing_banner_failures(control, want, texts), (
            f"[{theme}] 오류 없는 랜딩이 {want} 배너를 «그렸다» 고 판정됐다 — "
            "계기가 「랜딩이 뜨면 초록」으로 무너져 있다")

# ── E-13. 리포 인사이트의 «한 번도 안 그려진» 팔 (#1639 · repo_insights.html) ────
#
# `:72`(`kpi.score_delta > 0`) · `:74`(`< 0`) · `:266`(`s.count > 1`) 이 남아 있었다.
# 앞의 둘은 delta 리포 셋(+20 · −30 · 정확히 0)이 그대로 열어준다 — 리포 페이지의
# `repo_kpi` 는 대시보드와 같은 헬퍼다. `:266` 은 **같은 제안이 두 번 이상** 나와야
# 열리는데, `repo_ai_suggestions` 는 **30일 창만** 보므로 현재 창에 분석이 둘 필요하다.


_RI_PROBE_JS = r"""() => {
    const shown = el => el.checkVisibility(
        {opacityProperty: true, visibilityProperty: true});
    const badge = sel => {
        const el = document.querySelector(sel);
        return el && shown(el) ? el.innerText.trim() : null;
    };
    return {
        up: badge('.ri-delta-up'),
        down: badge('.ri-delta-down'),
        suggestions: [...document.querySelectorAll('.ri-suggestion-item')]
            .filter(shown).map(li => ({
                text: (li.querySelector('.ri-suggestion-text') || {}).innerText || '',
                count: (li.querySelector('.ri-suggestion-count') || {}).innerText || null,
            })),
    };
}"""


def _ri_failures(probe, suffix) -> list[str]:
    r"""리포 인사이트가 **시드한 부호와 건수** 를 그렸는가.

    🔴 계기를 믿기 전에 뒤집는다(verify.md 4). 소스를 열기 전에 적은 두 목록:
      claimed = {그 리포의 부호에 맞는 배지 하나(↑ / ↓ / 없음)와 **시드한 변화량** ·
                 제안 목록에 «2회» 뱃지가 붙은 항목과 안 붙은 항목이 **함께**}
      cheap   = {인사이트 페이지가 200 으로 떴다 · 배지가 어딘가 있다 · 제안 줄이 있다}
    - claimed\cheap(반드시 잡혀야) = 부호별 배지의 **유무 조합** + 시드한 변화량 +
      건수 뱃지가 붙은 항목의 **집합**.
    - cheap\claimed(반드시 무시돼야) = 배지의 존재 · 제안 줄의 존재.
    세 리포가 서로의 대조군이다(↑ 리포 · ↓ 리포 · 배지 없는 리포).

    🔴 «건수 뱃지가 없는 항목» 은 `:266` 의 거짓 팔이지만, 그 팔은 아무것도 그리지 않는다 —
       `{% if %}` 를 지우고 뱃지를 늘 그려도 «있는 쪽» 만 보는 판정은 못 잡는다. 그래서
       **붙은 집합과 안 붙은 집합을 둘 다** 시드와 맞춘다. 그래도 「루프 밖에서 걸러내는」
       구현과는 못 가른다 — 그 심판은 분기 프로브(`e2e/branchprobe.py`)다(#1671 `:564:2` 와
       같은 모양).
    """
    bad: list[str] = []
    want = expected_score_delta("mixed", suffix)
    if want > 0:
        if probe["up"] is None or probe["down"] is not None:
            bad.append(f"↑ 배지가 없거나 ↓ 가 함께 떴다 up={probe['up']!r} "
                       f"down={probe['down']!r} — 시드 delta={want}")
        elif f"{abs(want):g}" not in probe["up"]:
            bad.append(f"↑ 배지에 변화량 {abs(want):g} 가 없다 {probe['up']!r}")
    elif want < 0:
        if probe["down"] is None or probe["up"] is not None:
            bad.append(f"↓ 배지가 없거나 ↑ 가 함께 떴다 up={probe['up']!r} "
                       f"down={probe['down']!r} — 시드 delta={want}")
        elif f"{abs(want):g}" not in probe["down"]:
            bad.append(f"↓ 배지에 변화량 {abs(want):g} 가 없다 {probe['down']!r}")
    elif probe["up"] is not None or probe["down"] is not None:
        bad.append(f"delta 가 정확히 0 인데 배지가 떴다 up={probe['up']!r} "
                   f"down={probe['down']!r}")

    seen_all = {s["text"].strip() for s in probe["suggestions"]}
    seen_badged = {s["text"].strip() for s in probe["suggestions"] if s["count"]}
    want_all = set(DELTA_SUGGESTION_COUNTS)
    want_badged = {t for t, n in DELTA_SUGGESTION_COUNTS.items() if n > 1}
    if seen_all != want_all:
        bad.append(f"제안 목록이 {sorted(seen_all)} — 시드는 {sorted(want_all)}")
    elif seen_badged != want_badged:
        bad.append(f"건수 뱃지가 붙은 제안이 {sorted(seen_badged)} — 시드는 "
                   f"{sorted(want_badged)}. 붙지 않아야 할 항목에 붙었다면 `:266` 이 "
                   "조건 없이 도는 것이다")
    return bad


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_on_repo_insights_deltas(
        seeded_page, base_url, delta_users, theme):
    """🔴 리포 인사이트의 ↑ / ↓ / 없음 배지와 제안 건수 뱃지 글자가 AA 를 넘는가."""
    from urllib.parse import quote  # noqa: PLC0415

    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    with acting_as(delta_users["mixed"], login="e2e-delta-mixed"):
        for suffix in sorted(DELTA_REPO_SCORES["mixed"]):
            name = delta_repo_name("mixed", suffix)
            seeded_page.goto(f"{base_url}/repos/{quote(name, safe='')}/insights")
            assert "localhost" in seeded_page.url, (
                f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
            apply_theme(seeded_page, theme)
            seeded_page.add_style_tag(
                content="*,*::before,*::after{transition:none !important}")
            seeded_page.wait_for_timeout(200)
            _reveal_all(seeded_page)

            missing = _ri_failures(seeded_page.evaluate(_RI_PROBE_JS), suffix)
            assert not missing, f"[{theme}] {name}:\n  " + "\n  ".join(missing)

            total, bad = 0, []
            for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                              (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
                res = seeded_page.evaluate(js)
                assert not res.get("error"), res.get("error")
                total += sum(res["seen"][n] for n in names)
                bad += res["bad"]
            _assert_body_contributed(seeded_page, axis=theme, where=f"insights:{suffix}",
                                     selector="body *",
                                     colors=["--text-2", "--text-3", "--accent-text"])
            assert total > 0, (
                f"[{theme}] {name} 에서 토큰 글자를 하나도 찾지 못했다 — "
                "재지 못한 것이지 통과한 것이 아니다")
            assert not bad, (
                f"[{theme}] {name} 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
                + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                              for b in bad[:10]))


# ── E-14. RLS 감사의 «FORCE 는 걸렸는데 접속이 우회» 경고 (#1639 마지막 노드) ──
#
# `admin_rls_audit.html:37` 은 양쪽 팔 모두 미관측이었다. SQLite 에서는
# `_measure_force_applied` 가 False 라 **앞 갈래(`{% if not summary.force_applied %}`)가
# 늘 잡고**, 그 `elif` 는 평가조차 되지 않는다. 두 실측 함수를 이 시험 동안만 True 로
# 돌려 그 화면을 띄운다 — 실 PG 에서 실재하는 상태이고(pg 잡의 0041 왕복 시험이 두 값을
# 이미 실측한다) e2e 가 못 여는 이유는 방언 격차뿐이다.

_RLS_CARD_KEY = {"bypass": "admin.rls_audit.bypass_warning_title",
                 "force": "admin.rls_audit.force_warning_title"}

_RLS_CARD_JS = r"""() => [...document.querySelectorAll('.admin-info-card')]
    .filter(el => el.checkVisibility({opacityProperty: true, visibilityProperty: true}))
    .map(el => el.innerText.trim())"""


def _rls_texts(page):
    from src.i18n.loader import get_text  # noqa: PLC0415

    locale = page.evaluate("() => document.documentElement.lang") or "ko"
    out = {k: get_text(key, locale) for k, key in _RLS_CARD_KEY.items()}
    assert all(out.values()), f"정본 문구를 못 뽑았다 {out} — 로케일 {locale!r}"
    assert out["bypass"] not in out["force"] and out["force"] not in out["bypass"], out
    return out


def _rls_card_failures(cards, want, texts) -> list[str]:
    r"""그 경고 카드가 **그 갈래로** 떴는가.

    claimed = {`want` 쪽 제목이 보이는 카드 안에 있고, 다른 쪽 제목은 **없다**}
    cheap   = {`/admin/rls-audit` 가 200 으로 떴다 · 안내 카드가 하나 있다}
    - claimed\cheap(반드시 잡혀야) = 그 갈래 **전용** 제목.
    - cheap\claimed(반드시 무시돼야) = 카드의 존재 · 페이지가 떴다.
    두 갈래가 배타라서 서로가 서로의 대조군이다 — 창 밖에서는 정확히 반대가 나와야 한다.
    """
    joined = "\n".join(cards)
    other = next(k for k in _RLS_CARD_KEY if k != want)
    bad: list[str] = []
    if texts[want] not in joined:
        bad.append(f"{want} 경고 카드가 없다 (본 카드 {len(cards)}개)")
    if texts[other] in joined:
        bad.append(f"{other} 경고가 함께 떴다 — 두 갈래는 배타여야 한다")
    return bad


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_on_rls_bypass_warning(admin_page, base_url, theme):
    """🔴 «FORCE 는 걸렸는데 접속이 RLS 를 우회» 경고 카드 글자가 AA 를 넘는가."""
    from src.services import saas_service  # noqa: PLC0415

    admin_page.set_viewport_size(_WIDE_VIEWPORT)
    # 🔴 창이 끝난 뒤 **둘 다** 제자리인지 신원으로 확인한다. 화면만 보면 `force` 복원만
    #    증명된다 — `force` 가 거짓이면 앞 갈래가 잡아 `bypasses` 누수는 안 보인다
    #    (Grok `01a09d62`).
    before = (saas_service._measure_force_applied,
              saas_service._measure_connection_bypasses_rls)

    def visit():
        admin_page.goto(f"{base_url}/admin/rls-audit")
        assert "localhost" in admin_page.url, (
            f"{admin_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
        apply_theme(admin_page, theme)
        admin_page.add_style_tag(
            content="*,*::before,*::after{transition:none !important}")
        admin_page.wait_for_timeout(200)
        _reveal_all(admin_page)

    with rls_catalog_double():
        visit()
        texts = _rls_texts(admin_page)
        missing = _rls_card_failures(admin_page.evaluate(_RLS_CARD_JS), "bypass", texts)
        assert not missing, f"[{theme}] 우회 경고:\n  " + "\n  ".join(missing)

        total, bad = 0, []
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = admin_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += res["bad"]
        assert total > 0, (
            f"[{theme}] 우회 경고 화면에서 토큰 글자를 하나도 찾지 못했다 — "
            "재지 못한 것이지 통과한 것이 아니다")
        assert not bad, (
            f"[{theme}] 우회 경고 화면 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
            + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                          for b in bad[:10]))

    # ② FORCE 도 걸렸고 우회도 아닌 **건강한** 상태 — 경고가 **둘 다** 없어야 한다.
    #    이것이 `:37` 의 «거짓» 팔이다(앞 갈래가 거짓이라 그 elif 가 평가된다).
    with rls_catalog_double(bypasses=False):
        visit()
        cards = "\n".join(admin_page.evaluate(_RLS_CARD_JS))
        stray = [k for k, v in texts.items() if v in cards]
        assert not stray, (
            f"[{theme}] 건강한 상태인데 경고가 떴다 {stray} — FORCE 가 걸렸고 접속도 "
            "우회하지 않으면 두 카드 다 없어야 한다")

    # ③ FORCE 는 안 걸렸는데 접속은 우회 — 두 경고가 **배타** 임을 재는 유일한 조합이다.
    #    `elif` 가 형제 `if` 로 바뀌면 여기서 둘 다 떠서 red 가 된다.
    with rls_catalog_double(force=False, bypasses=True):
        visit()
        missing = _rls_card_failures(admin_page.evaluate(_RLS_CARD_JS), "force", texts)
        assert not missing, (
            f"[{theme}] FORCE 미설정 + 우회 상태:\n  " + "\n  ".join(missing)
            + "\n  (두 경고는 배타여야 한다 — 앞 갈래가 잡으면 뒤 elif 는 안 그린다)")

    # ④ 정책이 «빠진» 테이블이 한 줄 — 요약의 미적용 뱃지와 그 행의 «미적용» 뱃지.
    #    운영 상수로는 안 나오지만 템플릿이 표시하려고 쓴 상태다(단위 렌더 시험이 먹인다).
    with rls_catalog_double(matrix_missing=True):
        visit()
        res = admin_page.evaluate("""() => ({
            danger: [...document.querySelectorAll('.badge--danger')]
                .filter(el => el.checkVisibility(
                    {opacityProperty: true, visibilityProperty: true}))
                .map(el => el.innerText.trim()),
            rows: document.querySelectorAll('tbody tr').length,
        })""")
        assert len(res["danger"]) == 2, (
            f"[{theme}] 위험 뱃지가 {res['danger']} — 요약의 «미적용 N건» 하나와 그 행의 "
            "«미적용» 하나, 정확히 둘이어야 한다(대역이 한 줄만 바꾼다)")
        assert res["rows"] >= 13, f"[{theme}] 매트릭스 행이 {res['rows']}개 — 13 이상이어야"

    # 🔴 반드시 «무시돼야» 하는 쪽 — 창 밖에서는 정확히 반대 카드가 떠야 한다.
    visit()
    control = admin_page.evaluate(_RLS_CARD_JS)
    assert not _rls_card_failures(control, "force", texts), (
        f"[{theme}] 창 밖인데 FORCE 미설정 경고가 아니다 — 대역이 안 풀렸다(전역 상태 누수)")
    assert _rls_card_failures(control, "bypass", texts), (
        f"[{theme}] 창 밖인데 우회 경고를 «그렸다» 고 판정됐다 — "
        "계기가 「카드가 있으면 초록」으로 무너져 있다")
    assert not admin_page.evaluate(
        "() => [...document.querySelectorAll('.badge--danger')].length"), (
        f"[{theme}] 창 밖인데 위험 뱃지가 남았다 — 매트릭스 대역이 안 풀렸다")
    assert (saas_service._measure_force_applied,
            saas_service._measure_connection_bypasses_rls) == before, (
        f"[{theme}] 카탈로그 대역이 창 밖으로 샜다 — 뒤 시험들이 «PG 인 척하는» 앱을 "
        "재게 된다")

# ── E-15. 쿼리 파라미터만으로 열리는 팔 (#1639 · 부류 A) ────────────────────
#
# 남은 «한쪽 팔만 미관측» 을 부류로 나눴을 때, **시드가 전혀 필요 없는** 여덟 개가 나왔다.
# 여섯은 설정 화면의 PRG(post-redirect-get) 배너 플래그이고 둘은 대시보드 기간 탭이다.
#
# 🔴 그래도 «URL 만으로» 는 아니었다(Grok `01a09e4e` 가 내 계획을 BROKEN 으로 깎았다):
#   ① 여섯 배너는 `.s-card.adv-only` 안이라 **간단 모드에서 `display:none`** 이다.
#   ② 게다가 닫힌 `<details class="setup-actions">` 안이라 브라우저가 안 그린다.
#   → 이 파일의 다른 설정 스윕과 **같은 관용구**로 연다(고급 모드 + details 열기).
# 🔴 세 문구는 `| safe` 라 `<strong>` 을 품는다 — 원문 그대로 innerText 와 비교하면
#    **거짓 red** 가 난다. 태그를 벗겨 비교한다.


_SETTINGS_FLAG_KEY = {
    "webhook_ok": "settings_page.inbound.webhook_ok",
    "webhook_partial": "settings_page.inbound.webhook_partial",
    "webhook_fail": "settings_page.inbound.webhook_fail",
    "hook_ok": "settings_page.inbound.hook_ok",
    "hook_fail": "settings_page.inbound.hook_fail",
}
_STALE_FORM_KEY = "errors.stale_unclaimed_form"

_HOOK_ALERT_JS = r"""() => [...document.querySelectorAll('.hook-alert')]
    .filter(el => el.checkVisibility({opacityProperty: true, visibilityProperty: true}))
    .map(el => el.innerText.trim())"""


def _strip_tags(text: str) -> str:
    import re  # noqa: PLC0415

    return re.sub(r"<[^>]+>", "", text).strip()


def _settings_flag_texts(page):
    from src.i18n.loader import get_text  # noqa: PLC0415

    locale = page.evaluate("() => document.documentElement.lang") or "ko"
    out = {k: _strip_tags(get_text(key, locale))
           for k, key in _SETTINGS_FLAG_KEY.items()}
    assert all(out.values()), f"정본 문구를 못 뽑았다 {out} — 로케일 {locale!r}"
    assert len(set(out.values())) == len(out), f"정본 문구가 겹친다 {out}"
    return out


def _flag_banner_failures(alerts, want, texts) -> list[str]:
    r"""그 플래그의 배너 «만» 떴는가.

    claimed = {그 플래그의 정본 문구가 보이는 `.hook-alert` 안에 · 다른 플래그의 문구는 없음}
    cheap   = {설정 화면이 200 으로 떴다 · 배너가 하나 있다 · 고급 모드를 켰다}
    - claimed\cheap(반드시 잡혀야) = **그 플래그의** 문구.
    - cheap\claimed(반드시 무시돼야) = 배너의 존재 · 화면이 떴다.
    파라미터를 하나씩만 붙이므로 다섯이 서로의 대조군이다.
    """
    joined = "\n".join(alerts)
    bad: list[str] = []
    if texts[want] not in joined:
        bad.append(f"{want} 배너가 없다 (본 배너 {len(alerts)}개: {alerts[:2]})")
    others = [k for k in _SETTINGS_FLAG_KEY if k != want and texts[k] in joined]
    if others:
        bad.append(f"다른 플래그의 배너가 함께 떴다 {others} — 파라미터는 하나만 붙였다")
    return bad


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_on_settings_prg_banners(
        seeded_page, base_url, gated_settings_repo, theme):
    """🔴 설정 화면의 PRG 배너 다섯 + 낡은 폼 경고의 글자가 AA 를 넘는가."""
    from urllib.parse import quote  # noqa: PLC0415

    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    repo = quote(gated_settings_repo, safe="")

    def visit(query):
        seeded_page.goto(f"{base_url}/repos/{repo}/settings?{query}")
        assert "localhost" in seeded_page.url, (
            f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
        apply_theme(seeded_page, theme)
        # 🔴 배너는 `.adv-only` + 닫힌 `<details>` 안이다 — 이 파일의 다른 설정 스윕과
        #    같은 관용구로 연다(사용자가 고급 모드를 켜고 접힘을 펴는 것과 같다).
        seeded_page.evaluate(
            "() => { document.body.setAttribute('data-settings-mode', 'advanced');"
            " document.querySelectorAll('details').forEach(d => d.open = true); }")
        seeded_page.add_style_tag(
            content="*,*::before,*::after{transition:none !important}")
        seeded_page.wait_for_timeout(200)
        _reveal_all(seeded_page)

    def measure(where):
        _reveal_all(seeded_page)
        total, bad = 0, []
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = seeded_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += res["bad"]
        assert total > 0, (
            f"[{theme}] {where} 에서 토큰 글자를 하나도 찾지 못했다 — "
            "재지 못한 것이지 통과한 것이 아니다")
        assert not bad, (
            f"[{theme}] {where} 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
            + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                          for b in bad[:10]))

    texts = None
    for flag in sorted(_SETTINGS_FLAG_KEY):
        visit(f"{flag}=1")
        texts = texts or _settings_flag_texts(seeded_page)
        missing = _flag_banner_failures(
            seeded_page.evaluate(_HOOK_ALERT_JS), flag, texts)
        assert not missing, f"[{theme}] {flag}:\n  " + "\n  ".join(missing)
        measure(f"settings/{flag}")

    # 낡은 폼 경고 — `.adv-only` 밖이라 모드와 무관하다.
    from src.i18n.loader import get_text  # noqa: PLC0415

    visit("stale_form=1")
    locale = seeded_page.evaluate("() => document.documentElement.lang") or "ko"
    stale = _strip_tags(get_text(_STALE_FORM_KEY, locale))
    shown = seeded_page.evaluate("""() => {
        const el = document.getElementById('staleFormBanner');
        return el && el.checkVisibility({opacityProperty: true, visibilityProperty: true})
            ? el.innerText.trim() : null;
    }""")
    assert shown and stale in shown, (
        f"[{theme}] 낡은 폼 경고가 없다 {str(shown)[:70]!r}")
    measure("settings/stale_form")

    # 🔴 반드시 «무시돼야» 하는 쪽 — 파라미터가 없으면 배너도 경고도 없다.
    visit("")
    control = seeded_page.evaluate(_HOOK_ALERT_JS)
    for flag in _SETTINGS_FLAG_KEY:
        assert _flag_banner_failures(control, flag, texts), (
            f"[{theme}] 파라미터 없이도 {flag} 배너가 «떴다» 고 판정됐다 — "
            "계기가 「설정 화면이 뜨면 초록」으로 무너져 있다")
    assert not seeded_page.evaluate(
        "() => !!document.getElementById('staleFormBanner')"), (
        f"[{theme}] 파라미터 없이 낡은 폼 경고가 남았다")


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_on_dashboard_range_tabs(seeded_page, base_url, theme):
    """🔴 기간 탭(1d·90d)이 «선택됨» 일 때의 글자가 AA 를 넘는가."""
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    for days in (1, 90):
        seeded_page.goto(f"{base_url}/dashboard?mode=overview&days={days}")
        assert "localhost" in seeded_page.url, (
            f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
        apply_theme(seeded_page, theme)
        seeded_page.add_style_tag(
            content="*,*::before,*::after{transition:none !important}")
        seeded_page.wait_for_timeout(200)
        _reveal_all(seeded_page)

        # 🔴 «어딘가 active 가 있다» 가 아니라 **기간 토글 안에서 그 탭만** active 여야
        #    한다. `a[href*="days="]` 로 넓게 잡으면 **모드 탭**까지 걸린다 — 그 href 에도
        #    `days=` 가 들어가고 현재 모드는 늘 active 다(실측: 1d 인데 active 가 2개).
        active = seeded_page.evaluate(
            """() => [...document.querySelectorAll('.dash-range-toggle a')]
            .filter(a => a.classList.contains('active'))
            .map(a => new URL(a.href, location.origin).searchParams.get('days'))""")
        assert active == [str(days)], (
            f"[{theme}] days={days} 인데 active 탭이 {active} — 정확히 그 하나여야 한다")

        total, bad = 0, []
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = seeded_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += res["bad"]
        assert total > 0, (
            f"[{theme}] days={days} 화면에서 토큰 글자를 하나도 찾지 못했다")
        assert not bad, (
            f"[{theme}] days={days} 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
            + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                          for b in bad[:10]))

# ── E-16. 설정 화면의 «켜진» 상태 열 팔 (#1639 · settings 묶음) ──────────────
#
# 토글 두 개(체크 안 됨)·모델 선택·이슈 생성·알림 연결 점 다섯·Railway 토큰.
# 전부 `RepoConfig` 한 행이 정한다.
#
# 🔴 리포가 둘이다(Grok `01a09e76`). AI 리뷰를 끄면 CSS 가
#    `.ai-review-group:has(input[name="ai_review_enabled"]:not(:checked))` 로
#    `.ai-review-dependent`·`.ai-review-model` 을 `display:none` 한다 — 한 화면에서
#    「AI 리뷰 끔」과 「그 아래 필드가 보임」을 같이 잴 수 없다. 분기 프로브는 그래도
#    기록하지만 **대비는 못 잰다**. 그래서 켠 리포에서 아래 필드를 재고, 끈 리포에서
#    토글의 «미체크» 팔을 잰다.
# 🔴 대조군도 **그 사용자가 볼 수 있는** 리포여야 한다 — `get_accessible_repo` 는 남의
#    리포에 404 를 준다. 그래서 «끈» 리포가 대조군을 겸한다(알림 연결이 전부 꺼져 있다).


_CONN_DOT_FIELDS = ("discord_webhook_url", "slack_webhook_url", "email_recipients",
                    "custom_webhook_url", "n8n_webhook_url")

# 🔴 체크박스 «입력» 자체는 커스텀 스위치라 화면에 안 보인다(`.toggle-switch` 안에
#    숨고 옆의 `.toggle-track` 이 칠해진다). 그래서 상태는 입력에서 읽고, «보이는가» 는
#    그 트랙으로 판단한다. 입력의 가시성을 요구하면 늘 red 다(실측).
# 🔴 `.conn-dot` 은 화면에 여덟 개 넘게 있다(텔레그램 등 내가 시드하지 않은 것 포함).
#    그래서 **필드별 라벨**(`label[for="<필드>"]`)로 정확히 집는다.
_SETTINGS_STATE_JS = r"""(dotFields) => {
    const vis = el => el && el.checkVisibility(
        {opacityProperty: true, visibilityProperty: true});
    const box = name => {
        const el = document.querySelector(`input[name="${name}"]`);
        if (!el) return null;
        const track = el.closest('.toggle-switch')?.querySelector('.toggle-track');
        return {checked: el.checked, shown: vis(track)};
    };
    const sel = document.querySelector('select[name="review_model"]');
    return {
        ai_review_enabled: box('ai_review_enabled'),
        pr_review_comment: box('pr_review_comment'),
        create_issue: box('create_issue'),
        model: sel ? {value: sel.value, shown: vis(sel)} : null,
        dots: Object.fromEntries(dotFields.map(f => {
            const el = document.querySelector(`label[for="${f}"] .conn-dot`);
            return [f, el ? {on: el.classList.contains('is-on'), shown: vis(el)} : null];
        })),
    };
}"""


def _settings_state_failures(state, expect) -> list[str]:
    r"""설정 화면이 **시드한 설정 그대로** 그려졌는가.

    🔴 계기를 믿기 전에 뒤집는다(verify.md 4). 소스를 열기 전에 적은 두 목록:
      claimed = {세 체크박스가 **시드한 값** 대로 · 모델 select 가 **시드한 id** ·
                 연결 점 다섯이 **전부 켜짐/전부 꺼짐**}
      cheap   = {설정 화면이 200 으로 떴다 · 체크박스가 있다 · 점이 있다}
    - claimed\cheap(반드시 잡혀야) = 값이 시드와 일치.
    - cheap\claimed(반드시 무시돼야) = 요소의 존재.
    두 리포가 서로의 대조군이라, 같은 판정을 반대 기대값으로 두 번 돌린다.
    """
    bad: list[str] = []
    for name, want in expect["boxes"].items():
        got = state[name]
        if got is None:
            bad.append(f"{name} 체크박스가 화면에 없다")
        elif not got["shown"]:
            bad.append(f"{name} 체크박스가 보이지 않는다 — CSS 가 가렸다")
        elif got["checked"] is not want:
            bad.append(f"{name} 이 {got['checked']} — 시드는 {want}")
    want_model = expect.get("model")
    if want_model is not None:
        if state["model"] is None:
            bad.append("모델 select 가 화면에 없다")
        elif not state["model"]["shown"]:
            bad.append("모델 select 가 보이지 않는다 — AI 리뷰가 꺼져 CSS 가 가렸다")
        elif state["model"]["value"] != want_model:
            bad.append(f"선택된 모델이 {state['model']['value']!r} — 시드는 {want_model!r}")
    want_on = expect["dots_on"]
    for field in _CONN_DOT_FIELDS:
        dot = state["dots"].get(field)
        if dot is None:
            bad.append(f"{field} 의 연결 점을 못 찾았다 (`label[for=...]` 구조가 바뀌었다)")
        elif not dot["shown"]:
            bad.append(f"{field} 의 연결 점이 보이지 않는다")
        elif dot["on"] is not want_on:
            bad.append(f"{field} 연결 점이 {'켜짐' if dot['on'] else '꺼짐'} — "
                       f"시드는 {'켜짐' if want_on else '꺼짐'}")
    return bad


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_on_configured_settings(
        seeded_page, base_url, configured_repos, theme):
    """🔴 설정이 «다 켜진» 화면과 «AI 리뷰를 끈» 화면의 글자가 AA 를 넘는가."""
    from urllib.parse import quote  # noqa: PLC0415

    seeded_page.set_viewport_size(_WIDE_VIEWPORT)

    def visit(full_name):
        seeded_page.goto(f"{base_url}/repos/{quote(full_name, safe='')}/settings")
        assert "localhost" in seeded_page.url, (
            f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
        apply_theme(seeded_page, theme)
        seeded_page.evaluate(
            "() => { document.body.setAttribute('data-settings-mode', 'advanced');"
            " document.querySelectorAll('details').forEach(d => d.open = true); }")
        seeded_page.add_style_tag(
            content="*,*::before,*::after{transition:none !important}")
        seeded_page.wait_for_timeout(200)
        _reveal_all(seeded_page)

    def measure(where):
        _reveal_all(seeded_page)
        total, bad = 0, []
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = seeded_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += res["bad"]
        assert total > 0, (
            f"[{theme}] {where} 에서 토큰 글자를 하나도 찾지 못했다 — "
            "재지 못한 것이지 통과한 것이 아니다")
        assert not bad, (
            f"[{theme}] {where} 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
            + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                          for b in bad[:10]))

    with acting_as(CONFIG_USER_ID, login="e2e-config"):
        # ① 다 켜진 리포 — 토글 하나 꺼짐 · 모델 선택 · 이슈 생성 켜짐 · 연결 점 전부 켜짐.
        visit(configured_repos["on"])
        missing = _settings_state_failures(
            seeded_page.evaluate(_SETTINGS_STATE_JS, list(_CONN_DOT_FIELDS)),
            {"boxes": {"ai_review_enabled": True, "pr_review_comment": False,
                       "create_issue": True},
             "model": CONFIG_MODEL_ID, "dots_on": True})
        assert not missing, f"[{theme}] 켜진 설정:\n  " + "\n  ".join(missing)
        measure("settings/configured-on")

        # ② AI 리뷰를 끈 리포 — 그 토글의 «미체크» 팔. 알림은 전부 꺼져 있어 대조군을 겸한다.
        visit(configured_repos["off"])
        missing = _settings_state_failures(
            seeded_page.evaluate(_SETTINGS_STATE_JS, list(_CONN_DOT_FIELDS)),
            {"boxes": {"ai_review_enabled": False, "create_issue": False},
             "dots_on": False})
        assert not missing, f"[{theme}] 끈 설정:\n  " + "\n  ".join(missing)
        measure("settings/configured-off")

# ── E-17. «데이터가 없는» 대시보드 화면들 (#1639 · dashboard 묶음) ───────────
#
# 사용량 모드의 빈 상태(`:867`)와 지표 «없음» 둘(`:889`·`:909`), 리포 모드의 요약 셋
# (`:504` 평균 없음 · `:514` 경고 0 · `:554` 경고 리포 없음).
#
# 🔴 사용자 **둘**이 필요하다(Grok `01a09ea7`). `repo_count == 0` 이면 빈 상태 화면이
#    먼저 잡아 그 아래 지표 블록이 **아예 안 그려진다** — 「리포는 있고 분석은 없는」
#    사용자라야 `last_analysis_at`·`avg_score` 의 «없음» 팔에 닿는다.
# 🔴 `:525`(`total_repos > 0` 의 거짓 팔)는 **이 스위트에서 열 수 없다** — 리포 목록은
#    `user_id == me OR IS NULL` 이라 `owner/unclaimedrepo` 가 늘 보이고, 그 픽스처는
#    세션 공유 DB 에 남는다. 죽은 코드는 아니다(리포가 정말 0 인 배포에서는 나온다).


# 🔴 `:909` 는 **라벨이 아니라 값**만 바뀐다 — 평균 라벨은 늘 그려지고 값이 점수 또는
#    `-` 다. 「라벨이 없어야 한다」로 적었다가 틀렸다(실측). 반면 `:889`(마지막 분석)는
#    지표 «행 전체» 가 조건 안이라 라벨째 사라진다. 둘을 다르게 재야 한다.
_USAGE_METRIC_JS = r"""(args) => {
    const vis = el => el.checkVisibility(
        {opacityProperty: true, visibilityProperty: true});
    const seen = [...document.querySelectorAll('.dash-insight-metric-label')]
        .filter(vis).map(el => el.innerText.trim());
    const avgCard = [...document.querySelectorAll('.dash-insight-card')].filter(vis)
        .find(c => (c.querySelector('.dash-insight-title')?.innerText || '')
                     .includes(args.avgTitle));
    return {
        labels: seen,
        status: [...document.querySelectorAll('.dash-insight-status')]
            .filter(vis).map(el => el.innerText.trim()).join('\n'),
        grid: [...document.querySelectorAll('.dash-insight-grid')].filter(vis).length,
        avgValue: avgCard
            ? (avgCard.querySelector('.dash-insight-metric-value')?.innerText || '').trim()
            : null,
        wanted: (args.labels || []).filter(l => seen.some(s => s.includes(l))),
    };
}"""

_REPOS_SUMMARY_JS = r"""() => {
    const vis = el => el.checkVisibility(
        {opacityProperty: true, visibilityProperty: true});
    const kpis = [...document.querySelectorAll('.repos-kpi-grid .kpi')].filter(vis)
        .map(k => [(k.querySelector('.kpi__label')?.innerText || '').trim(),
                   (k.querySelector('.t-num')?.innerText || '').trim()]);
    return {
        kpis,
        warnings: [...document.querySelectorAll('.repos-warning-item')].filter(vis).length,
        // 🔴 조건을 지우면 **빈 래퍼**가 그려진다 — 항목 «개수» 만 보면 못 잡는다(실측).
        wrapper: document.querySelectorAll('.repos-warnings').length,
    };
}"""


def _usage_texts(page):
    from src.i18n.loader import get_text  # noqa: PLC0415

    locale = page.evaluate("() => document.documentElement.lang") or "ko"
    out = {"empty": get_text("dashboard.usage.empty_title", locale),
           "last": get_text("dashboard.usage.last_analysis_label", locale),
           "avg_title": get_text("dashboard.usage.avg_score_title", locale),
           "total": get_text("dashboard.usage.total_analyses_label", locale)}
    assert all(out.values()), f"정본 문구를 못 뽑았다 {out} — 로케일 {locale!r}"
    return out


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_on_empty_usage_screens(
        seeded_page, base_url, empty_user, analysis_free_repo, seeded_analysis, theme):
    """🔴 «리포가 없다»·«분석이 없다» 화면의 글자가 AA 를 넘는가."""
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)

    def visit(mode):
        seeded_page.goto(f"{base_url}/dashboard?mode={mode}")
        assert "localhost" in seeded_page.url, (
            f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
        apply_theme(seeded_page, theme)
        seeded_page.add_style_tag(
            content="*,*::before,*::after{transition:none !important}")
        seeded_page.wait_for_timeout(200)
        _reveal_all(seeded_page)

    def measure(where):
        _reveal_all(seeded_page)
        total, bad = 0, []
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = seeded_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += res["bad"]
        assert total > 0, (
            f"[{theme}] {where} 에서 토큰 글자를 하나도 찾지 못했다 — "
            "재지 못한 것이지 통과한 것이 아니다")
        assert not bad, (
            f"[{theme}] {where} 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
            + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                          for b in bad[:10]))

    # ① 리포가 하나도 없는 사용자 — 사용량 «빈 상태» 와 리포 요약의 «없음» 셋.
    with acting_as(EMPTY_USER_ID, login="e2e-empty"):
        visit("usage")
        texts = _usage_texts(seeded_page)
        res = seeded_page.evaluate(
            _USAGE_METRIC_JS, {"labels": [texts["total"]], "avgTitle": texts["avg_title"]})
        assert texts["empty"] in res["status"], (
            f"[{theme}] 사용량 빈 상태 문구가 없다 {res['status'][:70]!r}")
        assert not res["grid"], (
            f"[{theme}] 리포가 0인데 지표 그리드가 떴다 — `:867` 이 안 잡혔다")
        measure("usage/empty")

        visit("repos")
        summary = seeded_page.evaluate(_REPOS_SUMMARY_JS)
        nums = [v for _, v in summary["kpis"]]
        assert "—" in nums, (
            f"[{theme}] 평균 점수가 «—» 가 아니다 {summary['kpis']} — 분석이 없으면 "
            "`:504` 의 거짓 팔이다")
        assert "0" in nums, (
            f"[{theme}] 경고 리포 수가 0 이 아니다 {summary['kpis']} — `:514` 거짓 팔")
        assert summary["warnings"] == 0, (
            f"[{theme}] 경고 리포 항목이 {summary['warnings']}개 — `:554` 거짓 팔")
        assert summary["wrapper"] == 0, (
            f"[{theme}] 경고 리포가 없는데 `.repos-warnings` 래퍼가 "
            f"{summary['wrapper']}개 그려졌다 — `:554` 의 조건이 도는지는 «항목 개수» 가 "
            "아니라 래퍼의 유무로 갈린다(조건을 지우면 빈 래퍼가 남는다)")
        measure("repos/empty")

    # ② 리포는 있고 분석은 없는 사용자 — 지표 그리드는 뜨되 «마지막 분석»·«평균» 은 없다.
    with acting_as(NOANALYSIS_USER_ID, login="e2e-noanalysis"):
        visit("usage")
        res = seeded_page.evaluate(
            _USAGE_METRIC_JS,
            {"labels": [texts["last"], texts["total"]], "avgTitle": texts["avg_title"]})
        assert res["grid"], (
            f"[{theme}] 리포가 1인데 지표 그리드가 없다 — 빈 상태로 갔다 "
            f"{res['status'][:60]!r}")
        assert texts["total"] in " ".join(res["labels"]), (
            f"[{theme}] «누적 분석» 지표가 없다 {res['labels']} — 그리드가 반쯤 그려졌다")
        assert not any(texts["last"] in s for s in res["labels"]), (
            f"[{theme}] 분석이 없는데 «마지막 분석» 지표 행이 떴다 {res['labels']} — "
            "`:889` 의 거짓 팔이 안 열렸다(그 행은 조건 «안» 에 통째로 있다)")
        assert res["avgValue"] == "-", (
            f"[{theme}] 평균 점수 값이 {res['avgValue']!r} — 분석이 없으면 `-` 여야 한다"
            " (`:909` 의 거짓 팔. 이 팔은 라벨이 아니라 **값** 만 바꾼다)")
        measure("usage/no-analysis")

    # 🔴 반드시 «무시돼야» 하는 쪽 — 데이터가 있는 사용자에게는 그 지표가 있다.
    #    `seeded_analysis` 를 **명시로 받는다** — 안 받으면 `-k` 로 거른 실행에서 사용자 1
    #    에게도 분석이 없어 대조군이 무너진다(실측: 그 상태로 red 가 났다).
    visit("usage")
    res = seeded_page.evaluate(
        _USAGE_METRIC_JS, {"labels": [texts["last"]], "avgTitle": texts["avg_title"]})
    assert res["wanted"], (
        f"[{theme}] 데이터가 있는 사용자인데 «마지막 분석» 지표가 없다 "
        f"{res['labels']} — 계기가 「그리드가 있으면 초록」으로 무너져 있다")
    assert res["avgValue"] not in (None, "-"), (
        f"[{theme}] 데이터가 있는 사용자인데 평균 값이 {res['avgValue']!r} — "
        "`:909` 의 «참» 팔과 갈라지지 않는다")

# ── E-18. 분석 상세의 «필드가 있을 때» + 리포 인사이트의 «분석이 없을 때» ────
#
# analysis_detail `:58`(PR 번호) · `:68`(cli) · `:69`(pr) · `:290`(AI 요약) ·
# `:345`(파일별 피드백) · `:384`(줄번호 «없는» 이슈)
# repo_insights `:94`(평균 «—») · `:276`(분석 없음 카드)
#
# 🔴 `repo_insights:141`·`:186` 은 이 배치가 **아니다**(Grok `01a0a28d`). 둘은
#    `{% if recurring_issues or breakdown.total > 0 %}`(`:135`) 안에 있어서, 분석이 아예
#    없으면 **부모가 사라져** 그 팔들은 평가조차 안 된다. 열려면 «한쪽만 있는» 시드가
#    따로 필요하다 — 다음 배치의 일이다.
# 🔴 `analysis_detail:52`(commit_sha 가 거짓)도 열지 않는다 — 컬럼이 `nullable=False`
#    이고 빈 문자열은 앱이 쓰는 값이 아니다.


_DETAIL_FIELD_JS = r"""(args) => {
    const vis = el => el.checkVisibility(
        {opacityProperty: true, visibilityProperty: true});
    const text = [...document.querySelectorAll('body *')].filter(vis)
        .map(el => el.childNodes.length === 1 ? el.innerText : '').join('\n');
    return {
        prLink: [...document.querySelectorAll('a[href*="/pull/"]')].filter(vis)
            .map(a => a.getAttribute('href')),
        sourceLabels: args.sources.filter(s => text.includes(s)),
        hasSummary: text.includes(args.aiSummary),
        hasFileFeedback: text.includes(args.filePath),
        issuePaths: [...document.querySelectorAll('.issue__path')].filter(vis)
            .map(el => el.innerText.trim()),
    };
}"""


def _detail_texts(page):
    from src.i18n.loader import get_text  # noqa: PLC0415

    locale = page.evaluate("() => document.documentElement.lang") or "ko"
    out = {k: get_text(f"analysis_detail.source_{k}", locale)
           for k in ("cli", "pr", "push")}
    assert all(out.values()), f"정본 문구를 못 뽑았다 {out} — 로케일 {locale!r}"
    assert len(set(out.values())) == 3, f"소스 레이블이 겹친다 {out}"
    return out


def _detail_field_failures(probe, kind, texts) -> list[str]:
    r"""분석 상세가 **시드한 필드 그대로** 그렸는가.

    claimed = {PR 번호가 있으면 그 번호로 가는 링크 · 소스 레이블이 **그 하나** ·
               시드한 AI 요약 문구 · 시드한 파일 경로 · 이슈 경로에 **줄번호가 없음**}
    cheap   = {상세 페이지가 200 으로 떴다 · 어딘가 링크가 있다 · 글자가 있다}
    - claimed\cheap(반드시 잡혀야) = 시드한 값 그대로.
    - cheap\claimed(반드시 무시돼야) = 링크·글자의 존재.
    두 분석이 서로의 대조군이다(pr 쪽엔 링크가 있고 cli 쪽엔 없다).
    """
    bad: list[str] = []
    want_source = texts[kind if kind in ("cli", "pr") else "push"]
    if probe["sourceLabels"] != [want_source]:
        bad.append(f"소스 레이블이 {probe['sourceLabels']} — {kind} 면 {want_source!r} "
                   "하나여야 한다")
    if kind == "pr":
        if not any(f"/pull/{DETAIL_PR_NUMBER}" in h for h in probe["prLink"]):
            bad.append(f"PR {DETAIL_PR_NUMBER} 링크가 없다 {probe['prLink']} — `:58` 참 팔")
    elif probe["prLink"]:
        bad.append(f"PR 번호가 없는데 PR 링크가 떴다 {probe['prLink']}")
    if not probe["hasSummary"]:
        bad.append("시드한 AI 요약 문구가 없다 — `:290` 참 팔")
    if not probe["hasFileFeedback"]:
        bad.append("시드한 파일별 피드백 경로가 없다 — `:345` 참 팔")
    if not probe["issuePaths"]:
        bad.append("이슈 경로 줄이 없다 — 이슈가 안 그려졌다")
    elif any(":" in p for p in probe["issuePaths"]):
        bad.append(f"이슈 경로에 줄번호가 붙었다 {probe['issuePaths']} — 시드한 이슈에는 "
                   "`line` 이 없으므로 `:384` 의 거짓 팔이어야 한다")
    return bad


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_on_detail_field_variants(
        seeded_page, base_url, detail_field_variants, analysis_free_repo, theme):
    """🔴 PR 링크·소스 레이블·AI 요약·파일 피드백·줄번호 없는 이슈 · 빈 인사이트의 대비."""
    from urllib.parse import quote  # noqa: PLC0415

    seeded_page.set_viewport_size(_WIDE_VIEWPORT)

    def prepare():
        apply_theme(seeded_page, theme)
        seeded_page.add_style_tag(
            content="*,*::before,*::after{transition:none !important}")
        seeded_page.wait_for_timeout(200)
        _reveal_all(seeded_page)

    def measure(where):
        _reveal_all(seeded_page)
        total, bad = 0, []
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = seeded_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += res["bad"]
        assert total > 0, (
            f"[{theme}] {where} 에서 토큰 글자를 하나도 찾지 못했다 — "
            "재지 못한 것이지 통과한 것이 아니다")
        assert not bad, (
            f"[{theme}] {where} 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
            + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                          for b in bad[:10]))

    texts = None
    for kind, analysis_id in sorted(detail_field_variants.items()):
        seeded_page.goto(f"{base_url}/repos/owner%2Fgatedrepo/analyses/{analysis_id}")
        assert "localhost" in seeded_page.url, (
            f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
        prepare()
        texts = texts or _detail_texts(seeded_page)
        probe = seeded_page.evaluate(_DETAIL_FIELD_JS, {
            "sources": list(texts.values()), "aiSummary": DETAIL_AI_SUMMARY,
            "filePath": DETAIL_FILE_FEEDBACK_PATH})
        missing = _detail_field_failures(probe, kind, texts)
        assert not missing, f"[{theme}] detail/{kind}:\n  " + "\n  ".join(missing)
        measure(f"detail/{kind}")

    # ── 리포 인사이트 «분석이 하나도 없을 때» ─────────────────────────────
    from src.i18n.loader import get_text  # noqa: PLC0415

    with acting_as(NOANALYSIS_USER_ID, login="e2e-noanalysis"):
        seeded_page.goto(
            f"{base_url}/repos/{quote(analysis_free_repo, safe='')}/insights")
        assert "localhost" in seeded_page.url, (
            f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
        prepare()
        locale = seeded_page.evaluate("() => document.documentElement.lang") or "ko"
        empty = get_text("repo_insights.empty_no_data", locale).split("{")[0].strip()
        res = seeded_page.evaluate("""(empty) => {
            const vis = el => el.checkVisibility(
                {opacityProperty: true, visibilityProperty: true});
            const box = [...document.querySelectorAll('.ri-empty')].filter(vis)
                .map(el => el.innerText).join('\\n');
            const grade = document.querySelector('.ri-grade-badge');
            return {
                empty: !!empty && box.includes(empty),
                score: (document.querySelector('.ri-kpi-value')
                        || document.querySelector('.kpi__value'))?.innerText.trim() || null,
                twoCol: [...document.querySelectorAll('.ri-two-col')].filter(vis).length,
                gradeShown: !!grade && vis(grade),
            };
        }""", empty)
        assert res["empty"], (
            f"[{theme}] 분석이 없는데 «데이터 없음» 카드가 없다 — `:276` 참 팔 {res}")
        assert not res["twoCol"], (
            f"[{theme}] 분석이 없는데 2열(반복 이슈·도넛) 블록이 떴다 — `:135` 부모가 "
            "거짓이어야 한다")
        measure("insights/no-analysis")


# ── E-19. KPI 가 «줄었을 때» 세 팔 (#1639 · dashboard 1061·1076·1092) ────────
#
# 분석 수 · HIGH 보안 이슈 · 활성 리포 — 셋 다 이전 창보다 줄어든 사용자 한 명이
# 한 화면에서 세 elif 를 연다.
#
# 🔴 **클래스로 판정하지 않는다.** 보안 카드는 뒤집혀 있다 — 줄어들면 «좋음» 이라
#    `kpi__delta--up` 을 쓴다(분석 수·활성 리포는 줄면 `--down`). 부호는 **시드가 정하는
#    수치**로 본다(Grok `01a0a332` 가 이 대목을 짚었다).

_KPI_DELTA_JS = r"""(labels) => Object.fromEntries(labels.map(([key, label]) => {
    const vis = el => el.checkVisibility(
        {opacityProperty: true, visibilityProperty: true});
    const card = [...document.querySelectorAll('.kpi')].filter(vis).find(
        c => (c.querySelector('.kpi__label')?.innerText || '')
               .toLowerCase().includes(label.toLowerCase()));
    const d = card ? card.querySelector('.kpi__delta') : null;
    return [key, {card: !!card, text: d && vis(d) ? d.innerText.trim() : null}];
}))"""


def _kpi_down_failures(cards, expected, *, want_down: bool) -> list[str]:
    r"""세 KPI 가 **시드가 정하는 음수** 를 보여주는가.

    claimed = {세 카드 각각의 delta 줄에 «▼» 와 **시드한 값**(-2 · -1 · -1)이 있다}
    cheap   = {대시보드가 떴다 · KPI 카드가 있다 · delta 줄이 있다 · 어딘가 ▼ 가 있다}
    - claimed\cheap(반드시 잡혀야) = 카드마다 **그 카드의** 값.
    - cheap\claimed(반드시 무시돼야) = 카드/줄/화살표의 존재.
    🔴 클래스(`--up`/`--down`)로는 못 가른다 — 보안 카드는 줄면 `--up` 이다.
    """
    bad: list[str] = []
    for key, want in expected.items():
        slot = cards.get(key) or {"card": False, "text": None}
        if not slot["card"]:
            bad.append(f"{key} KPI 카드가 화면에 없다 — overview 모드가 아니다")
            continue
        if slot["text"] is None:
            bad.append(f"{key}: delta 줄이 없다(또는 안 보인다)")
            continue
        if want_down:
            if str(want) not in slot["text"]:
                bad.append(f"{key}: delta 줄이 {slot['text']!r} — 시드는 {want}")
            if "▼" not in slot["text"]:
                bad.append(f"{key}: ▼ 가 없다 {slot['text']!r} — 줄었으면 내림 표시다")
        elif "▼" in slot["text"]:
            bad.append(f"{key}: 줄지 않았는데 ▼ 가 떴다 {slot['text']!r}")
    return bad


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_token_text_meets_aa_on_kpi_down_deltas(
        seeded_page, base_url, shrinking_user, delta_users, theme):
    """🔴 «분석 수·보안 이슈·활성 리포가 줄었다» 표시의 글자가 AA 를 넘는가."""
    from src.i18n.loader import get_text  # noqa: PLC0415

    seeded_page.set_viewport_size(_WIDE_VIEWPORT)

    def visit():
        seeded_page.goto(f"{base_url}/dashboard?mode=overview&days={DELTA_DAYS}")
        assert "localhost" in seeded_page.url, (
            f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
        apply_theme(seeded_page, theme)
        seeded_page.add_style_tag(
            content="*,*::before,*::after{transition:none !important}")
        seeded_page.wait_for_timeout(200)
        _reveal_all(seeded_page)

    def cards():
        locale = seeded_page.evaluate("() => document.documentElement.lang") or "ko"
        labels = [["analysis_count", get_text("dashboard.kpi.analysis_count", locale)],
                  ["high_security", get_text("dashboard.kpi.high_security", locale)],
                  ["active_repos", get_text("dashboard.kpi.active_repos", locale)]]
        assert all(lbl for _, lbl in labels), f"정본 라벨을 못 뽑았다 {labels}"
        return seeded_page.evaluate(_KPI_DELTA_JS, labels)

    with acting_as(SHRINK_USER_ID, login="e2e-shrink"):
        visit()
        missing = _kpi_down_failures(cards(), shrinking_user, want_down=True)
        assert not missing, f"[{theme}] 줄어든 KPI:\n  " + "\n  ".join(missing)

        total, bad = 0, []
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = seeded_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += res["bad"]
        assert total > 0, (
            f"[{theme}] 줄어든 KPI 화면에서 토큰 글자를 하나도 찾지 못했다")
        assert not bad, (
            f"[{theme}] 줄어든 KPI 화면 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
            + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                          for b in bad[:10]))

    # 🔴 반드시 «무시돼야» 하는 쪽 — 늘어난/그대로인 사용자에게는 ▼ 가 없다.
    with acting_as(delta_users["up"], login="e2e-delta-up"):
        visit()
        control = _kpi_down_failures(cards(), shrinking_user, want_down=False)
        assert not control, (
            f"[{theme}] 줄지 않은 사용자인데 내림 표시가 떴다:\n  " + "\n  ".join(control))
        for key in shrinking_user:
            assert _kpi_down_failures({key: (cards() or {}).get(key, {})},
                                      {key: shrinking_user[key]}, want_down=True), (
                f"[{theme}] 줄지 않은 사용자의 {key} 가 «줄었다» 고 판정됐다 — "
                "계기가 「delta 줄이 있으면 초록」으로 무너져 있다")


# ── Q. 전체 글자 감사의 자기검증 · 어떤 스윕도 «연 적 없는» 팔 (2026-09-16 회고 P1-6·P1-8) ──


def test_the_all_text_audit_sees_untokened_text_and_skips_inactive_controls(
        seeded_page, base_url):
    r"""🔴 계기를 뒤집어 본다(`verify.md` 「판정식을 쓸 때」 4) — 두 목록을 먼저 적었다.

    claimed(이름 = «모든 글자») — 토큰이 아닌 색의 글자 · 토큰 색 글자(바닥) ·
      비활성 컨트롤(`:disabled`·`aria-disabled`) 안의 글자는 1.4.3 예외
    cheap(첫 출력 `bad`·`seen` 을 낼 가장 싼 과정 = 원래의 «토큰 색만 고르는» 감사)
      토큰 색 글자만 센다

    claimed\cheap = 리터럴 회색 글자(#999 on #fff = 2.85) → **반드시 잡혀야** 한다
    cheap\claimed = 싼 과정은 비활성 버튼도 «토큰이 아니라서» 안 본다 — 둘이 같은 답이라
      뒤집기가 안 된다. 그래서 **두 번째 싼 과정**(«토큰 필터만 걷은» 감사)이 틀리는 것을 심는다:
      비활성 컨트롤 안의 같은 회색 글자 → **반드시 무시돼야** 한다.
    """
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}/dashboard")
    apply_theme(seeded_page, "light")
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    _reveal_all(seeded_page)
    seeded_page.evaluate("""() => {
        const host = document.createElement('div');
        host.style.cssText = 'background:#ffffff;padding:8px';
        host.innerHTML = '<p style="color:#999999">plant live text</p>'
          + '<button disabled style="color:#999999;background:#ffffff">plant inactive</button>'
          + '<span aria-disabled="true" style="color:#999999">plant aria inactive</span>';
        document.body.prepend(host);
    }""")
    res = seeded_page.evaluate(_ALL_TEXT_AUDIT_JS)
    assert not res.get("error"), res.get("error")
    flagged = {b["text"] for b in res["bad"]}
    assert "plant live text" in flagged, (
        f"토큰이 아닌 색의 미달 글자를 못 잡았다 — «모든 글자» 가 아니다: {sorted(flagged)}")
    assert not flagged & {"plant inactive", "plant aria inactive"}, (
        f"비활성 컨트롤의 글자를 셌다 — 1.4.3 예외를 지키지 않는다: {sorted(flagged)}")
    assert res["seen"]["*"] > 0 and res["seen"]["--text-2"] > 0, (
        f"토큰별 바닥이 비었다({res['seen']}) — 기존 시험들의 «하나라도 봤는가» 가 무너진다")
    # 대조 — 원래 감사는 같은 화면에서 그 글자를 못 본다(파생이 실제로 무언가를 바꿨다).
    token_only = {b["text"] for b in seeded_page.evaluate(_TOKEN_TEXT_AUDIT_JS)["bad"]}
    assert "plant live text" not in token_only, (
        "원래 감사도 그 글자를 잡는다 — 이 시험은 파생의 효과를 재지 못한다")


def test_the_hover_audit_tells_its_two_states_apart(seeded_page, base_url):
    """🔴 계기 자기검증 — hover 두 상태(E-1)가 «각자 다른» 미달을 잡고, 끝나면 강제를 푼다.

    흰 행 하나를 심는다. 행 hover 면 #3a3a3a · 링크 쉼 #5a5a5a(흰 바탕 6.9 · hover 된 행 위 1.65) ·
    링크 hover #fff(11.4) · span 쉼 #111 · span hover #555(hover 된 행 위 1.53).

      - 쉬는 상태: 둘 다 통과해야 한다.
      - `hover`: span 만 걸려야 한다 — 링크도 hover 라 흰 글자다.
      - `hover·컨트롤 쉼`: span 과 «링크» 가 걸려야 한다 — 이 짝(쉬는 링크 × hover 된 행)이
        1번 상태만으로는 원리적으로 안 보이는 것이고, 이 상태를 둔 이유다.
      - `pointer-events:none` 부모 안의 버튼(같은 색 짝)은 «어느 상태에서도» 걸리면 안 된다 —
        그 부모는 버튼이 포인터 아래일 때만 hover 라 «부모 hover × 버튼 쉼» 은 없는 상태다
        (Grok `e16815a1` 반례. 컨트롤만 빼던 첫 표시가 그것을 쟀다).

    Both hover states must catch what only they can see, never measure an impossible
    combination, and forcing must be undone afterwards.
    """
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    seeded_page.goto(f"{base_url}/dashboard")
    apply_theme(seeded_page, "light")
    seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    seeded_page.add_style_tag(content=(
        ".zz-row{background:#ffffff;padding:8px} .zz-row:hover{background:#3a3a3a}"
        " .zz-ctl{color:#5a5a5a} .zz-ctl:hover{color:#ffffff}"
        " .zz-chip{color:#111111} .zz-chip:hover{color:#555555}"
        " .zz-pe{pointer-events:none;background:#ffffff;padding:8px} .zz-pe:hover{background:#3a3a3a}"
        " .zz-pe-btn{pointer-events:auto;color:#5a5a5a;background:transparent;border:0}"
        " .zz-pe-btn:hover{color:#ffffff}"))
    _reveal_all(seeded_page)
    seeded_page.evaluate("""() => {
        const row = document.createElement('div');
        row.className = 'zz-row';
        row.innerHTML = '<a href="#" class="zz-ctl">plant rest link</a> '
                      + '<span class="zz-chip">plant hover chip</span>';
        const pe = document.createElement('div');
        pe.className = 'zz-pe';
        pe.innerHTML = '<button type="button" class="zz-pe-btn">plant pe button</button>';
        document.body.prepend(pe);
        document.body.prepend(row);
    }""")
    plants = {"plant rest link", "plant hover chip", "plant pe button"}

    def flagged(res):
        assert not res.get("error"), res.get("error")
        return {b["text"] for b in res["bad"]} & plants

    assert flagged(seeded_page.evaluate(_ALL_TEXT_AUDIT_JS)) == set(), "쉬는 상태에서 심은 글자가 걸렸다"
    states = dict(_audit_text_under_hover(seeded_page))
    assert flagged(states["hover"]) == {"plant hover chip"}, (
        f"`hover` 상태가 hover 된 span 만 잡지 못했다: {flagged(states['hover'])}")
    assert flagged(states["hover·컨트롤 쉼"]) == {"plant rest link", "plant hover chip"}, (
        "`hover·컨트롤 쉼` 이 쉬는 링크 × hover 된 행을 못 잡았거나(2번 상태가 1번의 사본), "
        "pointer-events:none 부모를 «버튼 없이» hover 했다(없는 상태): "
        f"{flagged(states['hover·컨트롤 쉼'])}")
    # 끝나면 강제를 푼다 — 남으면 뒤에 오는 측정이 hover 화면을 «쉼» 으로 잰다.
    assert flagged(seeded_page.evaluate(_ALL_TEXT_AUDIT_JS)) == set(), (
        "측정 뒤에도 hover 가 남아 있다 — 강제를 풀지 않았다")


# 🔴 «팔» 을 여는 경로와, 그 팔이 «실제로 그려졌는지» 되짚는 식. 되짚기는 측정 «뒤» 에 한다
#    (여는 단계를 지우는 뮤테이션이 초록으로 남지 않게 — 모바일 오버레이에서 실증한 형태).
_UNSWEPT_ARMS = {
    # `dashboard.html` 「개선 권장」 — `repo_report.recurring_issues` 가 있어야 그려진다.
    # `/dashboard?mode=repos` 는 리포를 고르기 «전» 화면이라 이 절이 없다(회고 P1-8:
    # 「이 팔은 어떤 테스트도 렌더한 적이 없다」). 시드(`seeded_analysis`)의 error·warning 두 건.
    "repos-report-recommendations": (
        "/dashboard?mode=repos&repo=owner%2Ftestrepo",
        "() => document.querySelectorAll('.repos-rec-badge.repos-rec-error').length > 0"
        " && document.querySelectorAll('.repos-rec-badge.repos-rec-warning').length > 0"),
    # `repo_detail.html::renderSourceBadge` — JS 가 `color:` 를 조립해 정적 가드가 못 본다.
    # 표는 점수 없는 분석을 거르므로, 점수 있는 pr·cli 행을 따로 심는다(`source_badge_rows`).
    "source-badges": (
        "/repos/owner%2Fgatedrepo",
        """() => { const t = window._repoChartI18N || {};
                   const spans = Array.from(document.querySelectorAll('#analysisTable span'));
                   return [t.sourcePr, t.sourceCli].every(
                       l => l && spans.some(s => s.textContent.trim() === l.trim())); }"""),
    # `repo_detail.html::renderPagination` — 점수 있는 분석이 `PAGE_SIZE`(20)를 넘어야 그려진다.
    # 🔴 전체 실행에선 `test_repos_mode.py` 의 시드가 «먼저» 돌아 우연히 그려졌을 뿐, 이 파일만 돌리면
    #    없었다(실행 순서에 기댄 관측). 활성 페이지에 마우스를 올리면 accent 면 위 accent 글자(1.0)였다.
    "pagination": (
        "/repos/owner%2Ftestrepo",
        "() => document.querySelectorAll('#pagination .page-btn.active').length === 1"),
    # `repo_detail.html` 의 `{% if hook_installed %}` 배너 — 리포 등록 직후에만 뜬다.
    "hook-installed-banner": (
        "/repos/owner%2Ftestrepo?hook_installed=1",
        """() => Array.from(document.querySelectorAll('div')).some(
                 d => d.textContent.includes('.scamanager/install-hook.sh')
                      && d.checkVisibility({opacityProperty: true}))"""),
}


@pytest.mark.parametrize("arm", sorted(_UNSWEPT_ARMS))
@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_all_text_meets_aa_in_arms_no_sweep_had_opened(
        seeded_page, base_url, seeded_analysis, source_badge_rows, paginated_history, theme, arm):
    """🔴 열어야 그려지는 팔의 글자도 AA 를 넘어야 한다 — 열지 않으면 아무도 못 본다.

    실측(2026-10-15, 수정 전): repos 리포트 «개선 권장» 뱃지 dark 2.77 · catppuccin 2.32 ·
    light 4.18(리터럴 `#fff`/`#000`) · 보안 경고 수 pastel 2.79(`--warning` 을 글자로).
    훅 설치 배너 제목 dark 3.45 · pastel 3.37 · catppuccin 2.03(accent 면 위 리터럴 `#fff`),
    설명 줄은 `opacity:.9` 까지 겹쳐 light 4.28 · catppuccin 1.90.
    출처 배지는 수정 전엔 표에 «한 번도» 안 그려졌다(점수 없는 시드를 표가 거른다) — 되돌림
    뮤테이션으로 잰 값은 pastel PR 3.24 · CLI 2.79(면 토큰을 글자로).
    페이지네이션(2026-10-16, hover 축): 활성 페이지에 마우스를 올리면 hover 규칙이 활성 글자색을
    덮었다 — 글자만 hover 토큰으로 바꾼 첫 수정도 dark 1.30 · light 1.27 · pastel 2.43 · catppuccin 1.14.
    """
    path, opened = _UNSWEPT_ARMS[arm]
    _assert_arm_text_meets_aa(seeded_page, f"{base_url}{path}", opened, theme, arm)


def _assert_arm_text_meets_aa(page, url: str, opened: str, theme: str, arm: str) -> None:
    """한 팔의 화면을 열어 모든 글자(쉼 + hover 두 상태)가 AA 인지 재고, 그 팔이 그려졌는지 되짚는다."""
    page.set_viewport_size(_WIDE_VIEWPORT)
    page.goto(url)
    assert "localhost" in page.url, f"{page.url[:60]} 로 나갔다 — 남의 페이지를 잰다"
    _assert_open_page_text_meets_aa(page, opened, theme, arm)


def _assert_open_page_text_meets_aa(page, opened: str, theme: str, arm: str) -> None:
    """지금 열린 화면 그대로 — 다시 열지 않고 같은 측정을 한다(한 화면 안에서 상태가 바뀌는 팔).

    Same measurement on the page as it is now, for arms whose state changes within one page.
    """
    apply_theme(page, theme)
    page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
    page.wait_for_timeout(350)
    _reveal_all(page)
    res = page.evaluate(_ALL_TEXT_AUDIT_JS)
    assert not res.get("error"), res.get("error")
    bad = [dict(b, state="쉼") for b in res["bad"]]
    # hover 축(E-1) — 출처 배지는 «행» 안에 있다. 행 hover 가 그 바탕을 바꾼다.
    for state, hres in _audit_text_under_hover(page):
        assert not hres.get("error"), hres.get("error")
        bad += [dict(b, state=state) for b in hres["bad"]]
    assert page.evaluate(opened), (
        f"[{arm}] 그 팔이 그려지지 않았다 — 재지 못한 것이지 통과한 것이 아니다")
    assert not bad, (
        f"[{theme}] {arm} — 글자 {len(bad)}건이 AA 미달 (관측 {sum(res['seen'].values())}건):\n  "
        + "\n  ".join(f"[{b['state']}] {b['ratio']} < {b['need']} bg={b['bg']} "
                      f"cls={b['cls']!r} {b['text']!r}" for b in bad[:10]))


# ── E-22b. 대시보드 인사이트 서술 — 자리 → 조각 (회고 원장 #1706 안 C) ──────────────────────
#
# 🔴 조각 경로(`GET /dashboard/insight`)는 브라우저가 주소로 열지 않는다 — 대시보드의 자리 표시(`pending`)가 htmx 로
#    부른다. 그래서 이 스윕이 그 경로를 «연다» 는 것은 자리를 거쳐 조각이 실제로 바꿔 끼워지는 것이다. 요청이 그
#    경로로 나갔는지 확인하고, 두 상태(자리 · 채운 조각)의 글자를 같은 측정으로 잰다. Claude 호출은
#    `insight_call_held` 가 풀기 전까지 붙잡는다 — 자리 상태를 시간에 기대지 않고 잰다.
_INSIGHT_FRAGMENT_PATHS = ["/dashboard/insight"]
_INSIGHT_PENDING_OPENED = (
    "() => !!document.querySelector('#dashInsight[aria-busy=\"true\"] .dash-insight-status')?.checkVisibility()")
_INSIGHT_SWAPPED_OPENED = ("() => !!document.querySelector('#dashInsight .dash-insight-grid')?.checkVisibility()"
                           " && !document.querySelector('#dashInsight[aria-busy], #dashInsight[hx-get]')")


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_insight_placeholder_and_swapped_fragment_text_meet_aa(seeded_page, base_url, seeded_analysis, theme):
    """자리(로딩 문구)와 바꿔 낀 조각(네 카드)의 모든 글자가 네 테마에서 AA 다 — 조각 경로를 실제로 거친다."""
    seeded_page.context.add_cookies(
        [{"name": "preferred_language", "value": INSIGHT_LANGUAGE, "url": base_url}])
    with insight_call_held() as release:
        seeded_page.set_viewport_size(_WIDE_VIEWPORT)
        with seeded_page.expect_request(
                lambda r: r.url.split("?")[0].endswith(tuple(_INSIGHT_FRAGMENT_PATHS))):
            seeded_page.goto(f"{base_url}/dashboard?mode=insight&days=7")
        _assert_open_page_text_meets_aa(seeded_page, _INSIGHT_PENDING_OPENED, theme, "insight-pending")
        release()
        seeded_page.wait_for_function(_INSIGHT_SWAPPED_OPENED, timeout=15000)
        _assert_open_page_text_meets_aa(seeded_page, _INSIGHT_SWAPPED_OPENED, theme, "insight-fragment")


# ── E-22c. 리포 인사이트 서술 — 자리 → 조각 (원장 #1706 안 C 를 리포 인사이트에) ─────────────────
#
# 🔴 위 E-22b 와 같다 — 조각 경로(`GET /repos/{name}/insights/narrative`)는 리포 인사이트의 자리(`pending`)가 htmx 로
#    부른다. 요청이 그 경로로 나갔는지 확인하고, 두 상태(자리 · 채운 서술 카드)의 글자를 같은 측정으로 잰다.
#    Claude 호출은 `repo_insight_call_held` 가 풀기 전까지 붙잡는다.
_REPO_INSIGHT_FRAGMENT_PATHS = ["/repos/owner/testrepo/insights/narrative"]
_REPO_NARRATIVE_PENDING_OPENED = (
    "() => !!document.querySelector('#riNarrative[aria-busy=\"true\"] .ri-narrative-note')?.checkVisibility()")
_REPO_NARRATIVE_SWAPPED_OPENED = (
    "() => !!document.querySelector('#riNarrative .ri-narrative-card')?.checkVisibility()"
    " && !document.querySelector('#riNarrative[aria-busy], #riNarrative[hx-get]')")


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_repo_narrative_placeholder_and_swapped_fragment_text_meet_aa(seeded_page, base_url, seeded_analysis, theme):
    """리포 인사이트의 자리(로딩 문구)와 바꿔 낀 서술 카드의 모든 글자가 네 테마에서 AA 다 — 조각 경로를 실제로 거친다."""
    seeded_page.context.add_cookies(
        [{"name": "preferred_language", "value": INSIGHT_LANGUAGE, "url": base_url}])
    with repo_insight_call_held("owner/testrepo", days=30) as release:
        seeded_page.set_viewport_size(_WIDE_VIEWPORT)
        with seeded_page.expect_request(
                lambda r: r.url.split("?")[0].endswith(tuple(_REPO_INSIGHT_FRAGMENT_PATHS))):
            seeded_page.goto(f"{base_url}/repos/owner/testrepo/insights?days=30")
        _assert_open_page_text_meets_aa(seeded_page, _REPO_NARRATIVE_PENDING_OPENED, theme, "repo-narrative-pending")
        release()
        seeded_page.wait_for_function(_REPO_NARRATIVE_SWAPPED_OPENED, timeout=15000)
        _assert_open_page_text_meets_aa(seeded_page, _REPO_NARRATIVE_SWAPPED_OPENED, theme, "repo-narrative-fragment")


# ── E-23. 막 시작한 사용자가 보는 팔 (#1639 W12 · 분기 프로브 main `25ad2665`) ──────────
#
# 프로브가 «한 번도 안 그려졌다» 고 한 팔 가운데 새 표면을 내는 것들이다 — 위와 같은 측정을 그
# 사용자로 돈다. {이름: (주소, (사용자 id, 로그인), 그 창의 상태, 그 팔이 그려졌는지 되짚는 식)}.
# 주소의 `{first_analysis_id}` 는 `fresh_user` 가 채운다. 상태 `telegram` = 텔레그램 연결된 사용자,
# `stale` = GitHub 훅 목록이 `check_suite` 를 구독하지 않은 옛 훅(`stale_webhook_listing`).
_NEW_USER_ARMS = {
    # `repo_detail.html` 의 `{%- if _sorted %}` 거짓 — 분석 0개 리포. 머리에 «분석 N건» 만 남고
    # 차트·표가 빈 상태를 그린다.
    "repo-detail-no-analyses": (
        "/repos/owner%2Fe2enoanalysis", (NOANALYSIS_USER_ID, "e2e-noanalysis"), {},
        """() => { const e = document.getElementById('chartEmpty');
                   return document.querySelectorAll('.repo-hero__meta > span').length === 1
                       && !!e && e.checkVisibility()
                       && !!document.querySelector('#analysisTable td.filter-empty'); }"""),
    # `analysis_detail.html` 의 추세 조건(`trend_data|length > 1`) 거짓 두 곳 — 리포의 첫 분석.
    # 추세 카드와 Chart.js 스크립트가 빠진다(빠진 채로 JS 오류가 나면 `seeded_page` 가 잡는다).
    # 운영의 첫 분석은 점수 상세 카드(`.ad-breakdown`)를 늘 그린다 — 그 카드가 없으면 운영이 못 내는 화면을 잰 것이다.
    "analysis-detail-first-analysis": (
        f"/repos/{FRESH_FIRST_REPO.replace('/', '%2F')}/analyses/{{first_analysis_id}}",
        (FRESH_USER_ID, FRESH_LOGIN), {},
        f"""() => document.getElementById('trendChart') === null
                  && !!document.querySelector('.ad-breakdown')?.checkVisibility()
                  && Array.from(document.querySelectorAll('.ad-file-name')).some(
                       e => e.textContent.trim() === {json.dumps(FRESH_PROBLEM_FILE)}
                            && e.checkVisibility())"""),
    # `overview.html` 의 `elif item.analysis_count` 두 곳 — 분석은 있는데 기록된 점수가 없다.
    # 중립 등급 칩 «—» 와 «기록된 점수 없음» 줄.
    "overview-unscored-card": (
        "/", (FRESH_USER_ID, FRESH_LOGIN), {},
        f"""() => Array.from(document.querySelectorAll('.repo-card')).some(c =>
                 c.querySelector('.repo-card__name')?.textContent.trim()
                     === {json.dumps(FRESH_UNSCORED_REPO)}
                 && c.querySelector('.grade')?.textContent.trim() === '—'
                 && c.querySelector('.repo-card__no-score')?.checkVisibility())"""),
    # `dashboard.html` 의 `{% if repo_report.ai_suggestions %}` 참 — repos 리포트의 AI 제안 목록.
    "repos-report-ai-suggestions": (
        f"/dashboard?mode=repos&repo={FRESH_FIRST_REPO.replace('/', '%2F')}",
        (FRESH_USER_ID, FRESH_LOGIN), {},
        f"""() => Array.from(document.querySelectorAll('.repos-suggestion-text')).some(
                 e => e.textContent.trim() === {json.dumps(FRESH_SUGGESTION)}
                      && e.checkVisibility())"""),
    # `repo_insights.html` 의 `{% if problem_files %}` 참 — AI 리뷰의 `file_feedbacks` 로 세는 카드.
    "insights-problem-files": (
        f"/repos/{FRESH_FIRST_REPO.replace('/', '%2F')}/insights", (FRESH_USER_ID, FRESH_LOGIN), {},
        f"""() => Array.from(document.querySelectorAll('.ri-file-name')).some(
                 e => e.textContent.trim() === {json.dumps(FRESH_PROBLEM_FILE)}
                      && e.checkVisibility())"""),
    # `settings.html` 의 `{% if webhook_stale %}` 참 + `{% if current_user.is_telegram_connected %}`
    # 참 — 한 화면이라 함께 연다. 배너는 진짜 stale 판정이 낸다(바꾼 것은 GitHub 응답뿐).
    "settings-stale-webhook-telegram-linked": (
        f"/repos/{FRESH_FIRST_REPO.replace('/', '%2F')}/settings", (FRESH_USER_ID, FRESH_LOGIN),
        {"telegram": True, "stale": True},
        """() => !!document.getElementById('webhookStaleBanner')?.checkVisibility()
                 && document.getElementById('issueTelegramOtp') === null
                 && !!document.querySelector('#telegram-connect-section-notify p')?.checkVisibility()"""),
}


@contextlib.contextmanager
def _new_user_arm_state(user, state):
    """`_NEW_USER_ARMS` 한 줄의 사용자·상태로 앱을 돌린다."""
    uid, login = user
    with contextlib.ExitStack() as stack:
        stack.enter_context(acting_as(uid, login=login,
                                      is_telegram_connected=state.get("telegram", False)))
        if state.get("stale"):
            stack.enter_context(stale_webhook_listing())
        yield


@pytest.mark.parametrize("arm", sorted(_NEW_USER_ARMS))
@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_all_text_meets_aa_in_arms_a_new_user_opens(
        seeded_page, base_url, fresh_user, analysis_free_repo, theme, arm):
    """🔴 막 시작한 사용자가 보는 화면의 글자도 AA 를 넘어야 한다 — e2e 가 한 번도 안 그린 팔이다.

    첫 분석 상세 · 분석 0개 리포 · 점수가 기록 안 된 카드 · 첫 리포의 AI 제안·문제 파일 ·
    옛 훅 경고 배너 · 텔레그램 «연결됨». 분기 프로브(main `25ad2665`)가 이 팔들을 미관측으로 셌다.
    """
    path, user, state, opened = _NEW_USER_ARMS[arm]
    with _new_user_arm_state(user, state):
        _assert_arm_text_meets_aa(seeded_page, f"{base_url}{path.format(**fresh_user)}",
                                  opened, theme, arm)


def test_a_linked_telegram_account_is_stated_in_the_success_colour(
        seeded_page, base_url, fresh_user):
    """텔레그램 «연결됨» 은 성공 글자색(`--success-text`)이다 — 4테마 모두.

    🔴 이 줄의 `text-success` 는 Bootstrap 이름인데 CSS 어디에도 규칙이 없어, «연결됨» 이 본문 글자색으로
       나왔다(2026-11-04 W12 분류에서 발견 — 이 팔은 e2e 가 한 번도 그리지 않았다). 같은 화면의 연결
       상태 점(`.conn-dot.is-on`)은 성공색이다.
    """
    path, user, state, _ = _NEW_USER_ARMS["settings-stale-webhook-telegram-linked"]
    with _new_user_arm_state(user, state):
        seeded_page.set_viewport_size(_WIDE_VIEWPORT)
        seeded_page.goto(f"{base_url}{path}")
        seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
        got = {}
        for theme in ("dark", "light", "pastel", "catppuccin"):
            apply_theme(seeded_page, theme)
            got[theme] = seeded_page.evaluate("""() => {
                const p = document.querySelector('#telegram-connect-section-notify p');
                if (!p) return null;
                const ref = document.createElement('span');
                ref.style.color = 'var(--success-text)';
                p.parentElement.appendChild(ref);
                const pair = [getComputedStyle(p).color, getComputedStyle(ref).color];
                ref.remove();
                return pair;
            }""")
    assert all(got.values()), f"«연결됨» 줄이 없다 — 연결된 사용자로 그리지 못했다: {got!r}"
    off = {t: pair for t, pair in got.items() if pair[0] != pair[1]}
    assert not off, f"«연결됨» 이 성공 글자색이 아니다 — {{테마: [글자색, --success-text]}} {off!r}"


def test_the_stale_webhook_warning_keeps_its_icon_beside_the_text(
        seeded_page, base_url, fresh_user):
    """옛 훅 경고 배너의 ⚠️ 는 글의 첫 줄(제목) 옆에 선다 — 넓은 화면과 폰 폭 모두.

    🔴 배너는 `flex-wrap` 플렉스인데 글 덩어리가 max-content 폭이라, 아이콘만 첫 줄에 남고 글이
       다음 줄로 밀렸다(2026-11-04 W12 — 이 배너를 처음 그린 날 스크린샷에서 발견).
    🔴 같은 플렉스 행에 있는 것만으로는 부족하다 — `.alert` 의 `align-items: center` 때문에 글이
       여러 줄로 접히면 ⚠️ 가 글의 세로 가운데(폰 폭 4줄의 2·3줄 옆)에 섰다. 상자 겹침만 보던 첫 판은
       그것을 못 갈랐다. 그래서 ⚠️ 의 세로 가운데가 글 첫 줄 조각의 위·아래 안에 있는지 잰다.
    🔴 304px 이하(폴더블 커버 화면)도 잰다 — 글 덩어리 기본 폭 16rem 이 아이콘 옆에 안 들어가 ⚠️ 가 혼자 첫 행에
       남던 구간이다(#1639 · 주석에 «한계» 로 적혀 있었다).
    """
    path, user, state, _ = _NEW_USER_ARMS["settings-stale-webhook-telegram-linked"]
    got = {}
    with _new_user_arm_state(user, state):
        for width in (1440, 375, 320, 304, 280):
            seeded_page.set_viewport_size({"width": width, "height": 900})
            seeded_page.goto(f"{base_url}{path}")
            got[width] = seeded_page.evaluate("""() => {
                const b = document.getElementById('webhookStaleBanner');
                const icon = b && b.querySelector(':scope > span');
                const text = b && b.querySelector(':scope > div');
                if (!icon || !text) return null;
                const range = document.createRange();
                range.selectNodeContents(text);
                const rects = Array.from(range.getClientRects()).filter(r => r.width > 0 && r.height > 0);
                if (!rects.length) return null;
                const i = icon.getBoundingClientRect();
                const r1 = v => Math.round(v * 10) / 10;
                return {iconMid: r1((i.top + i.bottom) / 2), lineTop: r1(rects[0].top),
                        lineBottom: r1(rects[0].bottom)};
            }""")
    assert all(got.values()), f"배너의 아이콘·글을 찾지 못했다 — 배너가 그려지지 않았다: {got!r}"
    off = {w: r for w, r in got.items() if not r["lineTop"] <= r["iconMid"] <= r["lineBottom"]}
    assert not off, f"⚠️ 가 글의 첫 줄 옆에 있지 않다 — {{폭: 아이콘 가운데 · 첫 줄 위·아래}} {off!r}"


def _catalog_texts(key: str) -> list[str]:
    """번역 키의 세 언어 문자열 — 팔 되짚기가 화면 언어(브라우저 Accept-Language)에 기대지 않게."""
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "i18n", "translations")
    out = []
    for lang in ("en", "ko", "ja"):
        with open(os.path.join(root, f"{lang}.json"), encoding="utf-8") as fh:
            node = json.load(fh)
        for part in key.split("."):
            node = node[part]
        out.append(node)
    return out


# auto-merge KPI 카드 — 라벨의 «최종 성공 PR / 전체 PR» 표시(`N/M PR`)는 이 카드에만 있다.
_AUTO_MERGE_KPI_JS = r"""Array.from(document.querySelectorAll('.kpi.dash-kpi')).find(k =>
    Array.from(k.querySelectorAll('.kpi__label span')).some(s => /^\d+\/\d+ PR$/.test(s.textContent.trim())))"""

# ── E-24. 기록이 쌓인 뒤의 팔 · 오류 화면 (#1639 W12 «중간» · 분기 프로브 main `25ad2665`) ──────────
#
# 같은 틀에 다른 글자·토큰이 들어가는 팔이다 — 위와 같은 측정을 돈다. {이름: (주소, 사용자 (id, 로그인) 또는
# None(사용자 1), 그 팔이 그려졌는지 되짚는 식)}. 주소의 `{unclaimed_repo}` 는 그 픽스처가 채운다.
# 🔴 오류 화면(403·404)은 처리기가 `get_current_user` 를 «직접» 부른다 — 의존성 override 가 안 타서, 로그인한 사용자의
#    404 는 진짜 세션 쿠키로만 열린다. 이 표의 시험은 그래서 모두 `admin_page`(사용자 1 쿠키)로 돈다.
_HISTORY_ARMS = {
    # `repo_detail.html` 의 `{% if monthly_token_count > 0 %}` 참 — 이번 달 비용 `$…`(`--accent-text`).
    "repo-detail-monthly-cost": (
        f"/repos/{FRESH_FIRST_REPO.replace('/', '%2F')}", (FRESH_USER_ID, FRESH_LOGIN),
        r"""() => Array.from(document.querySelectorAll('span')).some(
                 e => /^\$\d+\.\d{4}$/.test(e.textContent.trim()) && e.checkVisibility())"""),
    # 🔴 `dashboard.html` 의 `{% if security.recent_pending %}` 거짓(알림은 있는데 대기 0)은 여기 없다 — 운영은
    #    알림의 `user_decision` 을 쓰지 않아 모든 알림이 대기다(도달 불가, #1639 W12 분류).
    # `dashboard.html` auto-merge KPI 의 `{% if auto_merge.delta > 0 %}` 참 — 직전 창보다 오른 성공률(▲).
    "auto-merge-delta-up": (
        "/dashboard", (SETTLED_UP_USER_ID, SETTLED_UP_LOGIN),
        f"""() => {{ const k = {_AUTO_MERGE_KPI_JS};
                   return !!k && !!k.querySelector('.kpi__delta--up')?.checkVisibility(); }}"""),
    # 같은 카드의 `{% else %}`(delta == 0) — «변화 없음». 비교가 없을 때(delta None)도 `--flat` 이라 글자로 가른다.
    "auto-merge-delta-flat": (
        "/dashboard", (SETTLED_FLAT_USER_ID, SETTLED_FLAT_LOGIN),
        f"""() => {{ const k = {_AUTO_MERGE_KPI_JS}; const d = k && k.querySelector('.kpi__delta--flat');
                   return !!d && d.checkVisibility()
                       && {json.dumps(_catalog_texts('dashboard.delta.attempts_no_change'))}
                            .includes(d.textContent.trim()); }}"""),
    # `error.html` 의 `{% if status_code == 403 %}` 참(제목 · 본문 두 곳) — 소유자 없는 리포의 `refresh=1`.
    "forbidden-page-403": (
        "/repos/{unclaimed_repo}/insights?refresh=1", None,
        """() => document.querySelector('.error-page__code')?.textContent.trim() === '403'
                 && !!document.querySelector('.error-page__title')?.checkVisibility()"""),
    # `error.html` 의 `{% if current_user %}` 참 — 로그인한 사용자의 404 에만 «대시보드로» 버튼이 붙는다.
    "not-found-page-404-signed-in": (
        "/e2e-no-such-page", None,
        """() => document.querySelector('.error-page__code')?.textContent.trim() === '404'
                 && !!document.querySelector('.error-page__actions a.btn--ghost[href="/dashboard"]')
                      ?.checkVisibility()"""),
}


# 요청 직전에 전제를 다시 세우는 팔 — 세션 시드는 한 번뿐이라 시간이 지나면 어긋나는 것만 둔다.
# Arms whose precondition is re-established right before the request (session seeds age).
_ARM_PREPARE = {"repo-detail-monthly-cost": keep_fresh_analysis_in_this_month}


def _e2e_db_path() -> str:
    return os.environ.get("DATABASE_URL", "").replace("sqlite:///", "")


@pytest.mark.parametrize("arm", sorted(_HISTORY_ARMS))
@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_all_text_meets_aa_in_arms_after_history_builds_up(
        admin_page, base_url, fresh_user, settled_users, unclaimed_repo, theme, arm):
    """🔴 기록이 쌓인 뒤에만 열리는 팔의 글자도 AA 를 넘어야 한다 — e2e 가 한 번도 안 그린 팔이다.

    이번 달 비용 · auto-merge 증감 ▲ · 변화 없음 · 403 화면 · 로그인한 사용자의 404.
    분기 프로브(main `25ad2665`)가 이 팔들을 미관측으로 셌다.
    """
    path, user, opened = _HISTORY_ARMS[arm]
    url = f"{base_url}{path.format(unclaimed_repo=unclaimed_repo.replace('/', '%2F'))}"
    if arm in _ARM_PREPARE:
        _ARM_PREPARE[arm](_e2e_db_path())
    with contextlib.ExitStack() as stack:
        if user is not None:
            stack.enter_context(acting_as(user[0], login=user[1]))
        _assert_arm_text_meets_aa(admin_page, url, opened, theme, arm)


def test_monthly_cost_arm_opens_after_the_session_crosses_a_utc_month(admin_page, base_url, fresh_user):
    """🔴 세션이 UTC 달 경계를 넘어도 «이번 달 비용» 팔이 열린다.

    `fresh_user` 는 시드 시각의 달에 첫 리뷰의 비용 기록을 심고, 리포 상세는 요청 시각의 달을 센다 — 경계를 넘은 세션은
    그 행이 «지난달» 에 있는 상태다. 그 상태를 만들어 같은 화면을 두 번 연다: 그대로 연 화면은 팔이 **닫혀야**
    하고(계기가 그 상태를 본다는 대조군), `keep_fresh_analysis_in_this_month` 를 거친 화면은 **열려야** 한다.
    행의 원래 시각은 끝에 되돌린다.
    A session that crossed a UTC month leaves that cost row in last month: the page must show the
    arm closed as-is (control) and open after the re-anchor. The original timestamp is restored.
    """
    from datetime import datetime, timedelta, timezone  # noqa: PLC0415

    from sqlalchemy import create_engine  # noqa: PLC0415
    from sqlalchemy.orm import Session  # noqa: PLC0415

    from src.models.claude_api_call import ClaudeApiCall  # noqa: PLC0415
    from src.models.repository import Repository  # noqa: PLC0415

    path, (user_id, login), opened = _HISTORY_ARMS["repo-detail-monthly-cost"]
    db_path = _e2e_db_path()
    engine = create_engine(f"sqlite:///{db_path}")

    def set_created_at(value):
        with Session(engine) as db:
            row = db.query(ClaudeApiCall).join(Repository, ClaudeApiCall.repo_id == Repository.id).filter(
                Repository.full_name == FRESH_FIRST_REPO).one()
            before = row.created_at
            row.created_at = value
            db.commit()
            return before

    month_start = datetime.now(timezone.utc).replace(
        tzinfo=None, day=1, hour=0, minute=0, second=0, microsecond=0)
    original = set_created_at(month_start - timedelta(hours=1))  # 지난달 마지막 날 23시 — 경계를 넘은 세션
    try:
        with acting_as(user_id, login=login):
            admin_page.goto(f"{base_url}{path}")
            closed_as_seeded = admin_page.evaluate(opened)
            moved = keep_fresh_analysis_in_this_month(db_path)
            admin_page.goto(f"{base_url}{path}")
            open_after_move = admin_page.evaluate(opened)
    finally:
        set_created_at(original)
        engine.dispose()

    assert not closed_as_seeded, "지난달로 밀린 비용 기록인데 팔이 열렸다 — 계기가 달 경계를 못 본다"
    assert moved, "지난달 비용 기록을 옮기지 않았다"
    assert open_after_move, "이번 달로 옮긴 뒤에도 «이번 달 비용» 팔이 닫혀 있다"


# ── E-25. 드물게 보는 팔 (#1639 W12 «낮음» · 분기 프로브 main `25ad2665`) ──────────
#
# 같은 마크업이거나 무언가가 «없는» 팔이다. {이름: (주소, 사용자 (id, 로그인) 또는 None(사용자 1),
# 그 창의 환경변수, 그 팔이 그려졌는지 되짚는 식)}. 관리자 화면이 있어 시험은 `admin_page` 로 돈다.
_LOW_ARMS = {
    # `dashboard.html` 의 `{% elif selected_repo %}` — repos 리포트에서 이름이 맞는 리포가 없다.
    "repos-report-unknown-repo": (
        "/dashboard?mode=repos&repo=owner%2Fe2e-no-such-repo", None, {},
        f"""() => {{ const p = document.querySelector('.repos-empty');
                   return !!p && p.checkVisibility()
                       && {json.dumps(_catalog_texts('dashboard.repo_not_found'))}.includes(p.textContent.trim()); }}"""),
    # `dashboard.html` 의 `{% if security and security.kill_switch_active %}` — 보안 자동 처리를 끈 운영(환경변수).
    "security-kill-switch": (
        "/dashboard?mode=security", None, {"SECURITY_AUTO_PROCESS_DISABLED": "1"},
        f"""() => {{ const s = document.querySelector('.dash-insight-status');
                   return !!s && s.checkVisibility()
                       && {json.dumps(_catalog_texts('dashboard.security.kill_switch_active'))}
                            .includes(s.textContent.trim()); }}"""),
    # `dashboard.html` 의 `{% if feedback and feedback.show_cta %}` 거짓 — 피드백 10건을 넘겨 CTA 가 사라졌다.
    "dashboard-feedback-cta-gone": (
        "/dashboard", (BUSY_USER_ID, BUSY_LOGIN), {},
        """() => document.querySelectorAll('.kpi.dash-kpi').length > 0
                 && document.querySelector('.dash-cta-banner') === null"""),
    # `admin_tenants.html` 의 `{% if t.last_analysis_at %}` 거짓 — 리포만 있고 분석이 아직 없는 사용자는 `-`.
    "admin-tenants-no-analysis-yet": (
        "/admin/tenants", None, {},
        """() => Array.from(document.querySelectorAll('tbody tr')).some(tr =>
                 tr.querySelector('.login-name')?.textContent.trim() === 'e2e-noanalysis'
                 && tr.cells.length > 5 && tr.cells[5].textContent.trim() === '-')"""),
    # `settings.html` 의 «내린 모델» 선택지 — 고정한 모델이 카탈로그에서 빠졌다(상세 모드의 모델 고르기).
    "settings-retired-model": (
        f"/repos/{BUSY_REPO.replace('/', '%2F')}/settings?mode=advanced", (BUSY_USER_ID, BUSY_LOGIN), {},
        f"""() => {{ const s = document.querySelector('select[name="review_model"]');
                   const o = s && s.selectedOptions[0];
                   return !!s && s.checkVisibility() && !!o && o.value === {json.dumps(BUSY_RETIRED_MODEL)}
                       && {json.dumps(_catalog_texts('settings.model_retired'))}
                            .some(t => o.textContent.includes(t)); }}"""),
}


@pytest.mark.parametrize("arm", sorted(_LOW_ARMS))
@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_all_text_meets_aa_in_arms_rarely_seen(
        admin_page, base_url, busy_user, analysis_free_repo, theme, arm):
    """🔴 드물게 보는 팔의 글자도 AA 를 넘어야 한다 — e2e 가 한 번도 안 그린 팔이다.

    없는 리포 이름의 repos 리포트 · 보안 자동 처리 kill-switch · 피드백 CTA 가 사라진 대시보드 ·
    분석 없는 사용자가 있는 관리자 사용자 표 · 내린 모델을 고정한 리포의 설정. 분기 프로브(main `25ad2665`)가
    이 팔들을 미관측으로 셌다.
    """
    from unittest import mock  # noqa: PLC0415

    path, user, env, opened = _LOW_ARMS[arm]
    with contextlib.ExitStack() as stack:
        if user is not None:
            stack.enter_context(acting_as(user[0], login=user[1]))
        if env:
            # 앱 서버가 같은 프로세스라 요청 때 읽는 환경변수를 이 창 동안만 바꾼다.
            stack.enter_context(mock.patch.dict(os.environ, env))
        _assert_arm_text_meets_aa(admin_page, f"{base_url}{path}", opened, theme, arm)


# ── E-20. 리포 인사이트 서술 — 카드·실패 줄과 «새로 고침» 링크 (#1639 W12 · repo_insights.html) ──
#
# 분기 프로브(`e2e/branchprobe.py`, 2026-11-02 전체 e2e)에서 양쪽 팔이 다 미관측인 노드는 둘뿐이었다 —
# 서술 카드 안과 실패 줄 안의 `{% if repo.user_id is not none %}`(새로 고침 링크). 서술은 키가 있어야
# 깨어나는데 e2e 에는 키가 없어서, 바깥 갈래(서술 카드 · 실패 줄)부터 한 번도 그려진 적이 없다.
# 연다: 키 창(`insight_key_window`) + 쓰기 경로가 만드는 캐시 행(`repo_narrative_state`).
# 🔴 링크가 지키는 계약은 라우트에 있다 — 소유자 없는 리포의 `refresh=1` 은 403 이다. 그래서 링크의
#    유무를 «그 주소를 라우트가 받는가» 와 맞댄다. 템플릿 조건과 라우트 가드가 갈라지면 red 다.
# 🔴 호출은 0 이어야 한다 — 캐시가 빗나가면 루프백 호출이 실패해 실패 줄이 «다른 길로» 열린다.
#    `claude_api_calls` 행 수가 그대로인지 본다.
# Opens the narrative card and failure line (never drawn in e2e: no key) for an owned and an
# unclaimed repo; the Refresh link must exist exactly where the route accepts refresh=1.

_NARRATIVE_PROBE_JS = r"""() => {
    const shown = el => !!el && el.checkVisibility(
        {opacityProperty: true, visibilityProperty: true});
    const card = document.querySelector('.ri-narrative-card');
    const failed = document.querySelector('.ri-narrative-failed');
    const text = card && card.querySelector('.ri-narrative-text');
    const line = failed && failed.querySelector('span');
    // 🔴 보이는 것만 모으지 않는다 — 숨긴 채 DOM 에 남긴 링크(`hidden` · `opacity:0`)도 세야
    //    «소유자 없는 리포엔 조작 요소 0» 이 성립한다(Grok `fda02d50` 1차 반례).
    // 🔴 선택자 목록으로 «조작 요소» 를 열거하지 않는다 — 바깥 form 을 가리키는
    //    `<input type=submit form=…>` 가 목록을 빠져나갔다(같은 세션 2차 반례). 포커스 순서에
    //    들 수 있는 것(`tabIndex >= 0`)과 클릭으로 무언가를 하는 마크업을 «전부» 센다.
    //    못 보는 것: 스크립트가 `addEventListener` 로 평범한 요소에 붙인 클릭(DOM 에 흔적이 없다) ·
    //    자리 «밖» 요소를 CSS 로 그 위에 덮어 그린 것.
    // Count every focusable or clickable element in the area, hidden or not; script-attached
    // listeners on plain elements and overlays positioned from outside are out of reach.
    const clickable = 'a[href], area[href], button, input, select, textarea, form, label, '
        + 'summary, iframe, object, embed, [usemap], [onclick], [role="button"], '
        + '[role="link"], [contenteditable]';
    const area = [card, failed].filter(Boolean)
        .flatMap(root => [root, ...root.querySelectorAll('*')]);
    return {
        card: shown(card),
        text: text ? text.textContent.trim() : null,
        failed: shown(failed),
        line: line ? line.textContent.trim() : null,
        controls: area.filter(el => el.tabIndex >= 0 || el.matches(clickable))
            .map(el => ({tag: el.tagName.toLowerCase(), href: el.getAttribute('href'),
                         shown: shown(el)})),
    };
}"""


def _narrative_failures(probe, *, state, owned, link) -> list[str]:
    r"""서술 자리가 시드한 상태를 그렸고, 새로 고침 링크가 소유 리포에만 있는가.

    🔴 계기를 믿기 전에 뒤집는다(verify.md 4). 소스를 열기 전에 적은 두 목록:
      claimed = {성공이면 카드 + 시드한 서술 «그대로» · 실패면 실패 줄 + 정본 문구 «그대로» ·
                 소유 리포에만 그 주소의 보이는 링크 하나 · 소유자 없는 리포엔 조작 요소 0}
      cheap   = {페이지가 200 으로 떴다 · 서술 자리에 무엇이든 있다 · 링크가 어딘가 보인다}
    - claimed\cheap(반드시 잡혀야) = 상태별 «카드 / 실패 줄» 의 배타 + 글자 완전 일치 +
      서술 자리의 조작 요소 «집합»(숨긴 것까지).
    - cheap\claimed(반드시 무시돼야) = 자리의 존재 · 보이는 링크의 존재.
    두 리포(소유 · 소유자 없음)와 두 상태가 서로의 대조군이다.
    """
    from src.i18n.loader import get_text  # noqa: PLC0415

    bad: list[str] = []
    if state == "success":
        if not probe["card"] or probe["failed"]:
            bad.append(f"서술 카드가 아니다 card={probe['card']} failed={probe['failed']} "
                       f"line={probe['line']!r} — 캐시가 빗나갔거나 키가 안 켜졌다")
        elif probe["text"] != REPO_NARRATIVE_TEXT:
            bad.append(f"서술이 시드와 다르다 {probe['text']!r}")
    else:
        want = get_text("repo_insights.narrative_failed", INSIGHT_LANGUAGE)
        if not probe["failed"] or probe["card"]:
            bad.append(f"실패 줄이 아니다 card={probe['card']} failed={probe['failed']}")
        elif probe["line"] != f"🤖 {want}":
            bad.append(f"실패 문구가 정본과 다르다 {probe['line']!r} — 정본 {want!r}")
    want_controls = [{"tag": "a", "href": link, "shown": True}] if owned else []
    if probe["controls"] != want_controls:
        bad.append(f"서술 자리의 조작 요소가 {probe['controls']!r} — 기대 {want_controls!r}"
                   f"({'소유' if owned else '소유자 없는'} 리포 · 숨긴 요소도 센다)")
    return bad


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_repo_narrative_offers_refresh_only_where_the_route_accepts_it(
        seeded_page, base_url, unclaimed_repo, theme):
    """🔴 서술 카드·실패 줄이 시드한 그대로 그려지고, 새로 고침 링크는 라우트가 받는 리포에만 있다.

    그 화면의 토큰 글자가 AA 를 넘는지도 잰다 — 이 두 자리는 대비 스윕에 한 번도 안 들어왔다.
    The narrative card and failure line render as seeded, Refresh appears only where the route
    accepts it, and their token text meets AA.
    """
    from urllib.parse import quote  # noqa: PLC0415

    seeded_page.context.add_cookies([
        {"name": "preferred_language", "value": INSIGHT_LANGUAGE, "url": base_url},
    ])
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    calls_before = claude_api_call_count()
    for full_name, owned in (("owner/testrepo", True), (unclaimed_repo, False)):
        for state in ("success", "failed"):
            with insight_key_window(), repo_narrative_state(full_name, state) as days:
                seeded_page.goto(
                    f"{base_url}/repos/{quote(full_name, safe='')}/insights?days={days}")
                assert "localhost" in seeded_page.url, (
                    f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
                apply_theme(seeded_page, theme)
                seeded_page.add_style_tag(
                    content="*,*::before,*::after{transition:none !important}")
                seeded_page.wait_for_timeout(200)
                _reveal_all(seeded_page)

                where = f"{full_name}:{state}"
                link = f"/repos/{full_name}/insights?days={days}&refresh=1"
                missing = _narrative_failures(seeded_page.evaluate(_NARRATIVE_PROBE_JS),
                                              state=state, owned=owned, link=link)
                assert not missing, f"[{theme}] {where}:\n  " + "\n  ".join(missing)

                total, bad = 0, []
                for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                                  (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
                    res = seeded_page.evaluate(js)
                    assert not res.get("error"), res.get("error")
                    total += sum(res["seen"][n] for n in names)
                    bad += res["bad"]
                _assert_body_contributed(seeded_page, axis=theme, where=where,
                                         selector=".ri-narrative-card *, .ri-narrative-failed *",
                                         colors=["--text-2"])
                assert not bad, (
                    f"[{theme}] {where} 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
                    + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                                  for b in bad[:10]))

                # 🔴 링크의 유무 = 라우트가 그 주소를 받는가. 리다이렉트를 따라가지 않는다 — 따라가면
                #    캐시를 지운 뒤 재생성 호출이 나간다. 받으면 PRG 303, 소유자 없는 리포는 403.
                #    «403 이 아니면 받음» 으로 두지 않는다 — 로그인 리다이렉트도 그렇게 읽힌다.
                # Link presence must equal the route accepting refresh=1: PRG 303 vs 403, exactly.
                status = seeded_page.request.get(f"{base_url}{link}", max_redirects=0).status
                assert status == (303 if owned else 403), (
                    f"[{theme}] {where}: refresh=1 이 {status} 인데 링크는 "
                    f"{'있다' if owned else '없다'} — 템플릿 조건과 라우트 가드가 갈라졌다")
    assert claude_api_call_count() == calls_before, (
        f"[{theme}] 서술 시험이 Claude 를 불렀다({calls_before} → {claude_api_call_count()}행) — "
        "캐시가 빗나가 실패 줄이 «다른 길로» 열렸을 수 있다")


# ── E-21. repos 리포트 추세의 «미검증 포함» 표기 (#1764 B) ─────────────────────────────
#
# 추세는 기록된 점수 전부(미검증 포함)를 평균하고, 위 평균 점수·등급은 검증된 점수만 쓴다 — 검증이 0 인
# 리포는 등급이 «?» 인데 추세는 그려진다. 그 차이를 차트 아래 한 줄로 적는다(값은 API 와 같다).
# e2e 시드에는 «점이 2개 이상이면서 미검증이 섞인» 리포가 없어 이 줄이 한 번도 안 그려진다 →
# `unverified_trend_day` 가 이 시험 동안만 그 모양을 만든다.
# The repos report notes how many unverified scores its trend averages; seeded only for this test.

_TREND_NOTE_JS = r"""() => {
    const shown = el => !!el && el.checkVisibility(
        {opacityProperty: true, visibilityProperty: true});
    return {
        canvas: shown(document.getElementById('repoTrendChart')),
        notes: [...document.querySelectorAll('.repos-trend-note')]
            .map(n => ({text: n.textContent.trim(), shown: shown(n)})),
    };
}"""


@pytest.mark.parametrize("theme", ["dark", "light", "pastel", "catppuccin"])
def test_repos_report_states_how_many_unverified_scores_the_trend_averages(
        seeded_page, base_url, unverified_repo, theme):
    """🔴 검증 0 리포의 repos 리포트 — 추세 아래 표기가 시드한 미검증 수 그대로이고, 그 글자가 AA 를 넘는다.

    The repos report of a repo with no verified score states the seeded unverified count under the
    trend, and that text meets AA.
    """
    from urllib.parse import quote  # noqa: PLC0415

    from src.i18n.loader import get_text  # noqa: PLC0415

    seeded_page.context.add_cookies([
        {"name": "preferred_language", "value": INSIGHT_LANGUAGE, "url": base_url},
    ])
    seeded_page.set_viewport_size(_WIDE_VIEWPORT)
    with unverified_trend_day(unverified_repo, window_days=7) as unverified:
        seeded_page.goto(
            f"{base_url}/dashboard?mode=repos&days=7&repo={quote(unverified_repo, safe='')}")
        assert "localhost" in seeded_page.url, (
            f"{seeded_page.url[:60]} 로 나갔다 — 남의 페이지를 잰다")
        apply_theme(seeded_page, theme)
        seeded_page.add_style_tag(content="*,*::before,*::after{transition:none !important}")
        seeded_page.wait_for_timeout(200)
        _reveal_all(seeded_page)

        probe = seeded_page.evaluate(_TREND_NOTE_JS)
        want = get_text("dashboard.trend_includes_unverified", INSIGHT_LANGUAGE, count=unverified)
        assert probe["canvas"], "추세 캔버스가 안 그려졌다 — 표기를 잴 자리가 없다"
        assert probe["notes"] == [{"text": want, "shown": True}], (
            f"[{theme}] 추세 표기가 {probe['notes']!r} — 기대 {want!r}(시드한 미검증 {unverified}건)")

        total, bad = 0, []
        for js, names in ((_ALL_TEXT_AUDIT_JS, ("--text-2", "--text-3")),
                          (_ACCENT_TEXT_AUDIT_JS, ("--accent-text",))):
            res = seeded_page.evaluate(js)
            assert not res.get("error"), res.get("error")
            total += sum(res["seen"][n] for n in names)
            bad += res["bad"]
        _assert_body_contributed(seeded_page, axis=theme, where="repos:trend-note",
                                 selector=".repos-trend-note", colors=["--text-2"])
        assert not bad, (
            f"[{theme}] repos 리포트 글자 {len(bad)}건이 AA 미달 (관측 {total}건):\n  "
            + "\n  ".join(f"{b['ratio']} < {b['need']} cls={b['cls']!r} {b['text']!r}"
                          for b in bad[:10]))


# ── E-22. 한국어는 어절 사이에서만 줄을 바꾼다 — 일본어는 글자 사이 그대로 ─────────────────────
#
# 브라우저 기본값(`word-break: normal`)은 한글 음절 사이에서도 줄을 바꾼다 — 375px repos 리포트의
# «미검증 포함» 줄이 «… 위 평 / 균 점수·등급은 …» 으로 끊겼다. `components.css` 의 `html:lang(ko)` 가
# keep-all 을 건다. 🔴 일본어에 걸면 안 된다 — 띄어쓰기가 없어 keep-all 이면 줄을 못 바꾸고 넘친다.
# 그래서 언어로 한정하고 일본어 쪽도 잰다. `landing.html` 은 head 가 따로라 그 길도 잰다.
# Korean wraps only between words (keep-all scoped by lang); Japanese must keep breaking anywhere.

_PHONE_WIDTHS = (320, 360, 375, 390, 414)

# 한글이 든 어절마다 Range 를 만들어 그 글자 상자가 몇 줄에 걸쳤는지 센다. 같은 줄 = 상자 중심이 줄 높이
# 절반 안 — 숫자와 한글이 다른 글꼴로 그려져 top 이 몇 px 어긋난다.
# 어절 = 공백 사이, 단 가운뎃점(·) «뒤» 도 경계다 — `점수·등급은` 은 `점수·` 와 `등급은` 이다. 크롬은
# keep-all 에서도 가운뎃점 뒤에서 줄을 바꾼다(414px 실측 «점수· / 등급은»). 가운뎃점 «앞» 에서 끊겨
# 줄이 `·` 로 시작하면 여전히 쪼개짐이다.
# 🔴 줄을 «세로 위치» 로만 가르므로 줄 상자가 계산된 줄 높이 간격으로 세로로 쌓일 때만 잴 수 있다 —
#    다단(column)·세로쓰기는 두 줄을 같은 높이에 두고(Grok 반례: 2단 · 단 높이 1줄), 이동 말고 다른 변형
#    (scale·rotate·zoom)·원근은 화면 위 간격을 줄 높이와 다르게 만든다(Grok 반례: scaleY(0.25) · 조상
#    perspective + translate Z). 조상 속성 검사 + «화면 위 상자 = 배치 상자» 검사에 걸리면 `unmeasurable`
#    로 돌려 시험을 빨갛게 한다 — 등장 애니메이션은 이동뿐이라 잰다.
# Per Hangul word, count the line boxes its glyph rects span; a break right after a middle dot is a
# word boundary (Korean convention), a break before it is still a split. Lines are told apart by
# vertical position at the computed line-height, so multi-column, vertical writing and any
# non-translation transform on the element or an ancestor are reported as unmeasurable.
_WORD_SPLIT_JS = r"""(sel) => {
    const lineCount = (rects, lh) => {
        const centres = [];
        for (const r of rects) {
            if (r.width === 0 || r.height === 0) continue;
            const c = (r.top + r.bottom) / 2;
            if (!centres.some(v => Math.abs(v - c) < lh / 2)) centres.push(c);
        }
        return centres.length;
    };
    const out = {elements: 0, words: 0, wrapped: 0, split: [], wordBreak: [], overflow: [],
                 unmeasurable: []};
    for (const el of document.querySelectorAll(sel)) {
        const cs = getComputedStyle(el);
        const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.2;
        out.elements += 1;
        out.wordBreak.push(cs.wordBreak);
        // 칠해지지 않는 요소(닫힌 details 안 등)는 잴 것이 아니다 — 불투명도는 줄바꿈과 무관해 묻지 않는다.
        // Unpainted elements are unmeasurable; opacity does not affect line breaking, so it is not asked.
        if (!el.checkVisibility({visibilityProperty: true})) {
            out.unmeasurable.push(`${el.tagName.toLowerCase()} not painted (checkVisibility)`);
        }
        for (let a = el; a; a = a.parentElement) {
            const s = getComputedStyle(a);
            const m = /^matrix\(([^)]+)\)$/.exec(s.transform);
            const [ta, tb, tc, td] = m ? m[1].split(',').map(Number) : [];
            const translateOnly = s.transform === 'none' || (m && ta === 1 && tb === 0 && tc === 0 && td === 1);
            if (s.columnCount !== 'auto' || s.columnWidth !== 'auto' || s.writingMode !== 'horizontal-tb'
                    || !translateOnly || s.scale !== 'none' || s.rotate !== 'none' || (s.zoom && s.zoom !== '1')) {
                out.unmeasurable.push(`${a.tagName.toLowerCase()} columns=${s.columnCount}/${s.columnWidth} `
                    + `${s.writingMode} transform=${s.transform} scale=${s.scale} rotate=${s.rotate} zoom=${s.zoom}`);
                break;
            }
        }
        // 화면 위 상자 = 배치 상자여야 한다 — 다르면 원근·변형(조상의 perspective + translate Z 등)이 화면 위
        // 줄 간격을 계산된 줄 높이와 다르게 만들었다. 속성을 하나씩 막는 대신 결과를 잰다.
        // The painted box must equal the layout box; otherwise a projection or transform changed spacing.
        const vb = el.getBoundingClientRect();
        if (Math.abs(vb.height - el.offsetHeight) > 1 || Math.abs(vb.width - el.offsetWidth) > 1) {
            out.unmeasurable.push(`${el.tagName.toLowerCase()} painted ${vb.width.toFixed(1)}x${vb.height.toFixed(1)}`
                + ` != layout ${el.offsetWidth}x${el.offsetHeight}`);
        }
        if (el.scrollWidth > el.clientWidth + 1) out.overflow.push(el.textContent.trim().slice(0, 40));
        const whole = document.createRange();
        whole.selectNodeContents(el);
        if (lineCount(whole.getClientRects(), lh) >= 2) out.wrapped += 1;
        const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        for (let n = walker.nextNode(); n; n = walker.nextNode()) {
            for (const m of n.data.matchAll(/[^\s·]+·?/g)) {
                if (!/[가-힣]/.test(m[0])) continue;
                const r = document.createRange();
                r.setStart(n, m.index);
                r.setEnd(n, m.index + m[0].length);
                out.words += 1;
                const k = lineCount(r.getClientRects(), lh);
                if (k > 1) out.split.push(`${m[0]}(${k})`);
            }
        }
    }
    return out;
}"""

# 같은 자리(같은 부모·같은 상속)에 좁힌 복제를 붙인다 — 계기의 바닥과 일본어 넘침 판정에 쓴다.
# Clone next to the original (same parent, same cascade), narrowed; optional explicit word-break.
_NARROW_CLONE_JS = r"""([sel, width, wordBreak]) => {
    const el = document.querySelector(sel);
    if (!el) return false;
    const c = el.cloneNode(true);
    c.setAttribute('data-e2e-narrow', '');
    c.style.width = width;
    if (wordBreak) c.style.wordBreak = wordBreak;
    el.after(c);
    return true;
}"""


def _measure_narrow_clone(page, sel: str, width: str, word_break: str | None) -> dict:
    assert page.evaluate(_NARROW_CLONE_JS, [sel, width, word_break]), f"{sel} 가 없다 — 복제할 원본이 없다"
    try:
        return page.evaluate(_WORD_SPLIT_JS, "[data-e2e-narrow]")
    finally:
        page.evaluate("() => document.querySelectorAll('[data-e2e-narrow]').forEach(e => e.remove())")


def _korean_wrap_failures(page, sel: str) -> list[str]:
    """다섯 폭마다 — 줄이 바뀌었고(잴 자리) · 어절이 안 쪼개졌고 · keep-all 이고 · 안 넘쳤는가.

    미달은 모아서 돌려준다 — 첫 미달에서 멈추면 다른 폭의 상태가 가려진다.
    Collects every miss across the five widths instead of stopping at the first.
    """
    failures = []
    for width in _PHONE_WIDTHS:
        page.set_viewport_size({"width": width, "height": 812})
        probe = page.evaluate(_WORD_SPLIT_JS, sel)
        if not probe["elements"] or probe["words"] < 5:
            failures.append(f"{width}px: 잴 한국어가 없다 — {probe}")
            continue
        if probe["unmeasurable"]:
            failures.append(f"{width}px: 줄을 세로 위치로 가를 수 없는 배치 {probe['unmeasurable']} — 못 잰다")
        if not probe["wrapped"]:
            failures.append(f"{width}px: 줄이 한 번도 안 바뀌었다 — 쪼개짐을 잴 자리가 없다")
        if probe["split"]:
            failures.append(f"{width}px: 어절이 두 줄에 걸쳤다 {probe['split']}")
        if set(probe["wordBreak"]) != {"keep-all"}:
            failures.append(f"{width}px: word-break = {sorted(set(probe['wordBreak']))} (keep-all 이어야 한다)")
        if probe["overflow"]:
            failures.append(f"{width}px: 글자가 상자 밖으로 넘쳤다 {probe['overflow']}")
    # 🔴 바닥 — 같은 자리의 break-all · 3em 복제에선 쪼개짐이 보여야 한다. 못 보면 위의 «쪼개짐 없음» 은
    #    잰 결과가 아니다(계기가 줄을 못 센다).
    # Floor: a break-all clone at 3em must show splits, or «no split» above means nothing.
    floor = _measure_narrow_clone(page, sel, "3em", "break-all")
    if not floor["split"]:
        failures.append(f"바닥: break-all · 3em 복제에서도 쪼개짐 0 — 계기가 줄을 못 센다 {floor}")
    return failures


def _open_trend_note(page, base_url: str, repo: str, language: str) -> None:
    from urllib.parse import quote  # noqa: PLC0415

    page.context.add_cookies([{"name": "preferred_language", "value": language, "url": base_url}])
    page.set_viewport_size({"width": 375, "height": 812})
    page.goto(f"{base_url}/dashboard?mode=repos&days=7&repo={quote(repo, safe='')}")
    assert "localhost" in page.url, f"{page.url[:60]} 로 나갔다 — 남의 페이지를 잰다"
    lang = page.evaluate("() => document.documentElement.lang")
    assert lang == language, f"<html lang={lang!r}> — {language} 화면을 열지 못했다"


def test_korean_report_note_wraps_between_words_on_a_phone(seeded_page, base_url, unverified_repo):
    """🔴 폰 폭 다섯 — repos 리포트의 «미검증 포함» 줄(한국어)이 어절 사이에서만 줄을 바꾼다.

    수정 전 실측(375px): «… 있습니다 — 위 평 / 균 점수·등급은 …» — `평균` 이 두 줄에 걸쳤다.
    Korean must wrap only between words at five phone widths; before the fix «평균» was split.
    """
    with unverified_trend_day(unverified_repo, window_days=7):
        _open_trend_note(seeded_page, base_url, unverified_repo, "ko")
        failures = _korean_wrap_failures(seeded_page, ".repos-trend-note")
    assert not failures, "repos 리포트 «미검증 포함» 줄:\n  " + "\n  ".join(failures)


def test_korean_landing_wraps_between_words_on_a_phone(anonymous_page, base_url):
    """🔴 head 가 따로인 랜딩도 같다 — 부제·기능 카드 설명이 어절 사이에서만 줄을 바꾼다.

    `landing.html` 은 `base.html` 을 상속하지 않는다 — 규칙이 랜딩이 안 읽는 CSS 로 옮겨 가면 여기만 빨개진다.
    The landing has its own head; this goes red if the rule moves to a sheet it does not load.
    """
    anonymous_page.context.add_cookies([{"name": "preferred_language", "value": "ko", "url": base_url}])
    anonymous_page.set_viewport_size({"width": 375, "height": 812})
    anonymous_page.goto(base_url)
    lang = anonymous_page.evaluate("() => document.documentElement.lang")
    assert lang == "ko", f"<html lang={lang!r}> — 한국어 랜딩을 열지 못했다"
    assert anonymous_page.locator(".features-grid").count() == 1, "기능 카드가 없다 — 랜딩이 아니다"
    failures = _korean_wrap_failures(anonymous_page, ".hero-sub, .features-grid .card p")
    assert not failures, "랜딩 부제·기능 카드:\n  " + "\n  ".join(failures)


def test_japanese_report_note_still_breaks_between_characters(seeded_page, base_url, unverified_repo):
    """🔴 일본어엔 keep-all 이 걸리지 않는다 — 걸리면 띄어쓰기 없는 문장이 줄을 못 바꾸고 넘친다.

    같은 줄을 일본어로 열어 7em 으로 좁힌 복제가 넘치지 않는지 잰다. 바닥 = 같은 복제에 keep-all 을
    직접 주면 넘친다 — 이게 안 넘치면 넘침 판정이 아무것도 못 잡는 것이다.
    Japanese must still break between characters: a 7em clone must not overflow, while the same
    clone with an explicit keep-all must (the floor).
    """
    with unverified_trend_day(unverified_repo, window_days=7):
        _open_trend_note(seeded_page, base_url, unverified_repo, "ja")
        note = seeded_page.evaluate(_WORD_SPLIT_JS, ".repos-trend-note")
        inherited = _measure_narrow_clone(seeded_page, ".repos-trend-note", "7em", None)
        floor = _measure_narrow_clone(seeded_page, ".repos-trend-note", "7em", "keep-all")
    failures = []
    if note["elements"] != 1:
        failures.append(f"일본어 «미검증 포함» 줄이 {note['elements']}개 — 1개여야 잴 수 있다")
    if note["unmeasurable"] or inherited["unmeasurable"]:
        failures.append(f"줄을 세로 위치로 가를 수 없는 배치 — 못 잰다 {note['unmeasurable']}")
    if note["wordBreak"] != ["normal"]:
        failures.append(f"원본 word-break = {note['wordBreak']} (normal 이어야 한다)")
    if note["overflow"]:
        failures.append(f"375px 원본이 넘쳤다 {note['overflow']}")
    if inherited["overflow"] or inherited["wrapped"] != 1:
        failures.append(f"7em 복제가 넘쳤거나 줄을 안 바꿨다 — 일본어가 글자 사이에서 못 끊긴다 {inherited}")
    if not floor["overflow"]:
        failures.append(f"바닥: keep-all 을 준 7em 복제도 안 넘쳤다 — 넘침 판정이 못 잡는다 {floor}")
    assert not failures, "일본어 «미검증 포함» 줄:\n  " + "\n  ".join(failures)
