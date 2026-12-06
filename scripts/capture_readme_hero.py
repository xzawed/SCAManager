#!/usr/bin/env python3
"""README 스크린샷 재생성 — 현재 코드에서 화면 표(`SHOTS`)의 모든 화면을 로케일마다.

Regenerate the README screenshots from the current code: every screen in `SHOTS`, per locale.

## 왜 이 스크립트가 필요한가

`docs/design/brief/screenshots/` 의 디자인 브리프 덤프는 gitignore 대상이고 실제로
**낡았다**(2026-05-25 캡처 vs 그 뒤로도 바뀐 UI). README 가 렌더링하는 이미지는 git 에
들어가므로 같은 방식으로 낡으면 **문서가 거짓을 그린다**. 재생성 수단을 코드로 남겨
UI 를 바꾼 사람이 한 줄로 다시 찍을 수 있게 한다.

`scripts/capture_design_screenshots.py` 는 이 용도로 쓸 수 없다 — 브라우저 세션 쿠키를
손으로 넣어야 하고, 출력이 gitignore 대상 디렉토리다.

## 무엇을 그리나

빈 대시보드는 히어로로 쓸 수 없다(모든 KPI 가 0, 빈 상태 일러스트). 그래서 7일치 분석 이력 · 데모 저장소 셋 ·
GitHub 보안 경보 · 인사이트 서술 캐시와 로케일마다 «대표 분석» 하나를 **시드**한다(`scripts/readme_seed.py`) —
그 사실은 README 캡션에 명시돼 있어야 한다. 비용 카드는 `$0.0000` 으로 남는다: 시드는 실제 API 호출 기록을
만들지 않기 때문이다. **비용을 지어내지 않는다.**

## 바깥으로 아무것도 나가지 않는다

README 그림은 공개 리포에 커밋된다. 그래서 캡처는 실제 GitHub · Anthropic 에 닿지 않는다:
- 브라우저 요청은 `route_policy` 가 가른다 — 캡처 서버만 통과, `/api/github/repos` 는 데모 목록(`DEMO_GITHUB_REPOS`),
  나머지는 끊는다(끊은 주소는 찍어 남긴다).
- 서버가 내는 바깥 HTTP 는 죽은 프록시(`isolated_env`)로 가서 로컬에서 실패한다. 인사이트 화면이 캐시를 읽는 분기로
  가도록 더미 키를 넣지만, 캐시가 빗나가도 하네스의 `ANTHROPIC_BASE_URL` 이 죽은 주소다.
- 찍기 전에 화면 언어 · 준비 선택자(`Shot.ready`) · AI 키 없음 안내를 스스로 잰다 — 틀리면 저장하지 않고 멈춘다.

사용법 / Usage:
    py -3 scripts/capture_readme_hero.py                          # en · ko · ja 전부 → docs/readme/
    py -3 scripts/capture_readme_hero.py --locale ko              # 한 로케일
    py -3 scripts/capture_readme_hero.py --out <임시 폴더>        # 시험 삼아 찍기
"""
# 🔴 이 스크립트는 리포 루트를 `sys.path` 에 넣은 뒤에야 리포 모듈을 볼 수 있고,
#    playwright·PIL·uvicorn 은 캡처할 때만 필요하다(문서 갱신용 도구가 import 만으로
#    무거운 의존을 끌면 안 된다). 두 패턴 모두 의도된 것이라 여기서 끈다.
# Both patterns are deliberate: path bootstrap precedes repo imports, and the heavy
# capture-only dependencies stay lazy.
# pylint: disable=import-error,wrong-import-position,import-outside-toplevel
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# 🔴 `sys.path` 를 세운 **뒤에야** 리포 모듈을 import 할 수 있다 — E402 는 그 순서의
#    필연적 결과이지 실수가 아니다. 포트/URL 은 e2e 하네스와 하나로 유지한다.
# The path bootstrap must precede this import; E402 here is intentional.
from e2e.conftest import BASE_URL as BASE  # noqa: E402

OUT_DIR = ROOT / "docs" / "readme"
_ANALYSIS = "/repos/owner/demo/analyses/{analysis_id}"
_DESKTOP = (1400, 980)
_PHONE = (390, 844)


@dataclass(frozen=True)
class Shot:
    """README 그림 한 장(로케일마다 한 파일) / one README picture, one file per locale.

    - `ready` — 이 선택자가 보여야 찍는다(빈 상태 · 로딩 골격을 찍지 않게). 안 보이면 예외로 멈춘다.
    - `clip` — 있으면 그 선택자의 앞 `_CARDS_IN_CLIP` 장을 이어 담고, 없으면 첫 화면을 담는다.
    - `path` 의 `{analysis_id}` 는 그 로케일의 대표 분석이다(`readme_seed.FEATURED`).
    `ready` must be visible before the capture (else it stops); `clip` captures the first cards together.
    """

    stem: str
    path: str
    ready: str
    clip: str | None = None
    viewport: tuple[int, int] = _DESKTOP
    # README 는 GitHub 의 밝은/어두운 크롬 양쪽에서 읽혀야 해 기본은 다크다 / dark reads on both GitHub chromes
    theme: str = "dark"
    locales: tuple[str, ...] = ("en", "ko")


# 항목 피드백 · 파일별 메모 · 정적 이슈 카드 — 내용 구조로 고른다. `style="--i: N"` 은 reveal 스크립트가 화면에 들 때
# 다시 쓰므로(`src/templates/base.html` 의 IntersectionObserver) 그걸로 고르면 도중에 빗나간다(실측).
# Category feedback, per-file notes and static issues, chosen by content: the reveal script rewrites `--i`.
_FINDINGS = ".card.reveal:has(.ad-feedback-item), .card.reveal:has(.ad-file-name), .card.reveal:has(> .issue)"
SHOTS: tuple[Shot, ...] = (
    Shot("dashboard", "/dashboard", ".kpi-row"),
    Shot("dashboard-insight", "/dashboard?mode=insight", ".dash-insight-metric-value"),
    Shot("dashboard-security", "/dashboard?mode=security", ".dash-insight-grid"),
    Shot("dashboard-repos", "/dashboard?mode=repos", ".repos-kpi-grid"),
    Shot("overview", "/", "a.repo-card[href='/repos/owner/demo-web']"),
    Shot("repo", "/repos/owner/demo", "canvas"),
    Shot("analysis", _ANALYSIS, ".ad-breakdown", clip=".ad-breakdown, .ad-breakdown ~ .card.reveal"),
    Shot("analysis-findings", _ANALYSIS, ".ad-breakdown", clip=_FINDINGS),
    Shot("insights", "/repos/owner/demo/insights", ".ri-narrative-text"),
    Shot("settings", "/repos/owner/demo/settings", "form"),
    # 닫힌 선택 칸의 option 은 «보이지 않음» 이다 — 데모 목록을 받은 select 자체를 기다린다
    # A closed select's options are never visible; wait for the select that received the demo list.
    Shot("add-repo", "/repos/add", "#repo_full_name:has(option[value^='owner/demo'])"),
    Shot("dashboard-mobile", "/dashboard", ".kpi-row", viewport=_PHONE),
    Shot("analysis-mobile", _ANALYSIS, ".ad-breakdown", viewport=_PHONE),
    Shot("theme-light", "/dashboard", ".kpi-row", theme="light", locales=("en",)),
    Shot("theme-pastel", "/dashboard", ".kpi-row", theme="pastel", locales=("en",)),
    Shot("theme-catppuccin", "/dashboard", ".kpi-row", theme="catppuccin", locales=("en",)),
    # 언어 비교용 일본어 한 장 — 대표 분석이 없는 로케일이라 분석 화면은 찍지 않는다
    # One Japanese shot for the language comparison; ja has no featured analysis.
    Shot("dashboard", "/dashboard", ".kpi-row", locales=("ja",)),
)
_CARDS_IN_CLIP = 3
_LOCALES = ("en", "ko", "ja")
# 앱 밖 재현 화면을 찍는 로케일 — README 두 판의 언어 / the README languages get the out-of-app previews
_PREVIEW_LOCALES = ("en", "ko")
# `/api/github/repos` 대신 돌려줄 데모 목록 — 저장소 추가 화면의 선택 칸이 실제 GitHub 계정을 보여 주지 않게.
# Demo answer for `/api/github/repos`, so the add-repository picker never shows a real GitHub account.
DEMO_GITHUB_REPOS = [
    {"full_name": "owner/demo-docs", "private": False, "description": "Documentation site"},
    {"full_name": "owner/demo-mobile", "private": True, "description": "Mobile client"},
    {"full_name": "owner/demo-infra", "private": True, "description": "Infrastructure as code"},
]
_STUBBED_PATHS = ("/api/github/repos",)
# 서버 쪽 바깥 호출은 죽은 프록시로 보낸다 — 실제 네트워크에 닿기 전에 로컬에서 실패한다(localhost 는 제외).
# Server-side outbound calls go to a dead proxy and fail locally; localhost is exempt.
_DEAD_PROXY = "http://127.0.0.1:1"
# Claude 를 부르는 분기에 들어가려면 키가 있어야 한다 — 캐시가 채운다. 빗나가도 `ANTHROPIC_BASE_URL` 이 죽은 주소다.
# A key is needed to reach the insight branches the cache fills; a miss still hits the harness's dead base URL.
_DUMMY_ANTHROPIC_KEY = "readme-capture-not-a-key"


def file_name(stem: str, locale: str) -> str:
    """`dashboard.png` · `dashboard.ko.png` — 영어가 README.md 의 기본 이미지다 / English is README.md's default."""
    return f"{stem}.png" if locale == "en" else f"{stem}.{locale}.png"


def route_policy(url: str) -> str:
    """브라우저 요청 하나의 처리 — 캡처 서버만 `allow`, GitHub 목록 API 는 `stub`, 나머지(외부 전부)는 `abort`.
    Per browser request: only the capture server is allowed, the GitHub list API is stubbed, everything else aborts."""
    base = urlsplit(BASE)
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:  # 읽을 수 없는 포트 — 못 가리면 끊는다 / an unreadable port aborts (fail closed)
        return "abort"
    if (parts.scheme, parts.hostname, port) != (base.scheme, base.hostname, base.port):
        return "abort"
    return "stub" if parts.path in _STUBBED_PATHS else "allow"


def isolated_env() -> dict[str, str]:
    """캡처 프로세스에 넣을 프록시 환경 — 서버가 내는 바깥 HTTP 는 죽은 프록시로 가서 실패한다.
    Proxy variables for the capture process: outbound HTTP from the server fails at a dead proxy."""
    env = {"NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env[key] = env[key.lower()] = _DEAD_PROXY
    return env


def _start_server(db_path: str):
    """앱을 임시 SQLite 로 띄우고 로그인 의존성을 demo 사용자로 우회한다.

    🔴 스키마 생성과 uvicorn 기동은 `e2e/conftest.py` 것을 **재사용**한다. 직접 짜면
    모델 등록 순서(빈 `Base.metadata` 로 create_all → 컬럼 없는 테이블)와 앱 부팅과의
    경합을 다시 밟는다 — 실측으로 둘 다 밟았다.
    Reuse the e2e harness: hand-rolling schema creation reproduces the empty-metadata and
    boot-race failures (both hit while writing this).
    """
    import requests  # noqa: PLC0415

    from e2e.conftest import _setup_e2e_db, _start_uvicorn  # noqa: PLC0415

    # 🔴 `_setup_e2e_db` 가 `src.database` 를 import 하며 설정을 짓는다 — 그 전에 자리표시 값을 넣는다.
    #    `.env` 가 없는 워크트리에서도 돌고, 있는 체크아웃에서도 `.env` 의 DB · 자격증명을 읽지 않는다
    #    (환경 변수가 `.env` 보다 앞선다). 세션 비밀은 실행마다 새로 만든다 — 소스에 비밀 꼴을 두지
    #    않는다. 나머지 설정은 `_start_uvicorn` 이 E2E 값으로 다시 못박고 `src.*` 를 새로 읽는다.
    # Settings are built on the first src import: give it placeholders first so no .env value is read.
    os.environ.update({"DATABASE_URL": f"sqlite:///{db_path}", "TELEGRAM_BOT_TOKEN": "readme-capture",
                       "TELEGRAM_CHAT_ID": "0", "SESSION_SECRET": secrets.token_hex(32)})
    _setup_e2e_db(db_path)
    server, thread = _start_uvicorn(db_path)

    from src.auth.session import CurrentUser, get_current_user, require_login  # noqa: PLC0415
    from src.main import app  # noqa: PLC0415

    demo = CurrentUser(id=1, github_login="demo", email="demo@example.com",
                       display_name="demo", plaintext_token="tok")
    app.dependency_overrides[require_login] = lambda: demo
    app.dependency_overrides[get_current_user] = lambda: demo
    # 인사이트 화면은 키가 있어야 캐시를 읽는 분기로 간다 — 시드한 캐시가 채우고, 빗나가도 하네스의 죽은 주소다.
    # The insight screens need a key to reach the cached branch; a miss still hits the harness's dead base URL.
    from src.config import settings  # noqa: PLC0415

    settings.anthropic_api_key = _DUMMY_ANTHROPIC_KEY

    for _ in range(60):
        try:
            if requests.get(f"{BASE}/health", timeout=1).status_code == 200:
                return server, thread
        except requests.RequestException:
            # 아직 안 떴을 뿐이다 — 기동 대기 중 연결 거부는 정상이라 재시도한다.
            # Not up yet; connection errors while polling are expected, so retry.
            pass
        time.sleep(0.5)
    server.should_exit = True
    raise RuntimeError("서버가 뜨지 않았다")


def _reveal_cards(page, selector: str, count: int) -> dict:
    """앞 `count` 장 카드를 차례로 화면에 들여 나타나게 하고, 다 나타났는지 스스로 잰 뒤 그 카드들을 감싸는 영역(문서
    좌표)을 돌려준다. 화면 아래 카드는 `.reveal { opacity: 0 }` 이라 스크롤로 들어올 때 `visible` 이 붙어야 보인다
    (`src/templates/base.html`) — 그대로 전체 페이지를 찍으면 빈 카드가 찍힌다(실측). 영역은 애니메이션이 끝난
    뒤에 잰다(움직이는 중의 위치는 끝 위치가 아니다). 못 재면 시간 초과로 멈춘다 — 빈 이미지를 남기지 않는다.
    Reveal the first `count` cards, self-check that they are opaque and settled, then return their union box."""
    for index in range(count):
        page.locator(selector).nth(index).scroll_into_view_if_needed()
    page.wait_for_function(
        """([sel, n]) => [...document.querySelectorAll(sel)].slice(0, n).length === n
               && [...document.querySelectorAll(sel)].slice(0, n).every(el => el.classList.contains('visible')
                   && getComputedStyle(el).opacity === '1'
                   && el.getAnimations().every(a => a.playState === 'finished'))""",
        arg=[selector, count], timeout=10_000)
    return page.evaluate(
        """([sel, n]) => {
               const r = [...document.querySelectorAll(sel)].slice(0, n).map(el => el.getBoundingClientRect());
               const top = Math.min(...r.map(b => b.top)) + scrollY, bottom = Math.max(...r.map(b => b.bottom)) + scrollY;
               const left = Math.min(...r.map(b => b.left)) + scrollX, right = Math.max(...r.map(b => b.right)) + scrollX;
               return {x: left - 24, y: top - 12, width: right - left + 48, height: bottom - top + 24};
           }""",
        [selector, count])


def _route(route) -> None:
    """브라우저 요청마다 `route_policy` 를 집행한다 — 끊은 바깥 요청은 찍어 남긴다.
    Enforce `route_policy` per browser request; aborted outbound requests are printed."""
    policy = route_policy(route.request.url)
    if policy == "allow":
        route.continue_()
    elif policy == "stub":
        route.fulfill(status=200, content_type="application/json", body=json.dumps(DEMO_GITHUB_REPOS))
    else:
        print(f"  ⛔ 바깥 요청 끊음: {route.request.url}")
        route.abort()


def shows_missing_key_notice(text: str) -> bool:
    """화면 글에 «AI 키 없음» 안내가 있는가 — 앱의 그 안내 문구(번역 카탈로그 `*.no_api_key`)는 모든 로케일에서
    환경 변수 이름을 그대로 담는다(시험이 카탈로그 전부로 잰다).
    Whether the screen shows the missing AI key notice; every catalog notice names the variable."""
    return "ANTHROPIC_API_KEY" in text


# 데이터가 없을 때만 그려지는 빈 상태 — 준비 표지(예: `.kpi-row`)는 데이터가 없어도 그려지므로, 이것이 보이면
# 시드가 화면에 닿지 않은 것이다(`src/templates/dashboard.html` · `repo_detail.html`).
# Empty states the app draws only without data; ready markers such as `.kpi-row` render either way.
EMPTY_STATES = (".dash-empty-state", ".repos-empty", ".chart-empty-state")


def _check_screen(page, shot: Shot, locale: str) -> None:
    """찍기 전 스스로 잰다 — 로케일이 맞고, 내용이 보이고, 빈 상태 · AI 키 없음 안내가 아니다. 아니면 저장하지
    않고 멈춘다.
    Self-check before saving: the locale matches, the content is visible, and neither an empty state nor
    a missing-key notice is shown."""
    lang = page.evaluate("document.documentElement.lang")
    if lang != locale:
        raise RuntimeError(f"{shot.stem}[{locale}]: 화면 언어가 {lang!r} 이다")
    page.locator(shot.ready).first.wait_for(state="visible", timeout=15_000)
    empty = [sel for sel in EMPTY_STATES if page.locator(f"{sel}:visible").count()]
    if empty:
        raise RuntimeError(f"{shot.stem}[{locale}]: 빈 상태가 보인다 {empty} — 시드가 화면에 닿았는지 확인")
    if shows_missing_key_notice(page.inner_text("body")):
        raise RuntimeError(f"{shot.stem}[{locale}]: AI 키 없음 안내가 찍힌다 — 캐시 · 더미 키를 확인")


def _capture(out_dir: Path, locale: str, analysis_id: int | None) -> list[Path]:
    """그 로케일의 Shot 을 모두 찍는다 — Shot 마다 새 브라우저 문맥(뷰포트 · 테마 · 로케일 · 요청 정책).
    Capture every shot of the locale, each in a fresh context with its viewport, theme, locale and request policy."""
    from playwright.sync_api import sync_playwright  # noqa: PLC0415

    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for shot in (s for s in SHOTS if locale in s.locales):
            if "{analysis_id}" in shot.path and analysis_id is None:
                raise RuntimeError(f"{shot.stem}: {locale} 에 대표 분석이 없다")
            ctx = browser.new_context(viewport={"width": shot.viewport[0], "height": shot.viewport[1]},
                                      base_url=BASE)
            ctx.route("**/*", _route)
            ctx.add_cookies([{"name": "preferred_language", "value": locale, "url": BASE}])
            # 🔴 키는 `sca-theme` 다 (`src/templates/base.html`). 초판은 `theme` 를 써서
            #    **아무 일도 하지 않았고**, 결과가 다크였던 건 그것이 기본값이기 때문이다 —
            #    지정한 척하며 지정하지 않는 줄이었다. 기본값이 바뀌면 조용히 다른 테마가 찍힌다.
            # The app reads `sca-theme`; the original `theme` write was a silent no-op that only
            # looked correct because dark is the default.
            ctx.add_init_script(f"localStorage.setItem('sca-theme', {json.dumps(shot.theme)})")
            page = ctx.new_page()
            out = out_dir / file_name(shot.stem, locale)
            page.goto(f"{BASE}{shot.path.format(analysis_id=analysis_id)}", wait_until="networkidle")
            _check_screen(page, shot, locale)
            page.wait_for_timeout(1500)
            if shot.clip is None:
                page.screenshot(path=str(out))
            else:
                page.screenshot(path=str(out), full_page=True, clip=_reveal_cards(page, shot.clip, _CARDS_IN_CLIP))
            ctx.close()
            _shrink(out)
            saved.append(out)
        if locale in _PREVIEW_LOCALES:
            saved += _capture_previews(browser, out_dir, locale)
        browser.close()
    return saved


def _capture_previews(browser, out_dir: Path, locale: str) -> list[Path]:
    """앱 밖 재현 화면(`readme_previews.render_channel`)을 `preview-<채널>` 로 찍는다 — 카드(`.preview`)만 담는다.
    Capture the out-of-app previews as `preview-<channel>`, the card only."""
    from readme_previews import CHANNELS, render_channel  # noqa: PLC0415 — scripts/ 의 형제 / a sibling

    saved = []
    for channel in CHANNELS:
        ctx = browser.new_context(viewport={"width": 920, "height": 900})
        ctx.route("**/*", _route)
        page = ctx.new_page()
        page.set_content(render_channel(channel, locale), wait_until="load")
        out = out_dir / file_name(f"preview-{channel}", locale)
        page.locator(".preview").screenshot(path=str(out))
        ctx.close()
        _shrink(out)
        saved.append(out)
    return saved


def _shrink(path: Path) -> None:
    """8-bit 팔레트로 다시 저장 — README 이미지는 수백 KB 를 쓸 이유가 없다."""
    try:
        from PIL import Image  # noqa: PLC0415
    except ImportError:
        print("  PIL 없음 — 최적화 생략")
        return
    before = path.stat().st_size
    with Image.open(path) as im:
        im.convert("P", palette=Image.ADAPTIVE, colors=256).save(path, optimize=True)
    print(f"  {path.name}: {before / 1024:.0f} KB → {path.stat().st_size / 1024:.0f} KB")


def main() -> int:
    # 🔴 `scripts/*.py` 전역 규칙 — 비-ASCII 출력이 cp949 콘솔에서 죽지 않게 한다.
    #    "이 스크립트는 안 쓴다" 는 판단을 두지 않는다(`test_stdout_encoding_guard.py`).
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass  # 캡처된 stream 등 reconfigure 미지원 — 무시 / stream without reconfigure

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--locale", choices=_LOCALES, action="append",
                    help="반복 지정 가능. 생략하면 전부.")
    ap.add_argument("--out", type=Path, default=OUT_DIR,
                    help="저장할 폴더(기본 docs/readme) — 시험 삼아 찍을 때 임시 폴더를 준다.")
    args = ap.parse_args()
    locales = args.locale or list(_LOCALES)
    # 서버가 내는 바깥 HTTP 는 서버를 띄우기 전에 막는다 / block server-side outbound HTTP before the server starts
    os.environ.update(isolated_env())

    # 🔴 Windows 는 서버 스레드가 SQLite 파일을 잡고 있어 정리에 실패한다 — 캡처를
    #    끝낸 뒤의 뒷정리 실패가 산출물을 버리게 하면 안 된다.
    # Windows holds the SQLite handle; cleanup failure must not discard the output.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db_path = str(Path(tmp) / "hero.db")
        server, _thread = _start_server(db_path)
        from readme_seed import seed  # noqa: PLC0415 — scripts/ 의 형제 모듈 / a sibling in scripts/

        featured = seed(db_path)
        try:
            for loc in locales:
                print(f"[{loc}] 캡처 중…")
                for out in _capture(args.out, loc, featured.get(loc)):
                    print(f"  저장: {out.as_posix()}")
        finally:
            server.should_exit = True
            time.sleep(0.5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
