"""UI 공용 헬퍼 — templates, logger, 접근 제어, delete cascade.

각 `src/ui/routes/*.py` 가 본 모듈의 함수·상수를 import 해서 사용한다.
mock 전략: helper 자체를 patch 하려면 `src.ui._helpers.<name>` 경로 사용.
"""
from __future__ import annotations

import logging
from urllib.parse import quote, urlencode

from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from src.auth.session import CurrentUser
from src.config import settings
from src.github_client.repos import delete_webhook
from src.models.analysis import Analysis
from src.models.gate_decision import GateDecision
from src.models.repository import Repository
from src.repositories import repo_config_repo, repository_repo
from src.shared.log_safety import sanitize_for_log

logger = logging.getLogger("src.ui")
templates = Jinja2Templates(directory="src/templates")

# Phase 2 PR-5 (사이클 84) — Jinja2 i18n 필터 등록 (i18n + i18n_args 사용 가능)
# Phase 2 PR-5 (Cycle 84) — Register Jinja2 i18n filters (i18n + i18n_args available)
from src.i18n.filters import register_i18n_filters  # noqa: E402  # pylint: disable=wrong-import-position

register_i18n_filters(templates.env)

# GitHub Webhook 수신 경로 — add_repo + settings 에서 사용 (상수화)
GITHUB_WEBHOOK_PATH = "/webhooks/github"


def get_locale(request: Request) -> str:
    """LocaleMiddleware 가 scope.state.locale 에 주입한 locale 반환.

    Return locale injected by LocaleMiddleware into scope.state.locale.

    LocaleMiddleware (src/middleware/locale.py) 가 매 request 시 5단계 감지
    (Cookie > Accept-Language > default > fallback) 후 scope["state"]["locale"]
    에 주입. 본 helper 가 모든 TemplateResponse 호출에서 동일 영역 사용 의무
    (정책 16 4번 원칙 — 사용처 ≥ 12 도달).

    LocaleMiddleware injects locale via 5-tier detection per request.
    This helper unifies access across all TemplateResponse calls (policy 16 #4).
    """
    try:
        return request.scope.get("state", {}).get("locale") or settings.default_locale
    except (AttributeError, KeyError):
        return settings.default_locale


def webhook_base_url(request: Request) -> str:
    """APP_BASE_URL 설정 시 해당 URL 우선 사용 (Railway HTTPS 보장)."""
    if settings.app_base_url:
        return settings.app_base_url.rstrip("/")
    return str(request.base_url).rstrip("/")


def redirect_without_refresh(request: Request) -> RedirectResponse:
    """같은 경로·같은 쿼리(순서 유지)에서 `refresh` 키만 모두 뺀 곳으로 303 — 새로 고침의 PRG.

    `?refresh=1` 요청은 캐시만 지우고 이 응답으로 떠난다. 주소창에 refresh 가 남지 않으니 F5 는
    평범한 GET 이 되어 성공 캐시나 부정 캐시에 걸린다. 목적지에 refresh 키가 없으므로 되돌아오지 않는다.
    hx-boost 요청도 htmx 가 리다이렉트된 주소(xhr.responseURL)를 히스토리에 넣는다.
    303 to the same path and query (order kept) minus every `refresh` key: PRG for Refresh. F5 on
    the destination is a plain GET served by the success or negative cache; with no refresh key
    left the destination cannot bounce back. For hx-boost, htmx pushes the redirected URL.
    경로는 scope 의 디코드된 값을 다시 인코딩한다 — `request.url.path` 는 경로 안의 `?`·`#` 에서 잘리고,
    디코드된 채 붙이면 그 뒤가 쿼리·조각이 된다.
    The path is scope's decoded path, re-encoded: `request.url.path` is cut at a `?` or `#` inside the
    path, and a raw decoded path would turn what follows into a query or fragment.
    """
    kept = [(k, v) for k, v in request.query_params.multi_items() if k != "refresh"]
    target = quote(request.scope["path"]) + (f"?{urlencode(kept)}" if kept else "")
    return RedirectResponse(url=target, status_code=303)


def get_accessible_repo(
    db: Session,
    repo_name: str,
    current_user: CurrentUser,
) -> Repository:
    """로그인 사용자가 소유한 리포를 반환. 없거나 남의 것이거나 소유자가 없으면 404.

    Return a repo the logged-in user owns; 404 when it is missing, someone else's or has no owner.
    소유자 없는 리포는 `/repos/add` 에서 GitHub 관리 권한을 확인받고 등록해야 열린다.
    A repo without an owner opens only after `/repos/add` verified GitHub admin rights and assigned it.
    """
    repo = repository_repo.find_by_full_name(db, repo_name)
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    if repo.user_id != current_user.id:
        raise HTTPException(status_code=404)
    return repo


async def delete_repo_webhook(full_name: str, webhook_id: int | None, github_token: str) -> None:
    """리포의 GitHub Webhook 을 지운다 — best-effort 라 GitHub 이 실패해도 DB 정리는 계속된다.
    Delete the repo's GitHub webhook; best-effort, so a GitHub failure never stops the DB cleanup.
    """
    if not webhook_id:
        return
    try:
        await delete_webhook(github_token, full_name, webhook_id)
    except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-except
        # best-effort: GitHub API 실패 시 운영 관측 위해 logger.warning (Railway 로그)
        # best-effort: log warning on GitHub API failure for observability (Railway logs)
        logger.warning(
            "delete_repo_webhook: webhook delete failed for %s: %s",
            sanitize_for_log(full_name), type(exc).__name__,
        )


def delete_repo_cascade(db: Session, repo: Repository) -> None:
    """리포 + 연관 데이터(GateDecision, Analysis, RepoConfig)를 모두 삭제한다. / Delete the repo and its related rows."""
    analysis_ids = [
        row.id for row in db.query(Analysis.id).filter(Analysis.repo_id == repo.id).all()
    ]
    if analysis_ids:
        db.query(GateDecision).filter(
            GateDecision.analysis_id.in_(analysis_ids)
        ).delete(synchronize_session=False)

    db.query(Analysis).filter(Analysis.repo_id == repo.id).delete(synchronize_session=False)
    repo_config_repo.delete_by_full_name(db, repo.full_name)
    db.delete(repo)
    db.commit()
