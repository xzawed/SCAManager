#!/usr/bin/env python3
"""README 스크린샷 재생성 — 현재 코드에서 로케일마다 대시보드 · 분석 상세 1장씩.

Regenerate the README screenshots from the current code: the dashboard and one analysis, per locale.

## 왜 이 스크립트가 필요한가

`docs/design/brief/screenshots/` 의 디자인 브리프 덤프는 gitignore 대상이고 실제로
**낡았다**(2026-05-25 캡처 vs 그 뒤로도 바뀐 UI). README 가 렌더링하는 이미지는 git 에
들어가므로 같은 방식으로 낡으면 **문서가 거짓을 그린다**. 재생성 수단을 코드로 남겨
UI 를 바꾼 사람이 한 줄로 다시 찍을 수 있게 한다.

`scripts/capture_design_screenshots.py` 는 이 용도로 쓸 수 없다 — 브라우저 세션 쿠키를
손으로 넣어야 하고, 출력이 gitignore 대상 디렉토리다.

## 무엇을 그리나

빈 대시보드는 히어로로 쓸 수 없다(모든 KPI 가 0, 빈 상태 일러스트). 그래서 7일치 분석 이력과
로케일마다 «대표 분석» 하나를 **시드**한다(`scripts/readme_seed.py`) — 그 사실은 README 캡션에
명시돼 있어야 한다. 비용 카드는 `$0.0000` 으로 남는다: 시드는 `analyses` 만 만들고 실제 API 호출
기록이 없기 때문이다. **비용을 지어내지 않는다.**

사용법 / Usage:
    py -3 scripts/capture_readme_hero.py            # en + ko 둘 다
    py -3 scripts/capture_readme_hero.py --locale ko
"""
# 🔴 이 스크립트는 리포 루트를 `sys.path` 에 넣은 뒤에야 리포 모듈을 볼 수 있고,
#    playwright·PIL·uvicorn 은 캡처할 때만 필요하다(문서 갱신용 도구가 import 만으로
#    무거운 의존을 끌면 안 된다). 두 패턴 모두 의도된 것이라 여기서 끈다.
# Both patterns are deliberate: path bootstrap precedes repo imports, and the heavy
# capture-only dependencies stay lazy.
# pylint: disable=import-error,wrong-import-position,import-outside-toplevel
from __future__ import annotations

import argparse
import os
import secrets
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# 🔴 `sys.path` 를 세운 **뒤에야** 리포 모듈을 import 할 수 있다 — E402 는 그 순서의
#    필연적 결과이지 실수가 아니다. 포트/URL 은 e2e 하네스와 하나로 유지한다.
# The path bootstrap must precede this import; E402 here is intentional.
from e2e.conftest import BASE_URL as BASE  # noqa: E402

OUT_DIR = ROOT / "docs" / "readme"

# 로케일마다 찍는 화면 — (파일 이름 앞부분, 경로). 분석 상세는 그 로케일의 대표 분석이다.
# Screens per locale: (file stem, path); the analysis is that locale's featured one.
# 담을 카드가 None 이면 첫 화면을, 아니면 그 선택자의 앞 세 카드(항목 점수 · AI 요약 · 제안)를 이어 담는다.
# With a card selector, capture the first three matching cards (breakdown, AI summary, suggestions) together.
_SCREENS = (("dashboard", "/dashboard", None),
            ("analysis", "/repos/owner/demo/analyses/{analysis_id}", ".ad-breakdown, .ad-breakdown ~ .card.reveal"))
_CARDS_IN_CLIP = 3
_LOCALES = ("en", "ko")
# README 는 GitHub 의 밝은/어두운 크롬 양쪽에서 읽혀야 해 다크로 고정한다.
# Fixed to dark: the README is read against both GitHub chromes.
THEME = "dark"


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


def _file_name(stem: str, locale: str) -> str:
    """`dashboard.png` · `dashboard.ko.png` — 영어가 README.md 의 기본 이미지다 / English is README.md's default."""
    return f"{stem}.png" if locale == "en" else f"{stem}.{locale}.png"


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


def _capture(locale: str, analysis_id: int) -> list[Path]:
    from playwright.sync_api import sync_playwright  # noqa: PLC0415

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    saved = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1400, "height": 980}, base_url=BASE)
        ctx.add_cookies([{"name": "preferred_language", "value": locale,
                          "url": BASE}])
        page = ctx.new_page()
        page.goto(f"{BASE}/dashboard", wait_until="networkidle")
        # 🔴 키는 `sca-theme` 다 (`src/templates/base.html`). 초판은 `theme` 를 써서
        #    **아무 일도 하지 않았고**, 결과가 다크였던 건 그것이 기본값이기 때문이다 —
        #    지정한 척하며 지정하지 않는 줄이었다. 기본값이 바뀌면 조용히 다른 테마가 찍힌다.
        # The app reads `sca-theme`; the original `theme` write was a silent no-op that only
        # looked correct because dark is the default.
        page.evaluate(f"localStorage.setItem('sca-theme','{THEME}')")
        for stem, path, cards in _SCREENS:
            out = OUT_DIR / _file_name(stem, locale)
            page.goto(f"{BASE}{path.format(analysis_id=analysis_id)}", wait_until="networkidle")
            page.wait_for_timeout(2000)
            if cards is None:
                page.screenshot(path=str(out))
            else:
                page.screenshot(path=str(out), full_page=True, clip=_reveal_cards(page, cards, _CARDS_IN_CLIP))
            _shrink(out)
            saved.append(out)
        browser.close()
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
    args = ap.parse_args()
    locales = args.locale or list(_LOCALES)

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
                for out in _capture(loc, featured[loc]):
                    print(f"  저장: {out.relative_to(ROOT).as_posix()}")
        finally:
            server.should_exit = True
            time.sleep(0.5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
