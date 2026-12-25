"""변경이 더한 검사 억제 표시를 센다 — 막지 않고 알림에 보인다(사용자 결정 2026-12-25).

Count the check-suppression directives a change adds; shown in notices, never blocking.
"""
from __future__ import annotations

import pytest

from src.analyzer.pure.suppressions import count_added_suppressions
from src.github_client.models import ChangedFile
from src.notifier.score_warnings import reliability_payload, unreliable_score_warning_lines


def _file(name, *lines):
    return ChangedFile(name, "", "@@ -1,3 +1,4 @@\n" + "\n".join(lines))


@pytest.mark.parametrize(("name", "line"), [
    ("a.py", "x = 1  # nosec"), ("a.py", "x = 1  # nosec B602"), ("a.py", "import os  # noqa: F401"),
    ("a.py", "# pylint: disable=too-many-locals"), ("a.py", "x = 1  # nosemgrep: rule-id"),
    ("a.js", "// eslint-disable-next-line no-eval"), ("a.js", "/* eslint-disable */"),
    ("a.ts", "// @ts-ignore"), ("a.ts", "// @ts-expect-error reason"), ("a.ts", "// @ts-nocheck"),
    ("a.c", "// cppcheck-suppress nullPointer"), ("a.go", "x() //nolint:gosec"),
    ("a.sh", "# shellcheck disable=SC2086"), ("a.rb", "x # rubocop:disable Lint/Eval"),
    ("a.sol", "// slither-disable-next-line reentrancy-eth"), ("a.yml", "key: v  # yamllint disable-line"),
    ("a.tf", "# tflint-ignore: rule"), ("a.sql", "SELECT 1 -- noqa: LT01"),
    ("Dockerfile", "# hadolint ignore=DL3008"),
])
def test_an_added_directive_is_counted(name, line):
    assert count_added_suppressions([_file(name, "+" + line)]) == 1


@pytest.mark.parametrize(("name", "line"), [
    ("a.py", " x = 1  # nosec"), ("a.py", "-x = 1  # nosec"), ("a.py", '+x = "nosec"'),
    ("a.py", "+x = 1  # this has nosecond meaning"), ("tests/test_a.py", "+import os  # noqa: F401"),
    ("README.md", "+Use `# nosec` to silence it"), ("a.py", "+disable = pylint"),
], ids=["그대로 있던 줄", "지운 줄", "주석이 아님", "다른 낱말의 일부", "시험 파일", "문서", "코드의 낱말"])
def test_anything_else_is_not_counted(name, line):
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
