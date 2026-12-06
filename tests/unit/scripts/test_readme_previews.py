"""README «결과가 도착하는 곳» 재현 화면 — 실제 메시지 생성 함수의 출력을 담고, 바깥을 부르지 않고, 데모 신원만 쓴다.
README "where results arrive" previews: they embed the real builders' output, load nothing external, name only demo identities.

재현 화면이 손으로 쓴 흉내라면 코드가 바뀌어도 그림은 그대로라 README 가 거짓을 그린다. 그래서 생성 함수를 바꿔 끼워
그 출력이 화면에 실리는지 잰다.
"""
import re
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_ROOT / "scripts"))
import readme_previews as mod  # noqa: E402

_SENTINEL = "PREVIEW-SENTINEL-7f3a"
# 채널 → (바꿔 끼울 생성 함수, 그 함수가 돌려주는 꼴의 표식)
# channel -> (builder to replace, a marker in the shape that builder returns)
_BUILDERS = {
    "github": ("src.notifier.github_comment._build_comment_from_result", _SENTINEL),
    "telegram": ("src.notifier.telegram._build_message", _SENTINEL),
    "discord": ("src.notifier.discord._build_embed",
                {"title": _SENTINEL, "description": "", "color": 0, "fields": []}),
    "slack": ("src.notifier.slack._build_payload",
              {"text": _SENTINEL, "attachments": []}),
    "email": ("src.notifier.email._build_html_body", f"<p>{_SENTINEL}</p>"),
    "cli": ("src.cli.formatter.format_result", _SENTINEL),
}


def test_every_channel_has_a_builder_under_test():
    assert set(_BUILDERS) == set(mod.CHANNELS)


@pytest.mark.parametrize("channel", sorted(_BUILDERS))
def test_each_channel_embeds_its_real_builder_output(channel, monkeypatch):
    target, marker = _BUILDERS[channel]
    monkeypatch.setattr(target, lambda *args, **kwargs: marker)
    assert _SENTINEL in mod.render_channel(channel, "en")


@pytest.mark.parametrize("channel", mod.CHANNELS)
def test_every_channel_renders_differently_per_locale(channel):
    assert mod.render_channel(channel, "en") != mod.render_channel(channel, "ko")


@pytest.mark.parametrize("channel", mod.CHANNELS)
def test_previews_load_nothing_external(channel):
    html = mod.render_channel(channel, "en")
    assert re.findall(r'(?:src|href|srcset)\s*=\s*["\']?\s*(?:https?:)?//', html, flags=re.I) == []
    assert "url(http" not in html.replace(" ", "").lower()


@pytest.mark.parametrize("channel", mod.CHANNELS)
def test_previews_name_only_demo_identities(channel):
    html = mod.render_channel(channel, "en")
    assert re.findall(r"[\w.+-]+@(?!example\.com\b)[\w-]+\.[\w.-]+", html) == []
    if channel != "cli":  # CLI 출력에는 저장소 이름이 없다 / the CLI output carries no repository name
        assert "owner/demo" in html


def test_cli_preview_turns_ansi_into_spans():
    html = mod.render_channel("cli", "en")
    assert "\x1b[" not in html and "<span" in html


def test_slack_preview_draws_grade_shortcodes_as_slack_shows_them():
    """Slack 은 `:large_blue_circle:` 을 그림으로 그린다 — 재현 화면이 단축 코드 글자를 그대로 두면 실제 모양과 다르다."""
    html = mod.render_channel("slack", "en")
    assert ":large_blue_circle:" not in html and "🔵" in html


def test_slack_shortcodes_follow_the_builders_grade_table(monkeypatch):
    """단축 코드 → 그림 글자 변환은 Slack 생성 함수의 등급 표에서 나온다 — 손으로 쓴 목록이면 표가 바뀔 때 남는다.
    The shortcode map is derived from the Slack builder's grade table, not a hand-written list."""
    monkeypatch.setattr("src.notifier.slack._SLACK_GRADE_EMOJI", {"B": ":blue_heart:"})
    html = mod.render_channel("slack", "en")
    assert ":blue_heart:" not in html and "🔵" in html


def test_the_entry_point_prints_one_preview_and_rejects_bad_arguments(capsys):
    """진입점 — `<채널> <로케일>` 로 재현 화면 HTML 한 장을 찍는다(디버깅용). 인자가 틀리면 사용법과 종료 코드 2."""
    assert mod.main([]) == 2
    assert mod.main(["fax", "en"]) == 2
    assert "usage" in capsys.readouterr().out
    assert mod.main(["telegram", "ko"]) == 0
    assert '<html lang="ko">' in capsys.readouterr().out


def test_an_unknown_channel_is_refused():
    with pytest.raises(ValueError):
        mod.render_channel("fax", "en")
