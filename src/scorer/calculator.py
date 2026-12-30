"""Score calculator — converts static analysis and AI review results into a 0–100 score."""
from __future__ import annotations
import re
from dataclasses import dataclass, replace
from src.analyzer.io.static import StaticAnalysisResult
from src.analyzer.io.ai_review import AiReviewResult
from src.analyzer.pure.registry import Category, Severity
from src.constants import (
    CODE_QUALITY_MAX, SECURITY_MAX,
    COMMIT_MSG_MAX, AI_REVIEW_MAX, TEST_COVERAGE_MAX,
    PYLINT_ERROR_PENALTY, PYLINT_WARNING_PENALTY, CQ_WARNING_CAP,
    BANDIT_HIGH_PENALTY, BANDIT_LOW_PENALTY,
    AI_DEFAULT_COMMIT, AI_DEFAULT_DIRECTION, AI_DEFAULT_TEST,
    AI_RAW_COMMIT_MAX, AI_RAW_DIRECTION_MAX, AI_RAW_TEST_MAX,
    GRADE_THRESHOLDS,
    BREAKDOWN_KEY_CODE_QUALITY, BREAKDOWN_KEY_SECURITY,
    BREAKDOWN_KEY_COMMIT_MESSAGE, BREAKDOWN_KEY_AI_REVIEW, BREAKDOWN_KEY_TEST_COVERAGE,
)
from src.github_client.models import ChangedFile


@dataclass
class ScoreResult:
    """분석 점수 결과 (총점·등급·항목별 세부 점수)."""
    total: int
    grade: str
    code_quality_score: int
    security_score: int
    breakdown: dict


def calculate_score(
    analysis_results: list[StaticAnalysisResult],
    ai_review: AiReviewResult | None = None,
) -> ScoreResult:
    """정적분석 결과와 AI 리뷰로부터 0–100 점수와 등급을 계산한다.

    Args:
        analysis_results: pylint·flake8·bandit 결과 목록 (빈 목록 허용)
        ai_review:        Claude AI 리뷰 결과 (None이거나 status != "success"면 기본값 적용)

    Returns:
        ScoreResult(total, grade, code_quality_score, security_score, breakdown)

    점수 체계 (합계 100점):
        코드품질(25) + 보안(20) + 커밋메시지(15) + AI방향성(25) + 테스트(15)
    """
    all_issues = [issue for r in analysis_results for issue in r.issues]

    # category 기반 집계 — tool 이름에 무관하게 미래 도구(Semgrep 등)도 동일하게 처리
    # Category-based aggregation — tool-agnostic, future tools (e.g. Semgrep) handled uniformly.
    cq_errors = sum(1 for i in all_issues if i.category == Category.CODE_QUALITY and i.severity == Severity.ERROR)
    cq_warnings = sum(1 for i in all_issues if i.category == Category.CODE_QUALITY and i.severity == Severity.WARNING)
    sec_errors = sum(1 for i in all_issues if i.category == Category.SECURITY and i.severity == Severity.ERROR)
    sec_warnings = sum(1 for i in all_issues if i.category == Category.SECURITY and i.severity == Severity.WARNING)

    code_quality_score = max(0, CODE_QUALITY_MAX
                             - cq_errors * PYLINT_ERROR_PENALTY
                             - min(cq_warnings, CQ_WARNING_CAP) * PYLINT_WARNING_PENALTY)
    security_score = max(0, SECURITY_MAX
                         - sec_errors * BANDIT_HIGH_PENALTY
                         - sec_warnings * BANDIT_LOW_PENALTY)

    ai_defaults_applied = False
    if ai_review is not None and ai_review.status == "success":
        # AI 점수를 새 배점으로 스케일링 (raw → 배점) 후 [0, cap] 중앙 클램프.
        # producer(ai_review/hook)가 raw 클램프를 빠뜨려도 breakdown 카테고리가 cap 초과·음수가
        # 되지 않도록 calculator 가 최종 방어 (유효 입력은 무영향 — 동작 보존).
        # Scale AI raw scores to the point allocation, then clamp to [0, cap] as central defense —
        # keeps breakdown within caps even if a producer forgets to clamp raw (no-op for valid input).
        commit_score = max(0, min(round(ai_review.commit_score * COMMIT_MSG_MAX / AI_RAW_COMMIT_MAX), COMMIT_MSG_MAX))
        ai_score = max(0, min(round(ai_review.ai_score * AI_REVIEW_MAX / AI_RAW_DIRECTION_MAX), AI_REVIEW_MAX))
        test_score = max(0, min(round(ai_review.test_score * TEST_COVERAGE_MAX / AI_RAW_TEST_MAX), TEST_COVERAGE_MAX))
    else:
        # AI 리뷰 없거나 기본값 적용 시 중립적 기본값
        # No AI review or failed call — fall back to neutral defaults.
        commit_score = AI_DEFAULT_COMMIT
        ai_score = AI_DEFAULT_DIRECTION
        test_score = AI_DEFAULT_TEST
        ai_defaults_applied = True

    total = max(0, min(code_quality_score + security_score + commit_score + ai_score + test_score, 100))

    breakdown: dict = {
        BREAKDOWN_KEY_CODE_QUALITY: code_quality_score,
        BREAKDOWN_KEY_SECURITY: security_score,
        BREAKDOWN_KEY_COMMIT_MESSAGE: commit_score,
        BREAKDOWN_KEY_AI_REVIEW: ai_score,
        BREAKDOWN_KEY_TEST_COVERAGE: test_score,
    }
    if ai_defaults_applied:
        breakdown["ai_defaults_applied"] = True

    return ScoreResult(
        total=total,
        grade=calculate_grade(total),
        code_quality_score=code_quality_score,
        security_score=security_score,
        breakdown=breakdown,
    )


def calculate_grade(score: int) -> str:
    """점수(0–100)를 등급 문자열(A/B/C/D/F)로 변환한다."""
    # 임계값 내림차순 정렬 — dict 삽입 순서 의존 제거(순서 바뀌어도 정답, 감사 worker-core-001)
    # Sort thresholds descending so the result is independent of dict insertion order.
    for grade, threshold in sorted(GRADE_THRESHOLDS.items(), key=lambda kv: kv[1], reverse=True):
        if score >= threshold:
            return grade
    return "F"


_HUNK = re.compile(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _added_lines(patch: str) -> set[int]:
    """patch 가 더한 줄의 번호(새 파일 기준). / Line numbers, in the new file, that the patch adds."""
    added: set[int] = set()
    number = 0
    for line in patch.split("\n"):
        if header := _HUNK.match(line):
            number = int(header[1])
        elif line.startswith("+"):
            added.add(number)
            number += 1
        elif line.startswith(" "):
            number += 1
    return added


def on_changed_lines(
    analysis_results: list[StaticAnalysisResult], files: list[ChangedFile],
) -> list[StaticAnalysisResult]:
    """코드 품질 지적을 바뀐 줄의 것만 남긴 사본 — 보안 지적은 모두 남는다. 점수를 바꿀지 정하려고 재는 데만 쓴다.

    바뀐 줄인지 모르면(줄 번호 없음 · GitHub 이 diff 를 빼고 줌) 남긴다.
    A copy that keeps code-quality issues only on changed lines and every security issue; used only to measure what
    such a score would be. An issue stays when we cannot tell (no line number, or GitHub left the diff out).
    """
    added = {f.filename: _added_lines(f.patch) for f in files if not f.patch_omitted}

    def counts(filename: str, issue) -> bool:
        return (issue.category != Category.CODE_QUALITY or (issue.line or 0) <= 0
                or filename not in added or issue.line in added[filename])

    return [replace(r, issues=[i for i in r.issues if counts(r.filename, i)]) for r in analysis_results]


def changed_lines_score(
    analysis_results: list[StaticAnalysisResult], files: list[ChangedFile], ai_review: AiReviewResult | None,
) -> tuple[ScoreResult, int]:
    """`on_changed_lines` 로 좁혀 셌다면의 점수와 남은 지적 수. / That score, and how many issues it would count."""
    narrowed = on_changed_lines(analysis_results, files)
    return calculate_score(narrowed, ai_review=ai_review), sum(len(r.issues) for r in narrowed)
