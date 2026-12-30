"""«바뀐 줄만 셌다면» 의 점수 — 로그로만 잰다 ([WBS] #2119 P2-2).

코드 품질만 바뀐 줄로 좁히고 보안은 그대로 센다. 바뀐 줄인지 모르면 센다.
The score had only changed lines counted; code quality is narrowed, security is not, and an unknown line is counted.
"""
from __future__ import annotations

import pytest

from src.analyzer.io.static import StaticAnalysisResult
from src.analyzer.pure.registry import AnalysisIssue, Category, Severity
from src.github_client.models import ChangedFile
from src.scorer.calculator import calculate_score, on_changed_lines

_PATCH = "@@ -1,3 +1,4 @@ def a():\n ctx1\n-old\n+new2\n+new3\n ctx4\n@@ -20 +21,2 @@\n ctx21\n+new22\n\\ No newline at end of file"


def _issue(line, category=Category.CODE_QUALITY, severity=Severity.WARNING):
    return AnalysisIssue(tool="t", severity=severity, message="m", line=line, category=category)


def _kept(patch, *issues, omitted=False, name="a.py"):
    files = [ChangedFile("a.py", "x", patch, patch_omitted=omitted)]
    results = [StaticAnalysisResult(filename=name, issues=list(issues))]
    return [i.line for r in on_changed_lines(results, files) for i in r.issues]


def test_only_added_lines_count_for_code_quality():
    """새 파일의 줄 번호로 센다 — 앞뒤 문맥 줄과 지운 줄은 바뀐 줄이 아니다."""
    assert _kept(_PATCH, *[_issue(n) for n in range(1, 24)]) == [2, 3, 22]


def test_security_counts_the_whole_file():
    assert _kept(_PATCH, _issue(1, Category.SECURITY), _issue(1)) == [1]


@pytest.mark.parametrize("line", [0, -1, None])
def test_an_issue_without_a_line_is_counted(line):
    """도구가 줄 번호를 null 로 주면 None 이 그대로 온다."""
    assert _kept(_PATCH, _issue(line)) == [line]


def test_a_patch_github_left_out_counts_everything():
    """diff 를 못 받았으면 모르는 것이다 — 모두 센다. 이름만 바꾼 파일은 바뀐 줄이 없는 것이다."""
    assert _kept("", _issue(5), omitted=True) == [5]
    assert _kept("", _issue(5)) == []


def test_a_result_without_its_file_counts_everything():
    assert _kept(_PATCH, _issue(5), name="other.py") == [5]


@pytest.mark.parametrize("patch, lines", [
    ("@@ -0,0 +1,2 @@\n+a\n+b", [1, 2]),
    ("@@ -5,2 +4,0 @@\n-a\n-b", []),
    ("@@ -1 +1 @@\n-a\n+++ b", [1]),
    ("@@ -1,2 +1,2 @@\n-a\n+@@ -9 +9 @@\n c", [1]),
], ids=["new-file", "only-deleted", "added-line-starts-with-plus", "added-line-looks-like-a-header"])
def test_line_numbers_follow_the_hunk_headers(patch, lines):
    assert _kept(patch, *[_issue(n) for n in range(1, 12)]) == lines


def test_the_original_results_are_untouched():
    """로그로만 쓴다 — 저장 · 알림 · 게이트가 보는 결과와 점수는 그대로다."""
    results = [StaticAnalysisResult(filename="a.py", issues=[_issue(1), _issue(2)])]
    before = calculate_score(results)
    narrowed = on_changed_lines(results, [ChangedFile("a.py", "x", _PATCH)])
    assert [i.line for i in results[0].issues] == [1, 2]
    assert calculate_score(results) == before
    assert calculate_score(narrowed).code_quality_score == before.code_quality_score + 1
