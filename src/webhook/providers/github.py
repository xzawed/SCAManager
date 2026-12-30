"""GitHub Webhook provider — POST /webhooks/github.

PR / push / issues 이벤트 수신 + 서명 검증 + 파이프라인 위임.
pull_request.closed + merged=true 시 `Closes #N` 키워드로 이슈 자동 close.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request
from sqlalchemy.exc import SQLAlchemyError

from src.config import settings
from src.config_manager.manager import get_repo_config
from src.constants import HANDLED_EVENTS, PR_HANDLED_ACTIONS
from src.database import WorkerSessionLocal as SessionLocal
from src.gate.github_review import dismiss_reviews, find_app_approvals
from src.gate.merge_reasons import BASE_CHANGED, SHA_DRIFT
from src.gate.native_automerge import disable_native_auto_merge
from src.github_client.issues import close_issue
from src.i18n.loader import get_text
from src.notifier._language import resolve_notification_language
from src.notifier.n8n import notify_n8n_issue
from src.repositories import analysis_repo, merge_attempt_repo, merge_retry_repo, repository_repo
from src.shared.http_client import HTTPX_SEND_ERRORS
from src.services.merge_retry_service import process_pending_retries
from src.shared.log_safety import sanitize_for_log
from src.shared.repo_token import owner_token
from src.shared.off_loop import run_blocking
from src.webhook._helpers import get_webhook_secret
from src.webhook.loop_guard import (
    BotInteractionLimiter,
    has_skip_marker,
    is_bot_sender,
    is_whitelisted_bot,
)
from src.webhook.validator import has_signature_shape, verify_github_signature
from src.worker.pipeline import is_base_change, run_analysis_pipeline

logger = logging.getLogger(__name__)

# 프로세스 전역 봇 상호작용 리미터 — 모듈 레벨 싱글톤
# Process-wide bot interaction limiter — module-level singleton
_bot_limiter = BotInteractionLimiter()
# GitHub 저장소 이름이 가질 수 있는 꼴 — `safe_repo_full_name` 과 달리 `owner/.github` 도 받는다.
# Any name GitHub can send; unlike `safe_repo_full_name` this accepts `owner/.github`.
_REPO_NAME = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")

# D9: check_suite debounce 캐시 — monorepo 이벤트 폭풍 방지 (30초 TTL)
# D9: check_suite debounce cache — prevents monorepo event storms (30s TTL)
# (repo_full_name, head_sha) → monotonic timestamp of last processing
_check_suite_debounce: dict[tuple[str, str], float] = {}
_CHECK_SUITE_DEBOUNCE_TTL = 30.0  # seconds

router = APIRouter()

# ReDoS 방지: `\s*:?\s*` 의 ambiguous matching 제거 — `[\s:]*` 단일 class 로 통합.
# 동일 입력 매칭 동작 유지 ("closes #1" / "closes: #1" / "closes:#1" 모두 match).
_CLOSING_KEYWORDS = re.compile(r"(?i)\b(?:closes|fixes|resolves)[\s:]*#(\d+)")


def _extract_closing_issue_numbers(body: str | None) -> list[int]:
    """PR body 에서 'Closes|Fixes|Resolves #N' 키워드를 파싱해 이슈 번호 목록 반환."""
    if not body:
        return []
    seen: set[int] = set()
    result: list[int] = []
    for match in _CLOSING_KEYWORDS.finditer(body):
        n = int(match.group(1))
        if n not in seen:
            seen.add(n)
            result.append(n)
    return result


async def _handle_merged_pr_event(data: dict, background_tasks: BackgroundTasks) -> dict:
    """pull_request.closed + merged=true 시 두 작업 수행:
    1) PR body 의 Closes #N 키워드로 Issue 를 close (기존 동작 — BackgroundTask 로 위임).
    2) Phase 3 PR-B1: MergeAttempt 의 state 를 enabled_pending_merge → actually_merged 로 전이.

    Phase 3 PR-B1: When a PR closes with merged=true:
      1) Auto-close referenced issues (existing behavior).
      2) Transition MergeAttempt state from enabled_pending_merge → actually_merged
         so dashboards/stats reflect the actual merge completion.
    """
    pr = data.get("pull_request") or {}
    if not pr.get("merged"):
        return {"status": "ignored"}

    repo_name = data.get("repository", {}).get("full_name", "")
    if not repo_name:
        return {"status": "ignored"}

    pr_number = pr.get("number")
    # Phase 3 PR-B1: MergeAttempt lifecycle 전이 (Issue close 와 독립적으로 시도)
    # Phase 3 PR-B1: MergeAttempt lifecycle transition (independent of issue close).
    if pr_number is not None:
        await _record_actual_merge(repo_name, int(pr_number))

    # 🔴 default 브랜치 머지에만 이슈 close (종합감사 P2) — GitHub 은 `Closes #N` 을 **default
    #   브랜치 머지 시에만** 자동 close 한다. base 브랜치 무관하게 close 하면 비-default 브랜치
    #   (develop/feature 등) 머지가 이슈를 조기 종료시킨다. _record_actual_merge 는 이 게이트
    #   앞에서 이미 수행(브랜치 무관 머지 추적).
    # Only close issues on default-branch merges — GitHub's own `Closes #N` semantics.
    base_ref = (pr.get("base") or {}).get("ref")
    default_branch = (data.get("repository") or {}).get("default_branch")
    if default_branch and base_ref and base_ref != default_branch:
        logger.info(
            "merged-pr issue close: base=%s != default=%s — skip (GitHub closes only on default)",
            sanitize_for_log(base_ref), sanitize_for_log(default_branch),
        )
        return {"status": "accepted"}

    body = pr.get("body") or ""
    numbers = _extract_closing_issue_numbers(body)
    if not numbers:
        return {"status": "accepted"}

    # 🔴 이슈 close 를 BackgroundTask 로 위임 (종합감사 P2) — close_issue 는 이슈당 GitHub API
    #   왕복 1회다. PR body 가 여러 `Closes #N` 을 참조하면 이 루프가 webhook 응답을 이슈 수 ×
    #   왕복시간만큼 지연시켜 GitHub 의 ~10s webhook 배달 타임아웃을 넘길 수 있다(재시도 폭주).
    #   응답을 즉시 반환하고 close 는 백그라운드에서 수행한다(_run_pipeline·n8n 릴레이와 동일 패턴).
    # Defer the per-issue GitHub close calls to a background task so the webhook responds immediately —
    #   N sequential close_issue round-trips could otherwise blow GitHub's ~10s delivery timeout.
    background_tasks.add_task(_close_referenced_issues, repo_name, numbers)
    return {"status": "accepted"}


def _owner_token(repo_name: str) -> str | None:
    """리포 소유자의 토큰 — 없거나 조회에 실패하면 None. / The repo owner's token; None when absent or unreadable."""
    try:
        with SessionLocal() as db:
            return owner_token(repository_repo.find_by_full_name(db, repo_name))
    except (SQLAlchemyError, KeyError, AttributeError) as exc:
        logger.warning("owner token lookup failed for %s: %s", sanitize_for_log(repo_name), exc)
        return None


async def _cancel_native_auto_merge(repo_name: str, pr_number: int, new_sha: str | None = None) -> None:
    """우리가 GitHub 에 예약했다고 기록한 자동 머지를 푼다 — 기록이 없으면 사람이 켠 것이라 건드리지 않는다.

    `new_sha` 로 분석해 건 예약은 둔다(같은 push 의 재배달). None(대상 변경)이면 가리지 않고 푼다.
    A merge armed for `new_sha` stays (a redelivered push); None (base change) cancels it regardless.

    사람이 켠 뒤 우리도 예약을 시도한 PR 은 우리 것으로 기록돼 있어 함께 풀린다.
    상태 전이는 GitHub 이 보내는 `auto_merge_disabled` 이벤트가 한다.
    Cancel the native auto-merge recorded as ours; without a record it is a person's and stays. One a person enabled
    before we also tried is recorded as ours and goes too. GitHub's `auto_merge_disabled` event moves the state.
    """
    try:
        with SessionLocal() as db:
            rows = merge_attempt_repo.list_armed_for_pr(db, repo_name, pr_number)
            armed = bool(rows)
            if armed and new_sha:
                analysis = analysis_repo.find_by_id(db, rows[0].analysis_id)
                armed = analysis is None or analysis.commit_sha != new_sha
    except SQLAlchemyError as exc:
        logger.warning("PR change: merge attempt lookup failed (pr=%d): %s", pr_number, type(exc).__name__)
        return
    if not armed:
        return
    try:
        token = _owner_token(repo_name)
        cancelled = token is not None and await disable_native_auto_merge(token, repo_name, pr_number)
    except Exception:  # pylint: disable=broad-exception-caught  # 새면 뒤에 선 재분석이 돌지 않는다 / would drop the reanalysis
        logger.exception("PR change: cancelling GitHub auto-merge raised (pr=%d)", pr_number)
        cancelled = False
    if not cancelled:
        logger.error(
            "PR change: could not cancel GitHub auto-merge (repo=%s, pr=%d) — it may merge on the old score",
            sanitize_for_log(repo_name), pr_number,
        )


async def _lift_stale_approvals(repo_name: str, pr_number: int, new_sha: str | None) -> None:
    """이 앱이 앞서 붙인 승인을 걷는다 — `new_sha` 에 붙인 것은 두고, None(대상 변경)이면 모두 걷는다.

    사람이 GitHub 에서 직접 낸 승인은 건드리지 않는다. 실패해도 뒤에 선 분석은 돌아야 하므로 예외를 삼킨다.
    Lift approvals this app posted earlier, keeping those on `new_sha`; None (base change) lifts them all. Errors
    stay here, because the analysis is queued behind this task.
    """
    try:
        token = _owner_token(repo_name)
        if token is None:
            logger.warning("earlier approvals not checked — no owner token (repo=%s, pr=%d)",
                           sanitize_for_log(repo_name), pr_number)
            return
        stale = await find_app_approvals(token, repo_name, pr_number, except_sha=new_sha)
        if not stale:
            return
        with SessionLocal() as db:
            language = resolve_notification_language(db, config=get_repo_config(db, repo_name))
        await dismiss_reviews(token, repo_name, pr_number, stale, get_text("notifier.gate.approval_lifted", language))
    except Exception:  # pylint: disable=broad-exception-caught  # 새면 분석이 돌지 않는다 / would drop the analysis
        logger.exception("earlier approvals not lifted (repo=%s, pr=%d)", sanitize_for_log(repo_name), pr_number)


async def _close_referenced_issues(repo_name: str, numbers: list[int]) -> None:
    """백그라운드 이슈 close — `Closes #N` 참조 이슈를 순차 close (webhook 응답 비차단).
    Guarded background issue-close; runs the sequential GitHub close calls off the response path.

    🔴 예외는 여기서 좁게 흡수해 ASGI 밖으로 전파시키지 않는다 — 무가드 BackgroundTask 예외는
    응답 송신 후 uvicorn 이 트레이스백으로 로깅한다(`_notify_n8n_issue_guarded` 동일 원칙).
    Guarded so a background failure never escapes to the ASGI layer.
    """
    token = _owner_token(repo_name)
    if not token:
        logger.info(
            "merged-pr issue close: no token available for %s — skipped",
            sanitize_for_log(repo_name),
        )
        return

    for issue_number in numbers:
        try:
            await close_issue(
                token=token,
                repo_full_name=repo_name,
                issue_number=issue_number,
            )
            logger.info(
                "Auto-closed issue #%d on %s (PR merge)",
                issue_number, sanitize_for_log(repo_name),
            )
        except HTTPX_SEND_ERRORS as exc:
            # exc 본문에 GitHub API 응답 세부사항이 포함될 수 있으므로 타입명만 기록
            # Log only the exception type — exc body may contain GitHub API response details.
            logger.warning(
                "Auto-close failed (repo=%s, issue=%d): %s",
                sanitize_for_log(repo_name), issue_number, type(exc).__name__,
            )


async def _record_actual_merge(repo_name: str, pr_number: int) -> None:
    """Phase 3 PR-B1: MergeAttempt state 를 actually_merged 로 전이.
    Phase 3 PR-B1: transition MergeAttempt state to actually_merged.

    걸어 둔 예약(enabled_pending_merge)을 모두 닫는다 — 가장 새 행만 보면 뒤에 쌓인 기록에 가려
    예약이 «대기 중» 으로 남는다. 다른 상태의 행은 건드리지 않는다.
    Closes every armed row; looking only at the newest one left an armed row pending behind later records.
    Rows in any other state stay as they are.
    """
    try:
        with SessionLocal() as db:
            # id 를 먼저 뽑는다 — 전이마다 커밋해 행 객체가 만료된다 / each transition commits and expires the rows
            armed = [row.id for row in merge_attempt_repo.list_armed_for_pr(db, repo_name, pr_number)]
            merged_at = datetime.now(timezone.utc)
            for attempt_id in armed:
                if merge_attempt_repo.mark_actually_merged(db, attempt_id=attempt_id, merged_at=merged_at):
                    logger.info(
                        "merge_attempt %d: enabled_pending_merge → actually_merged (repo=%s, pr=%d)",
                        attempt_id, sanitize_for_log(repo_name), pr_number,
                    )
    except (SQLAlchemyError, KeyError, AttributeError) as exc:
        # 관측 실패가 webhook 응답을 막지 않도록 격리 — Phase 3 PR-B1
        # Isolated so observability failure doesn't block the webhook response
        logger.warning(
            "actually_merged 전이 실패 (repo=%s, pr=%d): %s",
            sanitize_for_log(repo_name), pr_number, type(exc).__name__,
        )


async def _handle_auto_merge_disabled_event(data: dict) -> dict:
    """Phase 3 PR-B1: pull_request.auto_merge_disabled webhook 핸들러.

    GitHub 이 force-push, required check 실패, 사용자 수동 해제 등으로
    auto-merge 를 자동 비활성화할 때 발사. MergeAttempt state 를
    enabled_pending_merge → disabled_externally 로 전이.

    Phase 3 PR-B1: handler for pull_request.auto_merge_disabled webhook.
    GitHub fires this on force-push, required check failure, or manual disable;
    we transition MergeAttempt state from enabled_pending_merge → disabled_externally.
    """
    repo_name = data.get("repository", {}).get("full_name", "")
    pr = data.get("pull_request") or {}
    pr_number = pr.get("number")
    if not repo_name or pr_number is None:
        return {"status": "ignored"}
    try:
        pr_number_int = int(pr_number)
    except (TypeError, ValueError):
        return {"status": "ignored"}

    # GitHub payload 에 명시적 reason 필드 없음 — sender 기반 추론
    # GitHub payload has no explicit reason — infer from sender.
    sender_login = (data.get("sender") or {}).get("login")
    sender_type = (data.get("sender") or {}).get("type")
    if sender_type == "Bot":
        inferred_reason = "auto_merge_disabled_by_check_or_force_push"
    elif sender_login:
        inferred_reason = "auto_merge_disabled_by_user"
    else:
        inferred_reason = "auto_merge_disabled_external"

    try:
        with SessionLocal() as db:
            armed = [row.id for row in merge_attempt_repo.list_armed_for_pr(db, repo_name, pr_number_int)]
            if not armed:
                logger.info(
                    "auto_merge_disabled: no armed MergeAttempt row for %s pr=%d (skipped)",
                    sanitize_for_log(repo_name), pr_number_int,
                )
                return {"status": "ignored"}
            for attempt_id in armed:
                updated = merge_attempt_repo.mark_disabled_externally(
                    db, attempt_id=attempt_id,
                    disabled_at=datetime.now(timezone.utc),
                    reason=inferred_reason,
                )
                if updated:
                    logger.warning(
                        "merge_attempt %d: enabled_pending_merge → disabled_externally "
                        "(repo=%s, pr=%d, reason=%s)",
                        attempt_id, sanitize_for_log(repo_name), pr_number_int, inferred_reason,
                    )
    except (SQLAlchemyError, KeyError, AttributeError) as exc:
        logger.warning(
            "auto_merge_disabled 전이 실패 (repo=%s, pr=%d): %s",
            sanitize_for_log(repo_name), pr_number_int, type(exc).__name__,
        )
        return {"status": "ignored"}

    return {"status": "accepted"}


async def _notify_n8n_issue_guarded(  # pylint: disable=too-many-arguments
    *,
    webhook_url: str | None,
    repo_full_name: str,
    action: str,
    issue: dict,
    sender: dict,
    n8n_secret: str = "",
    repo_token: str = "",
) -> None:
    """백그라운드 n8n 릴레이 — 예외를 좁게 흡수해 ASGI 밖으로 전파시키지 않는다.
    Guarded background n8n relay; never lets the exception escape to the ASGI layer.

    🔴 왜 필요한가: 무가드 BackgroundTask 의 예외는 응답 송신 후 ASGI 밖으로 탈출해
    **uvicorn 이 `exc_info` 트레이스백으로 로깅**한다. n8n webhook 은
    `https://<host>/webhook/<UUID>` 처럼 **경로 자체가 credential** 이므로
    `raise_for_status()` 의 4xx/5xx 메시지에 그 시크릿이 그대로 실린다.
    Unguarded background-task exceptions escape to uvicorn, which logs the traceback — and an
    n8n webhook URL path *is* the credential.

    🔴 리댁션 필터(`src/logging_config.py`)로는 막을 수 없다 — 필터는 등재된 정규식만
    마스킹하는데 n8n 호스트는 **사용자가 지정하는 임의 호스트**라 열거가 불가능하다.
    따라서 여기(호출처)가 유일한 통제다. Telegram `_post_message_guarded` 와 동일 패턴.
    The redaction filter cannot cover arbitrary user-supplied hosts, so this guard is the only
    control — same pattern as telegram's `_post_message_guarded`.

    🔴 `**kwargs` 가 아니라 **명시 파라미터**다 — kwargs 로 받으면 pylint 가 호출을 검증하지
    못해(`missing-kwoa` 침묵) `notify_n8n_issue` 시그니처가 바뀌어도 조용히 어긋난다.
    Explicit params (not **kwargs) so the linter verifies the call and signature drift fails loudly.
    """
    try:
        await notify_n8n_issue(
            webhook_url=webhook_url,
            repo_full_name=repo_full_name,
            action=action,
            issue=issue,
            sender=sender,
            n8n_secret=n8n_secret,
            repo_token=repo_token,
        )
    except HTTPX_SEND_ERRORS as exc:
        # 🔴 예외 객체(`%s`)가 아니라 **타입명만** — str(exc) 에 시크릿 URL 이 들어있다.
        # Log the exception *type* only; str(exc) embeds the secret-bearing URL.
        logger.warning("n8n issue relay failed: %s", type(exc).__name__)


async def _handle_issues_event(data: dict, background_tasks: BackgroundTasks) -> dict:
    """GitHub Issues 이벤트를 n8n으로 릴레이한다."""
    repo_name = data.get("repository", {}).get("full_name", "")
    if not repo_name:
        return {"status": "ignored"}

    n8n_url = None
    repo_token: str | None = None
    try:
        with SessionLocal() as db:
            config = get_repo_config(db, repo_name)
            n8n_url = config.n8n_webhook_url
            # n8n 으로의 GitHub 토큰 릴레이는 명시적 opt-in(N8N_RELAY_REPO_TOKEN) + HMAC 시크릿 설정 시에만 수행 (자격증명 유출 차단)
            # Relay the GitHub token only when opted-in AND an HMAC secret is set (credential-leak guard)
            if settings.n8n_relay_repo_token and settings.n8n_webhook_secret:
                repo = repository_repo.find_by_full_name(db, repo_name)
                if repo and repo.owner:
                    repo_token = repo.owner.plaintext_token
    except (SQLAlchemyError, KeyError, AttributeError) as exc:
        logger.warning(
            "issues relay: repo config lookup failed for %s: %s",
            sanitize_for_log(repo_name), exc,
        )

    if not n8n_url:
        return {"status": "ignored"}

    action = data.get("action", "")
    issue = data.get("issue", {})
    sender = data.get("sender", {})
    background_tasks.add_task(
        _notify_n8n_issue_guarded,
        webhook_url=n8n_url,
        repo_full_name=repo_name,
        action=action,
        issue=issue,
        sender=sender,
        n8n_secret=settings.n8n_webhook_secret,
        repo_token=repo_token or "",
    )
    return {"status": "accepted"}


def _loop_guard_check(data: dict) -> dict | None:
    """자기 분석 무한 루프 방지 3-layer 체크 — skip 이유 dict 또는 None 반환.
    Three-layer loop guard: returns a skip-reason dict when the event should be
    suppressed, or None when the pipeline should proceed normally.

    Layer 1: kill-switch (scamanager_self_analysis_disabled)
    Layer 2: bot sender detection
    Layer 3: skip marker in commit/PR message + per-repo rate limit
    """
    # 레이어 1: 킬 스위치 — 전체 self-analysis 비활성화
    # Layer 1: kill-switch — disable all self-analysis pipeline
    if settings.scamanager_self_analysis_disabled:
        return {"status": "skipped", "reason": "self_analysis_disabled"}

    full_name = data.get("repository", {}).get("full_name", "")
    # GitHub 페이로드의 head_commit / pull_request 키가 존재하면서 값이 None 일 수
    # 있다 (예: 브랜치 삭제 push). 이때 .get(default) 는 None 을 반환하므로 후행
    # .get(...) 체이닝이 NPE — `or {}` 로 None 을 빈 dict 로 정규화.
    # GitHub may send head_commit / pull_request as None (e.g. branch-delete push).
    # `.get(default)` returns None in that case, so `.get(...)` chaining NPEs.
    # Normalize None to an empty dict via `or {}`.
    commit_msg = (
        (data.get("head_commit") or {}).get("message", "")
        or (data.get("pull_request") or {}).get("title", "")
        or ""
    )

    # 레이어 2: 봇 발신자 감지
    # Layer 2: bot sender detection
    if is_bot_sender(data):
        logger.warning(
            "loop_guard: bot sender skipped repo=%s",
            sanitize_for_log(full_name),
        )
        return {"status": "skipped", "reason": "bot_sender"}

    # 레이어 3-a: 커밋 메시지 skip 마커 감지
    # Layer 3-a: skip marker in commit message
    if has_skip_marker(commit_msg):
        logger.info(
            "loop_guard: skip marker detected repo=%s",
            sanitize_for_log(full_name),
        )
        return {"status": "skipped", "reason": "skip_marker"}

    # 레이어 3-b: 리포별 화이트리스트 봇 이벤트 슬라이딩 윈도우 레이트 리밋
    # Layer 3-b: per-repo sliding-window rate limit for whitelisted bots only
    #
    # 사람 발신과 sender 누락 이벤트는 무한 통과 — Phase 9 loop vector 분석 결과
    # 사람·OAuth 토큰 기반 자기 액션은 HANDLED_EVENTS (push/pull_request/issues/
    # check_suite) 를 재트리거하지 않으므로 SHA dedup 만으로 충분.
    # Human senders and missing-sender events pass freely — Phase 9 loop-vector
    # analysis showed user/OAuth-token self-actions do not re-trigger HANDLED_EVENTS,
    # so SHA dedup alone suffices.
    if is_whitelisted_bot(data) and not _bot_limiter.allow(full_name):
        logger.warning(
            "loop_guard: whitelisted bot rate limit exceeded repo=%s",
            sanitize_for_log(full_name),
        )
        return {"status": "skipped", "reason": "bot_rate_limit"}

    return None


def _run_pipeline(
    background_tasks: BackgroundTasks,
    x_github_event: str | None,
    data: dict,
) -> dict:
    """분석 파이프라인을 백그라운드 태스크로 등록하고 accepted 응답을 반환한다.
    Schedule the analysis pipeline as a background task and return accepted response.
    """
    background_tasks.add_task(run_analysis_pipeline, x_github_event, data)
    return {"status": "accepted"}


async def _preprocess_pull_request(
    data: dict, background_tasks: BackgroundTasks,
) -> dict | None:
    """pull_request 이벤트의 action 전처리 — 조기 반환 dict 또는 None(fall-through) 반환.
    Pre-process pull_request action — returns an early-exit dict or None to fall through.

    None 반환 시 caller 는 loop_guard → pipeline 으로 진행한다.
    When None is returned, caller proceeds to loop_guard → pipeline.
    """
    action = data.get("action")
    if action not in PR_HANDLED_ACTIONS:
        return {"status": "ignored"}
    if action == "closed":
        return await _handle_merged_pr_event(data, background_tasks)
    # Phase 3 PR-B1 — Tier 3 native auto-merge lifecycle 추적
    # GitHub 가 auto-merge 를 자동 비활성화 시 MergeAttempt state 전이
    # Phase 3 PR-B1 — track Tier 3 native auto-merge lifecycle.
    # When GitHub auto-disables auto-merge, transition MergeAttempt state.
    if action == "auto_merge_disabled":
        return await _handle_auto_merge_disabled_event(data)
    # force-push 감지: synchronize 시 이전 SHA pending 행 포기 처리
    # Force-push guard: abandon stale pending rows on synchronize
    if action == "synchronize":
        await _handle_pr_synchronize(data)
        new_sha = ((data.get("pull_request") or {}).get("head") or {}).get("sha")
        _queue_auto_merge_cancel(data, background_tasks, new_sha)
        _queue_approval_lift(data, background_tasks, new_sha)
    if action == "edited":
        if not is_base_change(data):
            return {"status": "ignored"}
        # 대상이 바뀌면 예전 점수로 기다리던 머지는 모두 무효다 — 재분석보다 먼저 취소한다
        # A new base voids every merge waiting on the old score; cancel before reanalysis
        await _handle_pr_synchronize(data, base_changed=True)
        _queue_auto_merge_cancel(data, background_tasks, None)
        _queue_approval_lift(data, background_tasks, None)
    # 이하 _loop_guard_check / _run_pipeline 으로 fall-through
    # Fall through to _loop_guard_check / _run_pipeline below
    return None


def _queue_auto_merge_cancel(data: dict, background_tasks: BackgroundTasks, new_sha: str | None) -> None:
    """걸어 둔 자동 머지 풀기를 분석보다 앞에 세운다 / queue cancelling the armed merge ahead of the analysis."""
    repo_name = (data.get("repository") or {}).get("full_name")
    pr_number = (data.get("pull_request") or {}).get("number")
    if repo_name and isinstance(pr_number, int):
        background_tasks.add_task(_cancel_native_auto_merge, repo_name, pr_number, new_sha)


def _queue_approval_lift(data: dict, background_tasks: BackgroundTasks, new_sha: str | None) -> None:
    """옛 승인 걷기를 분석보다 앞에 세운다 / queue lifting earlier approvals ahead of the analysis."""
    repo_name = (data.get("repository") or {}).get("full_name")
    pr_number = (data.get("pull_request") or {}).get("number")
    if repo_name and isinstance(pr_number, int):
        background_tasks.add_task(_lift_stale_approvals, repo_name, pr_number, new_sha)


async def _handle_pr_synchronize(  # NOSONAR python:S7503 — caller awaits for uniform interface
    data: dict, *, base_changed: bool = False,
) -> None:
    """pull_request.synchronize 이벤트 시 이전 SHA의 pending 재시도 행을 포기 처리한다.
    On pull_request.synchronize, abandon pending retry rows with the old SHA.

    force-push 감지 — 새 SHA로 교체됐으므로 구 SHA의 재시도는 의미 없음.
    Force-push guard — old-SHA retries are no longer relevant after head changed.

    base_changed=True 면 지금 SHA 의 재시도까지 모두 포기한다 / also drops the current SHA's rows.
    """
    repo_full_name = data.get("repository", {}).get("full_name", "")
    safe_repo_full_name = sanitize_for_log(repo_full_name)
    pr_number = data.get("number") or (data.get("pull_request") or {}).get("number", 0)
    new_sha = ((data.get("pull_request") or {}).get("head") or {}).get("sha", "")

    if not (repo_full_name and pr_number and new_sha):
        return

    try:
        safe_pr_number = int(pr_number)
    except (TypeError, ValueError):
        return

    try:
        with SessionLocal() as db:
            count = merge_retry_repo.abandon_stale_for_pr(
                db,
                repo_full_name=repo_full_name,
                pr_number=safe_pr_number,
                current_sha=None if base_changed else new_sha,
                reason=BASE_CHANGED if base_changed else SHA_DRIFT,
            )
            if count:
                logger.info(
                    "%s: abandoned %d stale retry rows for pr=%d repo=%s",
                    "base change" if base_changed else "synchronize",
                    count, safe_pr_number, safe_repo_full_name,
                )
    except (SQLAlchemyError, KeyError, AttributeError) as exc:
        logger.warning(
            "synchronize: abandon_stale_for_pr failed (repo=%s, pr=%d): %s",
            safe_repo_full_name, safe_pr_number, type(exc).__name__,
        )


async def _handle_check_suite_completed(  # NOSONAR python:S7503 — caller awaits for uniform interface
    data: dict,
    background_tasks: BackgroundTasks,
) -> dict:
    """check_suite.completed 이벤트 처리 — 해당 SHA의 pending 재시도 행 즉시 트리거.
    Handle check_suite.completed — immediately trigger retry rows for the completed SHA.

    D9 debounce: 동일 (repo, sha) 30초 내 중복 처리 방지.
    D9 debounce: prevents duplicate processing of the same (repo, sha) within 30s.
    """
    # 설정으로 check_suite 웹훅 처리 비활성화 시 즉시 반환
    # Return immediately if check_suite webhook processing is disabled via config
    if not settings.merge_retry_check_suite_webhook_enabled:
        return {"status": "disabled"}

    # 캐시 스테일 항목 정리 — 메모리 누수 방지
    # Evict stale entries from debounce cache to prevent unbounded growth
    _now = time.monotonic()
    stale_keys = [k for k, v in _check_suite_debounce.items() if _now - v >= _CHECK_SUITE_DEBOUNCE_TTL]
    for k in stale_keys:
        _check_suite_debounce.pop(k, None)

    action = data.get("action", "")
    # check_suite.completed 만 처리 — requested/rerequested 무시
    # Only handle check_suite.completed — ignore requested/rerequested
    if action != "completed":
        return {"status": "ignored"}

    check_suite = data.get("check_suite") or {}
    head_sha = check_suite.get("head_sha", "")
    repo_full_name = data.get("repository", {}).get("full_name", "")

    if not head_sha or not repo_full_name:
        return {"status": "ignored"}

    # D9: 30초 debounce — monorepo 50개 workflow 이벤트 폭풍 방지
    # D9: 30s debounce — suppresses storm of 50 check_suite events from monorepo workflows
    key = (repo_full_name, head_sha)
    now = time.monotonic()
    if now - _check_suite_debounce.get(key, 0.0) < _CHECK_SUITE_DEBOUNCE_TTL:
        logger.debug(
            "check_suite: debounced (repo=%s, sha=%.7s)", sanitize_for_log(repo_full_name), sanitize_for_log(head_sha)
        )
        return {"status": "debounced"}
    _check_suite_debounce[key] = now

    background_tasks.add_task(_trigger_retry_for_sha, repo_full_name, head_sha)
    return {"status": "accepted"}


async def _trigger_retry_for_sha(repo_full_name: str, commit_sha: str) -> None:
    """check_suite.completed 트리거 — SHA 특정 행 즉시 처리 + overdue 전체 sweep.
    Triggered by check_suite.completed — processes SHA-specific rows immediately,
    then sweeps all overdue pending items as a cron failure fallback.

    별도 DB 세션 내에서 실행 (background task) — 웹훅 요청 세션과 독립.
    Runs in a separate DB session (background task) — independent of the webhook request session.
    """
    try:
        # SHA 특정 행 우선 처리 (해당 CI 완료와 직접 연관된 항목)
        # Process SHA-specific rows first (directly tied to the completed CI run)
        with SessionLocal() as db:
            rows = merge_retry_repo.find_pending_by_sha(
                db,
                repo_full_name=repo_full_name,
                commit_sha=commit_sha,
            )
            ids = [r.id for r in rows]

        if ids:
            with SessionLocal() as db:
                await process_pending_retries(db, only_ids=ids)

        # overdue 전체 sweep — cron 실패 fallback (next_retry_at 만료 항목 처리)
        # Full overdue sweep — cron failure fallback (picks up items past next_retry_at)
        with SessionLocal() as db:
            await process_pending_retries(db)
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning(
            "_trigger_retry_for_sha 실패 (repo=%s, sha=%.7s): %s",
            sanitize_for_log(repo_full_name), sanitize_for_log(commit_sha), type(exc).__name__,
        )


def _parse_unverified(payload: bytes) -> tuple[dict, str]:
    """서명을 확인하기 전의 본문에서 `(내용, 저장소 이름)` — 시크릿을 찾는 데 이름이 필요하다. 읽을 수 없으면 `({}, "")`.
    Contents and repository name of a body whose signature is not checked yet; `({}, "")` when it is unusable."""
    try:
        data = json.loads(payload)
        full_name = data.get("repository", {}).get("full_name", "")
    except (ValueError, RecursionError, AttributeError):
        # 깨진 JSON · 글자로 못 읽음 · 지나친 중첩 · 객체가 아님 / broken, undecodable, nested too deep, not an object
        return {}, ""
    # 꼴이 아닌 이름은 DB 로 보내지 않는다(없는 이름은 빈 글이다) / never look up a name GitHub could not have sent
    if full_name != "" and not (isinstance(full_name, str) and _REPO_NAME.fullmatch(full_name)):
        return {}, ""
    return data, full_name


@router.post("/webhooks/github", status_code=202)
async def github_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
    x_github_event: Annotated[str | None, Header()] = None,
):
    """GitHub Webhook 수신 엔드포인트 — HMAC 서명 검증 후 이벤트를 파이프라인에 위임한다."""
    if not has_signature_shape(x_hub_signature_256):
        raise HTTPException(status_code=401, detail="Invalid signature")
    payload = await request.body()
    data, full_name = _parse_unverified(payload)
    secret = await run_blocking(get_webhook_secret, full_name) if full_name else settings.github_webhook_secret

    if not secret:
        raise HTTPException(status_code=401, detail="Webhook secret not configured")
    if not verify_github_signature(payload, x_hub_signature_256, secret):
        raise HTTPException(status_code=401, detail="Invalid signature")

    if not data:
        return {"status": "ignored"}

    if x_github_event not in HANDLED_EVENTS:
        return {"status": "ignored"}

    if x_github_event == "pull_request":
        early = await _preprocess_pull_request(data, background_tasks)
        if early is not None:
            return early

    if x_github_event == "issues":
        return await _handle_issues_event(data, background_tasks)

    if x_github_event == "check_suite":
        return await _handle_check_suite_completed(data, background_tasks)

    return _loop_guard_check(data) or _run_pipeline(background_tasks, x_github_event, data)
