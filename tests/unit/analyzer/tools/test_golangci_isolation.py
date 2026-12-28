"""파일 하나만 떼어 분석해서 생긴 Go 오류로 감점하지 않는다 — 다른 파일의 이름을 못 찾은 것은 «못 봄» 이다.

Errors caused by analyzing one Go file alone cost no points; the file is reported as unread instead.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from src.analyzer.io.tools.golangci_lint import _GolangciLintAnalyzer
from src.analyzer.pure.registry import AnalyzeContext, FileNotReadable
from tests.unit.scripts._dockerfile import DOCKERFILE, run_steps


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


# witness-corpus: golangci-lint 1.55.2 · 2.16.0 이 다른 파일의 이름을 못 찾아 낸 글(도커 실측) — 이름은 떼어 놓지 않으면 있다
_NAMES_ELSEWHERE = [
    "undefined: helper",
    "t.Save undefined (type T has no field or method Save)",
    "cannot use &T{} (value of type *T) as I value in return statement: *T does not implement I (missing method Foo)",
    "could not import tempmod (-: no non-test Go files in )",
    "could not import tempmod/helper (probe.go:3:8: package tempmod/helper is not in std (/usr/local/go/src/tempmod/helper))",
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
    "declared and not used: y",
    'cannot use "a" (untyped string constant) as int value in return statement',
    "unknown field Name in struct literal of type T",
]


@pytest.mark.parametrize("text", _ERRORS_HERE)
def test_an_error_of_the_file_itself_still_counts(tmp_path, text):
    assert _go_verdict(tmp_path, ("typecheck", text)) == [text]
    assert _go_verdict(tmp_path, ("typecheck", "undefined: helper"), ("typecheck", text)) == [text]


# witness-corpus: Go 1.21 로 지은 도구(1.55.2)가 Go 1.22 · 1.23 의 range 문법을 두고 낸 글(도커 실측) — 지금 판보다 새 문법도 같은 꼴이다
_NEWER_SYNTAX = [
    "cannot range over 10 (untyped int constant)",
    "cannot range over len(s) (value of type int)",
    "cannot range over k (variable of type Kind)",
    "cannot range over f (variable of type func(func(int) bool))",
]


@pytest.mark.parametrize("text", _NEWER_SYNTAX)
def test_syntax_newer_than_the_tool_costs_no_points(tmp_path, text):
    """🔴 도구가 모르는 새 문법은 파일의 결함이 아니다 — 못 읽은 것이다."""
    assert _go_verdict(tmp_path, ("typecheck", text)) == "unread"


def _clean_run(tmp_path):
    """깨끗한 파일 하나를 분석하며 부른 명령 / the call made for one clean file."""
    source = tmp_path / "probe.go"
    source.write_text("package main\n", encoding="utf-8")
    ctx = AnalyzeContext(filename="probe.go", content="package main\n", language="go", is_test=False,
                         tmp_path=str(source))
    with patch("src.analyzer.io.tools.golangci_lint.subprocess.run",
               return_value=subprocess.CompletedProcess([], 0, '{"Issues": []}', "")) as run:
        assert _GolangciLintAnalyzer().run(ctx) == []
    return run.call_args


def test_unused_is_not_asked_of_a_lone_file(tmp_path):
    """다른 파일에서만 쓰는 이름이 늘 «쓰지 않음» 으로 나온다. 결과에서 거르면 멀쩡한 파일이 «못 봄» 이 되므로 도구에서 끈다."""
    argv = _clean_run(tmp_path).args[0]
    assert argv[argv.index("--disable") + 1] == "unused"


def test_two_analyses_can_run_at_once(tmp_path):
    """🔴 이 도구는 다른 실행이 돌면 거절한다 — 파이프라인 둘이 겹치면 파일이 조용히 «못 봄» 이 된다."""
    assert "--allow-parallel-runners" in _clean_run(tmp_path).args[0]


def test_a_newer_toolchain_is_never_downloaded(tmp_path):
    assert _clean_run(tmp_path).kwargs["env"]["GOTOOLCHAIN"] == "local"


def test_the_config_keeps_the_scope_the_scores_were_built_on(tmp_path):
    """v2 가 없앤 v1 의 기본 예외를 되살리고 문체 규칙은 묻지 않는다 / v1's default exclusions, no style checks."""
    argv = _clean_run(tmp_path).args[0]
    config = yaml.safe_load(Path(argv[argv.index("--config") + 1]).read_text(encoding="utf-8"))
    linters = config["linters"]
    assert config["version"] == "2"
    assert set(linters["exclusions"]["presets"]) == {"comments", "std-error-handling", "common-false-positives", "legacy"}
    assert linters["exclusions"]["generated"] == "lax"
    checks = linters["settings"]["staticcheck"]["checks"]
    assert checks[:3] == ["SA*", "S*", "-ST*"] and all(name.startswith("-") for name in checks[3:])
    # 켤 것을 적는다 — 끌 것을 적으면 다음 판이 더한 점검이 말없이 켜진다 / an allow-list, so an upgrade adds nothing.
    govet = linters["settings"]["govet"]
    assert govet["disable-all"] is True and not {"inline", "hostport", "waitgroup", "stdversion"} & set(govet["enable"])


def test_the_module_asks_for_the_go_the_image_has(tmp_path):
    """🔴 `go.mod` 의 판이 이미지의 Go 보다 높으면 모든 파일이 «못 봄» 이고, 낮으면 새 문법을 못 읽는다."""
    _clean_run(tmp_path)
    asked = re.search(r"^go (\d+\.\d+)$", (tmp_path / "go.mod").read_text(encoding="utf-8"), re.M)
    image = re.search(r"https://go\.dev/dl/go(\d+\.\d+)\.\d+\.linux-amd64", "\n".join(run_steps(DOCKERFILE.read_text(encoding="utf-8"))))
    assert asked[1] == image[1]


def test_only_typecheck_reports_are_dropped(tmp_path):
    """다른 린터가 같은 글을 인용해도 그 지적은 남는다."""
    assert _go_verdict(tmp_path, ("staticcheck", "undefined: helper")) == ["undefined: helper"]
