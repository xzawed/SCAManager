"""파일 하나만 떼어 분석해서 생긴 Go 오류로 감점하지 않는다 — 다른 파일의 이름을 못 찾은 것은 «못 봄» 이다.

Errors caused by analyzing one Go file alone cost no points; the file is reported as unread instead.
"""
from __future__ import annotations

import json
import subprocess
from unittest.mock import patch

import pytest

from src.analyzer.io.tools.golangci_lint import _GolangciLintAnalyzer
from src.analyzer.pure.registry import AnalyzeContext, FileNotReadable


def _go_verdict(tmp_path, *found):
    """린터가 (린터 이름, 글) 들을 낸 파일의 결과 — 이슈 글 목록, 못 읽었으면 "unread"."""
    source = tmp_path / "probe.go"
    source.write_text("package main\n", encoding="utf-8")
    report = json.dumps({"Issues": [{"FromLinter": linter, "Text": text, "Pos": {"Line": 3}}
                                    for linter, text in found]})
    ctx = AnalyzeContext(filename="probe.go", content="package main\n", language="go", is_test=False,
                         tmp_path=str(source))
    with patch("src.analyzer.io.tools.golangci_lint.subprocess.run",
               return_value=subprocess.CompletedProcess([], 1, report, "")):
        try:
            return [issue.message for issue in _GolangciLintAnalyzer().run(ctx)]
        except FileNotReadable:
            return "unread"


# witness-corpus: golangci-lint 1.55.2 가 다른 파일의 이름을 못 찾아 낸 글(도커 실측) — 이름은 떼어 놓지 않으면 있다
_NAMES_ELSEWHERE = [
    "undefined: helper",
    "t.Save undefined (type T has no field or method Save)",
    "cannot use &T{} (value of type *T) as I value in return statement: *T does not implement I (missing method Foo)",
    "could not import tempmod (-: no non-test Go files in )",
    "undefined array length Size or missing type constraint",
    "pattern schema.sql: no matching files found",
]


@pytest.mark.parametrize("text", _NAMES_ELSEWHERE)
def test_a_name_that_lives_in_another_file_costs_no_points(tmp_path, text):
    """🔴 파일 하나만 떼어 분석하므로 같은 패키지의 다른 파일에 있는 이름은 늘 «undefined» 다 — 감점이 아니라 «못 봄» 이다."""
    assert _go_verdict(tmp_path, ("typecheck", text), ("typecheck", "undefined: other")) == "unread"


# witness-corpus: 같은 판이 낸 진짜 오류의 글 — 다른 파일이 있어도 고쳐지지 않는다(도커 실측)
_ERRORS_HERE = [
    "expected ')', found '{'",
    "y declared and not used",
    'cannot use "a" (untyped string constant) as int value in return statement',
    "unknown field Name in struct literal of type T",
]


@pytest.mark.parametrize("text", _ERRORS_HERE)
def test_an_error_of_the_file_itself_still_counts(tmp_path, text):
    assert _go_verdict(tmp_path, ("typecheck", text)) == [text]
    assert _go_verdict(tmp_path, ("typecheck", "undefined: helper"), ("typecheck", text)) == [text]


def test_only_typecheck_reports_are_dropped(tmp_path):
    """다른 린터가 같은 글을 인용해도 그 지적은 남는다."""
    assert _go_verdict(tmp_path, ("staticcheck", "undefined: helper")) == ["undefined: helper"]
