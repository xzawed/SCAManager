"""Application settings loaded from environment variables via pydantic-settings."""
import logging
from collections.abc import Mapping
from typing import Literal, get_args
from urllib.parse import urlparse, parse_qs, unquote_plus
from pydantic_settings import BaseSettings
from pydantic import Field, ValidationError, field_validator, model_validator
from src.constants import MERGE_VERIFIER_BAND_DEFAULT
from src.shared.model_catalog import parse_model_value
from src.logging_config import _redact

logger = logging.getLogger(__name__)

_SESSION_SECRET_MIN_LEN = 32  # 보안 권고: 32자 이상
# 예전 .env.example 이 싣던 공개 자리표시자 — 비밀값이 아니다
# The public placeholder an earlier .env.example shipped; it is not a secret.
_WEBHOOK_SECRET_PLACEHOLDER = "your_webhook_secret_here"  # nosec B105


def _drop_blank_sslmode(url: str) -> str:
    """쿼리에서 값이 빈 sslmode 토큰(`sslmode=` · 맨 `sslmode`)만 잘라 낸다.

    빈 값은 «없음» 이다 — parse_qs 도 SQLAlchemy 의 parse_qsl 도 그 토큰을 버린다. 남긴 채
    `sslmode=require` 를 덧붙이면 키가 둘인 URL 이 되고, 두 파서가 빈 값을 버리는 덕에
    우연히 require 가 이길 뿐이다. 판정은 parse_qsl 과 같다(키는 디코드, 값은 원문 길이).
    구분자는 urlsplit 과 같은 순서로 찾는다 — 첫 `#` 다음 그 앞의 첫 `?`. 다른 토큰·순서·
    userinfo 는 바이트 그대로 둔다. 덧붙임은 종전대로 문자열 끝이다 — SQLAlchemy 는 `#` 를
    일반 문자로 읽어서, `#` 가 있어도 그쪽이 보는 sslmode 는 require 하나다.
    A blank sslmode reads as absent to parse_qs and SQLAlchemy's parse_qsl alike; keeping it
    beside the appended value works only by accident. Only those tokens are cut; the append
    stays at the end because SQLAlchemy treats `#` as an ordinary character.
    """
    body, hmark, frag = url.partition('#')
    head, _, query = body.partition('?')
    tokens = query.split('&')
    kept = []
    for token in tokens:
        key, _, value = token.partition('=')
        if unquote_plus(key) == 'sslmode' and not value:
            continue
        kept.append(token)
    if len(kept) == len(tokens):
        return url
    rest = '&'.join(kept)
    return head + ('?' + rest if rest else '') + hmark + frag


def _query_separator(url: str) -> str:
    """`sslmode=require` 앞에 붙일 구분자 — `_drop_blank_sslmode` 와 같은 원문 분할로 정한다.

    `?` 가 없으면 `?`, 맨 `?`(빈 쿼리)면 빈 문자열, 아니면 `&`. urlparse 로 정하면 안 된다 —
    urlsplit 은 TAB/CR/LF 를 지워 `?\\r` 같은 원문 쿼리를 빈 쿼리로 읽고 `?` 를 한 번 더 붙인다.
    The separator for the appended `sslmode=require`, from the same raw split the blank-token cut
    uses; urlparse strips TAB/CR/LF and would read a raw `?\\r` query as empty.
    """
    _, mark, query = url.partition('#')[0].partition('?')
    if not mark:
        return '?'
    return '&' if query else ''


class Settings(BaseSettings):
    """Centralised configuration — all values read from environment / .env file."""
    database_url: str
    github_webhook_secret: str = ""   # 레거시 리포 fallback (optional)
    github_token: str = ""            # 레거시 리포 fallback (optional)
    telegram_bot_token: str
    telegram_chat_id: str
    telegram_webhook_secret: str = ""  # Telegram setWebhook secret_token — 설정 시 헤더 검증
    anthropic_api_key: str = ""  # 빈 문자열이면 AI 리뷰 건너뜀
    # 머지 검증자 (2nd-LLM) — 빈 키면 비활성(비용 0, 동작 변화 0)
    # Merge verifier (2nd-LLM) — empty key disables it (zero cost, zero behavior change)
    openai_api_key: str = ""
    openai_verifier_model: str = "gpt-5-mini"  # 저비용 소형 — 구현 시 최신 저가 모델로 확정/오버라이드
    # Low-cost small model — confirm/override with latest cheap model at implementation time
    # 검증자 엔드포인트 base_url — 빈 값이면 OpenAI 기본. OpenAI-호환 무료/저가 공급자(GitHub Models·
    # Groq·OpenRouter 등) 전환용 → openai_api_key 에 해당 공급자 키, openai_verifier_model 에 모델명.
    # 추가 비용 0/최소 활성화 경로(OpenAI 비구독자 = 무료 공급자 / OpenAI 보유자 = 빈 값 유지 + 저가 모델).
    # Verifier endpoint base_url — empty = OpenAI default. Set to an OpenAI-compatible free/cheap
    # provider (GitHub Models / Groq / OpenRouter) to avoid paid OpenAI; put that provider's key in
    # openai_api_key and its model in openai_verifier_model. Provider must support chat completions
    # with response_format=json_object.
    verifier_base_url: str = ""
    # 경계 밴드 폭(점) — >= 1 강제 (0/음수면 모든 score 가 밴드 밖 = 검증 silent 무효화 방지)
    # Band width in points — enforce >= 1 (0/negative would silently disable verification while key set)
    merge_verifier_band: int = Field(default=MERGE_VERIFIER_BAND_DEFAULT, ge=1)
    claude_review_model: str = "claude-sonnet-5"  # AI 코드리뷰 모델 (환경변수 CLAUDE_REVIEW_MODEL로 오버라이드)
    # Phase 2 d-🅓 (사이클 74) — Insight narrative 영역 한정 모델 (default Haiku — 67% 비용 절감)
    # AI 리뷰 (review_code) 는 claude_review_model (Sonnet) 보존 — 명시 제외 영역 (메모리 feedback-ai-review-quality-protect.md)
    # Phase 2 d-🅓 (Cycle 74) — model for Insight narrative only (default Haiku — 67% cheaper).
    # AI review (review_code) keeps Sonnet (memory feedback-ai-review-quality-protect.md exclusion).
    claude_insight_model: str = "claude-haiku-4-5"
    # Claude 호출의 effort(생각 깊이 · 토큰 소비) — effort 를 받는 판에만, 그 판이 받는 단계로 맞춰 보낸다(환경변수 CLAUDE_CALL_EFFORT).
    # 🔴 이름을 CLAUDE_EFFORT 로 두지 않는다 — Claude Code 가 자식 프로세스에 그 이름으로 세션 effort 를 넘긴다.
    # Effort for Claude calls, sent only to models that accept it and fitted to their levels (env CLAUDE_CALL_EFFORT).
    # Not CLAUDE_EFFORT: Claude Code passes its session effort to child processes under that name.
    # 기본 high — 코드 리뷰는 지능이 중요한 작업이라 high 이상을 권한다(Claude API 안내). 보내지 않으면 Haiku 5.5 ·
    #   Opus 5.5 는 판의 기본값 medium 으로 리뷰 깊이가 조용히 낮아진다. 리포마다 고른 값(repo_configs.review_effort)이 먼저다.
    # Default high: code review is intelligence-sensitive; sending none would quietly drop Haiku 5.5 and Opus 5.5 to
    #   medium. A repo's own choice (repo_configs.review_effort) comes first (A안, 11-22).
    claude_call_effort: Literal["low", "medium", "high"] = "high"
    # AI 리뷰 응답 출력 토큰 상한 (환경변수 CLAUDE_REVIEW_MAX_TOKENS) — 한국어 리뷰 JSON(~2660 토큰) 여유값.
    # 🔴 저한도 모델(claude-3-haiku/opus = 4096)을 claude_review_model 로 쓰면 8192 가 Anthropic 400
    #    거부 → api_error 이므로 그 경우 이 값을 모델 출력 한도 이하로 낮춰야 한다.
    # Output-token cap for AI review (env CLAUDE_REVIEW_MAX_TOKENS); lower it for low-output-limit models.
    claude_review_max_tokens: int = Field(default=8192, ge=1)
    # 운영 opt-out — Anthropic prompt caching (5분 ephemeral) 비활성화 (default-on)
    # Operational opt-out — disables Anthropic prompt caching (default-on, 5-min ephemeral)
    disable_prompt_cache: bool = False
    api_key: str = ""  # 빈 문자열이면 인증 건너뜀 (단, fail-closed 기본 — api_auth_disabled 참조)
    # REST API 무인증 명시 opt-out — API_KEY 미설정 시 기본은 fail-closed(503). 로컬 개발에서만
    # API_AUTH_DISABLED=1 로 무인증 통과 허용 (오설정으로 인한 cross-tenant 노출 방지).
    # Explicit opt-out for unauthenticated REST API — when API_KEY is unset the default is fail-closed
    # (503). Only local dev may set API_AUTH_DISABLED=1 to allow keyless access (prevents accidental
    # cross-tenant exposure from misconfiguration, e.g. http/empty APP_BASE_URL in production).
    api_auth_disabled: bool = False
    internal_cron_api_key: str = ""  # 내부 cron 엔드포인트 전용 키 (admin api_key와 분리)
    # Internal cron endpoint key — separate from admin api_key
    github_client_id: str = ""
    github_client_secret: str = ""
    # 🔴 쓸 수 있는 기본값이 없다 — 없거나(기본 "") 비었거나 32자 미만이면 어느 환경에서도 기동하지 않는다.
    #    공개된 기본 문자열로 세션 쿠키에 서명한 채 뜨는 경로를 닫는다(회고 원장 L18 P2-38 · 사용자 결정 11-15).
    #    `BaseSettings` 는 기본값도 검증한다(`validate_default` 기본 True) — 그 설정이 바뀌어도 «없음» 이 빈 시크릿으로
    #    뜨지 않게 필드에 명시한다. 생성: openssl rand -hex 32
    # No usable default: missing (""), empty or < 32 chars refuses to start everywhere. BaseSettings already
    # validates defaults; the field states it so a model_config change cannot let a missing value boot empty.
    session_secret: str = Field(default="", validate_default=True)
    app_base_url: str = ""  # Railway 등 리버스 프록시 환경에서 HTTPS redirect_uri 강제 지정
    # 명시 환경 신호 — "production" 이면 APP_BASE_URL 과 무관하게 프로덕션 하드닝 강제.
    # 미설정 시 기존 HTTPS 휴리스틱으로 판정(하위 호환). is_production 프로퍼티 참조.
    # Explicit environment signal — "production" forces prod hardening regardless of APP_BASE_URL.
    # When unset, falls back to the HTTPS heuristic (backward compatible). See is_production.
    environment: str = ""
    # GitHub OAuth 토큰 Fernet 암호화 키 (없으면 평문 저장 — 운영환경 필수 설정)
    # 생성: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    token_encryption_key: str = ""
    # 강한 모드 (Phase 2): True 면 prod (HTTPS) 환경에서 token_encryption_key 미설정 시
    # lifespan startup 차단. False(기본) 는 backwards compatible warning 만 출력.
    # Strict mode (Phase 2): when True, refuses to start in prod (HTTPS) without
    # a token_encryption_key. Defaults to False for backwards-compatible warnings.
    strict_token_encryption: bool = False
    # STRICT_MIGRATION (P1-② 2026-06-29 감사): True 면 lifespan DB 마이그레이션 실패/timeout 시
    # 앱 기동 차단(fail-fast). 기본 False = 기존 동작(로그 후 "starting app anyway").
    # Railway 는 pre-deploy `alembic upgrade head` 가 1차 게이트라 무해하나, 온프레미스/비-Railway
    # prod 는 lifespan 이 유일 게이트이므로 명시 opt-in 으로 fail-fast.
    # STRICT_MIGRATION: when True, abort startup if the lifespan DB migration fails/times out.
    # Default False keeps the legacy "start anyway" behavior (Railway pre-deploy is the primary gate).
    strict_migration: bool = False
    n8n_webhook_secret: str = ""  # n8n 전송 HMAC 서명 시크릿 (빈 문자열이면 서명 생략)
    # n8n issue 릴레이에 GitHub repo 토큰 포함 여부 — 명시적 opt-in (default off, 자격증명 유출 차단)
    # Whether to include the GitHub repo token in the n8n issue relay — explicit opt-in (default off)
    n8n_relay_repo_token: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_pass: str = ""
    # DB 연결 설정 (온프레미스 PostgreSQL 지원)
    db_sslmode: str = ""        # "require", "verify-full" 등 (빈 문자열=미적용)
    db_force_ipv4: bool = False  # True=Railway IPv4 강제 (온프레미스에서는 False)
    # 🔴 하한 검증 (감사 data-layer-003) — <1 이 무조건 오동작인 필드만 ge=1.
    # max_overflow(-1=무제한)·pool_recycle(-1=비활성)은 -1 sentinel 이 유효해 미제약(SQLAlchemy 의미론 보존).
    # Lower-bound validation: only fields where <1 is always broken get ge=1; max_overflow/pool_recycle
    # keep the valid SQLAlchemy -1 sentinel (unlimited / disabled) so they are intentionally unconstrained.
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = 10  # -1=무제한 sentinel 허용 (미제약)
    db_pool_timeout: int = Field(default=30, ge=1)   # seconds
    db_pool_recycle: int = 1800  # seconds (-1=recycle 비활성 sentinel 허용, 미제약)
    # DB Failover 설정 (빈 문자열이면 failover 비활성)
    database_url_fallback: str = ""
    # 🔴 ge=1 — 0/음수 시 _probe_primary_loop 가 time.sleep(0) busy-loop (100% CPU) (감사 data-layer-003)
    db_failover_probe_interval: int = Field(default=30, ge=1)  # Primary 복구 확인 주기(초)
    # background 전용 DB URL — RLS role 분리 옵션 A (rls-role-separation.md Phase 2)
    # 빈 문자열이면 DATABASE_URL 팩토리 재사용 (현행 동작 보존)
    # Background-only DB URL — RLS role separation Option A (Phase 2).
    # Empty string reuses the DATABASE_URL factory (preserves current behavior).
    database_url_worker: str = ""
    # 마이그레이션 전용 DB URL (owner role) — RLS Phase 4 "두 번째 벽" (rls-role-separation.md §6)
    # alembic/env.py 가 effective_migration_url(= 이 값 or DATABASE_URL)을 sqlalchemy.url 로 사용.
    # 빈 문자열이면 DATABASE_URL 사용(현행 동작 보존). Phase 4 에서 DATABASE_URL 이
    # 비-BYPASSRLS app role 로 바뀔 때, owner 자격 마이그레이션을 위해 이 값을 설정한다.
    # Migration-only DB URL (owner role) — RLS Phase 4 "second wall" (rls-role-separation.md §6).
    # alembic/env.py uses effective_migration_url (= this or DATABASE_URL) as sqlalchemy.url.
    # Empty reuses DATABASE_URL (current behavior). Set this in Phase 4 — when DATABASE_URL
    # switches to the non-BYPASSRLS app role — so migrations still run with owner credentials.
    migration_database_url: str = ""
    # Auto-merge unknown 상태 재시도 (Phase F Quick Win) — 운영 중 튜닝용
    merge_unknown_retry_limit: int = 3        # 기본 3회
    merge_unknown_retry_delay: float = 3.0    # 기본 3초 간격 (총 최대 9초)
    # 자기 분석 무한 루프 킬 스위치 — True 시 모든 webhook 분석 skip (Phase 9)
    # Kill-switch to disable self-analysis entirely — skips all webhook pipeline (Phase 9)
    scamanager_self_analysis_disabled: bool = False
    # Cycle 79 PR 2 — SaaS admin allow-list (CSV email 형식)
    # 빈 문자열 = admin 영역 비활성 (모든 admin 엔드포인트 503 반환)
    # 명시 = ',' 분리 email allow-list — `current_user.email in saas_admin_emails`
    # Cycle 79 PR 2 — SaaS admin allow-list (CSV email format)
    # Empty = admin area disabled (all admin endpoints return 503)
    # Set = comma-separated email allow-list — `current_user.email in saas_admin_emails`
    saas_admin_emails: str = ""
    # Phase 12: CI-aware Auto Merge 재시도 설정
    # Phase 12: CI-aware Auto Merge retry configuration
    # False 시 레거시 단일 시도 동작 / False falls back to legacy single-attempt behavior
    merge_retry_enabled: bool = True
    # 큐 행당 최대 재시도 횟수 (>= 1 — 0·음수 시 재시도 즉시 terminal)
    # Maximum retry attempts per queue row (>= 1 — 0/negative makes retries immediately terminal)
    merge_retry_max_attempts: int = Field(default=30, ge=1)
    # 큐 행 만료 시간 (시간, >= 1 — 0 시 즉시 만료)
    # Queue row expiry time in hours (>= 1 — 0 expires instantly)
    merge_retry_max_age_hours: int = Field(default=24, ge=1)
    # 첫 재시도 백오프 (초, >= 1 — 0·음수 시 백오프 소멸)
    # Initial retry backoff in seconds (>= 1 — 0/negative removes backoff)
    merge_retry_initial_backoff_seconds: int = Field(default=60, ge=1)
    # 최대 백오프 (초, >= 1, initial 이상 — model_validator 로 경계 강제)
    # Maximum retry backoff in seconds (>= 1, >= initial — enforced by model_validator)
    merge_retry_max_backoff_seconds: int = Field(default=600, ge=1)
    # check_suite 웹훅 활성화 / Enable check_suite webhook
    merge_retry_check_suite_webhook_enabled: bool = True
    # cron sweep 1회 처리 최대 행 수 (>= 1 — 0 시 sweep 무처리)
    # Max rows per cron sweep (>= 1 — 0 processes nothing)
    merge_retry_worker_batch_size: int = Field(default=50, ge=1)

    # Phase 1 PR-1a (사이클 84 — 다국어 지원 i18n 인프라)
    # 다국어 지원 (영어/한국어/일본어) — 5 환경변수 + I18N_DISABLED kill-switch
    # Phase 1 PR-1a (Cycle 84 — i18n infrastructure for multilingual support)
    # Multilingual support (English/Korean/Japanese) — 5 env vars + I18N_DISABLED kill-switch
    default_locale: str = "en"
    # 신규 사용자 기본 언어 (User.preferred_language 초기값 — alembic 0030 페어)
    # Default locale for new users (initial value for User.preferred_language — alembic 0030 pair)

    supported_locales: str = "en,ko,ja"
    # 지원 언어 목록 (쉼표 구분, 공백 제거 의무 — field_validator 정규화)
    # Supported language codes (comma-separated, whitespace stripped — field_validator normalized)

    locale_fallback: str = "en"
    # 모든 감지 실패 시 극한 fallback (번역 파일 미존재 / 미지원 locale 등)
    # Ultimate fallback when all detection fails (missing translation file / unsupported locale)

    i18n_translations_dir: str = "src/i18n/translations"
    # Babel + Jinja2 i18n 번역 파일 위치 (상대 또는 절대 경로)
    # Path to Babel + Jinja2 i18n translation files (relative or absolute)

    i18n_disabled: bool = False
    # i18n 기능 kill-switch — `I18N_DISABLED=1` 시 LocaleMiddleware skip + 영문 hardcoded fallback
    # i18n feature kill-switch — `I18N_DISABLED=1` skips LocaleMiddleware + English hardcoded fallback
    # 운영 사고 시 즉각 비활성 default — 사이클 78 NEW-P0-2 패턴 페어 (`is_disabled("I18N")`)
    # Operational incident response — pairs with Cycle 78 NEW-P0-2 pattern (`is_disabled("I18N")`)

    scheduler_disabled: bool = False
    # 인앱 주기 작업 스케줄러 kill-switch — `SCHEDULER_DISABLED=1` 시 5종 job 미기동
    # (retry-pending-merges·sweep-orphans·trend·retention-sweep·weekly-reports).
    # 🔴 스케줄러는 **운영(is_production)에서만** 기동한다 — 비운영에서는 이 값과 무관하게 미기동.
    # In-app periodic scheduler kill-switch; the scheduler only starts in production anyway.
    # 배경: railway.toml `[[deploy.cronJobs]]` 가 Railway 스키마에 없는 키라 5종이 한 번도 실행되지
    # 않았다(2026-07-19 P0) → 인앱 스케줄러로 대체. 상세: src/scheduler.py
    # Context: the railway.toml cron blocks were an unrecognized key and never ran (2026-07-19 P0).

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}

    @staticmethod
    def _normalize_pg_url(v: str) -> str:
        """맨 스킴(postgres:// · postgresql://) → postgresql+psycopg2:// 고정 + Supabase SSL 자동 추가."""
        # 🔴 드라이버를 URL 에 박는다 — SQLAlchemy 2.1 은 맨 `postgresql://` 의 기본 DBAPI 를
        # psycopg2 에서 psycopg(v3)로 바꿨고, requirements 가 설치하는 것은 psycopg2 뿐이다.
        # 맨 스킴을 두면 SQLAlchemy bump 하나로 앱과 pre-deploy `alembic upgrade head` 가
        # `ModuleNotFoundError: psycopg` 로 연결 불능이 된다. 드라이버를 이미 적은 URL
        # (`+psycopg`·`+asyncpg` …)은 운영자의 명시 선택이라 건드리지 않는다 — 접두만 본다.
        # Pin the driver: SQLAlchemy 2.1 made psycopg (v3) the default DBAPI for a bare
        # postgresql:// URL, but requirements install psycopg2 only. A URL that already names
        # a driver is an explicit choice and is left alone; only the scheme prefix is examined.
        for bare in ("postgres://", "postgresql://"):
            if v.startswith(bare):
                v = "postgresql+psycopg2://" + v[len(bare):]
                break
        # Supabase 호스트는 SSL 필수 — direct(db.<ref>.supabase.co) + pooler(aws-N.pooler.supabase.com).
        # 전체 URL substring 대신 hostname 을 파싱해 .supabase.co/.supabase.com 으로 endswith 판정 —
        # credential/path/query 에 'supabase.com' 이 섞인 비-Supabase URL 의 SSL 오강제(false-positive)와
        # 'evil-supabase.com' 류 유사 도메인을 배제. pooler(.com) 누락 회귀도 함께 차단(2026-06-15 맥락).
        # sslmode 존재 판정은 query param 기준(password 내 'sslmode' 문자열 false-negative 방지),
        # append 는 기존 query 유무로 separator 선택(? vs &)해 '?...?' query 손상 방지. urlunparse
        # 전체 재구성은 round-trip 재인코딩 위험이 있어 append-only 유지(정책 16 — URL 원형 보존).
        # 유일한 예외 = 값이 빈 sslmode 토큰 절삭(`_drop_blank_sslmode`) — 나머지 바이트는 그대로.
        # Host-parse for SSL targeting; sslmode checked per query-param; append uses ?/& by existing query.
        # The only non-append edit is cutting blank sslmode tokens; every other byte is kept.
        parsed = urlparse(v)
        host = parsed.hostname or ''
        is_supabase = host.endswith('.supabase.co') or host.endswith('.supabase.com')
        if is_supabase and 'sslmode' not in parse_qs(parsed.query):
            v = _drop_blank_sslmode(v)
            v += _query_separator(v) + 'sslmode=require'
        return v

    @field_validator("claude_review_model", "claude_insight_model", "claude_call_effort", mode="before")
    @classmethod
    def _blank_model_falls_back_to_default(cls, v, info):
        """빈 환경변수를 **미설정**으로 취급한다 — 빈 값이 기본값을 덮지 않게.

        🔴 실측 사고 (2026-08-05, 라이브 호출로만 발견): `.env` 의 `CLAUDE_REVIEW_MODEL=`
        (값 없음)이 기본값 `claude-sonnet-5` 를 **빈 문자열로 덮어써**, 모든 AI 리뷰가
        `400 model: String should have at least 1 character` 로 죽고 `api_error` 로
        기록됐다. pydantic-settings 는 `""` 도 **제공된 값**으로 보기 때문이다.

        🔴 이 클래스가 위험한 이유: 변수를 "비워 두는 것" 은 사람에게 *미설정* 으로
        읽히지만 기계에는 *빈 문자열 설정* 이다. 단위 테스트는 env 를 안 읽으니 초록이고,
        고장은 **실 API 호출에서만** 드러난다.
        A blank env var reads as "unset" to humans but is a provided empty string to
        pydantic-settings; unit tests never see it and only a live call fails.
        """
        if isinstance(v, str) and not v.strip():
            # 기본값 리터럴을 여기 복제하지 않는다 — 필드 정의에서 가져와 단일 출처 유지.
            # Read the default from the field definition instead of duplicating the literal.
            return cls.model_fields[info.field_name].default
        return v

    @field_validator("claude_review_model", "claude_insight_model")
    @classmethod
    def _model_value_has_a_known_shape(cls, v: str) -> str:
        """판 id 또는 `auto:<haiku|sonnet|opus|fable>` 만 — 모르는 계열은 기동에서 멈춘다(조용히 기본 판으로 떨어지지 않게).

        Only a model id or `auto:<line>` with a known line; an unknown line stops startup instead of silently
        falling back.
        """
        parse_model_value(v)
        return v

    @field_validator("session_secret")
    @classmethod
    def validate_session_secret(cls, v: str) -> str:
        """SESSION_SECRET 유효성 검사 — 모든 환경에서 32자 이상이어야 한다.

        Every environment needs 32+ characters; missing (""), empty or short values raise.
        """
        if len(v) < _SESSION_SECRET_MIN_LEN:
            raise ValueError(
                f"SESSION_SECRET must be at least {_SESSION_SECRET_MIN_LEN} characters long "
                f"(current: {len(v)} chars). "
                f"Generate one with: openssl rand -hex 32"
            )
        return v

    @field_validator("github_webhook_secret")
    @classmethod
    def _webhook_secret_is_not_the_placeholder(cls, v: str) -> str:
        """공개된 자리표시자면 모든 환경에서 기동하지 않는다 — 빈 값은 허용한다(리포별 비밀이 없으면 웹훅이 401).

        The published placeholder refuses to start everywhere; empty is allowed (webhooks without a
        per-repo secret then get 401).
        """
        if v.strip().lower() == _WEBHOOK_SECRET_PLACEHOLDER:
            raise ValueError(
                "GITHUB_WEBHOOK_SECRET is still the example placeholder. "
                "Leave it empty or generate one with: openssl rand -hex 32"
            )
        return v

    @property
    def is_production(self) -> bool:
        """프로덕션 하드닝(HSTS·쿠키 Secure·/docs 비노출·시작 검증) 활성 여부 — 단일 판정.

        Whether production hardening is active — single source of truth.

        🔴 명시 신호(`ENVIRONMENT=production`)가 있으면 APP_BASE_URL 오설정(http/빈값)에도 하드닝을
        **강제**한다 — 이전엔 `app_base_url.startswith("https")` 단일 휴리스틱이라 http/빈 APP_BASE_URL
        오설정 하나로 /docs 노출·쿠키 Secure 소실·HSTS 미주입이 **무성 다운그레이드**됐다(준비도 감사 #14).
        명시 신호는 하드닝을 강제만 하고 **해제하지 못한다** — `ENVIRONMENT=development` 라도 HTTPS
        배포면 prod 로 판정(secure 방향 우선). `api_auth` 의 명시 opt-out 패턴과 대칭(security.md).
        🔴 An explicit ENVIRONMENT=production forces hardening even if APP_BASE_URL is misconfigured;
        the explicit signal can only strengthen, never weaken (https deploy stays prod regardless).
        """
        if self.environment.strip().lower() == "production":
            return True
        return self.app_base_url.startswith("https")

    @field_validator("smtp_port", mode="before")
    @classmethod
    def coerce_smtp_port(cls, v: object) -> object:
        """Railway에서 SMTP_PORT=""(빈 문자열)로 설정된 경우 기본값 587로 대체."""
        if v == "" or v is None:
            return 587
        return v

    @field_validator("database_url")
    @classmethod
    def fix_postgres_url(cls, v: str) -> str:
        """DATABASE_URL 의 맨 PG 스킴을 postgresql+psycopg2:// 로 고정한다."""
        return cls._normalize_pg_url(v)

    @field_validator("database_url_fallback", "database_url_worker", "migration_database_url")
    @classmethod
    def fix_optional_pg_url(cls, v: str) -> str:
        """선택적 postgres URL 3종(fallback/worker/migration)의 맨 스킴 → postgresql+psycopg2:// 정규화.
        빈 값은 그대로 통과(미설정 = inert) — required database_url 과 달리 빈-값 가드 절을 보존한다.
        Pin bare PG schemes to postgresql+psycopg2:// for the 3 optional URLs (fallback/worker/migration).
        Empty values pass through (unset = inert), unlike the required database_url's validator.
        """
        if not v:
            return v
        return cls._normalize_pg_url(v)

    @property
    def effective_migration_url(self) -> str:
        """alembic 마이그레이션 실행에 쓸 URL — MIGRATION_DATABASE_URL 우선, 미설정 시 DATABASE_URL.

        RLS Phase 4 에서 DATABASE_URL 이 비-BYPASSRLS app role 로 전환돼도 owner 자격으로
        마이그레이션을 돌리기 위한 단일 결정점. 미설정 시 DATABASE_URL 재사용(현행 동작 보존).

        URL for running alembic migrations — prefers MIGRATION_DATABASE_URL, else DATABASE_URL.
        Single decision point so migrations keep owner credentials even after RLS Phase 4
        switches DATABASE_URL to the non-BYPASSRLS app role. Unset reuses DATABASE_URL.
        """
        return self.migration_database_url or self.database_url

    @model_validator(mode="after")
    def _validate_retry_backoff_bounds(self) -> "Settings":
        """최대 백오프는 초기 백오프 이상이어야 한다 (지수 백오프 단조성 보장).
        Max backoff must be >= initial backoff (preserves exponential backoff monotonicity).

        max < initial 이면 compute_next_retry_at 의 min(initial*2^n, max) 가 항상 max 로
        capped 되어 백오프 증가가 소멸한다 (retry_policy.py compute_next_retry_at 페어).
        If max < initial, compute_next_retry_at's min(initial*2^n, max) is always capped at max,
        so the intended growth disappears (paired with retry_policy.py compute_next_retry_at).
        """
        if self.merge_retry_max_backoff_seconds < self.merge_retry_initial_backoff_seconds:
            raise ValueError(
                "merge_retry_max_backoff_seconds "
                f"({self.merge_retry_max_backoff_seconds}) must be >= "
                "merge_retry_initial_backoff_seconds "
                f"({self.merge_retry_initial_backoff_seconds})"
            )
        return self

    # Phase 1 PR-1a — i18n 환경변수 4 field_validator (사이클 84)
    # i18n env var validators (Cycle 84)

    @field_validator("supported_locales")
    @classmethod
    def validate_supported_locales(cls, v: str) -> str:
        """SUPPORTED_LOCALES 유효성 검사 + 정규화.

        - 쉼표 구분 + 공백 제거
        - 최소 1개 언어 코드 의무
        - 각 코드 = 2~10 자 영숫자/하이픈 (ISO 639-1/BCP 47 호환)

        Validate and normalize SUPPORTED_LOCALES.
        - Comma-separated, whitespace stripped
        - At least one language code required
        - Each code = 2~10 chars alphanumeric/hyphen (ISO 639-1/BCP 47)
        """
        if not v or not v.strip():
            raise ValueError(
                "SUPPORTED_LOCALES must not be empty. "
                "Set at least one language code (e.g., 'en,ko,ja')"
            )
        langs = [lang.strip() for lang in v.split(",")]
        langs = [lang for lang in langs if lang and " " not in lang]
        if not langs:
            raise ValueError(
                "SUPPORTED_LOCALES must contain at least one non-empty language code"
            )
        for lang in langs:
            if not 2 <= len(lang) <= 10:
                raise ValueError(
                    f"Language code '{lang}' must be 2~10 characters "
                    "(e.g., 'en', 'ko', 'zh-Hans')"
                )
            if not all(c.isalnum() or c == "-" for c in lang):
                raise ValueError(
                    f"Language code '{lang}' must contain only alphanumeric "
                    "characters and hyphens"
                )
        return ",".join(langs)

    @field_validator("default_locale")
    @classmethod
    def validate_default_locale(cls, v: str) -> str:
        """DEFAULT_LOCALE 유효성 검사 + 좌우 공백 제거.

        Validate DEFAULT_LOCALE — strip and validate format.
        """
        if not v or not v.strip():
            raise ValueError(
                "DEFAULT_LOCALE must not be empty. "
                "Set a valid language code (e.g., 'en', 'ko')"
            )
        v = v.strip()
        if not 2 <= len(v) <= 10:
            raise ValueError(
                f"DEFAULT_LOCALE '{v}' must be 2~10 characters"
            )
        if not all(c.isalnum() or c == "-" for c in v):
            raise ValueError(
                f"DEFAULT_LOCALE '{v}' must contain only alphanumeric "
                "characters and hyphens"
            )
        return v

    @field_validator("locale_fallback")
    @classmethod
    def validate_locale_fallback(cls, v: str) -> str:
        """LOCALE_FALLBACK 유효성 검사 — 극한 fallback 영역 (특히 신중).

        Validate LOCALE_FALLBACK — ultimate fallback (handle with care).
        """
        if not v or not v.strip():
            raise ValueError(
                "LOCALE_FALLBACK must not be empty. "
                "Set a valid language code (e.g., 'en')"
            )
        v = v.strip()
        if not 2 <= len(v) <= 10:
            raise ValueError(
                f"LOCALE_FALLBACK '{v}' must be 2~10 characters"
            )
        if not all(c.isalnum() or c == "-" for c in v):
            raise ValueError(
                f"LOCALE_FALLBACK '{v}' must contain only alphanumeric "
                "characters and hyphens"
            )
        return v

    @model_validator(mode="after")
    def _validate_locale_membership(self) -> "Settings":
        """default_locale·locale_fallback 가 supported_locales 에 포함되는지 교차검증.

        Cross-check that default_locale and locale_fallback are members of supported_locales.

        field_validator 는 형식만 검사 → 오타 시 조용히 영어 fallback(또는 loader
        fallback 오타 시 raw 키 노출)으로 열화한다. startup 에서 fail-fast 하여 운영자
        설정 오류를 즉시 드러낸다 (api/repos.py per-repo 검증과 대칭).
        The field_validators check format only, so a typo silently degrades to English
        fallback (or raw i18n keys if LOCALE_FALLBACK itself is mistyped). Fail fast at
        startup instead, surfacing the operator config error (mirrors api/repos.py).
        """
        supported = {
            loc.strip() for loc in self.supported_locales.split(",") if loc.strip()
        }
        if self.default_locale not in supported:
            raise ValueError(
                f"DEFAULT_LOCALE '{self.default_locale}' must be one of "
                f"SUPPORTED_LOCALES {sorted(supported)}"
            )
        if self.locale_fallback not in supported:
            raise ValueError(
                f"LOCALE_FALLBACK '{self.locale_fallback}' must be one of "
                f"SUPPORTED_LOCALES {sorted(supported)}"
            )
        return self


# 🔴 민감 필드 판정 — 이름에 이 조각이 들어가면 **값을 인쇄하지 않는다** (backlog R77).
# 열거가 아니라 접미/부분 일치인 이유: 새 자격증명 필드가 늘어도 자동으로 보호되는 쪽이
# 안전 기본값이다. 반대 방향 실수(무해한 필드를 가림)는 진단이 불편해질 뿐 유출이 아니다.
# Substring hints, not an allowlist: new credential fields inherit protection by default.
_SENSITIVE_FIELD_HINTS = ("url", "secret", "token", "key", "password", "dsn", "pass", "user")


class SettingsValidationError(ValueError):
    """설정 검증 실패 — **값이 제거된** 메시지만 담는다.

    🔴 `ValueError` 를 상속하는 이유: pydantic 의 `ValidationError` 자체가 `ValueError` 하위라
    기존 호출부·테스트가 `pytest.raises(ValueError, match=...)` 계약에 의존한다. 이 래퍼가
    그 계약을 깨면 "보안 수정이 기능을 깨뜨렸다" 가 되므로 타입 호환을 유지한다.
    Subclasses ValueError so existing `pytest.raises(ValueError)` contracts keep holding.
    """


def _is_sensitive_field(loc: str) -> bool:
    """이 필드의 **값을 인쇄해도 되는가**를 판정한다.

    🔴 이름 힌트만으로는 과교정한다 — `claude_review_max_tokens` 는 `token` 을 포함하지만
    자격증명이 아니라 **개수**다(실측으로 잡힌 오탐). 그래서 **선언 타입**을 함께 본다:
    자격증명은 `str` 이고, `int`/`bool` 필드는 원리적으로 자격증명일 수 없다.
    Name hints alone over-redact (`..._max_tokens`); credentials are `str`, so non-str
    fields are never treated as sensitive.
    """
    # 🔴 모델 전체를 가리키는 loc 은 **항상 민감**이다 (Grok claim-review 가 BROKEN 으로 반증).
    #    `model_validator(mode="after")` 실패는 `loc=()` → `(root)` 인데, 그 `input` 은
    #    **모델 전체 dict** 라 형제 필드의 토큰·키가 한꺼번에 실린다. 필드 하나를 가리려다
    #    전부를 흘리는 형태였다(실측: telegram_bot_token·anthropic_api_key 동시 노출).
    if loc in ("(root)", "", "__root__"):
        return True
    field = Settings.model_fields.get(loc.split(".")[0])
    if field is not None and not _annotation_admits_str(field.annotation):
        return False
    return any(hint in loc.lower() for hint in _SENSITIVE_FIELD_HINTS)


def _annotation_admits_str(annotation) -> bool:
    """`str` 를 담을 수 있는 타입인가 — `str | None`·`Optional[str]` 포함.

    🔴 `annotation is str` 만 보면 Optional 로 선언된 자격증명이 전부 비민감으로 빠져나간다
    (Grok 지적). 자격증명은 문자열이므로 **문자열을 담을 수 있으면** 민감 후보로 본다.
    """
    if annotation is str:
        return True
    return str in get_args(annotation)


# URL 계열 — 자격증명만 가리고 나머지는 보여준다(진단 가능성 보존).
# Opaque secrets — 값 대신 길이만. 빈 값 오설정과 오타를 구분하게 해 준다.
_URL_FIELD_HINTS = ("url", "dsn")


def _render_error_value(loc: str, value) -> str:
    """검증 실패 메시지에 실을 **입력 표현**을 만든다.

    🔴 **왜 통째로 지우지 않는가 (사용자 지시 2026-08-10)**: 1차 설계는 민감 필드의 값을
    전부 지웠는데, 그러면 `database_url` 이 *왜* 틀렸는지(호스트 오타·포트·스킴) 알 수 없어
    운영자가 손댈 곳을 못 찾는다. 기동 실패 메시지가 쓸모없으면 그 자체가 품질 문제다.

    | 종류 | 표현 | 근거 |
    |---|---|---|
    | URL 계열 | `_redact` 로 **자격증명만** 마스킹 | R77 트리거인 `[::1:5432`(닫히지 않은 대괄호)가 눈에 보인다 |
    | 불투명 시크릿 | `(길이 N자)` | 빈 값 vs 오타 구분은 되되 값은 안 샌다 |
    | 그 외 | 값 그대로 | 자격증명이 아니면 가릴 이유가 없다 |

    🔴 마스킹 로직은 `logging_config._redact` 를 **재사용**한다 — 같은 정규식을 두 곳에 두면
    한쪽만 하드닝되는 drift 가 난다(이 리포가 반복해 온 형태). `logging_config` 는 stdlib 만
    import 하므로 순환이 없다(실측).
    Keep URLs diagnostic by masking only the credential; the startup error must stay actionable.
    """
    if not _is_sensitive_field(loc):
        return f"{value!r}"
    text = value if isinstance(value, str) else str(value)
    if any(hint in loc.lower() for hint in _URL_FIELD_HINTS):
        return _redact(text)
    return f"(길이 {len(text)}자 — 값은 인쇄하지 않습니다)"


def _sanitize_validation_error(exc: ValidationError) -> str:
    """`ValidationError` 를 **값 없는** 메시지로 바꾼다 (민감 필드 한정).

    🔴 **왜 validator 가 아니라 여기인가 (2026-08-10 실측)**: validator 에서 값 없는 메시지로
    `raise` 해도 pydantic v2 는 그 메시지 **뒤에** `input_value=...` 를 무조건 덧붙인다.
    즉 메시지를 아무리 깨끗하게 써도 값은 남는다. 통제 지점은 **생성 지점**뿐이다.

    무해한 필드의 입력값은 **남긴다** — 전부 지우면 운영자가 설정 오류를 못 고친다(과교정).
    pydantic appends input_value regardless of the validator's message, so the only control
    point is the construction site; non-sensitive inputs are kept for diagnosability.
    """
    lines = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ())) or "(root)"
        msg = err.get("msg", "")
        if _is_sensitive_field(loc) and not isinstance(err.get("input"), Mapping):
            lines.append(f"  {loc}: {msg} (입력: {_render_error_value(loc, err.get('input'))})")
        else:
            value = err.get("input")
            # 🔴 매핑이면 모델 전체 dump 다 — loc 판정과 **독립**인 2중 방어.
            #    한쪽만 두면 새 검증자가 다른 loc 으로 같은 dump 를 만들 수 있다.
            if isinstance(value, Mapping):
                lines.append(f"  {loc}: {msg} (모델 전체 입력이라 값은 인쇄하지 않습니다)")
            else:
                lines.append(f"  {loc}: {msg} (입력: {_render_error_value(loc, value)})")
    return "설정 검증 실패 — 아래 항목을 확인하세요:\n" + "\n".join(lines)


def build_settings(**overrides) -> Settings:
    """`Settings` 를 만들되, 검증 실패 시 **자격증명 없는** 오류로 바꿔 던진다.

    🔴 `from None` 은 필수다 — `from exc` 로 체인하면 원본 `ValidationError` 가 트레이스백에
    **다시 인쇄돼** 그대로 유출된다(실측 확인). 회귀 가드가 traceback 전문을 검사한다.
    🔴 이 축은 로그 필터로 막을 수 없다 — 모듈 import 시점이라 `configure_logging()` 보다
    먼저이고 애초에 `LogRecord` 가 만들어지지 않는다(R8 이 닫은 excepthook 축과 다른 축).
    Must use `from None`: chaining re-prints the original error (and its values) in the traceback.
    """
    try:
        return Settings(**overrides)
    except ValidationError as exc:
        raise SettingsValidationError(_sanitize_validation_error(exc)) from None


settings = build_settings()
