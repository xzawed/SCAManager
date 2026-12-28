"""화면 스크립트가 값을 «글자» 로만 다루는지 본다.

이벤트 속성에 템플릿을 끼우지 않고, 미리보기 표는 HTML 을 조립하지 않는다.

Page scripts must treat values as text: no template output inside event attributes, no HTML assembly in the preset table.
"""
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from ._code_view import template_code

_TEMPLATES = Path(__file__).resolve().parents[3] / "src" / "templates"


class _Handlers(HTMLParser):
    """`on…` · `hx-on…` 속성의 값을 모은다. / Collects the values of `on…` and `hx-on…` attributes."""

    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        self.found += [(tag, name, value or "") for name, value in attrs if re.match(r"(data-)?(hx-)?on", name)]


def _handlers(source: str) -> list[tuple]:
    # 템플릿 식 · 문의 따옴표가 속성을 끊지 않게 표지로 바꾼다. / Quotes inside template tags would end the attribute.
    parser = _Handlers()
    parser.feed(re.sub(r"\{\{.*?\}\}|\{%.*?%\}", " TEMPLATE ", template_code(source), flags=re.S))
    return parser.found


def _templated(source: str) -> list[tuple]:
    return [handler for handler in _handlers(source) if "TEMPLATE" in handler[2]]


def test_no_event_attribute_contains_template_output():
    seen = 0
    for path in sorted(_TEMPLATES.rglob("*.html")):
        source = path.read_text(encoding="utf-8")
        seen += len(_handlers(source))
        assert _templated(source) == [], path.name
    assert seen > 0


# witness-corpus: 이벤트 속성에 템플릿을 끼우는 여러 꼴 — 위 식의 글자가 아니라 이 리포와 Jinja 문서에서 쓰는 표기다
_TEMPLATED = [
    "<form onsubmit='go({{ 'a' | tojson }})'>",
    '<button onclick="go(\'{{ name }}\')">',
    '<input ONCHANGE="{% if auto %}this.form.submit(){% endif %}">',
    '<a {% if x %}onclick="{{ y }}"{% endif %}>',
    '<a hx-on:click="go({{ x }})">',
    '<a data-hx-on-click="go({{ x }})">',
    "<a\n  onclick='go({{\n x\n }})'>",
]


@pytest.mark.parametrize("source", _TEMPLATED)
def test_the_scan_sees_a_templated_handler(source):
    assert len(_templated(source)) == 1


def test_the_scan_leaves_plain_handlers_alone():
    assert not _templated("<form data-ask=\"{{ 'a' }}\" onsubmit=\"go(this.dataset.ask)\">")
    assert not _templated('<!-- <a onclick="{{ x }}"> --><a onclick="go()">')


def test_the_preset_table_is_built_from_text():
    source = template_code((_TEMPLATES / "settings.html").read_text(encoding="utf-8"))
    body = source[source.index("function renderPresetDiff("):source.index("function applyPreset(")]
    assert re.findall(r"\.(innerHTML|outerHTML|insertAdjacentHTML)\b", body) == []
    assert re.findall(r"\.textContent = ", body)
