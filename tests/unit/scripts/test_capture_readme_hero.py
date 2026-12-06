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
