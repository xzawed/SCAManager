"""파이프라인이 «바뀐 줄만 셌다면» 의 점수를 로그 한 줄로 남긴다 — 저장 · 게이트의 점수는 그대로다 ([WBS] #2119 P2-2)."""
# pylint: disable=protected-access
from __future__ import annotations

import logging

from src.analyzer.io.static import StaticAnalysisResult
from src.analyzer.pure.registry import AnalysisIssue, Severity
from src.github_client.models import ChangedFile
from src.scorer.calculator import calculate_score
from src.worker import pipeline


def _inputs():
    issues = [AnalysisIssue(tool="t", severity=Severity.WARNING, message="m", line=n) for n in range(1, 31)]
    return [StaticAnalysisResult(filename="a.py", issues=issues)], [ChangedFile("a.py", "x", "@@ -4,0 +5,2 @@\n+a\n+b")]


def test_the_line_carries_both_scores(caplog):
    results, files = _inputs()
    score = calculate_score(results)
    with caplog.at_level(logging.INFO, logger=pipeline.logger.name):
        pipeline._log_changed_lines_score(
            "owner/repo", 7, "0123456789abcdef", results, files, None, score, incomplete=False)
    [record] = [r for r in caplog.records if r.getMessage().startswith("changed_lines_score")]
    assert record.levelno == logging.INFO
    assert record.getMessage() == (
        f"changed_lines_score repo=owner/repo pr=7 sha=01234567 quality=0->23 total={score.total}->{score.total + 23} "
        "issues=30->2 incomplete=False no_diff=0")


def test_the_line_says_which_measurements_cannot_be_trusted(caplog):
    """미완료 분석과 diff 를 받지 못한 파일은 «차이 없음» 처럼 보인다 — 모을 때 걸러낼 수 있어야 한다."""
    results, _ = _inputs()
    files = [ChangedFile("a.py", "x", "", patch_omitted=True), ChangedFile("b.py", "x", "@@ -0,0 +1 @@\n+x")]
    with caplog.at_level(logging.INFO, logger=pipeline.logger.name):
        pipeline._log_changed_lines_score(
            "owner/repo", 7, "0123456789abcdef", results, files, None, calculate_score(results), incomplete=True)
    assert caplog.messages[-1].endswith("issues=30->30 incomplete=True no_diff=1")


def test_a_failure_never_reaches_the_analysis(caplog, monkeypatch):
    """재는 것이 실패해도 분석은 그대로 간다."""
    def boom(*_args):
        raise ValueError("bad patch")

    monkeypatch.setattr(pipeline, "changed_lines_score", boom)
    results, files = _inputs()
    pipeline._log_changed_lines_score(
        "owner/repo", None, "0123456789abcdef", results, files, None, calculate_score(results), incomplete=False)
    [message] = caplog.messages
    assert message == "changed_lines_score 를 재지 못했다: ValueError repo=owner/repo pr=None sha=01234567"
    assert "bad patch" not in caplog.text  # 예외의 글은 스택으로도 남기지 않는다 / nor through a traceback
