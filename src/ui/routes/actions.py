"""리포 쓰기 액션 — `POST /repos/{name}/delete`."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from src.auth.session import CurrentUser, require_login
from src.database import SessionLocal
from src.repositories import repository_repo
from src.ui._helpers import delete_repo_cascade, delete_repo_webhook, get_accessible_repo, get_locale

router = APIRouter()


@router.post("/repos/{repo_name:path}/delete")
async def delete_repo(
    request: Request,
    repo_name: str,
    current_user: Annotated[CurrentUser, Depends(require_login)],
):
    """리포지토리 + 연관 데이터(Webhook, Analysis, GateDecision, RepoConfig)를 삭제한다."""
    def writable_repo(db):
        return get_accessible_repo(
            db, repo_name, current_user, require_write=True, locale=get_locale(request),
        )

    def load() -> tuple[int, str, int | None]:
        with SessionLocal() as db:
            repo = writable_repo(db)
            return repo.id, repo.full_name, repo.webhook_id

    def delete() -> None:
        # GitHub 을 기다리는 동안 소유자가 바뀌었을 수 있다 — 권한을 다시 본다. 그 행이 이미 없으면 할 일이 없다.
        # The owner may have changed while GitHub was answering, so check access again; that row being gone means done.
        with SessionLocal() as db:
            current = repository_repo.find_by_full_name(db, full_name)
            if current is not None and current.id == repo_id:
                delete_repo_cascade(db, writable_repo(db))

    # 동기 DB 는 이벤트 루프 밖에서 돌고, GitHub 을 기다리는 동안 연결을 쥐지 않는다.
    # Sync DB runs off the event loop and no connection is held while awaiting GitHub.
    repo_id, full_name, webhook_id = await run_in_threadpool(load)
    await delete_repo_webhook(full_name, webhook_id, current_user.plaintext_token or "")
    await run_in_threadpool(delete)
    return RedirectResponse(url="/?deleted=1", status_code=303)
