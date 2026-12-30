"""HTTP client lifespan singleton — 신뢰 API 전용.

허용 도메인: api.github.com, api.telegram.org, backboard.railway.app.
외부 untrusted webhook (Discord / Slack / 사용자 정의 / n8n) 은
src/notifier/_http.py::build_safe_client() 를 사용해야 한다 (SSRF 방어).

FastAPI lifespan 에서 `init_http_client()` 로 초기화되고 `close_http_client()`
로 정리된다. BackgroundTasks 에서도 접근 가능하도록 모듈 전역 변수를 사용
(request.app.state 경로는 background 실행 시 없을 수 있음).

용도 구분:
- **내부 신뢰 API** (GitHub/Telegram/Railway): 본 모듈의 `get_http_client()`
  사용 (connection pooling, 매 요청 재사용)
- **외부 untrusted webhook** (n8n/discord/slack/custom): `src/notifier/_http.py`
  의 `build_safe_client()` 사용 (SSRF 방어, `follow_redirects=False`, 매
  호출 신규)
"""
from __future__ import annotations

import logging

import httpx

from src.constants import HTTP_CLIENT_TIMEOUT

logger = logging.getLogger(__name__)

# 🔴 httpx 예외 28종 중 **7종은 `HTTPError` 밖**이다 (실측):
#   InvalidURL · CookieConflict · StreamError(+ StreamClosed/StreamConsumed/
#   RequestNotRead/ResponseNotRead 4종이 그 하위).
#   그래서 `except httpx.HTTPError` 만 쓰면 그 7종이 그대로 빠져나간다 — 발신 경로에서는
#   ASGI 밖까지 탈출해 uvicorn 이 트레이스백 전문을 찍는다(#1489).
#   좁은 catch 를 쓰는 지점이 3곳이라 여기서 한 번만 정의한다 — 같은 드리프트 재발 방지.
# 7 of httpx's 28 exception classes sit OUTSIDE HTTPError (measured); catching only
#   HTTPError lets them escape to the ASGI layer, where uvicorn logs a full traceback.
# 🔴 **이 튜플을 anthropic/openai 호출부에 옮겨 붙이지 마라.** 그쪽은 `httpx` 가 아니라
#   별개 패키지 `httpx2` 를 쓴다 — 두 벌의 예외는 이름만 같고 서로 다른 타입이다
#   (공유 이름 28종 전부 `is` False, 실측). SDK 는 전송 오류를 자기 타입으로 감싸고
#   호출부 4곳이 전부 `except Exception` 이라 지금은 무해하다. 좁히려면 먼저
#   tests/unit/shared/test_httpx_dual_install_guard.py 의 docstring 을 읽어라 (#1501).
# Do not copy this tuple onto an anthropic/openai call site: those use httpx2, whose
#   exception classes are distinct types from httpx's despite sharing names.
HTTPX_SEND_ERRORS = (
    httpx.HTTPError,
    httpx.InvalidURL,
    httpx.StreamError,
    httpx.CookieConflict,
)


def is_unanswered(exc: BaseException) -> bool:
    """상대가 답하지 않은 오류인가 — 연결 · 시간 초과 · 5xx · 429. 거절(그 밖의 4xx)과 잘못된 주소는 아니다.
    Did the other side fail to answer? Connection errors, timeouts, 5xx and 429; a refusal or a bad URL is not."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return isinstance(exc, httpx.RequestError)


def failure_reason(exc: BaseException) -> str:
    """로그 · 알림 · DB 에 남길 실패 까닭 — 예외 종류와, 답이 왔으면 상태 코드. 문구는 싣지 않는다: httpx 는 깨진 헤더 값(토큰)과 URL 을 문구에 넣는다.
    The failure as recorded in logs, notifications and the database: the exception type, plus the status if one came
    back. Never the message, in which httpx may put a malformed header value (the token) or the URL."""
    name = type(exc).__name__
    return f"{name} {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else name


# Phase 2 — 명시적 connection pool 한도 (httpx 기본값 100/20 보다 여유)
# Phase 2 — explicit connection-pool limits (more headroom than httpx default 100/20)
# 폭주 시나리오 (monorepo check_suite 50개 동시 + 알림 6채널 fan-out + retry queue):
# - max_connections: 200 (peak 동시 호출 + Railway single instance)
# - max_keepalive_connections: 50 (warm pool 비율 1/4)
# - keepalive_expiry: 30초 (DNS rebinding 회피 + Railway IPv6 환경 호환)
# 14-에이전트 감사에서 식별된 R3-A concurrency / R3-B performance 권고.
_HTTP_LIMITS = httpx.Limits(
    max_connections=200,
    max_keepalive_connections=50,
    keepalive_expiry=30.0,
)

# 지연 생성되는 싱글톤 캐시 슬롯이라 상수가 아니다 (get_http_client 가 최초 호출 시 대입).
# Lazily-created singleton cache slot, not a constant (get_http_client assigns it on first call).
_client: httpx.AsyncClient | None = None  # pylint: disable=invalid-name


async def init_http_client() -> None:
    """FastAPI lifespan startup 에서 호출 — 전역 httpx.AsyncClient 생성."""
    global _client  # pylint: disable=global-statement
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=HTTP_CLIENT_TIMEOUT,
            limits=_HTTP_LIMITS,
        )
        logger.info(
            "HTTP client initialized (singleton, max_conn=%d, keepalive=%d)",
            _HTTP_LIMITS.max_connections, _HTTP_LIMITS.max_keepalive_connections,
        )


async def close_http_client() -> None:
    """FastAPI lifespan shutdown 에서 호출 — 전역 client 정리."""
    global _client  # pylint: disable=global-statement
    if _client is not None and not _client.is_closed:
        await _client.aclose()
        logger.info("HTTP client closed")
    _client = None


def get_http_client() -> httpx.AsyncClient:
    """현재 전역 httpx.AsyncClient 반환 — lifespan 외부 호출 시 RuntimeError."""
    if _client is None or _client.is_closed:
        raise RuntimeError(
            "HTTP client not initialized — lifespan 이 init_http_client() 를 호출해야 합니다."
        )
    return _client
