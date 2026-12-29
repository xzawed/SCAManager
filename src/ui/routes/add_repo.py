"""리포 추가 페이지 + GitHub 리포 목록 + `POST /repos/add`."""
from __future__ import annotations

import secrets
import time
from typing import Annotated

from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from src.auth.session import CurrentUser, require_login
from src.database import SessionLocal, WorkerSessionLocal
from src.github_client.repos import (
    commit_scamanager_files,
    create_webhook,
    list_user_repos,
)
from src.i18n.loader import get_text
from src.models.repo_config import RepoConfig
from src.models.repository import Repository
from src.repositories import repo_config_repo, repository_repo
from src.shared.http_client import HTTPX_SEND_ERRORS
from src.shared.log_safety import sanitize_for_log
from src.ui._helpers import (
    GITHUB_WEBHOOK_PATH,
    get_locale,
    logger,
    templates,
    webhook_base_url,
)
from src.webhook._helpers import forget_webhook_secret

router = APIRouter()

# user_id → (repos_list, expiry_monotonic) — GitHub API 중복 호출 방지 TTL 캐시
# user_id → (repos_list, expiry_monotonic) — TTL cache to avoid redundant GitHub API calls.
_user_repos_cache: dict[int, tuple[list[dict], float]] = {}
# _required_contexts_cache / _webhook_secret_cache 와 동일 5분 TTL
# Same 5-minute TTL as _required_contexts_cache / _webhook_secret_cache.
_USER_REPOS_CACHE_TTL = 300
# 🔴 상한 — 인증 사용자 누적 증가에 따른 무한 캐시 성장 차단 (api.md webhook-secret 캐시 패턴, 감사 api-ui-001)
# Cap entries to bound growth across distinct authenticated users (mirrors the webhook-secret cache).
_USER_REPOS_CACHE_MAX = 1024


def _store_user_repos(user_id: int, repos: list[dict], now: float) -> None:
    """TTL 캐시에 저장하되 상한 초과 시 만료분 정리 + 가장 빨리 만료될 엔트리 evict."""
    # Store with TTL; on overflow purge expired then evict the soonest-to-expire entry.
    if user_id not in _user_repos_cache and len(_user_repos_cache) >= _USER_REPOS_CACHE_MAX:
        for k in [k for k, (_, exp) in _user_repos_cache.items() if now >= exp]:
            del _user_repos_cache[k]
        if len(_user_repos_cache) >= _USER_REPOS_CACHE_MAX:
            del _user_repos_cache[min(_user_repos_cache, key=lambda k: _user_repos_cache[k][1])]
    _user_repos_cache[user_id] = (repos, now + _USER_REPOS_CACHE_TTL)


def _refusal_code(exc: Exception) -> str | None:
    """GitHub 이 웹훅 생성을 거절했으면 화면에 줄 코드, 답을 못 받았거나 속도 제한 등이면 None(502).
    The page's error code when GitHub refused the webhook; None (a 502) for outages, rate limits and the rest.

    404 = 권한이 없어 저장소를 숨긴 것. 403 은 보관된 저장소 · 조직의 앱 접근 제한 · SSO 로도 오므로 권한 탓으로 단정하지 않는다.
    404 hides missing rights. A 403 also means archived, org app restrictions or SSO, so no single cause is claimed.
    """
    if not isinstance(exc, httpx.HTTPStatusError):
        return None
    resp = exc.response
    if resp.status_code == 404:
        return "admin_required"
    # 2차 속도 제한은 헤더 없이 문구만 올 수 있다 / a secondary rate limit may carry only the message
    limited = (resp.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in resp.headers
               or "rate limit" in resp.text.lower())
    return "github_refused" if resp.status_code == 403 and not limited else None


@router.get("/repos/add", response_class=HTMLResponse)
async def add_repo_page(
    request: Request,
    current_user: Annotated[CurrentUser, Depends(require_login)],
):
    """리포 추가 페이지를 렌더링한다."""
    return templates.TemplateResponse(
        request,
        "add_repo.html",
        {"current_user": current_user, "locale": get_locale(request)},
    )


@router.get("/api/github/repos")
async def github_repos_list(
    current_user: Annotated[CurrentUser, Depends(require_login)],
):
    """사용자의 GitHub 리포 목록 중 미등록 리포만 반환한다."""
    # 토큰 없으면 빈 목록 반환 (401 전파 방지)
    # Return empty list if token missing (prevent 401 propagation)
    if not current_user.plaintext_token:
        return []

    # GitHub API 응답은 TTL 캐시로 재사용 — existing_names 는 항상 최신 DB 조회
    # Reuse GitHub API response via TTL cache — existing_names always queries fresh DB.
    now = time.monotonic()
    cached = _user_repos_cache.get(current_user.id)
    if cached and now < cached[1]:
        all_repos = cached[0]
    else:
        try:
            all_repos = await list_user_repos(current_user.plaintext_token)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # 🔴 실패를 «리포 없음» 으로 위장하지 않는다.
            #
            # 예전에는 모든 예외를 삼키고 200 + `[]` 를 돌려줬다. 그러면 클라이언트가
            # `repos.length === 0` 을 보고 「모든 리포가 이미 등록되었거나 접근 가능한
            # 리포가 없습니다」라고 **단정**한다 — 토큰 만료·rate limit 을 그렇게 말한다.
            # 사용자는 재인증하면 될 일을 「등록할 게 없다」로 읽고 떠난다 (감사 A8, #1519).
            #
            # `add_repo.html` 에는 이미 오류 경로가 있다(`!resp.ok` -> `loadFailed`).
            # 서버가 오류를 **오류로 알리기만** 하면 그 경로가 살아난다.
            #
            # 🔴 예외 본문은 응답에 싣지 않는다 — GitHub 오류 메시지가 토큰 일부나
            # 저장소 이름을 담을 수 있다. 로그에만 남긴다.
            # Report the failure; the client already knows how to show it.
            logger.warning(
                "GitHub repo list fetch failed for user %s: %s",
                current_user.id, type(exc).__name__,
            )
            raise HTTPException(
                status_code=502,
                detail="github_unavailable",
            ) from exc
        _store_user_repos(current_user.id, all_repos, now)

    def registered_names() -> set[str]:
        with SessionLocal() as db:
            return {
                r.full_name for r in db.query(Repository).filter(
                    Repository.user_id == current_user.id
                ).all()
            }

    existing_names = await run_in_threadpool(registered_names)
    return [r for r in all_repos if r["full_name"] not in existing_names]


@router.post("/repos/add")
async def add_repo(  # pylint: disable=too-many-locals
    request: Request,
    current_user: Annotated[CurrentUser, Depends(require_login)],
):
    """리포를 등록하고 GitHub Webhook을 생성한다."""
    locale = get_locale(request)
    form = await request.form()
    repo_full_name = (form.get("repo_full_name") or "").strip()
    if not repo_full_name:
        raise HTTPException(
            status_code=400,
            detail=get_text("errors.repo_name_required", locale),
        )

    def owner_state() -> tuple[bool, bool]:
        """(등록돼 있나, 소유자가 있나) — 남의 행도 봐야 하므로 worker 세션. / (registered, owned); sees every owner's rows."""
        with WorkerSessionLocal() as db:
            existing = repository_repo.find_by_full_name(db, repo_full_name)
            return existing is not None, existing is not None and existing.user_id is not None

    def claim() -> str | None:
        """소유자 없는 리포를 내 것으로 하고 DB 의 이름을 준다 — 그사이 남이 등록했으면 None(내 다른 탭이면 이름).
        Take ownership and return the name read back from the DB; None when someone else, not my other tab, got it.
        """
        with WorkerSessionLocal() as db:
            # 확인과 저장을 한 문장으로 — 나누면 겹친 요청이 서로의 소유권을 덮어쓴다.
            # Check and write in one statement, so overlapping claims cannot overwrite each other.
            db.query(Repository).filter(
                Repository.full_name == repo_full_name, Repository.user_id.is_(None),
            ).update({"user_id": current_user.id}, synchronize_session=False)
            db.commit()
            existing = repository_repo.find_by_full_name(db, repo_full_name)
            return existing.full_name if existing is not None and existing.user_id == current_user.id else None

    # 에러 코드만 URL 로 전달 → 템플릿이 코드→i18n 매핑 (한국어 URL 노출 제거)
    # Pass only error code in URL → template maps code→i18n (no hardcoded text in URL)
    already_registered = RedirectResponse(url="/repos/add?error=already_registered", status_code=303)

    # 동기 DB 는 이벤트 루프 밖에서 돌고, GitHub 을 기다리는 동안 연결을 쥐지 않는다.
    # Sync DB runs off the event loop and no connection is held while awaiting GitHub.
    registered, owned = await run_in_threadpool(owner_state)
    if owned:
        return already_registered
    if registered:
        # 🔴 소유권은 그 저장소의 GitHub 관리 권한이 있어야 얻는다 — 읽기만 되는 사람이 남의 저장소를 가져가지 못한다.
        # 새 리포는 웹훅 생성이 같은 권한을 요구한다. / Claiming needs admin rights; a new repo's webhook needs them too.
        # 🔴 try 범위는 이 호출 한 줄 — 아래 거절까지 감싸면 "권한 없음"이 502 로 삼켜진다.
        # 🔴 Scope the try to this call only — wrapping the refusal below would mask it as a 502.
        try:
            accessible = await list_user_repos(current_user.plaintext_token or "")
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-except
            # GitHub 상류 장애(401/403/429/timeout)는 서버 버그가 아니므로 500 이 아닌 502.
            # 🔴 원시 예외 문구는 토큰이 섞일 수 있어 응답에 절대 노출하지 않는다.
            # GitHub upstream failure is not a server bug → 502, not 500.
            # 🔴 Never surface the raw exception — it can embed the token.
            logger.warning(
                "add_repo: GitHub 리포 목록 조회 실패 (%s): %s",
                sanitize_for_log(repo_full_name), type(exc).__name__,
            )
            raise HTTPException(
                status_code=502,
                detail=get_text("errors.github_unavailable", locale),
            ) from exc
        if repo_full_name not in {r.get("full_name") for r in accessible if r.get("admin")}:
            return RedirectResponse(url="/repos/add?error=admin_required", status_code=303)
        claimed_name = await run_in_threadpool(claim)
        if claimed_name is None:
            return already_registered
        return RedirectResponse(url=f"/repos/{claimed_name}", status_code=303)

    webhook_secret = secrets.token_hex(32)
    hook_token = secrets.token_hex(32)
    webhook_url = webhook_base_url(request) + GITHUB_WEBHOOK_PATH
    # 🔴 GitHub 의 거절 · 장애는 서버 버그가 아니다 — 권한이면 까닭을 알리고, 나머지는 502. 예외 문구는 싣지 않는다(토큰).
    # A GitHub refusal or outage is not our bug: name missing rights, answer 502 otherwise, never echo the exception.
    try:
        webhook_id = await create_webhook(
            current_user.plaintext_token or "",
            repo_full_name,
            webhook_url,
            webhook_secret,
        )
    except (*HTTPX_SEND_ERRORS, KeyError, ValueError, OSError) as exc:
        logger.warning(
            "add_repo: 웹훅 생성 실패 (%s): %s %s",
            sanitize_for_log(repo_full_name), type(exc).__name__,
            exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else "",
        )
        if refusal := _refusal_code(exc):
            return RedirectResponse(url=f"/repos/add?error={refusal}", status_code=303)
        raise HTTPException(
            status_code=502,
            detail=get_text("errors.github_unavailable", locale),
        ) from exc

    def store() -> str:
        with SessionLocal() as db:
            repo = Repository(
                full_name=repo_full_name,
                user_id=current_user.id,
                webhook_secret=webhook_secret,
                webhook_id=webhook_id,
            )
            db.add(repo)
            db.commit()
            forget_webhook_secret(repo_full_name)

            config = repo_config_repo.find_by_full_name(db, repo_full_name)
            if config is None:
                config = RepoConfig(repo_full_name=repo_full_name, hook_token=hook_token)
                db.add(config)
            else:
                config.hook_token = hook_token
            db.commit()

            # 🔴 리다이렉트에 쓸 이름은 **DB 에서 읽는다** — 폼 값을 그대로 넣으면
            #    CodeQL py/url-redirection 이다. `fullmatch` 형태 검증만으로는 taint 가
            #    끊기지 않았다(실측: sanitizer 추가 후에도 재발). `settings.py:299` 가
            #    같은 이유로 `repo.full_name` 을 쓴다.
            # Read the name back from the DB: a regex check did not clear the taint.
            return repo.full_name

    persisted_repo_name = await run_in_threadpool(store)

    server_url = webhook_base_url(request)
    # 🔴 반환값을 **무시하지 않는다** (2026-08-21 전수 감사 · Grok claim-review `01a024b5` K2).
    #    구판은 결과와 무관하게 `?hook_installed=1` 로 보내, 커밋이 거부된 경우에도
    #    「설치됨」 배너를 띄웠다. 공개 리포는 이제 의도적으로 거부되므로
    #    (`commit_scamanager_files` 가 hook_token 을 공개 리포에 넣지 않는다),
    #    그 거부가 성공으로 보이면 사용자는 훅이 도는 줄 알고 기다린다.
    # Do not ignore the result: a refused commit used to still render "installed".
    hook_committed = await commit_scamanager_files(
        current_user.plaintext_token or "",
        repo_full_name,
        server_url,
        hook_token,
    )

    # 성공했을 때만 설치 배너를 띄운다. 실패 사유(공개 리포/조회 실패)는 서버 로그에
    # 남고, 사용자는 설정 화면에서 다시 시도할 수 있다 — 새 i18n 문자열을 만들지 않는다.
    # 🔴 `quote(..., safe="")` — 원문 보간은 CodeQL py/url-redirection.
    #    `settings.py:299` 가 같은 이유로 같은 관용구를 쓴다.
    suffix = "?hook_installed=1" if hook_committed else ""
    # 🔴 형태 검증 후 인코딩 — `quote` 만으로는 CodeQL taint 가 끊기지 않는다.
    #    위 `:150` 의 접근가능 목록 검사는 **의미** 검증이라 sanitizer 로 인식되지 않는다.
    safe_repo_name = quote(persisted_repo_name, safe="")
    return RedirectResponse(
        url=f"/repos/{safe_repo_name}{suffix}",
        status_code=303,
    )
