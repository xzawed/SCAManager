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
        pipeline._log_changed_lines_score("owner/repo", 7, results, files, None, score)
    [record] = [r for r in caplog.records if r.getMessage().startswith("changed_lines_score")]
    assert record.levelno == logging.INFO
    assert record.getMessage() == (
        f"changed_lines_score repo=owner/repo pr=7 quality=0->23 total={score.total}->{score.total + 23} issues=30->2")


def test_a_failure_never_reaches_the_analysis(caplog, monkeypatch):
    """재는 것이 실패해도 분석은 그대로 간다."""
    def boom(*_args):
        raise ValueError("bad patch")

    monkeypatch.setattr(pipeline, "changed_lines_score", boom)
    results, files = _inputs()
    pipeline._log_changed_lines_score("owner/repo", None, results, files, None, calculate_score(results))
    assert "ValueError" in caplog.text and "bad patch" not in caplog.text
