"""Analysis pipeline — orchestrates static analysis, AI review, scoring, and notifications."""
import asyncio
import contextvars
import logging
import time
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from html import escape

from github import GithubException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from src.database import WorkerSessionLocal as SessionLocal
from src.config import settings
from src.constants import PIPELINE_MAX_CONCURRENCY
from src.analyzer.pure.suppressions import count_added_suppressions
from src.shared.log_safety import sanitize_for_log
from src.shared.stage_metrics import stage_timer
from src.shared.time_utils import now_naive_utc
from src.github_client.diff import (
    ChangedFile, CommitNotFoundError, CommitSupersededError, get_pr_files, get_push_files,
)
from src.analyzer.io.static import analyze_file, StaticAnalysisResult, tool_batches
from src.analyzer.io.static_provenance import ensure_probed, invoked_tools, static_provenance
from src.analyzer.io.ai_review import AiReviewResult, review_code
from src.scorer.calculator import ScoreResult, calculate_score, changed_lines_score
from src.scorer.reliability import score_is_unreliable
from src.models.repository import Repository
from src.models.analysis import Analysis
from src.gate.engine import run_gate_check
from src.gate.merge_reasons import BASE_CHANGED
from src.config_manager.manager import get_repo_config
from src.i18n.loader import get_text
from src.notifier._language import resolve_notification_language
from src.notifier.registry import NotifyContext, REGISTRY
from src.notifier.telegram import telegram_post_message
from src.repositories import (
    analysis_attempt_repo, analysis_repo, gate_decision_repo, merge_retry_repo, repository_repo,
)
from src.shared.http_client import HTTPX_SEND_ERRORS
from src.shared import repo_token
from src.shared.off_loop import run_blocking

logger = logging.getLogger(__name__)

# 정적 분석 전체 타임아웃(deadline) 단일 출처 (초) — 초과 시 완료된 파일 부분결과 보존 +
# incomplete 신호 반환(auto-merge 차단), AI 리뷰는 계속 진행
# Single source of truth for the static-analysis deadline (seconds) — on overrun keeps the
# partial results of completed files and returns an incomplete flag (blocks auto-merge); AI review continues
# 나란히 도는 AI 호출 한 번의 상한(`ai_review.py::_CALL_TIMEOUT_SECONDS`)과 같다 — 더 짧으면 큰 파일만 못 끝내고, 더 길면 분석이 길어진다.
# Equal to the cap of the AI call running beside it: shorter only cuts big files, longer makes the analysis longer.
PIPELINE_ANALYSIS_TIMEOUT = 90


@dataclass
class _AnalysisSaveParams:  # pylint: disable=too-many-instance-attributes
    """_save_and_gate에 전달하는 분석 저장 파라미터 묶음."""

    repo_name: str
    commit_sha: str
    commit_message: str
    pr_number: int | None
    owner_token: str
    analysis_results: list
    ai_review: object  # AiReviewResult
    score_result: object  # ScoreResult
    author_login: str | None = None
    # 정적분석 타임아웃 등 불완전 분석 여부 — True 시 result 에 마커 + auto-merge 차단
    # Static analysis incomplete (e.g. timeout) — when True, marks result + blocks auto-merge
    static_incomplete: bool = False
    # 이 변경이 더한 검사 억제 표시의 줄 수 — 알림에만 쓴다 / check-suppression lines this change adds; notices only
    suppressions_added: int = 0
    # PR 의 대상 브랜치가 바뀌어 다시 하는 분석인가 / reanalysis because the PR's base branch changed
    base_changed: bool = False
    # 분석을 시작할 때 PR 의 대상 브랜치 — 머지는 이것과 지금 대상을 견준다
    # The PR's base branch when the analysis started; merging compares it with the live one
    pr_base_ref: str | None = None


# ---------------------------------------------------------------------------
# Notifier 채널 구현체는 Phase S.3-E 이후 src/notifier/*.py 로 이관됨.
# `src.notifier.…` 를 import 하면 패키지 `__init__` 이 먼저 돌며 각 채널의 `register()` 를 트리거해
# REGISTRY 에 자동 등록된다. 새 채널 추가 시:
#   1. src/notifier/<channel>.py 에 클래스 작성 + register() 호출
#   2. src/notifier/__init__.py 에 `import src.notifier.<channel>` 1줄
# ---------------------------------------------------------------------------



def _aggregate_no_dedicated_observers(analysis_results: list) -> list[str]:
    """전담 관측면이 하나도 돌지 않은 언어를 실행 단위로 모은다(정렬·중복 제거).

    `static_uncovered_languages` 와 같은 형태 — 게이트가 아니라 가시화 축이다.
    Collect languages whose files were seen only by the generic fallback.
    """
    return sorted({
        lang for r in analysis_results
        if (lang := getattr(r, "no_dedicated_observer", None))
    })


async def _probe_static_provenance(analysis_results: list) -> None:
    """이 분석에서 부른 분석기의 판을 루프 밖에서 읽어 둔다 — 프로세스마다 도구당 한 번.

    🔴 실패는 삼킨다(경고 한 줄). 출처 기록은 관측일 뿐이라 분석 저장 · 게이트를 막지 않는다 —
    못 읽은 판은 행에 None(모름)으로 남는다.
    Read the invoked analyzers' versions off the event loop (once per tool per process). Failures
    never block the save; unread versions are recorded as None.
    """
    try:
        await asyncio.to_thread(ensure_probed, invoked_tools(analysis_results))
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.warning("analyzer version probe failed — provenance records them as unknown", exc_info=True)


def build_analysis_result_dict(
    ai_review,
    score_result,
    analysis_results: list,
    source: str,
) -> dict:
    """Build the standardised analysis result dict stored in Analysis.result."""
    return {
        "source": source,
        "score": score_result.total,
        "grade": score_result.grade,
        "breakdown": score_result.breakdown,
        "ai_review_status": ai_review.status,
        # C22: diff 절단 마커 — auto-merge/auto-approve 차단 (static_analysis_incomplete 대칭).
        # getattr 기본 False: truncated 미보유 구 레코드/더블 안전.
        # C22: diff-truncation marker — blocks auto-merge/approve (mirrors static_analysis_incomplete).
        # getattr default False keeps legacy records/doubles without the field safe.
        "ai_review_truncated": bool(getattr(ai_review, "truncated", False)),
        # 🔴 폴백 원인 — `ai_review_status=="api_error"` 안쪽을 가른다 (#1446).
        # 실측(운영 DB 6,466행): `ai_review_status` 는 6,337행에 이미 있어 「왜 폴백했나」의
        # 6분류는 답이 나온다. 답이 없던 것은 `api_error` 안쪽뿐이고, 그 클래스는 벤더 실패와
        # **우리 코드 버그**를 같은 라벨로 덮는다(`src/shared/anthropic_caching.py:62-71`).
        # 143건 중 117건이 2026-05-19 하루인데 그날이 장애였는지 배포 버그였는지 구별 불가였다.
        # 🔴 성공 경로에서도 **키를 낸다**(값 None). 조건부로 넣으면 「키 없음」이
        # "실패가 아니었다" 와 "이 필드 이전의 낡은 행이다" 두 가지를 뜻하게 된다 —
        # 이 컬럼에는 이미 그 모호함이 있다(2026-04-12 이전 129행은 status 키 자체가 없다).
        # Always emit both keys (None on non-failure): a conditional key would make "absent"
        # mean two different things, an ambiguity this column already carries.
        "ai_review_error_type": ai_review.error_type,
        "ai_review_error_status_code": ai_review.error_status_code,
        # 🔴 벤더의 **구조화** 오류 필드 (#1506) — 클래스명이 원인을 잘못 가리킨 사고의 대응.
        # 2026-08-20~25 의 5일 100% 실패는 전부 `BadRequestError`/400 이었는데 실제
        # 원인은 **조직 지출 한도**였다. 클래스명+상태코드로는 「우리 요청이 malformed」와
        # 「계정 상태」를 원리적으로 못 가른다. 실측상 429 축은 `error_code` 로 완전히
        # 갈리고, 400 축은 안 갈려서 `request_id` 가 사람이 추적할 유일한 실마리다.
        # 위와 같은 규율으로 **성공 경로에서도 키를 낸다**(값 None).
        # Vendor structured error fields: the class name misattributed a 5-day outage whose
        # real cause was an account spend limit. Always emitted (None on success).
        "ai_review_error_vendor_type": ai_review.error_vendor_type,
        "ai_review_error_code": ai_review.error_code,
        "ai_review_error_request_id": ai_review.error_request_id,
        "ai_review_error_retry_after": ai_review.error_retry_after,
        # 🔴 400 축을 실제로 가르는 유일한 신호 — 문서화된 메시지 접두사에서 파생한
        #   **우리 소유 닫힌 어휘** 라벨(spend_limit_org | spend_limit_workspace).
        #   메시지 자체는 저장하지 않는다. 위 네 키만으로는 이번 사고를 진단하지
        #   못한다는 Grok 반박(USELESS)에 대한 응답이다.
        # Closed-vocabulary label derived from the documented message prefix; the only
        # signal that separates an account spend limit from a malformed 400.
        "ai_review_error_derived_cause": ai_review.error_derived_cause,
        # 🔴 정적분석 미커버 언어 — **차단 마커가 아니다**(가시화 전용, 사용자 결정).
        # 지원 분석기가 등록조차 안 된 언어(lua·perl·haskell·r 등)는 정적 45/45 만점을 받는데
        # 그건 "깨끗함" 이 아니라 "검사 안 함" 이다. 게이트는 건드리지 않고 사람에게만 알린다.
        # 🔴 Uncovered languages — informational only, never gates. Full static marks there mean
        # "not inspected", not "clean".
        "static_uncovered_languages": sorted({
            lang for r in analysis_results
            if (lang := getattr(r, "uncovered_language", None))
        }),
        # 🔴 지원은 되는데 **전담 관측면이 하나도 안 돈** 언어 — 범용 semgrep 하나만 봤다.
        # 그 언어의 취약 코드가 이슈 0건·만점으로 auto-merge 에 도달한다(어떤 언어인지는
        # `StaticAnalysisResult.no_dedicated_observer` 주석 — 여기 목록을 두면 따로 늙는다).
        # `static_uncovered_languages` 와 같은 계약이다 — **게이트를 건드리지 않고 알린다.**
        # Supported but observed only by the generic fallback. Informational, never gates.
        "static_no_dedicated_observers": _aggregate_no_dedicated_observers(analysis_results),
        # 전담 분석기가 읽은 파일이 하나라도 있는가 — 위 두 목록이 «일부» 인지 «전부» 인지 가른다(집계 판정용).
        # Whether any file got a dedicated check: tells "some" from "all" for the two lists above (aggregates only).
        "static_dedicated_observer_ran": any(
            getattr(r, "dedicated_observer_ran", False) is True for r in analysis_results),
        # 🔴 출처 — 이 행을 만든 빌드 커밋 · 부른 분석기의 판 · 고정 룰(회고 원장 L03 P2-104). 이것이 있어야
        # «분석기를 올린 배포 전후» 대조를 날짜가 아니라 판으로 가를 수 있다. 메모리만 읽는다 —
        # 판은 저장 전에 `_probe_static_provenance` 가 루프 밖에서 읽어 둔다. 점수 · 게이트는 읽지 않는다.
        # Provenance (build commit, invoked analyzers' versions, vendored ruleset); memory-only here.
        "static_provenance": static_provenance(analysis_results),
        "ai_summary": ai_review.summary,
        "ai_suggestions": ai_review.suggestions,
        "commit_message_feedback": ai_review.commit_message_feedback,
        "code_quality_feedback": ai_review.code_quality_feedback,
        "security_feedback": ai_review.security_feedback,
        "direction_feedback": ai_review.direction_feedback,
        "test_feedback": ai_review.test_feedback,
        "file_feedbacks": ai_review.file_feedbacks,
        "issues": [
            # category / language 추가 — 향후 dashboard 에서 언어별·카테고리별 사후 분석 가능
            # category / language added so future dashboards can slice by language/category
            {
                "tool": i.tool,
                "severity": i.severity,
                "message": i.message,
                "line": i.line,
                "category": i.category,
                "language": i.language,
                # 🔴 `file` — 없던 동안 분석 상세가 이슈의 파일 경로를 **영원히** 못 보여줬다.
                #   템플릿 가드 `iss.get('path') or iss.get('file')` 가 제품이 만드는 모든
                #   레코드에 대해 무조건 False 였다(#1488). 모델 부재가 아니라 **투영 시 폐기**다 —
                #   `r.filename` 은 바로 아래 루프 변수로 이미 스코프에 있었다.
                # `file` was dropped here, so the detail view could never render an issue's path;
                #   `r.filename` was already in scope on the very next line.
                "file": r.filename,
            }
            for r in analysis_results
            for i in r.issues
        ],
    }


def _persisted_score_is_unreliable(result_dict: dict) -> bool:
    """score/grade 컬럼을 NULL 로 저장해야 하는지 판정한다.
    Decide whether score/grade must be NULL-persisted.

    🔴 R46: NULL 대상은 genuine AI 실패만 (`should_null_persist_score`). CLI / AI 기본값 /
    disabled / uncovered 는 **점수를 남기고** 집계 측이 `score_is_unreliable` 로 제외한다
    (상세 페이지 표시 유지 · 역사 행 rewrite 0 · 최소 파괴).

    입력-diff 절단(`ai_review_truncated`)은 NULL 제외(C22) — 점수의 대부분(code_quality/
    security)은 전체 파일 정적분석 기반. auto-merge 차단은 마커 직접 참조(#885).

    R46: NULL-persist remains genuine AI failure only. CLI / AI-defaults / disabled / uncovered
    keep the score column; aggregates filter via `score_is_unreliable` (detail page stays useful,
    no historical rewrite). Truncation still keeps score (C22).
    """
    from src.scorer.reliability import (  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
        should_null_persist_score,
    )
    return should_null_persist_score(result_dict)


def _extract_commit_message(event: str, data: dict) -> str:
    """Extract the commit or PR message from the webhook payload."""
    if event == "pull_request":
        # pull_request 키가 present-but-None 일 수 있어 `or {}` 정규화 (PR #124 패턴)
        # pull_request key may be present-but-None — normalize with `or {}` (PR #124 pattern)
        pr = data.get("pull_request") or {}
        title = pr.get("title", "")
        body = pr.get("body") or ""
        return f"{title}\n\n{body}".strip() if body else title
    head = data.get("head_commit")
    if head:
        return head.get("message", "")
    commits = data.get("commits", [])
    return commits[-1]["message"] if commits else ""


def _extract_author_login(event_type: str, data: dict) -> str | None:
    """Webhook 페이로드에서 커밋 작성자 GitHub 로그인을 추출한다.
    Extract the commit author's GitHub login from the webhook payload.

    PR: data["pull_request"]["user"]["login"]
    push: data["head_commit"]["author"]["username"]
    키 누락 시 None 반환 — 조용히 실패.
    On missing keys, returns None silently.
    """
    if event_type == "pull_request":
        # user 키도 present-but-None 가능 — 한 단계 더 `or {}` 정규화 (PR #124 패턴)
        # user key may also be present-but-None — normalize one more level (PR #124 pattern)
        return ((data.get("pull_request") or {}).get("user") or {}).get("login")
    head = data.get("head_commit") or {}
    return (head.get("author") or {}).get("username")


def _extract_pr_head_ref(event: str, data: dict) -> str | None:
    """PR 이벤트에서 head 브랜치 ref 를 추출한다 (PR 외 이벤트는 None).
    Extract the head branch ref from a PR event (None for non-PR events).

    pull_request / head 키가 present-but-None 일 수 있어 `or {}` 정규화 (PR #124 패턴).
    pull_request / head keys may be present-but-None — normalize with `or {}` (PR #124 pattern).
    """
    if event != "pull_request":
        return None
    pr = data.get("pull_request") or {}
    return (pr.get("head") or {}).get("ref")


def _log_changed_lines_score(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    repo_log: str, pr_number: int | None, commit_sha: str, analysis_results: list[StaticAnalysisResult],
    files: list[ChangedFile], ai_review: AiReviewResult | None, score: ScoreResult, *, incomplete: bool,
) -> None:
    """코드 품질을 바뀐 줄만 셌다면 몇 점인지 로그에만 남긴다 — 저장 · 게이트의 점수는 그대로다. 실패해도 분석은 간다.

    모을 때 가려낼 것도 싣는다: 같은 커밋을 다시 잰 줄(`sha`), 정적 분석이 끝까지 가지 못한 줄(`incomplete`),
    diff 를 받지 못해 지적을 모두 센 파일의 수(`no_diff`).
    Log what the score would be with code quality counted on changed lines only; the real score is untouched and a
    failure here never reaches the analysis. The line also carries what is needed to drop repeats of one commit,
    runs whose static analysis was incomplete, and files whose missing diff made every issue count.
    """
    try:
        other, counted = changed_lines_score(analysis_results, files, ai_review)
        logger.info(
            "changed_lines_score repo=%s pr=%s sha=%.8s quality=%d->%d total=%d->%d issues=%d->%d "
            "incomplete=%s no_diff=%d",
            repo_log, pr_number, commit_sha,
            score.code_quality_score, other.code_quality_score, score.total, other.total,
            sum(len(r.issues) for r in analysis_results), counted, incomplete, sum(f.patch_omitted for f in files),
        )
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.warning("changed_lines_score 를 재지 못했다: %s repo=%s pr=%s sha=%.8s",
                       type(exc).__name__, repo_log, pr_number, commit_sha)


async def _run_static_analysis(
    files: list[ChangedFile], repo_config: object | None = None, batches: dict | None = None
) -> list[StaticAnalysisResult]:
    """Run registered analyzers on the given changed files in one worker thread.

    _run_static_with_timeout 가 파일별로 호출하며, 파일 단위 격리·deadline·실패 집계는
    호출측(_run_static_with_timeout)이 담당한다. 여기서는 동기 분석 루프만 to_thread 로 offload.
    Called per-file by _run_static_with_timeout; per-file isolation, deadline, and failure
    counting live in the caller. This only offloads the sync analysis loop to a thread.

    repo_config: RepoConfig 인스턴스 — disabled_tools 필터링에 사용.
    repo_config: RepoConfig instance — used for disabled_tools filtering.
    """
    return await asyncio.to_thread(
        lambda: [analyze_file(f.filename, f.content, repo_config=repo_config, batches=batches) for f in files]
    )


async def _run_static_with_timeout(
    files: list[ChangedFile], repo_config: object | None = None
) -> tuple[list[StaticAnalysisResult], bool]:
    """정적분석을 PIPELINE_ANALYSIS_TIMEOUT 초 deadline 으로 파일 단위 순차 실행한다.
    Run static analysis file-by-file under a PIPELINE_ANALYSIS_TIMEOUT-second deadline.

    각 파일을 독립 to_thread 로 순차 await 하므로 (1) subprocess 동시 폭주가 없고,
    (2) deadline 초과 시 그때까지 완료된 파일의 부분결과를 보존하며,
    (3) 타임아웃으로 고아가 되는 워커 스레드는 진행 중이던 단일 파일 1개로 한정된다
    (파일당 도구 subprocess timeout=STATIC_ANALYSIS_TIMEOUT 합산으로 bounded — 자연 종료).
    Each file runs in its own to_thread, awaited sequentially, so (1) there is no concurrent
    subprocess blow-up, (2) partial results of completed files are preserved on deadline, and
    (3) at most one in-flight file's worker thread can be orphaned on timeout (bounded by the
    sum of that file's per-tool subprocess timeouts).

    파일 단위 격리(Q2): 한 파일의 analyze_file 예외(디스크/encoding/tempfile 오류 등)는
    빈 StaticAnalysisResult 로 격리하고 다음 파일을 계속 분석한다 (배치/AI리뷰 미중단).
    Per-file isolation (Q2): a single file's analyze_file failure is isolated as an empty result
    and the loop continues — it does not abort the batch or AI review.

    Returns:
        (results, incomplete). incomplete=True 는 (a) deadline 초과, 또는 (b) 끝까지 분석하지 못한
        파일이 하나라도 있다는 신호로, 부분/누락 분석이 "이슈 없음"(만점)으로 오인되어
        미분석 코드가 auto-merge 되는 것을 막는다. AI 리뷰는 계속 진행.
        incomplete=True flags (a) a deadline overrun or (b) any file that was not fully analyzed,
        so partial/missing analysis is not mistaken for "no issues" and auto-merged.
    """
    results: list[StaticAnalysisResult] = []
    incomplete = False
    loop = asyncio.get_running_loop()
    deadline = loop.time() + PIPELINE_ANALYSIS_TIMEOUT
    # semgrep 은 파일마다 뜨지 않고 이 묶음으로 한 번 돈다 — 첫 파일의 시간에 든다.
    # semgrep runs once for all files through this batch; its cost falls on the first file that needs it.
    batches = tool_batches(files)
    for f in files:
        remaining = deadline - loop.time()
        if remaining <= 0:
            incomplete = True
            logger.warning(
                "static analysis deadline (%ss) reached — %d/%d files analyzed, "
                "marking incomplete (auto-merge blocked, partial preserved)",
                PIPELINE_ANALYSIS_TIMEOUT, len(results), len(files),
            )
            break
        try:
            part = await asyncio.wait_for(
                _run_static_analysis([f], repo_config=repo_config, batches=batches),
                timeout=remaining,
            )
            results.extend(part)
        except asyncio.TimeoutError:
            incomplete = True
            logger.warning(
                "static analysis deadline (%ss) reached during %s — %d/%d files analyzed, "
                "marking incomplete (auto-merge blocked, partial preserved)",
                PIPELINE_ANALYSIS_TIMEOUT, f.filename, len(results), len(files),
            )
            break
        except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            # 파일 단위 격리(Q2) — 실패 파일은 이슈 0건 · 미완료로 남기고 다음 파일 진행
            # Per-file isolation (Q2) — a failed file yields an empty, incomplete result; the loop continues
            results.append(StaticAnalysisResult(filename=f.filename, incomplete=True))
            logger.warning(
                "static analysis failed for %s — isolated as empty result",
                f.filename, exc_info=True,
            )
    # 파일 하나라도 «미완료» 면 실행 전체를 incomplete 로 전파 — 무음 폐기된 이슈가 만점 인플레로
    # auto-merge 되는 것 차단(#7). 원인은 파일마다 `analyze_file` 이 이미 로그에 남겼다: 도구 타임아웃
    # (도구 상한에만 닿고 전체 deadline 은 남은 때) · 크래시 · 조달 분석기 부재 · 그 파일을 못 돎.
    # Any incomplete file marks the run incomplete (#7); `analyze_file` already logged each cause
    # (tool timeout, crash, provisioned analyzer missing, or unable to run that file).
    incomplete_files = sum(1 for r in results if getattr(r, "incomplete", False))
    if incomplete_files:
        incomplete = True
        logger.warning(
            "%d/%d files had incomplete static analysis (tool timeout, crash, or a provisioned "
            "analyzer missing or unable to run it) — marking incomplete (auto-merge blocked)",
            incomplete_files, len(files),
        )
    # 내용을 얻지 못한 파일(`ChangedFile.fetch_failed`)이 있으면 미분석 코드다 —
    # 빈 content 는 이슈0=만점 인플레로 이어지므로 incomplete 로 fail-closed 처리(#6).
    # AutoMergeAction/ApproveAction(#779/#783)이 이 마커로 자동 머지/승인을 차단한다.
    # Files whose content could not be obtained are unanalyzed — empty content inflates the
    # score, so mark incomplete (fail-closed, #6) to block auto-merge/approve.
    fetch_failed_count = sum(1 for f in files if getattr(f, "fetch_failed", False))
    if fetch_failed_count:
        incomplete = True
        logger.warning(
            "%d/%d files had no readable content — marking incomplete (auto-merge blocked)",
            fetch_failed_count, len(files),
        )
    # 글을 못 얻었고 분석기도 없는 언어 — 막지 않고, 읽은 파일과 같이 «미커버» 로 드러낸다.
    # No text and no analyzer for the language: surface as uncovered like a readable file, never block.
    for f, r in zip(files, results):
        r.uncovered_language = r.uncovered_language or f.uncovered_language
    return results, incomplete


def build_notification_tasks(  # pylint: disable=too-many-positional-arguments,too-many-arguments
    repo_config,
    repo_name, commit_sha, pr_number,
    owner_token, score_result, analysis_results, ai_review,
    analysis_id=None, result_dict=None,
    pr_head_ref=None,
):
    """Build coroutine task list for all active notification channels.

    채널을 추가하려면 Notifier 프로토콜을 구현하고 register()를 호출하면 됩니다.
    """
    ctx = NotifyContext(
        repo_name=repo_name, commit_sha=commit_sha, pr_number=pr_number,
        score_result=score_result, analysis_results=analysis_results, ai_review=ai_review,
        owner_token=owner_token, analysis_id=analysis_id, result_dict=result_dict,
        pr_head_ref=pr_head_ref, config=repo_config,
    )
    tasks = []
    names = []
    for notifier in REGISTRY:
        if notifier.is_enabled(ctx):
            tasks.append(notifier.send(ctx))
            names.append(notifier.name)
    return tasks, names


def _resolve_review_language(repo_name: str) -> str:
    """AI 리뷰 출력 언어 결정 — Phase 4 PR-12 (사이클 84).

    Resolve AI review output language — Phase 4 PR-12 (Cycle 84).

    우선순위 (priority):
    1. Repository.user_id → User.preferred_language (repo owner 언어)
    2. settings.default_locale (env-based fallback)

    notifier/_language.py 의 3-layer fallback 과 분리 — AI 리뷰는 repo 레벨 (DB 저장 + 다중 채널 재사용).
    notifier 는 channel-level (Telegram/Discord/Slack/Email/GitHub 마다 다른 언어 가능).

    Args:
        repo_name: GitHub full name (owner/repo).

    Returns:
        언어 코드 ('en' / 'ko' / 'ja') — SUPPORTED_LOCALES 영역 내.
    """
    try:
        with SessionLocal() as db:
            repo = db.query(Repository).filter(Repository.full_name == repo_name).first()
            if repo and repo.user_id:
                from src.models.user import User  # noqa: WPS433  # pylint: disable=import-outside-toplevel
                user = db.query(User).filter(User.id == repo.user_id).first()
                if user and user.preferred_language:
                    return user.preferred_language
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.warning(
            "_resolve_review_language failed for repo=%s: %s — falling back to default_locale",
            sanitize_for_log(repo_name), exc,
        )
    return settings.default_locale


def _extract_event_metadata(event: str, data: dict) -> tuple[str, str, str, int | None]:
    """Webhook 페이로드에서 repo_name, commit_sha, commit_message, pr_number를 추출한다."""
    # 브랜치 삭제 push 시 "repository" 키가 None일 수 있으므로 `or {}` 패턴 필수 (PR #124 규칙)
    # "repository" key may be None on branch-delete push — `or {}` pattern required (PR #124 rule)
    repo_name: str = (data.get("repository") or {}).get("full_name", "")
    commit_message = _extract_commit_message(event, data)
    if event == "pull_request":
        # data.get — 같은 블록의 다른 키(repository/head)와 방어 일관성(감사 worker-core-003)
        # data.get for defensive consistency with the other keys in this block.
        pr_number: int | None = data.get("number")
        # head 키도 present-but-None 가능 — 한 단계 더 `or {}` 정규화 (PR #124 패턴)
        # head key may also be present-but-None — normalize one more level (PR #124 pattern)
        commit_sha: str = ((data.get("pull_request") or {}).get("head") or {}).get("sha", "")
    else:
        pr_number = None
        # 브랜치 삭제 시 "after"가 없거나 0000...000일 수 있음 — .get() 방어
        # Branch-delete sends "after" as missing or all-zeros — use .get() defensively
        commit_sha = data.get("after", "")
    return repo_name, commit_sha, commit_message, pr_number


def is_base_change(data: dict) -> bool:
    """PR 의 대상 브랜치를 바꾼 이벤트인가 — 제목 · 본문만 고친 `edited` 는 아니다.
    Did this event change the PR's base branch? An `edited` that only touches the title or body did not.
    """
    return data.get("action") == "edited" and bool((data.get("changes") or {}).get("base"))


def _is_blank_sha(sha: str) -> bool:
    """SHA 가 비었거나 all-zeros 인지 판정 (브랜치/태그 삭제 push 의 GitHub zero-SHA).
    True if the SHA is empty or all-zeros (GitHub's zero-SHA for branch/tag-delete pushes).

    GitHub 는 브랜치/태그 삭제 시 after 를 40-zero SHA 로 보낸다 (예: src/github_client/repos.py
    의 REMOTE_SHA 비교와 동일 컨벤션). 길이에 무관하게 all-zeros 를 포착하도록 set 비교 사용.
    GitHub sends a 40-zero after-SHA on branch/tag deletion (same convention as the REMOTE_SHA
    check in src/github_client/repos.py). Uses a set comparison to catch all-zeros of any length.
    """
    return not sha or set(sha) == {"0"}


def _trace_event(event: str, data: dict) -> str:
    """흔적에 적을 이벤트 이름 — 대상 브랜치가 바뀐 재분석은 옛 대상의 분석과 갈라 적는다.

    The event name for the breadcrumb; a base-changed re-analysis is told apart from the run for the old base.
    """
    return analysis_attempt_repo.BASE_CHANGE_EVENT if is_base_change(data) else event


def _finish_attempt(repo_id: int, commit_sha: str, pr_number: int | None, event: str) -> None:
    """이 실행이 대신하는 분석 흔적을 지운다 — 파이프라인 **정상 종료** 신호 (소실 탐지 페어).

    Clear the breadcrumb this run covers — signals a NORMAL pipeline exit (loss-detection pair).

    🔴 정상 종료 경로에서만 호출한다. 예외/크래시 경로에서 호출하면 소실 증거가 사라져
    이 메커니즘 전체가 무의미해진다. SIGTERM/OOM 은 코드가 아예 안 돌아 자동으로 행이 남는다.
    자체 세션 사용 — 호출 시점에 원 세션이 이미 닫혀 있다.
    관측 실패가 파이프라인을 깨뜨리지 않도록 예외를 삼킨다(로그만) — 최악의 결과는
    false-positive orphan 1건이며, 이는 분석 소실보다 훨씬 가벼운 실패 모드다.
    🔴 Call only on normal-exit paths. Calling it on a failure path erases the very evidence this
    mechanism exists for. SIGTERM/OOM skip it automatically since no code runs. Uses its own
    session (the original one is already closed here). Swallows exceptions so an observability
    failure cannot break the pipeline — the worst case is one false-positive orphan, a far milder
    failure mode than a lost analysis.
    """
    try:
        with SessionLocal() as db:
            analysis_attempt_repo.finish_attempt(
                db, repo_id=repo_id, commit_sha=commit_sha, pr_number=pr_number, event=event)
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.warning("analysis_attempt 정리 실패 (sha=%s): %s", commit_sha[:8], exc)


def _begin_attempt(repo_id: int, commit_sha: str, pr_number: int | None, event: str | None) -> None:
    """분석 시작 흔적을 남긴다 — 자체 세션·fail-safe (소실 탐지 페어, `_finish_attempt` 대칭).

    Record the analysis-start breadcrumb — own session, fail-safe (loss-detection pair).

    🔴 흔적 기록은 best-effort observability — write 실패(IntegrityError 외 DB 오류)가 정상 분석을
    중단시키면 관측용 흔적이 관측 대상을 죽이는 자기모순이다. `_finish_attempt` 와 대칭으로 예외를
    삼킨다(로그만) — 최악은 소실 창 1건 미기록(탐지 누락)이며 정상 분석 abort 보다 훨씬 가볍다.
    흔적을 못 남겨도 분석은 계속한다 — dedup 게이트가 아니다.
    🔴 자체 세션 사용 — 실패가 원 파이프라인 세션을 오염(PendingRollbackError)시키지 않게 격리(#1069 학습).
    🔴 Breadcrumb write is best-effort — swallow non-IntegrityError DB failures (symmetric to
    `_finish_attempt`) so a write failure can't abort a healthy analysis. Own session isolates the
    failure from the pipeline session (avoids PendingRollbackError — #1069 lesson).
    """
    try:
        with SessionLocal() as db:
            # 슬롯 대기 전에 남긴 흔적이면 시작 시각을 지금으로 — 긴 대기가 고아 판정 기준을 먹지 않게.
            # 덜 본 실행의 흔적이면 넘겨받는다 — 그 실행이 끝나며 지우지 못하게.
            # A breadcrumb written before the slot wait restarts its clock, so a long wait does not
            # count toward the orphan threshold; one left by a lesser run is taken over.
            analysis_attempt_repo.claim_attempt(
                db, repo_id=repo_id, commit_sha=commit_sha, pr_number=pr_number, event=event)
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.warning("analysis_attempt 시작 흔적 기록 실패 (sha=%s): %s", commit_sha[:8], exc)


def _begin_queued_attempt(
    repo_name: str, commit_sha: str, pr_number: int | None, event: str, refresh: bool = False,
) -> None:
    """슬롯 대기 전 흔적 — 리포 행이 이미 있으면 시작 흔적을 남긴다(워커 스레드 · 자체 세션 · fail-safe).

    Breadcrumb before the slot wait: when the repo row already exists (worker thread, own session,
    fail-safe). A first-seen repo has no row yet; the body registers it and writes the breadcrumb then.

    `refresh` 는 기다리는 동안의 갱신이다 — 있는 흔적의 시각만 고친다. 없으면 같은 커밋의 앞 실행이 끝나며 지운 것이라
    되살리지 않는다(되살리면 끝난 분석이 «사라진 분석» 으로 알려진다).
    `refresh` only touches an existing breadcrumb: a missing one was cleared by a sibling run that finished.
    """
    try:
        with SessionLocal() as db:
            repo = repository_repo.find_by_full_name(db, repo_name)
            if repo is None:
                return
            # 덜 본 실행이 남긴 흔적은 넘겨받는다. / Take over a breadcrumb left by a lesser run.
            write = analysis_attempt_repo.restart_attempt if refresh else analysis_attempt_repo.claim_attempt
            write(
                db, repo_id=repo.id, commit_sha=commit_sha, pr_number=pr_number, event=event)
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.warning("analysis_attempt 대기 흔적 기록 실패 (sha=%s): %s", commit_sha[:8], exc)


def _clear_trace_of_analyzed_commit(repo_name: str, commit_sha: str, pr_number: int | None, event: str) -> None:
    """이미 분석된 커밋의 흔적을 지운다 — «이미 분석함» 출구(자체 세션 · fail-safe).

    Clear the breadcrumb of an already-analyzed commit on the dedup exit (own session, fail-safe).

    🔴 슬롯을 기다린 이벤트는 기다리기 전에 흔적을 남긴다(`_begin_queued_attempt`). 본문이 «이미 분석함» 으로
    끝나면 `_begin_attempt` · `_finish_attempt` 짝에 닿지 않아, 지우지 않으면 30분 뒤 고아 정리가 잃은 것 없는
    분석을 «사라진 분석» 으로 알린다. 저장된 분석이 이 이벤트를 대신하니, 이 이벤트가 덮는 흔적은 소실 증거가 아니다.
    더 본 실행(도는 중인 PR 분석)의 흔적은 남긴다.
    🔴 An event that waited for a slot wrote a breadcrumb first. A body ending on the dedup path never reaches the
    begin/finish pair, so the orphan sweep would report a lost analysis 30 minutes later; the persisted analysis
    stands in for this event, so a breadcrumb it covers is no evidence of a loss. A run that sees more keeps its own.
    """
    try:
        with SessionLocal() as db:
            repo = repository_repo.find_by_full_name(db, repo_name)
            if repo is not None:
                analysis_attempt_repo.finish_attempt(
                    db, repo_id=repo.id, commit_sha=commit_sha, pr_number=pr_number, event=event)
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logger.warning("analysis_attempt 정리 실패 (sha=%s): %s", commit_sha[:8], exc)


def _is_cli_only(analysis: Analysis) -> bool:
    """이 Analysis 가 CLI 훅 산출물인가 — 즉 정적분석이 한 번도 실행되지 않았는가.

    Whether this Analysis came from the CLI hook, i.e. no analyzer ever ran for it.

    🔴 CLI 훅(`src/api/hook.py`)은 `calculate_score([], ...)` 로 정적 45/45 를 무검증 부여한다.
    """
    result = analysis.result or {}
    return result.get("source") == "cli"


def _yields_to(analysis: Analysis, pr_number: int | None, base_changed: bool = False) -> bool:
    """이 행이 지금 이벤트의 분석에 자리를 내주는가 — 저장된 분석이 이벤트보다 좁게 봤는가.

    CLI 훅 행은 정적분석을 돌리지 않았으므로 언제나 내준다. PR 이벤트에는 PR 을 본 적 없는 행도 내준다:
    push 분석은 head 커밋 하나만 보므로 그 결과로 게이트하면 나머지 커밋을 보지 않은 채 승인 · 머지된다.
    커밋이 하나인 PR 도 예외가 아니다 — 커밋 조회는 파일 300개에서 잘린다.
    이미 어느 PR 이 쓴 행은 내주지 않는다(first-writer-wins). 그 PR 자신의 대상 브랜치가 바뀐 때만 예외다 —
    head 가 같아도 PR 의 diff 와 머지될 곳이 달라져 예전 판정이 맞지 않는다.
    🔴 dedup 예외와 교체 판정의 단일 출처다 — 갈라지면 다시 한 분석이 매번 버려지거나 두 번 게이트된다.
    Does the stored row cover less than this event? CLI rows always yield; a row no PR has claimed yields to a
    PR event, because a push analysis sees only the head commit. Rows claimed by a PR yield only to that same PR
    when its base branch changed. Single source for both the dedup exception and the supersede decision.
    """
    if _is_cli_only(analysis):
        return True
    return pr_number is not None and (
        analysis.pr_number is None or (base_changed and analysis.pr_number == pr_number)
    )


class _OwnerLoginNeeded(Exception):
    """소유자의 GitHub 토큰이 없거나 GitHub 이 받지 않는다 — 다시 로그인해야 분석한다. / The owner must log in again."""


def _ensure_repo(
    db: Session, repo_name: str, commit_sha: str, pr_number: int | None = None, base_changed: bool = False,
) -> tuple[Repository, str] | None:
    """등록된 저장소와 그 소유자의 토큰. 소유자가 없거나 이미 분석한 커밋이면 None(분석하지 않는다).

    소유자가 있는데 토큰이 없으면 `_OwnerLoginNeeded` 를 낸다.
    🔴 예외: 기존 Analysis 가 이 이벤트보다 좁게 봤으면(`_yields_to`) 중복으로 보지 않고 분석을 진행시킨다 —
    `_save_and_gate` 가 그 행을 제자리 교체한다.
    The registered repo with its owner's token; None without an owner or for an already analyzed commit.
    Raises `_OwnerLoginNeeded` when the owner has no token.
    """
    repo = repository_repo.find_by_full_name(db, repo_name)
    if repo is None or repo.user_id is None:
        logger.warning(
            "소유자가 없는 저장소라 분석하지 않는다 — /repos/add 에서 등록하면 다음 이벤트부터 분석한다: %s "
            "(not analyzed: no registered owner)", sanitize_for_log(repo_name),
        )
        return None
    existing = analysis_repo.find_by_sha(db, commit_sha, repo.id)
    if existing is not None and not _yields_to(existing, pr_number, base_changed):
        if pr_number is not None and existing.pr_number != pr_number:
            # 같은 head SHA 를 두 PR 이 쓰면 먼저 온 쪽만 게이트한다 — 뒤의 PR 은 판정 없이 남는다.
            # Two PRs on one head SHA: only the first is gated.
            logger.warning(
                "sha=%s already gated for PR #%s, skip PR #%d (first-writer-wins)",
                commit_sha[:8], existing.pr_number, pr_number,
            )
        logger.info("Commit %s already analyzed, skipping", commit_sha)
        return None
    if existing is not None:
        logger.info("Commit %s has only a narrower analysis — running a full one to supersede it", commit_sha)
    token = repo_token.owner_token(repo)
    if token is None:
        raise _OwnerLoginNeeded
    return repo, token


# 저장소마다 «다시 로그인» 을 마지막으로 알린 때(monotonic) — 이벤트마다 되풀이하지 않는다. 메모리에만 두므로 재시작하면
# 한 번 더 간다. / When each repo was last told to log in; in memory only, so a restart may repeat it once.
_login_notice_at: dict[str, float] = {}
_LOGIN_NOTICE_INTERVAL_SECONDS = 24 * 60 * 60


async def _tell_owner_to_log_in(repo_name: str) -> None:
    """분석하지 못한 까닭을 그 저장소의 Telegram 채팅으로 하루 한 번 알린다 — 실패해도 예외를 내지 않는다.
    Tell the repo's Telegram chat, once a day, why nothing was analyzed; never raises.
    """
    now = time.monotonic()
    for name in [n for n, at in _login_notice_at.items() if now - at >= _LOGIN_NOTICE_INTERVAL_SECONDS]:
        del _login_notice_at[name]
    if repo_name in _login_notice_at:
        return
    # 보내기 전에 적는다 — 전송을 기다리는 사이 온 이벤트가 또 보내지 않게. / Marked first, so events meanwhile stay silent.
    _login_notice_at[repo_name] = now
    try:
        with SessionLocal() as db:
            config = get_repo_config(db, repo_name)
            language = resolve_notification_language(db, config=config)
        chat_id = config.notify_chat_id or settings.telegram_chat_id
        text = get_text("notifier.gate.owner_login_needed", language, repo=escape(repo_name))
        sent = await telegram_post_message(
            settings.telegram_bot_token, chat_id, {"text": text, "parse_mode": "HTML"},
        )
    except (*HTTPX_SEND_ERRORS, SQLAlchemyError, KeyError, ValueError) as exc:
        sent = False
        logger.warning("owner login notice failed: %s", type(exc).__name__)
    if not sent:
        _login_notice_at.pop(repo_name, None)  # 못 보냈으면 다음 이벤트가 다시 알린다 / let the next event retry


def _claim_and_supersede(
    db: Session, analysis: Analysis, params: "_AnalysisSaveParams",
    result_dict: dict, null_persist_score: bool,
) -> tuple[Analysis, bool] | None:
    """더 좁게 본 행을 원자적으로 claim 해 이번 분석으로 **제자리 교체**한다. 패배 시 None.

    돌려주는 값은 (행, 이미 알렸는가) — push 분석은 저장하며 스스로 알렸으므로 교체한 쪽은 다시 알리지 않는다.
    CLI 훅 행은 알린 적이 없고, 대상 브랜치가 바뀐 PR 은 새로 알린다.
    Atomically claim a narrower row and supersede it in place; None when the race is lost. The flag says whether
    the replaced analysis already sent its own notifications (a push did, a CLI-hook row did not).

    🔴 제자리 교체인 이유 — row id 를 유지해야 `analysis_feedback`·`gate_decisions` 등 FK 가
    살아남는다. 교체 뒤에는 `_yields_to` 가 거짓이 되므로 다음 이벤트부터 통상 dedup 이 재개된다.

    🔴 원자적 claim 인 이유 — 동시 webhook 2건이 **둘 다** 좁은 행을 보면 둘 다 dedup 을 통과해 둘 다 여기
    도달한다. 잠금 없이 두면 둘 다 gate 를 실행해 **이중 머지 시도**가 난다. 행을 잠그고 **여전히 자리를
    내주는 경우에만** 승자가 교체한다.
    🔴 Two concurrent webhooks can both reach here; only the lock winner supersedes, so no duplicate gate occurs.
    """
    # 🔴 `populate_existing()` 필수 (2026-07-31 회고 P0-A · 교차 세션 실측 재현).
    #   `analysis` 는 이미 이 Session 의 identity map 에 **만료되지 않은 채** 존재한다
    #   (`save_new` 의 IntegrityError → rollback → `find_by_sha` 경로가 방금 로드했다).
    #   그 상태에서 SQLAlchemy 는 재조회 결과를 **버리고 캐시된 인스턴스를 반환**하므로,
    #   다른 세션의 승자가 이미 `source` 를 pr/push 로 바꿔 commit 한 뒤에도 패자에게는
    #   여전히 교체 전 행으로 보인다 → 패자도 교체를 강행해 **gate(auto-merge 시도) +
    #   notify(Telegram/PR 코멘트)가 2회** 실행된다.
    # 🔴 `with_for_update()` 는 **별개 축**이다 — SQL 잠금만 걸고 ORM 속성은 갱신하지 않는다.
    #   PG READ COMMITTED 에서 잠금이 없으면 두 트랜잭션이 둘 다 supersede 이전 행을 읽어
    #   둘 다 술어를 통과하고, `UPDATE … WHERE id=?` 에는 술어 재검증이 없어 둘 다 commit 된다.
    #   즉 두 호출은 대체재가 아니라 **각각 봉인의 절반**이다(다관점 검증 2026-07-31).
    # populate_existing() defeats the identity-map stale read; with_for_update() serialises the
    # readers. Neither substitutes for the other — each carries half the seal.
    locked = (
        db.query(Analysis)
        .populate_existing()
        .filter(Analysis.id == analysis.id)
        .with_for_update()
        .one_or_none()
    )
    if locked is None or not _yields_to(locked, params.pr_number, params.base_changed):
        logger.info("supersede lost the race (sha=%s) — skipping duplicate gate/notify", params.commit_sha)
        return None
    # 대상이 바뀐 PR 의 새 판정은 다시 알린다 — 앞서 알린 것은 예전 대상의 점수다.
    # A new base means a new verdict worth announcing; the earlier notice was about the old base.
    rejudged = params.base_changed and locked.pr_number == params.pr_number
    already_notified = not _is_cli_only(locked) and not rejudged
    discarded = gate_decision_repo.discard(db, locked.id) if rejudged else None
    ai = params.ai_review
    locked.commit_message = params.commit_message
    if params.pr_number is not None:
        locked.pr_number = params.pr_number
    # 🔴 `null_persist_score` 와 `score_unreliable` 은 **서로 다른 판정**이다.
    #    전자 = `should_null_persist_score` (genuine AI 실패만 → score/grade NULL 저장)
    #    후자 = `score_is_unreliable`       (CLI·기본값·미커버 포함 → 집계에서만 제외)
    #    초판 인자명이 `score_unreliable` 이라 둘이 같아 보였다 — 섞으면 R46 결함이 되돌아온다.
    #    The two predicates are different; the old parameter name made them look identical.
    locked.score = None if null_persist_score else params.score_result.total
    locked.grade = None if null_persist_score else params.score_result.grade
    locked.result = result_dict
    # result 를 다시 쓰면 캐시도 함께 갱신한다 — 이 경로를 빠뜨리면 CLI 행이 승격된 뒤에도
    # 옛 판정으로 남아 평균이 조용히 틀어진다.
    locked.score_unreliable = score_is_unreliable(result_dict)
    # 저장 시각도 이번 분석의 것으로 — 추세 · 주간 요약이 새 점수를 옛 날에 세지 않게.
    # The time is this analysis' too, so trends and weekly digests do not count the new score on the old day.
    locked.created_at = now_naive_utc()
    locked.author_login = params.author_login
    locked.review_model = getattr(ai, "used_model", None)
    locked.input_tokens = getattr(ai, "input_tokens", None) or None
    locked.output_tokens = getattr(ai, "output_tokens", None) or None
    if rejudged:
        # 예전 대상으로 돌던 분석이 그사이 예약한 머지까지 취소한다 — 웹훅이 취소한 뒤에 들어온 것이다.
        # 🔴 커밋 앞에 둔다: 교체와 취소가 한 트랜잭션이어야 새 분석을 가리키는 옛 점수의 행이 보이지 않는다.
        # Also cancel a merge queued meanwhile for the old base. Before the commit, so both land in one transaction
        # and no old-score row is ever visible next to the new analysis.
        merge_retry_repo.abandon_stale_for_pr(
            db, repo_full_name=params.repo_name, pr_number=params.pr_number, current_sha=None, reason=BASE_CHANGED)
    db.commit()
    if discarded is not None:
        # 지운 결정은 로그에만 남는다 — 커밋 뒤에 적어 되돌려진 삭제를 적지 않는다.
        # The log is the only trace of the deleted decision; written after the commit, so never for a rollback.
        logger.info(
            "Discarded the gate decision made for the old base (repo=%s, pr=#%s, analysis=%d): "
            "%s by %s (%s) at %s",
            sanitize_for_log(params.repo_name), params.pr_number, locked.id, discarded.decision,
            sanitize_for_log(discarded.decided_by or "-"), discarded.mode,
            discarded.decided_at.isoformat() if discarded.decided_at else "-",
        )
    logger.info(
        "Superseded a stored analysis (sha=%s, id=%d)",
        params.commit_sha, locked.id,
    )
    return locked, already_notified


async def _save_and_gate(db: Session, params: _AnalysisSaveParams):
    """Analysis를 DB에 저장하고 Gate Engine을 실행한다.

    Returns:
        (repo_config, analysis_id, result_dict) 튜플.
        알림을 보내지 않을 실행이면 result_dict 가 None 이다 — 이미 저장된 커밋(None, None, None)이거나,
        이미 알림을 보낸 push 행을 교체하고 게이트까지 마친 경우.
        result_dict is None means "do not notify": the commit was already saved, or this run replaced and
        gated a push row that had already notified.
    """
    repo = repository_repo.find_by_full_name(db, params.repo_name)
    if repo is None:
        logger.warning(
            "Repository not found in second session: %s",
            sanitize_for_log(params.repo_name),
        )
        return None, None, None
    # 멱등성 재확인 — 동시 Webhook 전달로 인한 중복 Analysis 삽입 방지 (TOCTOU 완화)
    # Idempotency re-check — defends against concurrent webhooks racing past the first dedup.
    existing = analysis_repo.find_by_sha(db, params.commit_sha, repo.id)
    if existing is not None and not _yields_to(existing, params.pr_number, params.base_changed):
        logger.info("Commit %s already saved (concurrent insert detected), skipping", params.commit_sha)
        return None, None, None
    result_dict = build_analysis_result_dict(
        params.ai_review, params.score_result, params.analysis_results,
        source="pr" if params.pr_number else "push",
    )
    # 정적분석 불완전(타임아웃) 시 마커 — run_gate_check 가 읽어 auto-merge 차단 + DB 관측 보존
    # Mark incomplete static analysis (timeout) — run_gate_check reads it to block
    # auto-merge; also persisted on the Analysis row for observability.
    if params.static_incomplete:
        result_dict["static_analysis_incomplete"] = True
    result_dict["static_suppressions_added"] = params.suppressions_added
    if params.pr_base_ref:
        result_dict["pr_base_ref"] = params.pr_base_ref
    ai = params.ai_review
    # AI genuine 실패(#25/#814) 시에만 score/grade NULL 저장 → 집계 오염 차단(쿼리 변경 0).
    # 입력-diff 절단은 NULL 제외(점수 유지)·예외(no_api_key/empty_diff)는 _persisted_score_is_unreliable 도크스트링 참조.
    # NULL-persist score/grade only on a genuine AI failure — see helper docstring (truncation excluded).
    _null_persist = _persisted_score_is_unreliable(result_dict)
    analysis, created = analysis_repo.save_new(db, Analysis(
        repo_id=repo.id,
        commit_sha=params.commit_sha,
        commit_message=params.commit_message,
        pr_number=params.pr_number,
        score=None if _null_persist else params.score_result.total,
        grade=None if _null_persist else params.score_result.grade,
        result=result_dict,
        # 🔴 `score_is_unreliable` 의 비정규화 캐시 (0046). ORM 이벤트가 아니라 **명시 대입**이다 —
        #    이 리포에는 모델 이벤트가 하나도 없고, 쓰기 지점은 grep 가능한 3곳뿐이라
        #    보이지 않는 훅보다 여기 한 줄이 정직하다. 누락은 가드가 잡는다
        #    (`tests/unit/scorer/test_reliability_cache_contract.py`).
        score_unreliable=score_is_unreliable(result_dict),
        author_login=params.author_login,
        review_model=getattr(ai, "used_model", None),
        input_tokens=getattr(ai, "input_tokens", None) or None,
        output_tokens=getattr(ai, "output_tokens", None) or None,
    ))
    already_notified = False
    if not created:
        # unique 제약이 막았다 — 먼저 저장된 행이 더 좁으면 교체하고, 아니면(교체 경합에서 진 것 포함) 물러난다.
        # Blocked by the unique constraint: supersede the stored row if it is narrower, otherwise step back.
        claimed = (
            _claim_and_supersede(db, analysis, params, result_dict, _null_persist)
            if _yields_to(analysis, params.pr_number, params.base_changed) else None
        )
        if claimed is None:
            logger.info("Commit %s already saved by another run — skipping gate/notify", params.commit_sha)
            return None, None, None
        analysis, already_notified = claimed
    analysis_id = analysis.id
    try:
        repo_config = get_repo_config(db, params.repo_name)
    except (SQLAlchemyError, KeyError):
        logger.warning(
            "Failed to load repo config for %s, using defaults",
            sanitize_for_log(params.repo_name),
        )
        repo_config = None
    if params.pr_number is not None:
        try:
            await run_gate_check(
                repo_name=params.repo_name,
                pr_number=params.pr_number,
                analysis_id=analysis_id,
                result=result_dict,
                github_token=params.owner_token,
                db=db,
                config=repo_config,
                commit_sha=params.commit_sha,
            )
        except (*HTTPX_SEND_ERRORS, SQLAlchemyError, KeyError, ValueError, OSError):
            # Phase H PR-6A: logger.exception 으로 stack trace 보존
            logger.exception("Gate check failed")
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            logger.error("Gate check unexpected error: %s", exc, exc_info=True)
    return repo_config, analysis_id, None if already_notified else result_dict


def _collect_files(
    event: str,
    owner_token: str,
    repo_name: str,
    commit_sha: str,
    pr_number: int | None,
) -> list:
    """이벤트 타입에 따라 변경 파일 목록을 수집한다."""
    if event == "pull_request":
        return get_pr_files(owner_token, repo_name, pr_number, commit_sha)
    return get_push_files(owner_token, repo_name, commit_sha)


async def _send_notifications(notify_tasks: list, task_names: list[str]) -> None:
    """알림 채널들을 병렬 실행하고 실패를 로그로 기록한다.

    🔴 HTTP 실패는 **타입명 + 상태코드만** 남긴다 (2026-07-19 P0 학습 — 시크릿-in-URL).
    httpx 예외는 메시지에 URL 전문을 담는다:
    `Client error '404 Not Found' for url 'https://n8n.example/webhook/<TOKEN>'`.
    n8n·custom webhook 은 **URL 경로 자체가 credential** 이라 `%s`(=str(exc)) 나 `exc_info`
    트레이스백으로 찍으면 그대로 유출된다. Telegram/Slack/Discord 는 `logging_config`
    리댁션 필터(계층 2)가 마스킹하지만 **n8n·custom 은 임의 호스트라 정규식으로 열거할 수
    없어** 이 호출처가 유일한 통제다 (`tests/unit/notifier/test_ssrf_log_redaction.py`).
    Log only the exception type + status for HTTP failures: httpx embeds the full URL in the
    message, and webhook URLs are themselves credentials. Arbitrary hosts (n8n/custom) cannot
    be covered by the redaction filter, so this call site is the only control.

    전송 오류(`HTTPX_SEND_ERRORS`)가 **아닌** 예외만 트레이스백을 보존한다(진단 가치 유지).
    🔴 판정을 `httpx.HTTPError` 로 두면 안 된다 — `InvalidURL` 등 7종이 그 밖이라
    수다스러운 분기로 떨어진다(#1498).
    실측(httpx 0.28.1 `_urlparse.py`): 그 메시지에 실리는 URL 유래 값은 **호스트·포트**
    까지다 — `Invalid IPv6 address: '[::zz]'` · `Invalid port: 'notaport'`. **경로·쿼리·
    userinfo 는 어느 raise 지점에서도 실리지 않는다**(361·376·392 는 `{host!r}`, 411 은
    `{port!r}`, 나머지는 문자 1개+위치 또는 컴포넌트 이름). 여기서 지켜야 할 credential 은
    **경로**이므로 지금은 유출이 아니다. 그래도 분기를 맞추는 이유는 메시지 포맷이 httpx 의
    사정이고 이쪽 계약은 「전송 오류는 타입명만」이기 때문이다.
    Only non-transport exceptions keep their traceback; the isinstance check must use the
    same widened tuple as the except clauses, not httpx.HTTPError.
    """
    results = await asyncio.gather(*notify_tasks, return_exceptions=True)
    for idx, exc in enumerate(results):
        if isinstance(exc, BaseException):
            name = task_names[idx] if idx < len(task_names) else "unknown"
            # 🔴 `except` 만 넓히고 이 판정을 두면 새로 도달한 7종이 else 로 떨어진다
            #   — 전송 오류인데 str(exc)+트레이스백이 붙는 쪽이다 (#1498).
            #   Widening the except clauses without this check leaves the new classes
            #   in the verbose branch.
            if isinstance(exc, HTTPX_SEND_ERRORS):
                response = getattr(exc, "response", None)
                status = response.status_code if response is not None else "n/a"
                logger.error(
                    "Notification [%s] failed: %s (status=%s)", name, type(exc).__name__, status
                )
            else:
                logger.error("Notification [%s] failed: %s", name, exc,
                             exc_info=(type(exc), exc, exc.__traceback__))


@dataclass
class _SlotGeneration:
    """한 이벤트 루프·한 상한에 묶인 파이프라인 슬롯 — 세마포어와 지금 기다리는 수.
    Pipeline slots bound to one event loop and one limit — the semaphore and the waiter count.
    """

    loop: asyncio.AbstractEventLoop
    limit: int
    semaphore: asyncio.Semaphore
    waiting: int = 0


_slot_state: dict[str, _SlotGeneration] = {}

# 지금 슬롯을 쥔 **태스크** — 참/거짓 표시가 아니다. 슬롯 안에서 만든 태스크는 문맥을 복사해 이 값을
# 물려받지만 자기 자신이 아니므로 재진입으로 거절되지 않는다(상한만 받는다).
# The *task* holding a slot, not a flag: tasks spawned inside inherit this value with the context
# but are not that task, so they are capped rather than rejected as re-entry.
_slot_holder: contextvars.ContextVar["asyncio.Task[object] | None"] = contextvars.ContextVar(
    "pipeline_slot_holder", default=None,
)


def _current_slots() -> _SlotGeneration:
    """실행 중인 루프의 슬롯을 돌려준다 — 루프가 바뀌었으면 그 루프의 상한으로 새로 만든다.
    Return the running loop's slots, rebuilt with the current limit when the loop changed.

    🔴 `asyncio.Semaphore` 는 처음 기다리는 순간 그 루프에 묶여, 다른 루프에서 기다리면 RuntimeError 다.
    운영은 루프가 하나지만 테스트는 매번 새 루프를 쓴다. 루프는 약참조하지 않는다 — uvloop 의 Loop 는
    약참조를 못 받을 수 있다(붙잡는 것은 마지막 루프 하나뿐이다).
    A Semaphore binds to a loop on its first wait; production has one loop, tests use a fresh one
    each time. The loop is held strongly (only the latest) since uvloop's Loop may reject weakrefs.
    """
    loop = asyncio.get_running_loop()
    slots = _slot_state.get("current")
    if slots is None or slots.loop is not loop:
        slots = _SlotGeneration(loop, PIPELINE_MAX_CONCURRENCY, asyncio.Semaphore(PIPELINE_MAX_CONCURRENCY))
        _slot_state["current"] = slots
    return slots


# 따로 띄운 대기 전 흔적 쓰기 — 참조를 쥐어 끝나기 전에 수거되지 않게 한다(끝나면 스스로 빠진다).
# Spawned before-wait breadcrumb writes; held here so none is garbage-collected mid-flight.
_queued_notes: set[asyncio.Task] = set()

# 기다리는 동안 흔적의 시각을 다시 잡는 간격 — 고아 판정 기준(cron_service 의 30분)보다 넉넉히 짧아야 한다.
# How often a waiting pipeline refreshes its breadcrumb; well under the 30-minute orphan threshold (cron_service).
_QUEUED_TRACE_REFRESH_SECONDS = 600


async def _keep_queued_note(write: Callable[[bool], Awaitable[None]], waiting_over: asyncio.Event) -> None:
    """흔적을 쓰고, 기다리는 동안 그 시각을 고친다(`write(True)`).

    살아서 줄 선 파이프라인이 «사라진 분석» 으로 알려지지 않게.

    Write the breadcrumb, then refresh its time (`write(True)`) while waiting: a live queued pipeline is not lost.
    """
    await write(False)
    while True:
        try:
            await asyncio.wait_for(waiting_over.wait(), timeout=_QUEUED_TRACE_REFRESH_SECONDS)
            return
        except TimeoutError:
            await write(True)


def _spawn_queued_note(note: Awaitable[None]) -> asyncio.Task:
    """대기 전 흔적 쓰기를 따로 띄운다 — 줄은 곧바로 서고, 대기 중 취소에도 쓰기는 끝까지 간다."""
    task = asyncio.ensure_future(note)
    _queued_notes.add(task)
    task.add_done_callback(_queued_notes.discard)
    return task


@asynccontextmanager
async def _pipeline_slot(*, sha: str = "", on_wait: Callable[[bool], Awaitable[None]] | None = None):
    """분석 파이프라인 슬롯 하나를 쥔다 — 비었으면 바로, 아니면 도착 순서대로 기다린다.
    Hold one analysis-pipeline slot — immediately if free, otherwise wait FIFO.

    기다려야 할 때만 INFO 두 줄(대기 시작·대기 끝)을 남겨 운영 로그에서 버스트가 보이게 한다.
    Logs two INFO lines (queued / dequeued) only when it has to wait, so bursts show in the logs.
    기다려야 할 때만 `on_wait`(대기 전 흔적)를 **따로 띄우고 곧바로 줄을 선다** — 그 쓰기를 기다렸다 줄을 서면 쓰기가
    끝나는 순서대로 줄이 서 도착 순서가 깨진다. 슬롯을 잡은 뒤 본문 전에 그 쓰기를 기다려, 늦게 끝난 흔적이 정상
    종료 뒤에 생겨 고아로 남지 않게 한다. 대기 중 취소돼도 그 쓰기는 따로 끝난다. 바로 들어가면 본문이 흔적을 남긴다.
    대기가 길면 그 쓰기를 되풀이하고(`_keep_queued_note`), 대기가 끝나면(취소 포함) 멈춘다.
    `on_wait` is spawned and the pipeline queues at once (awaiting it first would order the queue by write
    completion, not arrival); it is awaited after the slot is taken and before the body. Cancellation while
    waiting leaves it running. An immediate entry leaves the breadcrumb to the body. A long wait repeats the write
    (`_keep_queued_note`) until the wait ends, by a slot or by cancellation.

    🔴 이미 슬롯을 쥔 태스크가 또 잡으면 기다리지 않고 바로 RuntimeError — 상한 2 에서는 남는 자리가
    교착을 가려 테스트는 초록이다가 파이프라인 2 개가 겹치는 운영에서 멈춘다.
    A task that already holds a slot gets RuntimeError instead of waiting: at a limit of 2 the spare
    permit hides that deadlock in tests until two pipelines overlap in production.
    """
    me = asyncio.current_task()
    if me is not None and _slot_holder.get() is me:
        raise RuntimeError("this task already holds a pipeline slot — a nested acquire would deadlock")
    slots = _current_slots()
    queued_at: float | None = None
    queued_note: asyncio.Task | None = None
    waiting_over = asyncio.Event()
    if slots.semaphore.locked():
        queued_at = time.monotonic()
        # 대기 수 증가와 대기 로그도 try 안 — 로그가 예외를 내도 finally 가 수를 되돌린다.
        # The increment and the queued log sit inside the try so a raising log cannot drift the count.
        try:
            slots.waiting += 1
            logger.info("pipeline queued: waiting=%d limit=%d sha=%s", slots.waiting, slots.limit, sha[:8])
            if on_wait is not None:
                queued_note = _spawn_queued_note(_keep_queued_note(on_wait, waiting_over))
            await slots.semaphore.acquire()
        finally:
            slots.waiting -= 1
            waiting_over.set()
    else:
        await slots.semaphore.acquire()
    # 🔴 acquire 직후부터는 전부 이 try 안이다 — 대기 끝 로그도 여기서 남겨야 그것이 예외를 내도 슬롯이
    #   새지 않는다(Grok claim-review 적발: try 밖이면 로그 예외 한 번에 슬롯 하나가 영구히 사라진다).
    # Everything after acquire sits inside this try — even the dequeued log, or an exception
    #   there would leak the permit for good (found by Grok claim-review).
    holder_token = None
    try:
        holder_token = _slot_holder.set(me)
        if queued_at is not None:
            logger.info(
                "pipeline dequeued: waited_ms=%d waiting=%d sha=%s",
                int((time.monotonic() - queued_at) * 1000), slots.waiting, sha[:8],
            )
        if queued_note is not None:
            # 본문의 시작 흔적보다 먼저 끝나게 — shield: 이 파이프라인이 취소돼도 쓰기는 끝까지 간다.
            # Finish before the body's own breadcrumb; shielded so cancelling the pipeline leaves it running.
            await asyncio.shield(queued_note)
        yield
    finally:
        # 반환이 먼저 — 표시 해제가 (다른 문맥에서 닫혀) 예외를 내도 슬롯은 이미 돌아갔다.
        # Release first, so even a failing reset (closed from another context) cannot leak the permit.
        slots.semaphore.release()
        if holder_token is not None:
            _slot_holder.reset(holder_token)


def _has_no_commit_to_analyse(event: str, data: dict) -> bool:
    """본문이 DB 에 닿기 전에 끝낼 이벤트인가 — 브랜치/태그 삭제처럼 SHA 가 비었거나 all-zeros.
    Will the body return before any DB work — a blank or all-zeros SHA (branch/tag delete)?

    판정이 예외를 내면 False — 그 페이로드는 평소처럼 슬롯을 거쳐 본문의 터미널 except 가 다룬다.
    A raising check answers False, so that payload takes the slot path to the body's terminal except.
    """
    try:
        return _is_blank_sha(_extract_event_metadata(event, data)[1])
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        return False


async def run_analysis_pipeline(event: str, data: dict) -> None:
    """분석 파이프라인 진입점 — 슬롯을 쥔 뒤에만 본문을 돈다(동시 `PIPELINE_MAX_CONCURRENCY` 개).
    Pipeline entry point — runs the body only while holding a slot (at most PIPELINE_MAX_CONCURRENCY).

    본문은 이벤트 루프 위에서 동기 DB 블록을 돌린다. 상한이 없으면 버스트 때 새 웹훅의 202 가 그 블록들
    뒤에 줄 서 GitHub 10초 타임아웃에 걸린다. 무엇을 하는지는 바꾸지 않고 언제 도는지만 정한다.
    🔴 본문(`_run_pipeline_body`)과 그 아래에서 이 함수를 다시 부르지 않는다 — 같은 태스크면
    RuntimeError 지만, 본문이 만들어 기다리는 태스크에서 부르면 상한만큼 겹칠 때 멈춘다.
    분석할 커밋이 없는 이벤트(브랜치 삭제)는 슬롯 없이 본문을 돌아 줄 서지 않는다.
    The body runs sync DB blocks on the event loop; uncapped bursts made new webhooks' 202 queue
    behind them into GitHub's 10 s timeout. This decides only *when* a pipeline runs. Never call this
    from inside the body: the same task gets RuntimeError, but a task the body spawns and awaits
    deadlocks once N overlap. Events with no commit (branch delete) run the body slot-free.
    """
    if _has_no_commit_to_analyse(event, data):
        # 본문도 같은 판정으로 DB 에 닿기 전에 로그 한 줄 남기고 끝난다 — 동작은 그대로, 대기만 없다.
        # The body makes the same check and returns before any DB work — same behaviour, no queueing.
        await _run_pipeline_body(event, data)
        return
    try:
        repo_name, commit_sha, _message, pr_number = _extract_event_metadata(event, data)
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # 메타를 못 읽는 페이로드 — 흔적 없이 줄 서고, 본문의 터미널 except 가 다룬다.
        # Unreadable payload: queue without a breadcrumb; the body's terminal except handles it.
        async with _pipeline_slot():
            await _run_pipeline_body(event, data)
        return

    async def _note_queued(refresh: bool) -> None:
        # 🔴 기다리는 동안 배포 · 재시작에 사라지면 흔적이 없어 고아 정리도 못 찾았다(회고 원장 L17 P2-32).
        #   기다리기 **전에** 남긴다 — 루프 밖(대기분 수만큼 겹칠 수 있다).
        # A pipeline lost while waiting used to leave no breadcrumb; write it before waiting, off the loop.
        await run_blocking(
            _begin_queued_attempt, repo_name, commit_sha, pr_number, _trace_event(event, data), refresh)

    async with _pipeline_slot(sha=commit_sha, on_wait=_note_queued):
        await _run_pipeline_body(event, data)


async def _run_pipeline_body(event: str, data: dict) -> None:  # pylint: disable=too-many-locals,too-many-statements
    """Webhook 이벤트를 받아 정적분석 + AI 리뷰 → 점수 → Gate → 알림 파이프라인을 실행한다.

    Args:
        event: GitHub 이벤트 타입 ("push" | "pull_request")
        data:  GitHub Webhook JSON 페이로드

    흐름:
        1. 등록된 저장소의 소유자 · 토큰 확인 / SHA 중복 체크 (없거나 중복이면 분석하지 않고 반환)
        2. 변경 파일 수집 (get_pr_files / get_push_files)
        3. asyncio.gather — 정적분석(pylint·flake8·bandit) + AI 리뷰 병렬 실행
        4. 점수·등급 계산 → Analysis DB 저장
        5. run_gate_check (PR 이벤트만) — Review Comment·Approve·Auto Merge
        6. build_notification_tasks → Telegram·Discord·Slack·Webhook·Email·n8n 알림

    Phase E.2c — 주요 단계에 `stage_timer` 추가. 구조화된 duration_ms/status 로그로
    실측 지연 추적.
    """
    # 메타 추출이 실패해도 아래 실패 로그가 쓸 값 / values for the failure log when extraction itself fails
    repo_log, commit_sha, pr_number = "?", "?", None
    try:
        with stage_timer("pipeline_total", event=event):
            repo_name, commit_sha, commit_message, pr_number = _extract_event_metadata(event, data)
            base_changed = is_base_change(data)
            trace_event = _trace_event(event, data)
            # user-controlled webhook 입력이므로 로그 인젝션 방어 (CLAUDE.md 규약)
            repo_log = sanitize_for_log(repo_name)
            pr_head_ref = _extract_pr_head_ref(event, data)

            # 브랜치/태그 삭제 push 는 zero-SHA(all-zeros) 또는 빈 SHA — 분석할 커밋이 없다.
            # 가드 없이 진입하면 _collect_files 가 존재하지 않는 SHA 를 GitHub 에 조회 → 매번 404 + 예외 로그.
            # Branch/tag-delete push carries a zero-SHA (all-zeros) or empty SHA — no commit to analyze.
            # Without this guard, _collect_files queries a nonexistent SHA on GitHub → a 404 + exception log every time.
            if _is_blank_sha(commit_sha):
                logger.info(
                    "Skipping %s — no analyzable commit SHA (branch/tag delete or missing head)",
                    repo_log,
                )
                return

            with SessionLocal() as db:
                ensure_result = _ensure_repo(db, repo_name, commit_sha, pr_number, base_changed)
                if ensure_result is None:
                    # 기다리기 전에 남긴 흔적도 지운다. / Clear a before-wait breadcrumb too.
                    _clear_trace_of_analyzed_commit(repo_name, commit_sha, pr_number, trace_event)
                    return
                _ensured_repo, github_token = ensure_result
                # C1 T3.2 — Anthropic 비용 귀속용 repo id. 세션이 아직 열려있는 동안(이 with
                # 블록 내부) 스칼라만 추출 — 세션 종료 후 접근 시 lazy-load 위험 회피.
                # `_ensure_repo` 는 이미 등록된 행을 돌려주므로 id 가 있다.
                # C1 T3.2 — repo id for Anthropic cost attribution. Extract the scalar while
                # the session is still open (inside this with-block) to avoid a lazy-load
                # after the session closes. `_ensure_repo` returns an already registered row, so it has an id.
                _review_repo_id = _ensured_repo.id

                # 🔴 소실 탐지 흔적 — 반드시 **비싼 작업(파일 수집·Claude 리뷰) 전**에 남긴다.
                # 이 지점 이후 SIGTERM(Railway 재배포)/OOM/크래시가 나면 Analysis 행도 재시도도
                # GitHub 재전송도 없어 분석이 조용히 증발한다. 이 행이 유일한 증거다.
                # 반환값(False = 동시 webhook 이 먼저 시작)은 **의도적으로 무시** — begin_attempt 는
                # dedup 게이트가 아니다. 중복 차단은 _ensure_repo/_save_and_gate 의 find_by_sha
                # first-writer-wins(#794·#780) 단독 책임이며, 여기서 조기 return 하면 두 메커니즘이
                # 얽혀 동작이 갈라진다.
                # 🔴 Loss-detection breadcrumb — must be written BEFORE the expensive work (file
                # collection + Claude review). Past this point a SIGTERM (Railway redeploy)/OOM/crash
                # leaves no Analysis row, no retry and no redelivery: this row is the only evidence.
                # The return value (False = a concurrent webhook started first) is intentionally
                # ignored — begin_attempt is not a dedup gate. Deduplication is solely the job of
                # find_by_sha's first-writer-wins (#794/#780) in _ensure_repo/_save_and_gate;
                # short-circuiting here would entangle the two mechanisms and diverge.
                # 🔴 자체 세션·fail-safe 헬퍼 — 흔적 write 실패가 정상 분석을 abort 하지 않는다(P2#18).
                # Own-session, fail-safe helper — a breadcrumb-write failure never aborts the analysis.
                _begin_attempt(_review_repo_id, commit_sha, pr_number, trace_event)

            with stage_timer("collect_files", repo=repo_log) as ctx:
                # Phase H PR-3A: PyGithub 동기 I/O 를 별도 스레드로 격리
                # _collect_files 내부의 PyGithub 호출은 sync HTTP I/O — async
                # 컨텍스트에서 직접 실행 시 이벤트 루프 블록 (20파일 PR 시 5-15s).
                # asyncio.to_thread 로 wrap 해 다른 BackgroundTask 처리를 막지 않음.
                # Phase H PR-3A: offload PyGithub sync I/O to a worker thread.
                # Direct calls block the event loop (~5-15s on 20-file PRs);
                # asyncio.to_thread keeps other BackgroundTasks responsive.
                try:
                    files = await asyncio.to_thread(
                        _collect_files, event, github_token, repo_name, commit_sha, pr_number,
                    )
                except CommitNotFoundError:
                    # 강제 push 등으로 커밋이 사라졌다 — 잃은 분석이 아니라 볼 것이 없는 push 다.
                    # The commit is gone (e.g. a force push): nothing to analyse, not a lost analysis.
                    logger.warning("GitHub 에 커밋이 없어 분석을 건너뛴다: %s @ %s", repo_log, sanitize_for_log(commit_sha))
                    _finish_attempt(_review_repo_id, commit_sha, pr_number, trace_event)
                    return
                except CommitSupersededError as exc:
                    # 여기서 이으면 앞 커밋의 이름으로 뒤 커밋을 잰다. 뒤 커밋은 자기 웹훅이 분석한다.
                    # 봇의 push 라 루프 가드가 막은 커밋이면 둘 다 분석이 없다.
                    # Going on would score the newer code under this commit. That commit's own webhook analyses it,
                    # unless the loop guard drops it as a bot push; then neither is analysed.
                    logger.info("PR 의 head 가 바뀌어 앞 커밋의 분석을 건너뛴다: %s #%s @ %s → %s", repo_log, pr_number,
                                sanitize_for_log(commit_sha), sanitize_for_log(str(exc)))
                    _finish_attempt(_review_repo_id, commit_sha, pr_number, trace_event)
                    return
                except GithubException as exc:
                    if exc.status != 401:
                        raise
                    # 토큰은 있어도 GitHub 이 받지 않는다(앱 연결 해제 등). / GitHub no longer accepts the token.
                    raise _OwnerLoginNeeded from exc
                _login_notice_at.pop(repo_name, None)  # 로그인이 살아 있다 — 다시 풀리면 바로 알린다 / the login works again
                ctx["file_count"] = len(files)

            if not files:
                logger.info("No changed files in %s @ %s", repo_log, commit_sha)
                # 정상 종료 — 분석할 게 없었을 뿐 소실이 아니다 (false-positive orphan 방지).
                # Normal exit — nothing to analyze, not a loss (avoids a false-positive orphan).
                _finish_attempt(_review_repo_id, commit_sha, pr_number, trace_event)
                return

            patches = [(f.filename, f.patch) for f in files if f.patch]
            # Phase 4 PR-12 (사이클 84) — repo owner 언어 결정 (User.preferred_language → default_locale)
            # AI 리뷰 출력 언어 = repo owner 의 preferred_language. RepoConfig.notification_language 는
            # 알림 채널 영역 (notifier/_language.py) — AI 리뷰는 DB 저장 + 다중 채널 재사용 → repo 레벨 결정.
            # Phase 4 PR-12 (Cycle 84) — resolve repo owner's language (User.preferred_language → default_locale).
            # AI review output language = repo owner's preferred_language. RepoConfig.notification_language
            # is for channel-level (notifier/_language.py) — AI review is DB-stored + reused across channels.
            review_language = _resolve_review_language(repo_name)
            # 리포 설정 단일 조회 — review_model + disabled_tools 양쪽에 사용
            # Single DB fetch — used for both review_model and disabled_tools
            repo_review_model: str | None = None
            repo_review_effort: str | None = None
            _static_repo_cfg: object | None = None
            # 리포별 AI 리뷰 on/off — 조회 실패/부재 시 default True(기존 동작 보존)
            # Per-repo AI review on/off — default True on fetch failure/absence
            _ai_review_enabled = True
            try:
                with SessionLocal() as db_cfg:
                    _cfg = get_repo_config(db_cfg, repo_name)
                    repo_review_model = _cfg.review_model or None
                    # 리포가 고른 리뷰 effort — 비면 review_code 가 운영 변수를 쓴다(#1905 ③a · 사용자 11-22 A안)
                    # The repo's review effort; blank lets review_code use the global setting.
                    repo_review_effort = _cfg.review_effort or None
                    _static_repo_cfg = _cfg
                    _ai_review_enabled = getattr(_cfg, "ai_review_enabled", True)
            except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
                # 🔴 이 분기는 **fail-open** 이다 — `_ai_review_enabled` 가 default `True` 로
                #   남아, 사용자가 명시적으로 끈 저장소도 AI 리뷰가 돌고 **과금된다**(#1485).
                #   동작은 가용성(일시적 DB 블립이 리뷰를 조용히 없애지 않는 것)을 위해 유지하되,
                #   `debug` 는 기본 INFO 설정에서 한 줄도 남기지 않아 이 분기가 **관측 불가능**했다.
                #   비용이 걸린 fail-open 은 최소한 보여야 한다 → `warning`.
                # Fail-open by design (availability); `debug` made it invisible at the default
                #   INFO level, so a billing-relevant fail-open left no trace. Raised to warning.
                #   🔴 `sanitize_for_log` 필수 — 20줄 위 `repo_log` 와 같은 규약이다. 원시
                #   `repo_name` 은 CR/LF 를 담을 수 있어 WARNING 한 줄이 여러 줄로 쪼개진다
                #   (로그 주입). debug 였을 때는 안 보였으니 무해했지만 이제는 보인다.
                #   `exc_info` — 「무엇이 실패했는지」 없이 「실패했다」만 남기면 운영자가 못 고친다.
                #   트레이스백은 핸들러의 리댁션 필터를 거친다(test_exception_traceback_is_redacted).
                # sanitize_for_log matches the convention 20 lines above (raw repo_name can carry
                #   CR/LF and split the line); exc_info tells the operator *why* it failed.
                logger.warning(
                    "repo_config fetch failed for %s — ai_review runs with defaults "
                    "(enabled=True); a repo you disabled may still be billed",
                    sanitize_for_log(repo_name),
                    exc_info=True,
                )

            with stage_timer("analyze", repo=repo_log) as ctx:
                static_outcome, ai_review = await asyncio.gather(
                    _run_static_with_timeout(files, repo_config=_static_repo_cfg),
                    review_code(
                        settings.anthropic_api_key, commit_message, patches,
                        language=review_language,
                        model=repo_review_model,
                        effort=repo_review_effort,
                        enabled=_ai_review_enabled,
                        repo_id=_review_repo_id,
                        patches_omitted=any(f.patch_omitted for f in files),
                    ),
                )
                # (결과 리스트, 타임아웃 여부) — 타임아웃 시 auto-merge 차단 신호로 전파
                # (results, timed_out) — timed_out propagates as the auto-merge block signal
                analysis_results, static_timed_out = static_outcome
                ctx["file_count"] = len(analysis_results)
                ctx["issue_count"] = sum(len(r.issues) for r in analysis_results)

            with stage_timer("score_and_save", repo=repo_log) as ctx:
                score_result = calculate_score(analysis_results, ai_review=ai_review)
                ctx["score"] = score_result.total
                _log_changed_lines_score(
                    repo_log, pr_number, commit_sha, analysis_results, files, ai_review, score_result,
                    incomplete=static_timed_out,
                )
                # 정적 분석 제한 시간 밖 · 저장 직전 — 행에 실을 판을 읽어 둔다(회고 원장 L03 P2-104)
                # Outside the static deadline, right before the save: read the versions the row records.
                await _probe_static_provenance(analysis_results)
                save_params = _AnalysisSaveParams(
                    repo_name=repo_name,
                    commit_sha=commit_sha,
                    commit_message=commit_message,
                    pr_number=pr_number,
                    owner_token=github_token,
                    analysis_results=analysis_results,
                    ai_review=ai_review,
                    score_result=score_result,
                    author_login=_extract_author_login(event, data),
                    static_incomplete=static_timed_out,
                    suppressions_added=count_added_suppressions(files),
                    base_changed=base_changed,
                    pr_base_ref=((data.get("pull_request") or {}).get("base") or {}).get("ref"),
                )
                with SessionLocal() as db:
                    repo_config, analysis_id, result_dict = await _save_and_gate(db, save_params)

            # `_save_and_gate` 가 result_dict=None 을 주면 알리지 않는다: repo 가 사라졌거나, 다른 실행이 이미
            # 저장했거나, 이미 알림을 보낸 push 행을 교체했다. `analysis_id` 로는 가르지 않는다 — 교체한 실행은
            # id 가 있고, mock db 시험에서는 정상 경로도 None 이다.
            # result_dict is None = do not notify (repo gone, saved by another run, or a push row that had
            # already notified was replaced). `analysis_id` cannot tell: a replacing run has one.
            if result_dict is None:
                logger.info(
                    "Already notified or saved by another run, or repo missing for %s @ %s — skipping notify stage",
                    repo_log, commit_sha,
                )
                # 정상 종료 — 이 SHA 분석이 증발한 게 아니다 (false-positive orphan 방지).
                # Normal exit; this SHA's analysis did not vanish (avoids a false-positive orphan).
                _finish_attempt(_review_repo_id, commit_sha, pr_number, trace_event)
                return

            # 🔴 Analysis 영속화 성공(result_dict 존재) — 이 시점 이후의 실패(notify 등)는 소실이
            # 아니므로 흔적을 **여기서** 지운다(#21). 이전엔 finish 가 notify **뒤**(아래)에 있어,
            # notify 단계 예외가 터미널 except 로 삼켜지면 흔적이 남아 정상 분석이 orphan 으로 오탐됐다.
            # gate 예외(_save_and_gate 내부 삼킴)와 동일한 "영속화 후 실패는 소실 아님" 원칙의 notify 판.
            # 🔴 Analysis is persisted here, so any later failure (notify) is not a loss — clear the
            # breadcrumb now (#21). Previously finish ran after notify, so a swallowed notify-stage
            # exception left the row and misreported a healthy analysis as an orphan.
            _finish_attempt(_review_repo_id, commit_sha, pr_number, trace_event)

            with stage_timer("notify", repo=repo_log) as ctx:
                notify_tasks, task_names = build_notification_tasks(
                    repo_config=repo_config,
                    repo_name=repo_name,
                    commit_sha=commit_sha,
                    pr_number=pr_number,
                    owner_token=github_token,
                    score_result=score_result,
                    analysis_results=analysis_results,
                    ai_review=ai_review,
                    analysis_id=analysis_id,
                    result_dict=result_dict,
                    pr_head_ref=pr_head_ref,
                )
                ctx["channel_count"] = len(task_names)
                await _send_notifications(notify_tasks, task_names)

            # 흔적은 위(영속화 직후)에서 이미 지웠다(#21) — 여기서 재삭제하지 않는다.
            # The breadcrumb was already cleared right after persistence (#21); nothing to do here.

    except _OwnerLoginNeeded:
        # 세션을 닫은 뒤에 알린다 — 전송을 기다리는 동안 연결을 쥐지 않는다. / Told after the session is closed.
        logger.warning("소유자의 GitHub 토큰이 없거나 거절돼 분석하지 않는다: %s (owner must log in)", repo_log)
        _clear_trace_of_analyzed_commit(repo_name, commit_sha, pr_number, trace_event)
        await _tell_owner_to_log_in(repo_name)
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # 🔴 여기서 _finish_attempt 를 호출하지 않는다 — 남은 행이 곧 "분석이 실패했다"는
        # 증거다. 로그는 아무도 안 읽지만 orphan 행은 조회된다.
        # 🔴 Deliberately no _finish_attempt here — the surviving row IS the evidence that the
        # analysis failed. Nobody reads logs; orphan rows get queried.
        logger.exception(
            "Analysis pipeline failed for event=%s repo=%s pr=%s sha=%s",
            event, repo_log, sanitize_for_log(str(pr_number)), sanitize_for_log(commit_sha),
        )
