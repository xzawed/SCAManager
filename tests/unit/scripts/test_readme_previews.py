"""README «결과가 도착하는 곳» 재현 화면 — 실제 메시지 생성 함수의 출력을 담고, 바깥을 부르지 않고, 데모 신원만 쓴다.
README "where results arrive" previews: they embed the real builders' output, load nothing external, name only demo identities.

재현 화면이 손으로 쓴 흉내라면 코드가 바뀌어도 그림은 그대로라 README 가 거짓을 그린다. 그래서 생성 함수를 바꿔 끼워
그 출력이 화면에 실리는지 잰다.
"""
import importlib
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


def remote_references(html: str) -> list[str]:
    """페이지 어디든 `//호스트` 꼴(스킴이 붙든 아니든) — 속성 · CSS · 글 어디에 있든 잡는다.
    Any `//host` reference anywhere in the page, with or without a scheme."""
    return re.findall(r"(?:[a-z][a-z0-9+.-]*:)?//[\w-][^\s\"'<>)]*", html, flags=re.I)


def foreign_identities(html: str) -> list[str]:
    """`example.com` 밖의 전자우편 주소와 `@이름` 멘션 — 스타일 블록(`@media`)은 뺀다.
    E-mail addresses outside example.com and @mentions, ignoring style blocks."""
    body = re.sub(r"(?is)<style\b.*?</style>", "", html)
    emails = re.findall(r"[\w.+-]+@(?!example\.com\b)[\w-]+\.[\w.-]+", body)
    mentions = re.findall(r"(?<![\w@/.+-])@[A-Za-z0-9][\w-]*", body)
    return emails + mentions


@pytest.mark.parametrize("locale", ["en", "ko"])
@pytest.mark.parametrize("channel", mod.CHANNELS)
def test_previews_load_nothing_external(channel, locale):
    assert remote_references(mod.render_channel(channel, locale)) == []


@pytest.mark.parametrize("locale", ["en", "ko"])
@pytest.mark.parametrize("channel", mod.CHANNELS)
def test_previews_name_only_demo_identities(channel, locale):
    html = mod.render_channel(channel, locale)
    assert foreign_identities(html) == []
    if channel != "cli":  # CLI 출력에는 저장소 이름이 없다 / the CLI output carries no repository name
        assert "owner/demo" in html


# 생성 함수가 낼 법한 바깥 참조 — 꼴마다 하나. 오늘의 생성 함수는 하나도 내지 않아서(실측) 위 두 시험만으로는
# 빈 집합을 잰다. 바꿔 끼운 생성 함수로 심어 지워지는지 잰다.
# Plausible outbound references, one per form. Today's builders emit none, so plant them through a swapped builder.
_PLANTED_REFERENCES = [
    '<img src="https://cdn.example.net/a.png">',
    '<img/src="https://cdn.example.net/b.png">',
    "<a href='https://example.net/x'>link</a>",
    '<img srcset="https://cdn.example.net/c.png 2x">',
    '<link rel="stylesheet" href="//cdn.example.net/s.css">',
    '<div style="background-image:url(\'https://cdn.example.net/bg.png\')">x</div>',
    '<div style=\'background:url("https://cdn.example.net/bg2.png")\'>x</div>',
    '<div style="background:url(https://cdn.example.net/bg3.png)">x</div>',
    "<style>@import 'https://fonts.example.net/f.css';</style>",
    '<style>@import url("https://fonts.example.net/g.css");</style>',
    '<table background="https://cdn.example.net/t.png"><tr><td>x</td></tr></table>',
    '<video poster="https://cdn.example.net/p.png"></video>',
    "<object data=//cdn.example.net/o.swf></object>",
    '<img alt="x"src="https://cdn.example.net/n.png">',
    '<meta http-equiv="refresh" content="1;url=https://cdn.example.net/">',
    "<div style=\"background-image:image-set('https://cdn.example.net/is.png' 1x)\">x</div>",
]

# 리뷰 글이 흔히 담는, 속성 · CSS 처럼 생긴 글 — 태그가 아니므로 그대로 남아야 한다(생성 함수가 이스케이프한 꼴)
# review text that merely looks like attributes or CSS; it is not markup and must survive as written
_TEXT_THAT_LOOKS_LIKE_MARKUP = (
    "Add alt text to <code>&lt;img src=logo.png&gt;</code> in the header. "
    "Set src = Path(root) before the loop; href=self.url is unused. "
    "Prefer url() over @import in CSS."
)


@pytest.mark.parametrize("channel", ["email", "telegram"])
def test_review_text_that_mentions_attributes_is_left_alone(channel, monkeypatch):
    """지우기는 태그 · 스타일 블록 안만 본다 — 글에 적힌 `src=` · `url()` · `@import` 를 지우면 생성 함수의 출력이
    아니게 된다. / The strip touches only tags and style blocks, never text."""
    target = _BUILDERS[channel][0]
    monkeypatch.setattr(target, lambda *args, **kwargs: f"<p>{_SENTINEL} {_TEXT_THAT_LOOKS_LIKE_MARKUP}</p>")
    assert _TEXT_THAT_LOOKS_LIKE_MARKUP in mod.render_channel(channel, "en")


@pytest.mark.parametrize("planted", _PLANTED_REFERENCES)
@pytest.mark.parametrize("channel", ["email", "telegram"])
def test_a_planted_outbound_reference_is_removed(channel, planted, monkeypatch):
    """HTML 을 내는 생성 함수가 바깥 참조를 심어도 재현 화면에서는 지워진다 — 계기는 먼저 그 꼴을 잡는다.
    A reference planted through an HTML builder is gone from the preview; the detector catches the form first."""
    assert remote_references(planted), f"계기가 이 꼴을 못 잡는다: {planted}"
    target = _BUILDERS[channel][0]
    monkeypatch.setattr(target, lambda *args, **kwargs: f"<p>{_SENTINEL}</p>{planted}")
    html = mod.render_channel(channel, "en")
    assert _SENTINEL in html
    assert remote_references(html) == []


@pytest.mark.parametrize("planted", ["alice@corp.example.org", "@alice", "cc @alice-b"])
@pytest.mark.parametrize("channel", sorted(_BUILDERS))
def test_a_planted_identity_is_caught(channel, planted, monkeypatch):
    """데모가 아닌 신원이 생성 함수에서 나오면 신원 계기가 렌더된 페이지에서 잡는다 / a non-demo identity is caught."""
    target, marker = _BUILDERS[channel]
    if isinstance(marker, dict):
        marker = {**marker, ("title" if channel == "discord" else "text"): f"{_SENTINEL} {planted}"}
    else:
        marker = marker.replace(_SENTINEL, f"{_SENTINEL} {planted}")
    monkeypatch.setattr(target, lambda *args, **kwargs: marker)
    html = mod.render_channel(channel, "en")
    assert _SENTINEL in html
    assert foreign_identities(html)


def test_the_preview_page_forbids_every_fetch():
    """페이지 머리의 첫 요소가 모든 가져오기를 막는 CSP 다 — 지우기가 놓친 꼴도 브라우저가 부르지 않는다.
    The first thing in the head after the charset is a CSP that forbids every fetch."""
    html = mod.render_channel("email", "en")
    head = re.search(r"(?is)<head>(.*?)</head>", html).group(1)
    first = re.match(r"\s*<meta charset=\"utf-8\">\s*(<meta [^>]*>)", head)
    assert first, head[:200]
    csp = first.group(1)
    assert 'http-equiv="Content-Security-Policy"' in csp
    policy = re.search(r'content="([^"]*)"', csp).group(1)
    directives = {d.split()[0]: d.split()[1:] for d in policy.split(";") if d.strip()}
    assert directives["default-src"] == ["'none'"]
    assert set(directives) <= {"default-src", "style-src", "img-src", "font-src"}
    assert all("http" not in " ".join(v) and "*" not in " ".join(v) for v in directives.values())


# Discord · Slack 생성 함수는 사전을 낸다 — 재현 화면이 그 열쇠 하나라도 빠뜨리면 카드가 비어도 시험은 모른다.
# 그래서 읽는 열쇠마다 다른 표식을 심고, 실제 생성 함수가 내는 열쇠가 모두 그 안에 있는지도 잰다.
# Dict builders: a distinct marker in every key the preview draws, and the real builder's keys all among them.
_FULL_MARKERS = {
    "discord": {
        "title": f"{_SENTINEL}-title", "description": f"{_SENTINEL}-description", "color": 0x123456,
        "fields": [{"name": f"{_SENTINEL}-field-name", "value": f"{_SENTINEL}-field-value", "inline": True}],
        "footer": {"text": f"{_SENTINEL}-footer"},
    },
    "slack": {
        "text": f"{_SENTINEL}-text",
        "attachments": [{"color": "#654321", "pretext": f"{_SENTINEL}-pretext", "text": f"{_SENTINEL}-att-text",
                         "fallback": "plain fallback",
                         "fields": [{"title": f"{_SENTINEL}-field-title", "value": f"{_SENTINEL}-field-value",
                                     "short": True}]}],
    },
}
# 화면에 그리지 않는 열쇠 — 배치 표시(inline · short)와 알림용 평문(fallback, Slack 앱 화면에 안 보인다)
# keys that are not drawn: layout flags and the notification-only fallback text
_UNDRAWN_KEYS = {"fields[].inline", "attachments[].fields[].short", "attachments[].fallback"}


def _key_paths(value, prefix: str = "") -> set[str]:
    """사전 · 목록 안의 열쇠 경로 — `attachments[].fields[].title` 꼴 / key paths inside nested dicts and lists."""
    if isinstance(value, dict):
        out = set()
        for key, inner in value.items():
            path = f"{prefix}{key}"
            out |= {path} | _key_paths(inner, path + ".")
        return out
    if isinstance(value, list):
        return set().union(*(_key_paths(item, prefix[:-1] + "[].") for item in value))
    return set()


def _sentinels(value) -> list[str]:
    """표식 사전 안의 표식 글 전부 / every marker string inside a marker dict."""
    if isinstance(value, dict):
        return [s for inner in value.values() for s in _sentinels(inner)]
    if isinstance(value, list):
        return [s for inner in value for s in _sentinels(inner)]
    return [value] if isinstance(value, str) and value.startswith(_SENTINEL) else []


@pytest.mark.parametrize("channel", sorted(_FULL_MARKERS))
def test_dict_previews_draw_every_key(channel, monkeypatch):
    marker = _FULL_MARKERS[channel]
    monkeypatch.setattr(_BUILDERS[channel][0], lambda *args, **kwargs: marker)
    html = mod.render_channel(channel, "en")
    assert _sentinels(marker)
    assert [s for s in _sentinels(marker) if s not in html] == []
    assert ("#123456" if channel == "discord" else "#654321") in html


@pytest.mark.parametrize("channel", sorted(_FULL_MARKERS))
def test_the_real_dict_builders_emit_only_drawn_keys(channel, monkeypatch):
    """실제 생성 함수의 출력 열쇠가 모두 위 표식이 그려 보인 열쇠 안에 있다 — 새 열쇠(예: Slack `blocks`)는 빨강이다.
    The real builder's keys are all drawn keys; a new key such as Slack `blocks` turns this red."""
    target = _BUILDERS[channel][0]
    module, _, name = target.rpartition(".")
    real = getattr(importlib.import_module(module), name)
    seen = []
    monkeypatch.setattr(target, lambda *args, **kwargs: seen.append(real(*args, **kwargs)) or seen[-1])
    mod.render_channel(channel, "en")
    assert seen and _key_paths(seen[0])
    assert _key_paths(seen[0]) - _key_paths(_FULL_MARKERS[channel]) - _UNDRAWN_KEYS == set()


def test_the_key_paths_flip():
    """계기 뒤집기 — 새 열쇠 하나 · 목록 안 새 열쇠 하나가 경로 차집합에 나타난다."""
    base = _key_paths(_FULL_MARKERS["slack"])
    assert "attachments[].fields[].title" in base
    grown = {**_FULL_MARKERS["slack"], "blocks": [{"type": "section"}]}
    assert _key_paths(grown) - base == {"blocks", "blocks[].type"}


@pytest.mark.parametrize("locale", ["en", "ko"])
@pytest.mark.parametrize("channel", [c for c in sorted(_BUILDERS) if c != "cli"])
def test_each_builder_is_asked_for_the_preview_locale(channel, locale, monkeypatch):
    """재현 화면의 로케일이 생성 함수의 `language` 로 간다 — 한글 화면에 영어 메시지가 실리지 않게.
    CLI 출력에는 언어 인자가 없다. / The preview locale reaches the builder; the CLI formatter takes none."""
    target, marker = _BUILDERS[channel]
    asked = []
    monkeypatch.setattr(target, lambda *args, **kwargs: asked.append(kwargs.get("language")) or marker)
    mod.render_channel(channel, locale)
    assert asked == [locale]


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
