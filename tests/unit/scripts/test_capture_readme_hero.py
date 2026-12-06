"""README 캡처 계획 — 화면 표가 관리자 화면 · 같은 파일 이름 · 빈 화면을 찍지 않고, 캡처가 바깥으로 요청을 내지 않는다.
README capture plan: no admin screen, no file-name clash, every shot waits for content, and nothing leaves the machine.

README 이미지는 공개 리포에 커밋된다 — 관리자 화면이나 실제 GitHub · Anthropic 응답이 찍히면 되돌릴 수 없다.
"""
import sys
from pathlib import Path

import httpx
import pytest

_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_ROOT / "scripts"))
sys.path.insert(0, str(_ROOT))
import capture_readme_hero as mod  # noqa: E402

BASE = mod.BASE


def test_no_shot_points_at_an_admin_page():
    assert mod.SHOTS, "화면 표가 비었다 — 계기 공허"
    assert [s.path for s in mod.SHOTS if s.path.startswith("/admin")] == []


def test_every_shot_writes_a_distinct_file():
    names = [mod.file_name(s.stem, locale) for s in mod.SHOTS for locale in s.locales]
    assert len(names) == len(set(names)), sorted(n for n in names if names.count(n) > 1)


def test_every_shot_waits_for_its_content():
    assert [s.stem for s in mod.SHOTS if not s.ready.strip()] == []


def test_english_is_the_default_image_and_other_locales_are_suffixed():
    assert mod.file_name("dashboard", "en") == "dashboard.png"
    assert mod.file_name("dashboard", "ko") == "dashboard.ko.png"


@pytest.mark.parametrize("url, want", [
    (f"{BASE}/dashboard", "allow"),
    (f"{BASE}/static/css/app.css", "allow"),
    (f"{BASE}/api/github/repos", "stub"),
    ("https://api.github.com/user/repos", "abort"),
    ("https://api.anthropic.com/v1/messages", "abort"),
    ("https://fonts.googleapis.com/css2?family=Inter", "abort"),
    (f"{BASE.replace('localhost', 'localhost.evil.example')}/x", "abort"),
    (f"{BASE}0/dashboard", "abort"),
])
def test_route_policy(url, want):
    assert mod.route_policy(url) == want


def test_the_github_stub_lists_only_demo_repos():
    assert mod.DEMO_GITHUB_REPOS
    assert all(set(r) >= {"full_name", "private"} for r in mod.DEMO_GITHUB_REPOS)
    assert all(r["full_name"].startswith("owner/demo") for r in mod.DEMO_GITHUB_REPOS)


def test_isolated_env_stops_an_outbound_call(monkeypatch):
    """서버 쪽 바깥 호출은 죽은 프록시로 막는다 — 실제 네트워크에 닿기 전에 로컬에서 실패한다.
    실패의 꼴까지 잰다: 죽은 프록시는 연결 거부, 네트워크가 없는 PC 는 이름 풀이 실패다 — 오프라인으로 초록이 되지 않게.
    The failure must be the dead proxy refusing, not a name-resolution failure on an offline machine."""
    for key, value in mod.isolated_env().items():
        monkeypatch.setenv(key, value)
    with pytest.raises(httpx.ConnectError) as caught:
        httpx.get("https://api.github.com/zen", timeout=3)
    chain, exc = [], caught.value
    while exc is not None:
        chain.append(exc)
        exc = exc.__cause__ or exc.__context__
    assert any(isinstance(e, ConnectionRefusedError) for e in chain), [type(e).__name__ for e in chain]


# witness-corpus: 앱이 AI 키 없음을 알리는 번역 문구 키들 — 화면마다 다른 문장이고 로케일마다 글이 다르다
_MISSING_KEY_NOTICES = [
    "dashboard.insight.no_api_key",
    "analysis_detail.ai_defaults.no_api_key",
    "errors.no_api_key",
]


def _catalog(locale: str) -> dict:
    import json  # noqa: PLC0415 — 이 시험들만 쓴다 / only these tests use it

    return json.loads((_ROOT / "src" / "i18n" / "translations" / f"{locale}.json").read_text(encoding="utf-8"))


def _flatten(node, path=()):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _flatten(value, path + (key,))
    else:
        yield ".".join(path), node


@pytest.mark.parametrize("locale", ["en", "ko", "ja"])
def test_every_missing_key_notice_is_caught_in_every_locale(locale):
    """캡처가 «AI 키 없음» 화면을 찍으면 멈춰야 한다 — 앱의 실제 안내 문구 전부를 로케일마다 잡는다."""
    texts = dict(_flatten(_catalog(locale)))
    for key in _MISSING_KEY_NOTICES:
        assert mod.shows_missing_key_notice(f"<main>{texts[key]}</main>"), (locale, key)


def test_the_notice_corpus_is_every_no_api_key_entry_in_the_catalog():
    """닫기 — 코퍼스가 카탈로그의 `*.no_api_key` 전부와 같다(새 안내가 생기면 여기서 red)."""
    keys = {key for key, _ in _flatten(_catalog("en")) if key.rsplit(".", 1)[-1] == "no_api_key"}
    assert keys == set(_MISSING_KEY_NOTICES)


def test_an_ordinary_screen_is_not_a_missing_key_notice():
    import readme_seed  # noqa: PLC0415

    assert not mod.shows_missing_key_notice(readme_seed.FEATURED["en"]["result"]["ai_summary"])


# ── 캡처가 판정 함수를 실제로 거는가 ────────────────────────────────────────────────
# 판정 함수(route_policy · isolated_env · shows_missing_key_notice)만 시험하면, 캡처가 그것을 부르지 않게 바뀌어도
# 초록이다. 가짜 Playwright 로 `_capture` 를 돌려 문맥마다 요청 정책이 걸리고, 키 없음 화면에서 멈추는지 잰다.
# Run `_capture` against a fake Playwright: every context routes requests, and a missing-key screen stops it.

class _FakeLocator:
    def __init__(self, page, selector=""):
        self._page, self._selector = page, selector
        self.first = self

    def nth(self, _index):
        return self

    def wait_for(self, **_kwargs):
        if self._page.browser.never_ready:
            raise TimeoutError(f"준비 표지가 뜨지 않았다: {self._selector}")

    def count(self):
        return sum(sel in self._selector for sel in self._page.browser.visible_empty)

    def scroll_into_view_if_needed(self):
        return None

    def screenshot(self, path):
        self._page.shoot(path)


class _FakePage:
    def __init__(self, ctx):
        self._ctx = ctx
        self.browser = ctx.browser

    def goto(self, url, **_kwargs):
        self._ctx.log.append("goto")

    def set_content(self, _markup, **_kwargs):
        self._ctx.log.append("set_content")

    def evaluate(self, expression, _arg=None):
        if "documentElement.lang" in expression:
            return self._ctx.browser.lang or self._ctx.locale
        return {"x": 0, "y": 0, "width": 10, "height": 10}

    def wait_for_function(self, *_args, **_kwargs):
        return None

    def locator(self, selector):
        return _FakeLocator(self, selector)

    def inner_text(self, _selector):
        return self._ctx.browser.body_text

    def wait_for_timeout(self, _ms):
        return None

    def screenshot(self, path, **_kwargs):
        self.shoot(path)

    def shoot(self, path):
        Path(path).write_bytes(b"png")
        self._ctx.log.append("screenshot")


class _FakeContext:
    def __init__(self, browser):
        self.browser, self.log, self.routes, self.locale = browser, [], [], None

    def route(self, pattern, handler):
        self.routes.append((pattern, handler))
        self.log.append("route")

    def add_cookies(self, cookies):
        self.locale = next(c["value"] for c in cookies if c["name"] == "preferred_language")

    def add_init_script(self, _script):
        return None

    def new_page(self):
        self.log.append("new_page")
        return _FakePage(self)

    def close(self):
        return None


class _FakeBrowser:
    def __init__(self, body_text, *, lang=None, never_ready=False, visible_empty=()):
        self.body_text, self.contexts = body_text, []
        # 화면이 내는 언어(없으면 쿠키 로케일) · 준비 표지가 끝내 안 뜸 · 보이는 빈 상태 선택자
        # the page's language (default: the cookie locale), a ready marker that never shows, visible empty states
        self.lang, self.never_ready, self.visible_empty = lang, never_ready, tuple(visible_empty)

    def new_context(self, **_kwargs):
        self.contexts.append(_FakeContext(self))
        return self.contexts[-1]

    def close(self):
        return None


def _fake_playwright(monkeypatch, browser):
    """`playwright.sync_api.sync_playwright` 를 가짜 브라우저 하나를 내는 것으로 바꾼다 / swap in a fake browser."""
    import contextlib  # noqa: PLC0415
    import types  # noqa: PLC0415

    @contextlib.contextmanager
    def fake():
        yield types.SimpleNamespace(chromium=types.SimpleNamespace(launch=lambda: browser))

    monkeypatch.setattr("playwright.sync_api.sync_playwright", fake)
    monkeypatch.setattr(mod, "_shrink", lambda _path: None)


def test_every_capture_context_routes_requests_before_opening_a_page(monkeypatch, tmp_path):
    browser = _FakeBrowser(body_text="Dashboard")
    _fake_playwright(monkeypatch, browser)
    saved = mod._capture(tmp_path, "en", analysis_id=1)  # pylint: disable=protected-access
    assert saved and browser.contexts, "아무것도 찍지 않았다 — 계기가 비었다"
    assert any("set_content" in ctx.log for ctx in browser.contexts), "재현 화면 문맥을 하나도 못 봤다"
    for ctx in browser.contexts:
        assert ctx.routes == [("**/*", mod._route)]  # pylint: disable=protected-access
        assert ctx.log.index("route") < ctx.log.index("new_page")


def test_the_capture_stops_before_saving_a_missing_key_screen(monkeypatch, tmp_path):
    browser = _FakeBrowser(body_text="Set ANTHROPIC_API_KEY to enable AI review")
    _fake_playwright(monkeypatch, browser)
    with pytest.raises(RuntimeError, match="AI"):
        mod._capture(tmp_path, "en", analysis_id=1)  # pylint: disable=protected-access
    assert list(tmp_path.iterdir()) == []


class _ServerStarted(Exception):
    """가짜 서버 시작이 던진다 — main 을 서버 앞에서 멈춘다 / raised by the fake server start."""


def test_main_isolates_the_server_before_starting_it(monkeypatch, tmp_path):
    """서버를 띄우는 순간 바깥 HTTP 를 막는 환경이 이미 걸려 있다 / the isolation env is set when the server starts."""
    expected = mod.isolated_env()
    # 🔴 delenv(raising=False) 는 없던 열쇠를 기록하지 않아 main 이 넣은 프록시가 뒤 시험들에 남는다 — setenv 로
    #    기록해 두면 시험이 끝날 때 원래대로(없던 열쇠는 지움) 돌아간다.
    # delenv records nothing for an absent key, so main()'s proxies would leak into later tests; setenv records it.
    for key in expected:
        monkeypatch.setenv(key, "")
    seen = {}

    def fake_start(_db_path):
        import os  # noqa: PLC0415
        seen.update({key: os.environ.get(key) for key in expected})
        raise _ServerStarted

    monkeypatch.setattr(mod, "_start_server", fake_start)
    monkeypatch.setattr(sys, "argv", ["capture_readme_hero.py", "--locale", "en", "--out", str(tmp_path)])
    with pytest.raises(_ServerStarted):
        mod.main()
    assert seen == expected


@pytest.mark.parametrize("browser_kwargs, match", [
    ({"lang": "en"}, "언어"),
    ({"never_ready": True}, "준비"),
    ({"visible_empty": [".dash-empty-state"]}, "빈 상태"),
], ids=["wrong-locale", "content-never-appears", "empty-state"])
def test_the_capture_stops_before_saving_a_wrong_screen(browser_kwargs, match, monkeypatch, tmp_path):
    """로케일이 다르거나 · 내용이 끝내 안 뜨거나 · 데이터 없는 빈 상태가 보이면 저장 전에 멈춘다.
    A wrong locale, content that never shows, or a visible empty state stops the capture before saving."""
    browser = _FakeBrowser(body_text="Dashboard", **browser_kwargs)
    _fake_playwright(monkeypatch, browser)
    with pytest.raises((RuntimeError, TimeoutError), match=match):
        mod._capture(tmp_path, "ko", analysis_id=1)  # pylint: disable=protected-access
    assert list(tmp_path.iterdir()) == []


def test_every_empty_state_selector_is_a_class_the_app_renders():
    """빈 상태 선택자마다 앱 템플릿에 실제로 있는 클래스다 — 없는 이름이면 검사가 늘 초록이다.
    Each empty-state selector is a class some template renders; an unknown name would never fire."""
    import re  # noqa: PLC0415

    templates = " ".join(p.read_text(encoding="utf-8") for p in (_ROOT / "src" / "templates").glob("*.html"))
    rendered = set(re.findall(r'class="([^"]+)"', templates))
    classes = {c for attr in rendered for c in attr.split()}
    assert mod.EMPTY_STATES
    assert [sel for sel in mod.EMPTY_STATES if sel.lstrip(".") not in classes] == []
