"""Session helpers — get_current_user() and require_login Depends."""
from dataclasses import dataclass, field
from fastapi import Request, HTTPException
from src.config import settings
from src.database import SessionLocal
from src.repositories import user_repo
from src.shared.feature_kill_switch import is_disabled


@dataclass
class CurrentUser:
    """세션 사용자 정보 — ORM 세션과 독립된 순수 데이터 컨테이너.
    Session user data — pure data container independent of the ORM session.

    DetachedInstanceError 위험 없이 세션 밖에서 안전하게 사용 가능.
    Safe to use outside the ORM session — no DetachedInstanceError risk.
    """
    id: int
    github_login: str | None
    email: str
    display_name: str
    plaintext_token: str
    # Telegram 연동 여부 — True이면 Telegram 계정이 연결된 상태
    # Whether a Telegram account is linked — True when linked.
    is_telegram_connected: bool = field(default=False)


def get_current_user(request: Request) -> CurrentUser | None:
    """세션에서 현재 사용자를 반환. 없으면 None.
    Return the current user from the session, or None if not logged in.
    """
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    try:
        with SessionLocal() as db:
            user = user_repo.find_by_id(db, user_id)
            if not user:
                return None
            return CurrentUser(
                id=user.id,
                github_login=user.github_login,
                email=user.email,
                display_name=user.display_name,
                plaintext_token=user.plaintext_token or "",
                # telegram_user_id가 있으면 연동 완료 상태
                # is_telegram_connected is True when telegram_user_id is set.
                is_telegram_connected=user.is_telegram_connected,
            )
    except Exception:  # pylint: disable=broad-exception-caught
        # 세션 변조 값(오버플로우 정수 등)이 DB 오류를 유발해도 안전하게 None 반환
        # Safely return None when session-injected values (e.g. overflow int) cause DB errors
        return None


def require_login(request: Request) -> CurrentUser:
    """로그인 필수 의존성. 비로그인 시 /auth/github 으로 302 리다이렉트.

    htmx 요청(boost 이동 · 조각)은 302 를 따라가다 다른 출처인 GitHub 에서 막혀 화면이 그대로 남는다 — `HX-Redirect`
    로 브라우저 전체 이동을 시킨다.
    Requires a login. An htmx request would follow the 302 to another origin (GitHub), be blocked there and leave the
    page unchanged, so it gets `HX-Redirect`, which makes the browser navigate.
    """
    # /login 중간 단계 제거 — GitHub OAuth 직행 (사이클 117)
    # Skip /login intermediate step — go straight to GitHub OAuth (cycle 117)
    user = get_current_user(request)
    if not user:
        if request.headers.get("HX-Request") == "true":
            raise HTTPException(status_code=401, headers={"HX-Redirect": "/auth/github"})
        raise HTTPException(status_code=302, headers={"Location": "/auth/github"})
    return user


def _parse_admin_emails(raw: str) -> set[str]:
    """CSV 형식 admin email allow-list 파싱 — 공백 trim + lowercase 정규화.

    Parse CSV admin email allow-list — strip + lowercase.
    """
    return {e.strip().lower() for e in (raw or "").split(",") if e.strip()}


def is_admin(user: CurrentUser) -> bool:
    """`SAAS_ADMIN_EMAILS` 에 있는 사용자인가 — 비어 있으면 아무도 아니다. / Whether the user is a listed admin."""
    return (user.email or "").lower() in _parse_admin_emails(settings.saas_admin_emails)


def require_admin(request: Request) -> CurrentUser:
    """SaaS admin 영역 접근 필수 의존성 (Cycle 79 PR 2 신설).

    SaaS admin area access dependency (Cycle 79 PR 2).

    3 layer 검증:
    1. kill-switch (`SAAS_MULTITENANT_DISABLED=1`) → 503 (멀티 테넌트 영역 비활성)
    2. require_login → 401 (비로그인)
    3. user.email in `SAAS_ADMIN_EMAILS` → 403 (admin 부재)
    """
    # Layer 1: kill-switch (Phase 9 패턴 — feature_kill_switch helper 활용)
    # Layer 1: kill-switch (Phase 9 pattern — feature_kill_switch helper)
    if is_disabled("SAAS_MULTITENANT"):
        raise HTTPException(status_code=503, detail="SaaS admin area disabled")

    # Layer 2: require_login (기존 패턴 차용)
    # Layer 2: require_login (existing pattern)
    user = require_login(request)

    # Layer 3: admin email allow-list 검증
    # Layer 3: admin email allow-list check
    if not _parse_admin_emails(settings.saas_admin_emails):
        # Allow-list 미설정 = 모든 사용자 차단 (silent open access 회피)
        # Allow-list unset = block all (avoid silent open access)
        raise HTTPException(status_code=503, detail="SAAS_ADMIN_EMAILS unset")
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="admin access required")
    return user
