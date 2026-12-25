"""변경이 더한 검사 억제 표시를 센다 — 막지 않고 알림에 보인다(사용자 결정 2026-12-25).

Count the check-suppression directives a change adds; shown in notices, never blocking.
"""
from __future__ import annotations

import pytest

from src.analyzer.io import static  # noqa: F401  # 등록부를 채운다 / fills the registry
from src.analyzer.pure.language import detect_language
from src.analyzer.pure.registry import REGISTRY, AnalyzeContext
from src.analyzer.pure.suppressions import DIRECTIVES, count_added_suppressions
from src.github_client.models import ChangedFile
from src.notifier.score_warnings import reliability_payload, unreliable_score_warning_lines


def _file(name, *lines):
    return ChangedFile(name, "", "@@ -1,3 +1,4 @@\n" + "\n".join(lines))


# 분석기마다 그 도구가 따르는 표기 하나 이상 / at least one honoured form per analyzer
_FORMS = [
    ("bandit", "a.py", "x = 1  # nosec"), ("bandit", "a.py", "x = 1  # noqa: E501  # nosec B602"),
    ("flake8", "a.py", "import os  # noqa: F401"), ("flake8", "a.py", "import os  # NOQA"),
    ("pylint", "a.py", "# pylint: disable=too-many-locals"), ("semgrep", "a.py", "x = 1  # nosemgrep: rule-id"),
    ("semgrep", "A.java", "x(); // nosemgrep"), ("eslint", "a.js", "// eslint-disable-next-line no-eval"),
    ("eslint", "a.js", "/* eslint-disable */"), ("tsc", "a.ts", "// @ts-ignore"),
    ("tsc", "a.ts", "// @ts-expect-error reason"), ("tsc", "a.ts", "// @ts-nocheck"),
    ("cppcheck", "a.c", "// cppcheck-suppress nullPointer"), ("golangci-lint", "a.go", "x() //nolint:gosec"),
    ("golangci-lint", "a.go", "//lint:ignore SA1019 reason"), ("clippy", "a.rs", "#[allow(clippy::unwrap_used)]"),
    ("rubocop", "a.rb", "x # rubocop:disable Lint/Eval"), ("shellcheck", "a.sh", "# shellcheck disable=SC2086"),
    ("slither", "a.sol", "// slither-disable-next-line reentrancy-eth"), ("sqlfluff", "a.sql", "SELECT 1 -- noqa: LT01"),
    ("yamllint", "a.yml", "key: v  # yamllint disable-line"), ("hadolint", "Dockerfile", "# hadolint ignore=DL3008"),
    ("tflint", "a.tf", "# tflint-ignore: rule"), ("ktlint", "a.kt", "x // ktlint-disable no-wildcard-imports"),
    ("ktlint", "a.kt", '@Suppress("ktlint:standard:no-wildcard-imports")'),
    ("phpstan", "a.php", "// @phpstan-ignore-next-line"), ("stylelint", "a.css", "/* stylelint-disable */"),
    ("swiftlint", "a.swift", "// swiftlint:disable force_cast"), ("dart_analyze", "a.dart", "// ignore: avoid_print"),
    ("dart_analyze", "a.dart", "// ignore_for_file: avoid_print"),
    ("buf_lint", "a.proto", "// buf:lint:ignore ENUM_ZERO_VALUE_SUFFIX"),
    ("htmlhint", "a.html", "<!-- htmlhint tag-pair:false -->"),
    ("psscriptanalyzer", "a.ps1", "[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '')]"),
]


@pytest.mark.parametrize(("tool", "name", "line"), _FORMS)
def test_an_added_directive_is_counted(tool, name, line):
    assert detect_language(name, "") in DIRECTIVES[tool][0], "표본의 파일이 이 분석기의 언어가 아니다"
    assert count_added_suppressions([_file(name, "+" + line)]) == 1


def test_every_registered_analyzer_has_a_form_and_a_sample():
    """🔴 분석기를 더하고 억제 표기를 빠뜨리면 여기서 걸린다 — 이름도, 보는 언어도 등록부와 같아야 한다."""
    known = {name for languages, _ in DIRECTIVES.values() for name in languages}
    seen = {
        a.name: {x for x in known if a.supports(AnalyzeContext(
            filename="a.x", content="", language=x, is_test=False, tmp_path="a.x", repo_config=None))}
        for a in REGISTRY
    }
    assert seen, "등록된 분석기가 없다 — 이 시험이 재는 것이 없다"
    assert {tool: set(languages) for tool, (languages, _) in DIRECTIVES.items()} == seen
    assert {tool for tool, _, _ in _FORMS} == set(seen)


@pytest.mark.parametrize(("name", "line"), [
    ("a.py", " x = 1  # nosec"), ("a.py", "-x = 1  # nosec"), ("a.py", '+x = "nosec"'),
    ("a.py", "+x = 1  # this has nosecond meaning"), ("tests/test_a.py", "+import os  # noqa: F401"),
    ("README.md", "+Use `# nosec` to silence it"), ("a.py", "+disable = pylint"),
    ("a.py", '+q = "SELECT id FROM t -- noqa: LT01"'), ("tests/main.c", "+// cppcheck-suppress nullPointer"),
    ("a.tex", "+% text // nolint"), ("a.go", "+x() // eslint-disable"),
], ids=["그대로 있던 줄", "지운 줄", "주석이 아님", "다른 낱말의 일부", "시험 파일", "문서", "코드의 낱말",
        "다른 언어의 주석 꼴", "규칙 없는 언어의 시험 폴더", "분석기가 안 보는 언어", "다른 도구의 표기"])
def test_anything_else_is_not_counted(name, line):
    assert count_added_suppressions([_file(name, line)]) == 0


@pytest.mark.parametrize("name", [
    "app/tests.py", "Tests/MyLibTests/A.swift", "cypress/e2e/login.cy.js", "Foo.Tests.ps1", "My.Tests/UnitTest1.cs",
    "src/tests/main.c",
])
def test_test_files_of_any_language_are_skipped(name):
    lines = ["+x # noqa", "+// swiftlint:disable a", "+// eslint-disable-line", "+[SuppressMessageAttribute('a', '')]",
             "+// nosemgrep", "+// cppcheck-suppress a"]
    assert count_added_suppressions([_file(name, *lines)]) == 0
    assert count_added_suppressions([_file("src/contest" + name[name.rindex("."):], *lines)]) > 0, "전제 붕괴"


@pytest.mark.parametrize(("name", "line"), [
    ("a.rs", "+/// Use #[allow(dead_code)] on the method."),
    ("a.kt", '+@Suppress("UNCHECKED_CAST") // ktlint baseline'),
    ("a.ps1", "+# [SuppressMessageAttribute('PSAvoidUsingWriteHost', '')]"),
])
def test_an_attribute_quoted_in_a_comment_is_not_counted(name, line):
    assert count_added_suppressions([_file(name, line)]) == 0


def test_a_line_with_two_directives_counts_once_and_files_add_up():
    files = [_file("a.py", "+x = 1  # noqa: E501  # nosec", "+y = 2  # nosec"), _file("b.js", "+// eslint-disable-line")]
    assert count_added_suppressions(files) == 3


def test_a_file_without_a_patch_is_harmless():
    assert count_added_suppressions([ChangedFile("a.py", "", ""), ChangedFile("b.py", "", None)]) == 0


@pytest.mark.parametrize("flavor", ["md", "html", "plain"])
def test_the_notice_names_the_count(flavor):
    (line,) = [x for x in unreliable_score_warning_lines(
        {"static_suppressions_added": 3}, "ko", flavor=flavor) if x]
    assert "3" in line


def test_no_directive_no_notice():
    assert unreliable_score_warning_lines({"static_suppressions_added": 0}, "ko") == []


def test_the_machine_payload_does_not_change():
    """🔴 억제 표시는 점수를 못 믿을 까닭이 아니다 — 웹훅 · n8n 의 신뢰도 값은 그대로다."""
    assert reliability_payload({"static_suppressions_added": 3}) == {
        "score_unreliable": False, "reliability_reasons": []}
