"""리포 설정 관련 페이지/폼/webhook 재설치 엔드포인트."""
from __future__ import annotations

import secrets
from dataclasses import fields as dataclass_fields
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from src.auth.session import CurrentUser, require_login
from src.config_manager.manager import RepoConfigData, get_repo_config, upsert_repo_config
from src.config import settings as app_settings
from src.constants import (
    GATE_DEFAULT_APPROVE_THRESHOLD,
    GATE_DEFAULT_REJECT_THRESHOLD,
    GATE_DEFAULT_MERGE_THRESHOLD,
)
from src.database import SessionLocal
from src.github_client.repos import (
    WEBHOOK_EVENTS,
    commit_scamanager_files,
    create_webhook,
    delete_webhook,
    list_webhooks,
)
from src.i18n.loader import get_text
from src.models.repo_config import RepoConfig
from src.repositories import repo_config_repo
from src.shared import model_catalog as mc
from src.shared.claude_metrics import headline_rate
from src.shared.log_safety import sanitize_for_log
from src.shared.ssrf import is_safe_webhook_url
from src.ui._helpers import (
    GITHUB_WEBHOOK_PATH,
    get_accessible_repo,
    get_locale,
    logger,
    templates,
    webhook_base_url,
)
from src.shared.http_client import HTTPX_SEND_ERRORS
from src.webhook._helpers import forget_webhook_secret

router = APIRouter()

# SSRF 방어 webhook URL 검증은 src/shared/ssrf.py::is_safe_webhook_url 단일 출처 (REST API repos.py 와 공유).
# Storage-time webhook-URL SSRF validation lives in src/shared/ssrf.py::is_safe_webhook_url
# (single source, shared with the REST API repos.py).


# 저장 시 SSRF 검증 대상 webhook 필드 — 모듈 상수로 올려 아래 `_NOTIFY_SECRET_FIELDS` 와
# 대조 가능하게 한다(가드가 「쓰기에서 검증하는 URL 은 읽기에서 가려진다」를 강제한다).
# Hoisted so a guard can assert every write-validated URL is also read-redacted.
WEBHOOK_URL_FIELDS = (
    "n8n_webhook_url", "discord_webhook_url",
    "slack_webhook_url", "custom_webhook_url",
)

# 🔴 소유자 미등록(NULL-owner) 저장소에서 **값을 렌더하지 않는** 필드 단일 출처.
#
# `GET /repos/{n}/settings` 는 읽기라 NULL-owner 저장소에 대해 모든 인증 사용자에게 열려
# 있다(의도된 설계 — `_helpers.py:78-80`, RLS 0026 이 `user_id IS NULL` 을 whitelist).
# 그런데 아래 값들은 **bearer 자격증명**이다: webhook URL 을 아는 사람은 별도 인증 없이
# 그 채널에 게시할 수 있고, `notify_chat_id` 는 Telegram 발송 대상, `email_recipients` 는
# 수신자 PII 다. `type="password"` 는 화면 표시만 가릴 뿐 DOM 에 평문이 들어 있고 같은
# 화면의 `toggleFieldMask` 버튼이 한 번의 클릭으로 벗긴다.
#
# 소유 저장소는 `get_accessible_repo` 가 타인을 404 로 막으므로(`_helpers.py:96`) 소유권으로
# 분기하면 정확히 유출 경로만 닫히고 소유자의 편집 흐름은 보존된다. 같은 화면
# `railway_webhook_url` 이 이미 그 분기를 쓴다 — 이 상수는 그 비대칭을 없앤다.
#
# Single source for fields whose values are withheld on unclaimed repos. The settings GET is a
# read, so unclaimed repos are viewable by any authenticated user by design — but these values
# are bearer credentials. Branching on ownership closes exactly the leak path.
_NOTIFY_SECRET_FIELDS = ("notify_chat_id", "email_recipients", *WEBHOOK_URL_FIELDS)


def renderable_secrets(config, *, claimed: bool) -> dict[str, str]:
    """템플릿이 `value=` 로 쓸 알림 자격증명. 소유자 미등록이면 전부 빈 문자열.

    🔴 템플릿이 `config.<필드>` 를 직접 읽지 않고 이 dict 만 보게 하는 것이 요점이다 —
    새 비밀 필드가 생겼을 때 가려야 할 자리가 **한 곳**으로 모인다. 연결 상태 점
    (`conn-dot`)은 `config` 를 그대로 보므로 「설정됨」 표시는 거짓이 되지 않는다.

    Template reads only this dict, so a newly added secret has one place to be redacted.
    """
    if not claimed:
        return {name: "" for name in _NOTIFY_SECRET_FIELDS}
    return {name: getattr(config, name) or "" for name in _NOTIFY_SECRET_FIELDS}


def _validate_webhook_urls(form, locale: str) -> None:
    """폼의 모든 webhook URL을 검증한다. 안전하지 않으면 HTTPException(400).
    Validate all webhook URLs in the form. Raises HTTPException(400) if unsafe."""
    for field in WEBHOOK_URL_FIELDS:
        url = form.get(field) or ""
        if url and not is_safe_webhook_url(url):
            raise HTTPException(
                status_code=400,
                detail=get_text("errors.invalid_url", locale, field=field),
            )


async def _write_config(write):
    """설정 행을 쓰는 함수를 루프 밖에서 돌린다 — 겹친 요청이 행을 먼저 만들어 INSERT 가 지면 한 번 다시 한다.
    Run a settings-row write off the loop; retry once when an overlapping request created the row first.
    """
    try:
        return await run_in_threadpool(write)
    except IntegrityError:
        return await run_in_threadpool(write)


async def _detect_stale_webhook(
    token: str,
    repo_full_name: str,
    webhook_id: int | None,
) -> bool:
    """등록된 webhook 이 check_suite 이벤트를 구독하지 않으면 True 를 반환한다.
    Returns True if the registered webhook is missing the check_suite event subscription.

    조회 실패 시 False 반환 — 배너를 오 표시하지 않도록 실패 시 안전 기본값 사용.
    Returns False on any error — fail-safe default avoids false banner display.
    """
    if not webhook_id or not token:
        return False
    try:
        hooks = await list_webhooks(token, repo_full_name)
        for hook in hooks:
            if hook.get("id") == webhook_id:
                hook_events = hook.get("events", [])
                # WEBHOOK_EVENTS 에 포함된 이벤트 중 누락된 것이 있으면 stale
                # Stale if any event from WEBHOOK_EVENTS is missing from the registered hook
                return any(ev not in hook_events for ev in WEBHOOK_EVENTS)
        # webhook_id 와 일치하는 훅 없음 → 배너 표시 불필요
        # No hook matching webhook_id — no banner needed
        return False
    except (*HTTPX_SEND_ERRORS, KeyError, ValueError) as exc:
        safe_repo_full_name = sanitize_for_log(repo_full_name)
        logger.debug("_detect_stale_webhook: API call failed for %s: %s", safe_repo_full_name, exc)
        return False


# 단순 모드에서 그대로 노출되는 핵심 필드 4개 (+ Telegram OTP 는 user 글로벌이라 별도)
# 4 core fields exposed in simple mode (Telegram OTP is user-global, handled separately)
_SIMPLE_MODE_FIELDS = frozenset({
    "notify_chat_id", "pr_review_comment", "auto_merge", "merge_threshold",
})


# 🔴 폼이 보내지 않는 설정 — 저장 시 **현재 값에서 보존**한다.
#
# `upsert_repo_config` 는 `RepoConfigData` 의 전 필드를 무조건 덮어쓴다. 그래서 폼에
# 없는 필드를 그냥 두면 dataclass 기본값(`None`·`[]`)이 저장된 값을 지우고, 라우트는
# `?saved=1` 로 성공을 표시한다 — 사용자는 유실을 모른다(감사 A1, #1519 실측).
#
# 형제인 REST `PUT /api/repos/{repo}/config` 는 `model_dump(exclude_unset=True)` 로
# 같은 문제를 이미 막고 있다. 이 목록은 그 관용구의 UI 판이다.
#
# 새 필드를 `RepoConfigData` 에 추가하면 **폼에서 받거나 여기 등재하거나** 해야 한다 —
# 둘 다 안 하면 `test_every_config_field_is_either_posted_or_explicitly_preserved` 가 red 다.
#
# Fields the settings form never posts; preserved from the stored row on save.
PRESERVED_CONFIG_FIELDS: tuple[str, ...] = (
    "notification_language",
    "disabled_tools",
)


def build_repo_config_from_form(db, repo_name: str, form) -> RepoConfigData:
    """폼 + 보존 필드로 `RepoConfigData` 를 만든다 — 저장 경로의 단일 출처.

    Build RepoConfigData from the form, carrying over fields the form does not post.
    """
    current = get_repo_config(db, repo_name)
    preserved = {name: getattr(current, name) for name in PRESERVED_CONFIG_FIELDS}
    return RepoConfigData(
        repo_full_name=repo_name,
        pr_review_comment=form.get("pr_review_comment") == "on",
        # AI 리뷰 독립 토글 — 프리셋과 무관 (비용 제어, Task 2.4)
        # Standalone AI-review toggle — independent of presets (cost control, Task 2.4)
        ai_review_enabled=form.get("ai_review_enabled") == "on",
        approve_mode=form.get("approve_mode", "disabled"),
        approve_threshold=int(form.get("approve_threshold", GATE_DEFAULT_APPROVE_THRESHOLD)),
        reject_threshold=int(form.get("reject_threshold", GATE_DEFAULT_REJECT_THRESHOLD)),
        notify_chat_id=form.get("notify_chat_id") or None,
        n8n_webhook_url=form.get("n8n_webhook_url") or None,
        discord_webhook_url=form.get("discord_webhook_url", "") or None,
        slack_webhook_url=form.get("slack_webhook_url", "") or None,
        custom_webhook_url=form.get("custom_webhook_url", "") or None,
        email_recipients=form.get("email_recipients", "") or None,
        auto_merge=form.get("auto_merge") == "on",
        merge_threshold=int(form.get("merge_threshold", GATE_DEFAULT_MERGE_THRESHOLD)),
        commit_comment=form.get("commit_comment") == "on",
        create_issue=form.get("create_issue") == "on",
        railway_deploy_alerts=form.get("railway_deploy_alerts") == "on",
        auto_merge_issue_on_failure=form.get("auto_merge_issue_on_failure") == "on",
        review_model=form.get("review_model") or None,
        # 빈 값 = 운영 변수(CLAUDE_CALL_EFFORT) — 검사는 저장 관문(upsert_repo_config)이 한다(#1905 ③b).
        # 키가 없으면(effort 칸 이전에 열어 둔 탭) 저장값을 그대로 — 지우지 않는다.
        # Blank means the global setting; a missing key (a tab older than the field) keeps the stored value.
        review_effort=form.get("review_effort", current.review_effort) or None,
        # leaderboard_opt_in 폐기 (그룹 60 사용자 결정 정정 — alembic 0025)
        **preserved,
    )


def _money(value: float) -> str:
    # 정수 달러는 그대로($2), 아니면 센트까지($0.10) / whole dollars plain, otherwise to the cent
    return f"{value:g}" if float(value).is_integer() else f"{value:.2f}"


def _price(model_id: str) -> dict:
    price_in, price_out, estimated = headline_rate(model_id)
    return {"price_in": _money(price_in), "price_out": _money(price_out), "estimated": estimated}


def _model_selector(stored: str | None) -> dict:
    """설정 화면의 리뷰 모델 선택 상자 — «최신 계열» 넷 · 판 고정 · 고른 값 · 목록에 없는 저장값(K10).

    The settings screen's review-model select: four lines, pinned models, the selected value and an unlisted
    stored value. 🔴 고른 값은 저장값이 가리키는 **판** 으로 찾는다 — 날짜 붙은 id 로 저장돼 있어도 그 판의 선택지가
    선택되고, 어느 선택지도 그 판이 아니면 저장값을 그대로 한 줄 더 보여 준다(없으면 다른 설정을 저장하기만 해도
    고정이 조용히 지워진다 — 회고 2026-09-16 K10). 가격은 요율표 하나에서 읽는다(`headline_rate`).
    The selection is found by model; a stored value no option names gets its own selected line so that saving
    other settings never clears it. Prices come from the rate table alone.
    """
    auto, pinned = mc.catalog_choices()
    text = (stored or "").strip()
    selected, orphan = "", None
    if text:
        try:
            choice = mc.parse_model_value(text)
        except ValueError:
            choice = None
        if choice is not None and choice.kind == "auto":
            selected = next((c.value for c in auto if c.line == choice.line), "")
        elif choice is not None and choice.kind == "pinned":
            entry = mc.entry_for(text)
            selected = next((c.value for c in pinned
                             if c.value == text or (entry is not None and mc.entry_for(c.value) is entry)), "")
        if not selected:
            # 🔴 원문 그대로 — 공백을 떼어 그리면 저장 관문이 «바뀐 값» 으로 보고 검사해 거부한다(그 리포의 모든 저장이 막혔다).
            # Keep the exact stored text: a trimmed copy reads as a change and the store's check refuses it.
            selected, orphan = stored, stored
    return {
        "auto": [{"value": c.value, "line": c.line.capitalize(), "name": c.current_name, **_price(c.current_id)}
                 for c in auto],
        "pinned": [{"value": c.value, "name": c.name, "retiring": c.retiring, "unverified": c.unverified,
                    "failed": c.failed, **_price(c.value)} for c in pinned],
        "selected": selected,
        "orphan": orphan,
    }


def _default_model_name(locale: str) -> str:
    """«전역 기본값» 이 가리키는 모델의 화면 이름 — 계열이면 지금 부르는 판까지, 고정 판이면 id 그대로.

    What the global default runs, in words: a line with the model it runs now, or a pinned id as is.
    """
    default = app_settings.claude_review_model
    choice = mc.parse_model_value(default)
    if choice.kind != "auto":
        return default
    auto, _pinned = mc.catalog_choices()
    current = next(c for c in auto if c.line == choice.line)
    return get_text("settings.model_auto_option", locale, line=current.line.capitalize(), name=current.current_name)


def _detect_initial_mode(config: RepoConfigData, railway_api_token_set: bool) -> str:
    """단순 모드 노출 5개 핵심 필드 외에 사용자가 한 번이라도 비-기본값으로 저장한 흔적이 있으면 'advanced' 반환.
    Return 'advanced' when any non-simple-mode field carries a non-default value.

    이 신호는 클라이언트의 localStorage 가 비어있을 때만 사용되는 server fallback.
    `data-initial-mode` 속성으로 템플릿에 내려가고, JS `initSettingsMode()` 가 우선순위를
    localStorage > data-initial-mode > 'simple' 순으로 적용한다.
    """
    default = RepoConfigData(repo_full_name=config.repo_full_name)
    for field in dataclass_fields(RepoConfigData):
        name = field.name
        if name == "repo_full_name" or name in _SIMPLE_MODE_FIELDS:
            continue
        if getattr(config, name) != getattr(default, name):
            return "advanced"
    if railway_api_token_set:
        return "advanced"
    return "simple"


@router.get("/repos/{repo_name:path}/settings", response_class=HTMLResponse)
async def repo_settings(  # pylint: disable=too-many-positional-arguments,too-many-locals,too-many-arguments
    # 인자 수는 FastAPI **쿼리 파라미터**라 자연스러운 형태다 — 묶으면 라우팅이
    #   그 dataclass 를 쿼리로 인식하지 못해 오히려 배선이 깨진다.
    # The arg count is FastAPI query params; bundling them breaks query binding.
    request: Request,
    repo_name: str,
    current_user: Annotated[CurrentUser, Depends(require_login)],
    hook_ok: int = 0,
    hook_fail: int = 0,
    # 🔴 웹훅 재설치는 CLI 훅 커밋과 **다른 동작**이라 신호도 분리한다 (#1504 R1).
    #   예전엔 둘 다 `hook_ok` 를 써서, GitHub 웹훅을 재등록해도 배너가
    #   「.scamanager/ 파일이 커밋됐습니다」라는 무관한 문구를 띄웠다.
    # Webhook reinstall is a different action from the CLI-hook commit; sharing one flag
    # showed the wrong banner text.
    webhook_ok: int = 0,
    webhook_partial: int = 0,
    webhook_fail: int = 0,
    saved: int = 0,
    save_error: int = 0,
    stale_form: int = 0,
):
    """리포 Gate·알림 설정 페이지를 렌더링한다."""
    def load():
        with SessionLocal() as db:
            repo = get_accessible_repo(db, repo_name, current_user)
            config_orm = repo_config_repo.find_by_full_name(db, repo_name)
            return (
                get_repo_config(db, repo_name),
                config_orm.railway_webhook_token if config_orm else None,
                bool(config_orm and config_orm.railway_api_token),
                repo.webhook_id,
                repo.user_id is not None,
            )

    # 동기 DB 는 이벤트 루프 밖에서 — 이 파일의 다른 라우트도 같다. / Sync DB runs off the event loop, as in every route here.
    config, railway_webhook_token, railway_api_token_set, repo_webhook_id, repo_is_claimed = (
        await run_in_threadpool(load))

    # 🔴 소유자 미등록(NULL-owner) 저장소에는 **살아있는 토큰을 절대 렌더하지 않는다**.
    # 이 페이지는 읽기라 NULL-owner 에게도 열려 있는데(의도된 설계), 그 토큰이 곧
    # `POST /webhooks/railway/{token}` 의 인증 수단이다 — 그 엔드포인트는 **세션이 없어**
    # NULL-owner 쓰기 차단 가드가 물리적으로 붙지 않으므로(HMAC 아닌 DB 토큰 조회 인증),
    # 유출 지점을 막는 것이 유일한 방어다. 같은 화면 `railway_api_token` 의 '****' 마스킹과 대칭.
    # 소유 저장소는 `get_accessible_repo` 가 타인을 404 로 막으므로 소유자 본인만 본다 →
    # 소유권으로 분기하면 정상 셋업 흐름(토큰 복사)은 그대로 보존된다.
    # 🔴 Never render the live token for an unclaimed (NULL-owner) repo. This page is a read, so
    # unclaimed repos are viewable by design — but the token IS the credential for
    # `POST /webhooks/railway/{token}`, which has no session (DB-token auth, not HMAC), so the
    # write-block guard cannot reach it. Sealing the leak is the only defence. Owned repos are
    # already 404-gated to their owner, so branching on ownership preserves the setup flow.
    railway_webhook_url = ""
    if railway_webhook_token and repo_is_claimed:
        base = webhook_base_url(request)
        railway_webhook_url = f"{base}/webhooks/railway/{railway_webhook_token}"
    # 토큰은 있으나 소유자가 없는 상태 — 템플릿이 "미설정(pending)" 대신 "소유권 확보 필요"로
    # 안내하도록 구분한다(토큰이 실제로는 설정돼 있으므로 pending 은 거짓 안내).
    # Distinguish "configured but unclaimed" so the template does not lie with a "pending" hint.
    railway_webhook_unclaimed = bool(railway_webhook_token) and not repo_is_claimed

    # check_suite 이벤트 구독 여부 확인 — 없으면 재등록 배너 표시 (Phase 12)
    # Check whether check_suite is subscribed — show reinstall banner if missing (Phase 12)
    webhook_stale = await _detect_stale_webhook(
        token=current_user.plaintext_token or "",
        repo_full_name=repo_name,
        webhook_id=repo_webhook_id,
    )

    # 알림 채널 미설정 + Telegram 미연결 → 온보딩 배너 표시
    # Show onboarding banner when no notification channel is configured and Telegram is not linked.
    onboarding_needed = (
        not config.notify_chat_id and
        not current_user.is_telegram_connected
    )

    # 사용자 신호 기반 초기 모드 판정 — localStorage 가 비어있을 때만 fallback 으로 사용됨
    # User-signal initial-mode detection — used as fallback only when localStorage is empty
    initial_mode = _detect_initial_mode(config, railway_api_token_set)

    return templates.TemplateResponse(request, "settings.html", {
        "repo_name": repo_name, "config": config,
        # 🔴 자격증명 값은 `config` 가 아니라 이것으로 렌더한다 (`renderable_secrets` docstring).
        "secrets": renderable_secrets(config, claimed=repo_is_claimed),
        "notify_secrets_hidden": not repo_is_claimed,
        "hook_ok": bool(hook_ok), "hook_fail": bool(hook_fail),
        "webhook_ok": bool(webhook_ok), "webhook_partial": bool(webhook_partial),
        "webhook_fail": bool(webhook_fail),
        "saved": bool(saved), "save_error": bool(save_error),
        # 낡은 폼(소유권 확보 전 렌더)이 거절된 뒤의 안내 — 위 POST 분기 참조.
        "stale_form": bool(stale_form),
        "current_user": current_user,
        "railway_webhook_url": railway_webhook_url,
        "railway_webhook_unclaimed": railway_webhook_unclaimed,
        "railway_api_token_set": railway_api_token_set,
        "webhook_stale": webhook_stale,
        "onboarding_needed": onboarding_needed,
        "initial_mode": initial_mode,
        "locale": get_locale(request),
        "model_selector": _model_selector(config.review_model),
        "default_review_model": _default_model_name(get_locale(request)),
        "default_review_effort": app_settings.claude_call_effort,
    })


@router.post(
    "/repos/{repo_name:path}/settings",
    responses={400: {"description": "Invalid webhook URL (SSRF blocked)"}},
)
async def update_repo_settings(
    request: Request,
    repo_name: str,
    current_user: Annotated[CurrentUser, Depends(require_login)],
):
    """폼 데이터로 리포 Gate·알림 설정을 저장한다."""
    form = await request.form()
    # SSRF 방어: webhook URL 사전 검증 — 내부 네트워크 요청 차단
    # SSRF defence: validate webhook URLs before saving — blocks internal network requests.
    _validate_webhook_urls(form, get_locale(request))
    # 🔴 소유자 미등록 상태에서 렌더된 폼은 자격증명 칸이 **비어 있다**(renderable_secrets).
    #    GET 이후 다른 탭에서 소유권을 확보하면 `require_write` 를 통과하므로, 그 낡은 폼이
    #    저장된 webhook·chat_id·수신자를 전부 빈값으로 덮어쓴다. 표식을 보고 거절한다 —
    #    사용자는 새로고침 후 실값이 담긴 폼으로 저장한다.
    #    A form rendered while unclaimed carries blank credential fields; if ownership is
    #    acquired between GET and POST it would pass require_write and wipe them.

    def save():
        with SessionLocal() as db:
            repo = get_accessible_repo(
                db, repo_name, current_user, require_write=True, locale=get_locale(request),
            )
            # 🔴 소유자 미등록 상태에서 렌더된 폼은 자격증명 칸이 **비어 있다**. GET 이후 다른
            #    탭에서 소유권을 확보하면 위 `require_write` 를 통과하므로, 그 낡은 폼이 저장된
            #    webhook·chat_id·수신자를 전부 빈값으로 덮어쓴다. 저장 **전에** 되돌린다.
            #
            # 🔴 409 가 아니라 303 이다 (2026-08-24): htmx 는 `200 <= status < 400` 만 swap 하고
            #    이 리포에는 `htmx:responseError` 핸들러가 0건이라(실측), 409 는 화면에 아무것도
            #    남기지 않았다 — 사용자는 저장됐다고 믿는다. 리다이렉트는 배너를 보여주고,
            #    그 화면에는 소유권 확보 후의 **실값**이 있어 바로 다시 저장할 수 있다.
            #
            # 🔴 URL 은 **DB 가 돌려준 이름**을 `quote` 해서 만든다 — 경로 인자를 그대로 끼우면
            #    검증 전 사용자 입력이 리다이렉트에 실린다(CodeQL py/url-redirection).
            #    같은 파일의 다른 리다이렉트와 동일한 관용구다.
            # Redirect (not 409) so the banner is actually seen; build the URL from the DB-validated
            # name, never the raw path parameter.
            if form.get("rendered_unclaimed"):
                safe_name = quote(repo.full_name, safe="")
                return RedirectResponse(
                    url=f"/repos/{safe_name}/settings?stale_form=1", status_code=303
                )
            try:
                upsert_repo_config(db, build_repo_config_from_form(db, repo_name, form))
                # railway_webhook_token, railway_api_token — RepoConfigData 외부 관리
                config_orm = repo_config_repo.find_by_full_name(db, repo_name)
                if config_orm and not config_orm.railway_webhook_token:
                    config_orm.railway_webhook_token = secrets.token_hex(32)
                new_api_token = form.get("railway_api_token", "")
                if config_orm and new_api_token and new_api_token != "****":  # nosec B105
                    from src.crypto import encrypt_token  # pylint: disable=import-outside-toplevel
                    config_orm.railway_api_token = encrypt_token(new_api_token)
                if config_orm:
                    db.commit()
            except ValueError:
                # NOSONAR 이유: SonarCloud taint analysis 가 str.replace 기반 커스텀
                # sanitizer 를 인식하지 못함 — log_safety 모듈에서 실제 방어 완료.
                logger.warning(  # NOSONAR python:S5145 — sanitized via log_safety
                    "Settings for %s not saved — a value failed validation (thresholds, review model or effort)",
                    sanitize_for_log(repo_name),
                )
                return RedirectResponse(
                    url=f"/repos/{repo_name}/settings?save_error=1", status_code=303
                )
        return RedirectResponse(url=f"/repos/{repo_name}/settings?saved=1", status_code=303)

    return await _write_config(save)


@router.post("/repos/{repo_name:path}/reinstall-hook")
async def reinstall_hook(
    request: Request,
    repo_name: str,
    current_user: Annotated[CurrentUser, Depends(require_login)],
):
    """기존 등록 리포에 .scamanager/ 파일을 재커밋한다."""
    def ensure_token() -> tuple[str, str]:
        with SessionLocal() as db:
            repo = get_accessible_repo(
                db, repo_name, current_user, require_write=True, locale=get_locale(request),
            )
            config = repo_config_repo.find_by_full_name(db, repo.full_name)
            if config is None:
                config = RepoConfig(
                    repo_full_name=repo.full_name,
                    hook_token=secrets.token_hex(32),
                )
                db.add(config)
            elif not config.hook_token:
                config.hook_token = secrets.token_hex(32)
            db.commit()
            # 🔴 커밋이 행을 만료시킨다 — 이름은 세션 안에서 읽는다(닫은 뒤에 읽으면 500).
            # Commit expires the row; read the name while the session is open (reading it later is a 500).
            return repo.full_name, config.hook_token

    full_name, hook_token = await _write_config(ensure_token)
    server_url = webhook_base_url(request)
    ok = await commit_scamanager_files(
        current_user.plaintext_token or "",
        full_name,
        server_url,
        hook_token,
    )

    status = "hook_ok" if ok else "hook_fail"
    # DB 가 돌려준 이름 사용 — CodeQL py/url-redirection 차단
    # Use the name read back from the DB to prevent CodeQL py/url-redirection
    safe_repo_name = quote(full_name, safe="")
    return RedirectResponse(
        url=f"/repos/{safe_repo_name}/settings?{status}=1",
        status_code=303,
    )


@router.post("/repos/{repo_name:path}/reinstall-webhook")
async def reinstall_webhook(  # pylint: disable=too-many-locals  # 3분기 보고(#1504 R1)로 +1
    request: Request,
    repo_name: str,
    current_user: Annotated[CurrentUser, Depends(require_login)],
):
    """GitHub Webhook을 삭제하고 새 URL(HTTPS)로 재등록한다. 중복 웹훅도 모두 정리한다."""
    def writable_repo(db):
        return get_accessible_repo(
            db, repo_name, current_user, require_write=True, locale=get_locale(request),
        )

    def check() -> str:
        with SessionLocal() as db:
            return writable_repo(db).full_name

    def store(new_id: int, new_secret: str) -> None:
        # GitHub 을 기다리는 동안 소유자가 바뀌었을 수 있다 — 권한을 다시 본다.
        # The owner may have changed while GitHub was answering, so check access again.
        with SessionLocal() as db:
            repo = writable_repo(db)
            repo.webhook_id = new_id
            repo.webhook_secret = new_secret
            db.commit()
        forget_webhook_secret(full_name)

    # GitHub 을 기다리는 동안 DB 연결을 쥐지 않는다. / No DB connection is held while awaiting GitHub.
    full_name = await run_in_threadpool(check)
    token = current_user.plaintext_token or ""

    webhook_url = webhook_base_url(request) + GITHUB_WEBHOOK_PATH

    # 🔴 정리 실패는 **부분 성공**이다 — 완전 성공으로 보고하지 않는다 (#1504 R1).
    #   실패하면 옛 훅이 GitHub 에 남고, 아래에서 DB 가 **새 secret 만** 갖게 되므로
    #   그 옛 훅의 배달은 전부 서명 검증에 실패한다 — 조용한 중복 배달 + 조용한 실패다.
    #   재설치 자체는 계속한다: 훅 0개(재설치 중단)가 훅 2개보다 나쁘다.
    #   고치는 것은 **보고**이지 흐름이 아니다.
    # A cleanup failure leaves a stale hook whose deliveries fail signature verification.
    # Keep reinstalling (no hook is worse than two) but stop calling it a full success.
    cleanup_ok = True
    try:
        all_hooks = await list_webhooks(token, repo_name)
        for hook in all_hooks:
            hook_url = hook.get("config", {}).get("url", "")
            if GITHUB_WEBHOOK_PATH in hook_url:
                # 🔴 `delete_webhook` 은 **예외를 던지지 않는다** — `status_code == 204`
                #   를 반환할 뿐이라 404/403/500 이면 조용히 `False` 다
                #   (`github_client/repos.py::delete_webhook`). 반환값을 안 보면
                #   「GitHub 이 삭제를 거부했다」가 완전 성공으로 보고된다 —
                #   이 라우트가 고치려는 바로 그 위양성 초록이다 (Grok 지적).
                # delete_webhook returns a bool (no raise_for_status): ignoring it would
                # report a refused delete as full success.
                if not await delete_webhook(token, repo_name, hook["id"]):
                    cleanup_ok = False
                    logger.warning(
                        "Webhook delete refused by GitHub (id=%d) — stale hook remains",
                        hook["id"],
                    )
                    continue
                logger.info("Deleted duplicate webhook id=%d url=%s", hook["id"], hook_url)
    except (*HTTPX_SEND_ERRORS, KeyError, ValueError, OSError) as exc:
        cleanup_ok = False
        logger.warning("Webhook cleanup failed, proceeding with reinstall: %s", exc)

    # create_webhook 실패(빈 토큰·GitHub API 오류 등) 시 hook_fail 리다이렉트
    # Redirect to hook_fail on create_webhook failure (empty token, GitHub API error, etc.)
    try:
        new_secret = secrets.token_hex(32)
        new_id = await create_webhook(token, repo_name, webhook_url, new_secret)
    except (*HTTPX_SEND_ERRORS, KeyError, ValueError, OSError) as exc:
        logger.warning("Webhook reinstall failed: %s", exc)
        # DB 가 돌려준 이름 사용 — CodeQL py/url-redirection 차단
        # Use the name read back from the DB to prevent CodeQL py/url-redirection
        safe_repo_name = quote(full_name, safe="")
        return RedirectResponse(
            url=f"/repos/{safe_repo_name}/settings?webhook_fail=1",
            status_code=303,
        )

    await run_in_threadpool(store, new_id, new_secret)

    # DB 가 돌려준 이름 사용 — CodeQL py/url-redirection 차단
    # Use the name read back from the DB to prevent CodeQL py/url-redirection
    safe_repo_name = quote(full_name, safe="")
    # 🔴 세 결과를 구분한다: 완전 성공 / **부분 성공** / 실패 (#1504 R1).
    #   부분 성공을 실패(`hook_fail`)로 뭉뚱그리면 훅이 없다고 오해하고, 완전 성공
    #   (`hook_ok`)으로 뭉뚱그리면 옛 훅이 남은 것을 모른다. 둘 다 틀리다.
    # Three distinct outcomes; collapsing partial into either of the other two misleads.
    flag = "webhook_ok=1" if cleanup_ok else "webhook_partial=1"
    return RedirectResponse(
        url=f"/repos/{safe_repo_name}/settings?{flag}",
        status_code=303,
    )
