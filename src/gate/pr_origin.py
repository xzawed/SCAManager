"""PR 출처 판정 — 사람 없이 하는 승인 · 머지는 이 리포 안의 브랜치에서 온 PR 에만 한다.

이 리포에 브랜치를 만들 수 있다는 것이 곧 쓰기 권한이다. fork 에서 온 PR 은 점수와 상관없이 사람이 정한다 —
변경 요청(REQUEST_CHANGES) · 리뷰 댓글 · 반자동 승인 요청은 출처를 가리지 않는다.
Being able to create a branch here is write access. Pull requests from forks are decided by a person whatever
the score; change requests, review comments and semi-auto requests do not depend on the origin.
"""
import asyncio
import logging
from typing import TYPE_CHECKING

from src.constants import GITHUB_API
from src.github_client.helpers import github_api_headers
from src.shared.http_client import HTTPX_SEND_ERRORS, get_http_client
from src.shared.log_safety import sanitize_for_log

if TYPE_CHECKING:
    from src.gate.actions import GateContext

logger = logging.getLogger(__name__)

_FORK_HOLD_COMMENT = (
    "🔒 **Auto-merge withheld — this pull request comes from a fork.**\n\n"
    "SCAManager approves and merges on its own only when the branch lives in this repository. "
    "A maintainer should review this change and merge it manually."
)


async def get_pr_repo_ids(github_token: str, repo_name: str, pr_number: int) -> tuple[int | None, int | None]:
    """PR 의 (head 리포 id, base 리포 id) — head 리포가 지워졌으면 None 이다.
    (head repository id, base repository id); the head is None once its repository is deleted."""
    response = await get_http_client().get(
        f"{GITHUB_API}/repos/{repo_name}/pulls/{pr_number}", headers=github_api_headers(github_token),
    )
    response.raise_for_status()
    data = response.json()
    head, base = (((data.get(side) or {}).get("repo") or {}).get("id") for side in ("head", "base"))
    return head, base


async def head_is_in_this_repo(*, github_token: str, repo_name: str, pr_number: int) -> bool | None:
    """이 리포 안의 브랜치인가 — 알아내지 못하면 None. 호출부는 True 일 때만 자동으로 정한다.
    Whether the branch lives in this repository; None when undetermined. Callers act only on True."""
    try:
        head_id, base_id = await get_pr_repo_ids(github_token, repo_name, pr_number)
    except (*HTTPX_SEND_ERRORS, ValueError) as exc:
        logger.warning("PR origin lookup failed (repo=%s, pr=%s): %s",
                       sanitize_for_log(repo_name), pr_number, type(exc).__name__)
        return None
    if base_id is None:
        logger.warning("PR origin undetermined — no base repository id (repo=%s, pr=%s)",
                       sanitize_for_log(repo_name), pr_number)
        return None
    return head_id == base_id


async def shared_origin(ctx: "GateContext") -> bool | None:
    """이 게이트 실행의 출처 — 승인과 자동 머지가 나란히 돌아도 한 번만 묻고 같은 답을 쓴다.

    따로 물으면 한쪽만 실패할 수 있고, 그러면 승인 쪽이 머지 쪽에 맡긴 보류 댓글이 빠진다.
    The origin for this gate run: asked once and shared, so approve and auto-merge never disagree. Separate
    lookups could fail on one side only, dropping the hold comment that approve leaves to auto-merge.
    """
    if "origin" not in ctx.shared:
        ctx.shared["origin"] = asyncio.ensure_future(head_is_in_this_repo(
            github_token=ctx.github_token, repo_name=ctx.repo_name, pr_number=ctx.pr_number,
        ))
    return await ctx.shared["origin"]


async def origin_blocks_merge(ctx: "GateContext") -> bool:
    """자동 머지를 보류해야 하면 True — fork 면 PR 에 이유를 남긴다. 댓글이 실패해도 보류는 그대로다.
    True to withhold auto-merge; a fork gets a comment, and a failed comment does not lift the hold."""
    github_token, repo_name, pr_number = ctx.github_token, ctx.repo_name, ctx.pr_number
    in_this_repo = await shared_origin(ctx)
    if in_this_repo:
        return False
    logger.warning("auto-merge skipped — PR branch is not known to live in this repository (repo=%s, pr=%s)",
                   sanitize_for_log(repo_name), pr_number)
    if in_this_repo is False:
        # 지연 임포트 — github_comment ↔ gate 순환 회피 / lazy import avoids the github_comment ↔ gate cycle
        from src.notifier.github_comment import post_plain_pr_comment  # pylint: disable=import-outside-toplevel
        try:
            await post_plain_pr_comment(github_token, repo_name, pr_number, _FORK_HOLD_COMMENT)
        except HTTPX_SEND_ERRORS as exc:
            logger.warning("fork hold comment failed (repo=%s, pr=%s): %s",
                           sanitize_for_log(repo_name), pr_number, type(exc).__name__)
    return True
