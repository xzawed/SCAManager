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
    """서버 쪽 바깥 호출은 죽은 프록시로 막는다 — 실제 네트워크에 닿기 전에 로컬에서 실패한다."""
    for key, value in mod.isolated_env().items():
        monkeypatch.setenv(key, value)
    with pytest.raises(httpx.HTTPError):
        httpx.get("https://api.github.com/zen", timeout=3)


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
