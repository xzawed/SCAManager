#!/usr/bin/env python3
"""README «결과가 도착하는 곳» 재현 화면 — 실제 메시지 생성 함수에 시드와 같은 데모 결과를 넣어 HTML 한 장으로 그린다.

README "where results arrive" previews: the real message builders, fed the seed's demo result, drawn as one HTML page.

## 왜 실제 생성 함수인가

PR 리뷰 댓글 · Telegram · Discord · Slack · 이메일 · CLI 화면은 앱 밖이라 캡처 서버로 찍을 수 없다. 손으로 흉내 낸
그림은 코드가 바뀌어도 그대로라 README 가 거짓을 그린다. 그래서 `src/notifier/*` · `src/cli/formatter.py` 의 생성
함수를 **그대로 불러** 그 출력을 담는다(시험이 생성 함수를 바꿔 끼워 출력이 실리는지 잰다).

## 모양

다른 서비스의 화면(상표 · 고유 UI)을 흉내 내지 않는다 — 중립 카드 · 터미널 모양에 채널 이름과 «재현» 표기를 단다.
출력 안의 링크 · 이미지 주소는 지운다(글은 남는다) — 그림이 바깥을 부르지 않게.

캡처: `scripts/capture_readme_hero.py` 가 `render_channel` 을 `page.set_content` 로 열어 찍는다.
"""
# 🔴 `src.*` 는 설정을 import 시점에 검증한다 — 호출하는 쪽(캡처 스크립트 · 시험)이 환경을 세운 뒤에 부르도록 함수 안에서 import 한다.
# `src.*` validates settings on import, so it is imported inside functions, after the caller has set the environment.
# pylint: disable=import-error,import-outside-toplevel
from __future__ import annotations

import html
import importlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import readme_seed  # noqa: E402 — scripts/ 의 형제 모듈 / a sibling in scripts/

CHANNELS = ("github", "telegram", "discord", "slack", "email", "cli")
_PR_NUMBER = 128
# 카드 머리의 채널 이름 · 재현 표기 / channel names and the reproduction note on each card
_LABELS = {
    "en": {"github": "GitHub pull request — review comment", "telegram": "Telegram — analysis summary",
           "discord": "Discord — webhook embed", "slack": "Slack — webhook attachment",
           "email": "Email — HTML report", "cli": "Terminal — python -m src.cli review",
           "note": "Reproduced from SCAManager's own message code with seeded demo data"},
    "ko": {"github": "GitHub 풀 리퀘스트 — 리뷰 댓글", "telegram": "Telegram — 분석 요약",
           "discord": "Discord — 웹훅 임베드", "slack": "Slack — 웹훅 첨부",
           "email": "이메일 — HTML 보고서", "cli": "터미널 — python -m src.cli review",
           "note": "SCAManager 의 실제 메시지 생성 코드에 시드한 데모 데이터를 넣어 재현한 화면"},
}
_ANSI = re.compile(r"\x1b\[([0-9;]*)m")
_ANSI_STYLE = {"1": "font-weight:700", "2": "opacity:.7", "31": "color:#f38ba8", "32": "color:#a6e3a1",
               "33": "color:#f9e2af", "34": "color:#89b4fa", "35": "color:#cba6f7", "36": "color:#94e2d5",
               "90": "color:#7f849c", "91": "color:#f38ba8", "92": "color:#a6e3a1", "93": "color:#f9e2af"}
_CSS = """
*{box-sizing:border-box} body{margin:0;padding:28px;background:#0f0f17;font:15px/1.55 system-ui,-apple-system,
"Segoe UI","Malgun Gothic",sans-serif;color:#cdd6f4}
.preview{width:860px;background:#1e1e2e;border:1px solid #313244;border-radius:14px;overflow:hidden}
.preview__head{display:flex;justify-content:space-between;align-items:center;padding:12px 18px;background:#181825;
border-bottom:1px solid #313244;font-size:13px;color:#a6adc8}
.preview__head b{color:#cdd6f4;font-size:14px}
.preview__body{padding:18px 22px}
.preview__note{padding:9px 18px;border-top:1px solid #313244;font-size:12px;color:#7f849c}
.md h1,.md h2,.md h3{margin:.6em 0 .4em;font-size:1.05em} .md table{border-collapse:collapse;margin:.5em 0}
.md td,.md th{border:1px solid #45475a;padding:4px 10px} .md code{background:#313244;padding:1px 5px;border-radius:4px}
.md blockquote{margin:.5em 0;padding:.2em .9em;border-left:3px solid #6c7086;color:#bac2de}
.msg{white-space:pre-wrap} .embed{display:flex;border-radius:8px;overflow:hidden;background:#181825}
.embed__bar{width:5px;flex:none} .embed__main{padding:12px 16px;flex:1}
.fields{display:grid;grid-template-columns:repeat(3,1fr);gap:8px 18px;margin-top:10px}
.fields dt{font-size:12px;color:#a6adc8} .fields dd{margin:0;font-weight:600}
.term{background:#11111b;font:13px/1.5 "Cascadia Mono",Consolas,monospace;white-space:pre-wrap;padding:16px;
border-radius:8px} .mail{background:#fff;color:#1e1e2e;border-radius:8px;padding:8px}
"""


@dataclass(frozen=True)
class DemoInputs:
    """생성 함수에 넣을 데모 결과 한 벌 / one demo result for the builders."""

    score: object
    static: list
    ai_review: object
    result: dict
    commit_sha: str


def demo_inputs(locale: str) -> DemoInputs:
    """시드의 대표 분석(`readme_seed.FEATURED[locale]`)을 생성 함수가 받는 객체로 옮긴다 — 점수는 항목의 합, 등급은 정본.
    The seed's featured analysis as builder inputs; the score is the sum of parts and the grade is canonical."""
    from src.analyzer.io.ai_review import AiReviewResult
    from src.analyzer.io.static import StaticAnalysisResult
    from src.analyzer.pure.registry import AnalysisIssue, Category, Severity
    from src.scorer.calculator import ScoreResult, calculate_grade

    item = readme_seed.FEATURED[locale]
    raw = item["result"]
    breakdown = dict(readme_seed.FEATURED_BREAKDOWN)
    total = sum(breakdown.values())
    grade = calculate_grade(total)
    score = ScoreResult(total=total, grade=grade, code_quality_score=breakdown["code_quality"],
                        security_score=breakdown["security"], breakdown=breakdown)
    by_file: dict[str, list] = {}
    for issue in raw["issues"]:
        by_file.setdefault(issue["file"], []).append(AnalysisIssue(
            tool=issue["tool"], severity=Severity(issue["severity"]), message=issue["message"],
            line=issue["line"], category=Category(issue["category"])))
    static = [StaticAnalysisResult(filename=name, issues=issues) for name, issues in by_file.items()]
    # 원시 척도(커밋 0–20 · 방향 0–20 · 테스트 0–10)는 항목 점수에서 거꾸로 낸다 / raw scales derived from the parts
    ai_review = AiReviewResult(
        commit_score=round(breakdown["commit_message"] * 20 / 15), ai_score=round(breakdown["ai_review"] * 20 / 25),
        test_score=round(breakdown["test_coverage"] * 10 / 15), summary=raw["ai_summary"],
        suggestions=list(raw["ai_suggestions"]), commit_message_feedback=raw["commit_message_feedback"],
        code_quality_feedback=raw["code_quality_feedback"], security_feedback=raw["security_feedback"],
        direction_feedback=raw["direction_feedback"], test_feedback=raw["test_feedback"],
        file_feedbacks=list(raw["file_feedbacks"]), status="success")
    result = {**raw, "score": total, "grade": grade, "breakdown": breakdown, "ai_review_status": "success",
              "commit_message": item["message"]}
    return DemoInputs(score=score, static=static, ai_review=ai_review, result=result,
                      commit_sha=readme_seed._sha(f"featured-{locale}"))  # pylint: disable=protected-access


def _builder(path: str):
    """`모듈.함수` 를 부를 때마다 찾는다 — 시험이 바꿔 끼운 생성 함수가 그대로 쓰이게.
    Resolve `module.function` at call time so a builder replaced by a test is the one used."""
    module, _, name = path.rpartition(".")
    return getattr(importlib.import_module(module), name)


_ATTR_VALUE = r"(?:\"[^\"]*\"|'[^']*'|[^\s>]+)"
# 값이 `//호스트`(스킴이 붙든 아니든)로 시작하는 속성 — 이름과 상관없이(background · poster · data …)
# an attribute whose value starts with `//host`, with or without a scheme, whatever its name
_REMOTE_VALUE = r"(?:\"\s*(?:[a-z][a-z0-9+.-]*:)?//[^\"]*\"|'\s*(?:[a-z][a-z0-9+.-]*:)?//[^']*'|(?:[a-z][a-z0-9+.-]*:)?//[^\s>]*)"


# 가져오거나 다른 곳으로 옮기기만 하는 요소(새로고침 meta 포함) — 통째로 뺀다
# elements that only fetch or navigate (a refresh meta included) — dropped whole
_LOADING_TAGS = re.compile(r"(?is)<(?:meta|base|link)\b[^>]*>")
_TAG = re.compile(r"<[a-zA-Z][^>]*>")
_STYLE_BLOCK = re.compile(r"(?is)(<style\b[^>]*>)(.*?)(</style>)")


def _strip_css(css: str) -> str:
    """CSS 안의 `url(…)` 은 none 으로, 따옴표 친 주소(`image-set('https://…')` 등)는 빈 글로, `@import` 는 통째로.
    url() becomes none, a quoted address becomes empty, @import goes."""
    css = re.sub(r"url\(\s*(?:\"[^\"]*\"|'[^']*'|[^)]*)\s*\)", "none", css, flags=re.I)
    css = re.sub(r"([\"'])\s*(?:[a-z][a-z0-9+.-]*:)?//.*?\1", "''", css, flags=re.I)
    return re.sub(r"@import\b[^;]*;?", "", css, flags=re.I)


def _strip_tag(tag: str) -> str:
    """태그 하나에서 링크 · 이미지 속성과 값이 주소인 속성을 지우고 style 속성의 CSS 를 거른다. 속성 앞은 공백 ·
    `/`(`<img/src=…>`) · 따옴표(`alt="x"src=…`) 모두 잡는다.
    Drop link/image attributes and any attribute whose value is an address; filter inline CSS."""
    tag = re.sub(rf"(?<=[\s/\"'])(?:href|src|srcset)\s*=\s*{_ATTR_VALUE}", "", tag, flags=re.I)
    tag = re.sub(rf"(?<=[\s/\"'])[^\s\"'<>/=]+\s*=\s*{_REMOTE_VALUE}", "", tag, flags=re.I)
    return _strip_css(tag)


def _strip_links(markup: str) -> str:
    """바깥을 부를 수 있는 참조를 지운다 — 태그와 `<style>` 블록 안만 본다. 글에 적힌 `src=` · `url()` · `@import`
    (리뷰 문장, 생성 함수가 이스케이프한 꼴)는 생성 함수의 출력 그대로 남는다. 놓친 꼴은 페이지의 CSP 가 막는다.
    Drop references that could fetch, inside tags and style blocks only — text stays as the builder wrote it.
    The page CSP stops whatever form this misses."""
    markup = _LOADING_TAGS.sub("", markup)
    markup = _STYLE_BLOCK.sub(lambda m: m.group(1) + _strip_css(m.group(2)) + m.group(3), markup)
    return _TAG.sub(lambda m: _strip_tag(m.group(0)), markup)


# 재현 화면은 아무것도 가져오지 않는다 — 인라인 스타일만 허용 / the preview fetches nothing; inline styles only
_CSP = "default-src 'none'; style-src 'unsafe-inline'"


def _slack_grade_shortcodes() -> dict[str, str]:
    """Slack 생성 함수의 등급 단축 코드 → 앱 공용 등급 그림 글자 — 두 표를 등급으로 잇는다(손으로 쓴 목록 없음).
    The Slack builder's grade shortcodes mapped to the shared grade emoji, joined on the grade."""
    from src.constants import GRADE_EMOJI
    from src.notifier import slack

    return {code: GRADE_EMOJI[grade] for grade, code in slack._SLACK_GRADE_EMOJI.items()  # pylint: disable=protected-access
            if grade in GRADE_EMOJI}


def _slack_mrkdwn(text: str) -> str:
    """Slack mrkdwn 의 굵게 · 기울임 · 코드 · `<주소|글>` 을 HTML 로 / a minimal mrkdwn renderer."""
    out = html.escape(text, quote=False)
    for code, emoji in _slack_grade_shortcodes().items():
        out = out.replace(code, emoji)
    out = re.sub(r"&lt;[^|&]*\|([^&]*)&gt;", r"\1", out)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<b>\1</b>", out)
    return re.sub(r"(?<![\w_])_([^_\n]+)_(?![\w_])", r"<i>\1</i>", out)


def _ansi_to_html(text: str) -> str:
    """CLI 의 ANSI 색 코드를 `<span style>` 로 / ANSI colour codes as spans."""
    out, open_spans, pos = [], 0, 0
    for match in _ANSI.finditer(text):
        out.append(html.escape(text[pos:match.start()], quote=False))
        pos = match.end()
        codes = [c for c in match.group(1).split(";") if c]
        if not codes or codes == ["0"]:
            out.append("</span>" * open_spans)
            open_spans = 0
            continue
        style = ";".join(_ANSI_STYLE[c] for c in codes if c in _ANSI_STYLE)
        out.append(f'<span style="{style}">')
        open_spans += 1
    out.append(html.escape(text[pos:], quote=False))
    out.append("</span>" * open_spans)
    return "".join(out)


def _body(channel: str, locale: str, demo: DemoInputs) -> str:
    args = (readme_seed.REPO, demo.commit_sha, demo.score, demo.static, _PR_NUMBER, demo.ai_review)
    kwargs = {"language": locale, "result": demo.result}
    if channel == "github":
        import markdown

        text = _builder("src.notifier.github_comment._build_comment_from_result")(demo.result, language=locale)
        head = f"<p><b>{readme_seed.REPO}</b> #{_PR_NUMBER}</p>"
        return head + f'<div class="md">{markdown.markdown(text, extensions=["tables", "fenced_code"])}</div>'
    if channel == "telegram":
        return f'<div class="msg">{_builder("src.notifier.telegram._build_message")(*args, **kwargs)}</div>'
    if channel == "discord":
        import markdown

        embed = _builder("src.notifier.discord._build_embed")(*args, **kwargs)
        fields = "".join(f"<div><dt>{html.escape(str(f['name']))}</dt><dd>{html.escape(str(f['value']))}</dd></div>"
                         for f in embed.get("fields", []))
        footer = html.escape(str((embed.get("footer") or {}).get("text", "")))
        return (f'<div class="embed"><div class="embed__bar" style="background:#{int(embed.get("color", 0)):06x}">'
                f'</div><div class="embed__main"><b>{html.escape(str(embed.get("title", "")))}</b>'
                f'<div class="md">{markdown.markdown(str(embed.get("description", "")), extensions=["nl2br"])}</div>'
                f'<dl class="fields">{fields}</dl><small>{footer}</small></div></div>')
    if channel == "slack":
        payload = _builder("src.notifier.slack._build_payload")(*args, **kwargs)
        parts = [f'<div class="msg">{_slack_mrkdwn(str(payload.get("text", "")))}</div>']
        for att in payload.get("attachments", []):
            fields = "".join(f"<div><dt>{html.escape(str(f['title']))}</dt><dd>{html.escape(str(f['value']))}</dd>"
                             "</div>" for f in att.get("fields", []))
            parts.append(f'<div class="embed"><div class="embed__bar" style="background:{att.get("color", "#6366f1")}">'
                         f'</div><div class="embed__main"><div class="msg">{_slack_mrkdwn(str(att.get("pretext", "")))}'
                         f'</div><dl class="fields">{fields}</dl><div class="msg">'
                         f'{_slack_mrkdwn(str(att.get("text", "")))}</div></div></div>')
        return "".join(parts)
    if channel == "email":
        body = _builder("src.notifier.email._build_html_body")(*args, **kwargs)
        body = re.sub(r"(?is)</?(?:html|head|body)[^>]*>|<meta[^>]*>|<title>.*?</title>", "", body)
        return f'<div class="mail">{body}</div>'
    if channel == "cli":
        text = _builder("src.cli.formatter.format_result")(demo.score, demo.static, demo.ai_review, use_color=True)
        prompt = '<span style="color:#a6e3a1">$</span> python -m src.cli review --base main\n'
        return f'<div class="term">{prompt}{_ansi_to_html(text)}</div>'
    raise ValueError(f"모르는 채널: {channel!r}")


def render_channel(channel: str, locale: str) -> str:
    """채널 하나의 재현 화면 — 완결된 HTML 한 장(바깥 참조 없음) / one channel's preview as a self-contained page."""
    if channel not in CHANNELS:
        raise ValueError(f"모르는 채널: {channel!r}")
    labels = _LABELS[locale if locale in _LABELS else "en"]
    body = _strip_links(_body(channel, locale, demo_inputs(locale)))
    return (f'<!DOCTYPE html><html lang="{locale}"><head><meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="{_CSP}"><style>{_CSS}</style></head><body>'
            f'<div class="preview"><div class="preview__head"><b>{html.escape(labels[channel])}</b>'
            f'<span>{readme_seed.REPO}</span></div><div class="preview__body">{body}</div>'
            f'<div class="preview__note">{html.escape(labels["note"])}</div></div></body></html>')


def main(argv: list[str] | None = None) -> int:
    """`<채널> <로케일>` 의 재현 화면 HTML 을 찍는다 — 브라우저로 열어 모양을 볼 때(디버깅용).
    Print one preview page for `<channel> <locale>`, to open in a browser while adjusting the look."""
    # 🔴 `scripts/*.py` 전역 규칙 — 비-ASCII 출력이 cp949 콘솔에서 죽지 않게 한다(`test_stdout_encoding_guard.py`).
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass  # 캡처된 stream 등 reconfigure 미지원 — 무시 / stream without reconfigure
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] not in CHANNELS:
        print(f"사용 / usage: py -3 scripts/readme_previews.py <{'|'.join(CHANNELS)}> <en|ko>")
        return 2
    print(render_channel(args[0], args[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
