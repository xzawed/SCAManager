"""브라우저 화면 요청의 404·403·5xx 는 오류 «화면» — API·비브라우저 요청은 기본 응답 그대로.

Browser page requests get an error page for 404/403/5xx; everything else keeps the default response.

없는 리포·분석 주소(삭제된 리포 · 알림 속 옛 링크 · 남의 리포)로 가면 브라우저에
`{"detail": "..."}` 원문이 보였다(2026-10-16 렌더링 검수). 사용자 결정 = «브라우저 요청만».
🔴 hx-boost 링크 클릭(XHR, `Accept: */*`)은 여기 해당하지 않는다 — htmx 는 4xx 를 교체하지 않는다.
"""
from __future__ import annotations

import logging

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import PlainTextResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.auth.session import get_current_user
from src.ui._helpers import get_locale, templates

logger = logging.getLogger(__name__)

# 5xx 와 함께 오류 «화면» 으로 그리는 상태 — 그 밖(401·405·422)은 기본 처리기가 맡는다.
# Rendered as an error page along with 5xx; the default handler keeps every other status.
_PAGE_STATUSES = frozenset({403, 404})
# 화면이 아닌 경로 — 브라우저가 직접 열어도 JSON 계약을 지킨다.
# Non-page paths keep their JSON contract even when a browser opens them.
_NON_PAGE_PREFIXES = ("/api/", "/webhooks/", "/static/", "/health", "/internal/", "/auth/", "/mcp")


def wants_error_page(request: Request) -> bool:
    """GET · 화면 경로 · `Accept` 의 미디어 타입 목록에 `text/html` 이 «있을» 때만 True.

    True only for a GET to a page path whose Accept header lists the text/html media type.
    """
    if request.method != "GET" or request.url.path.startswith(_NON_PAGE_PREFIXES):
        return False
    accept = request.headers.get("accept", "")
    media_types = {part.split(";", 1)[0].strip().lower() for part in accept.split(",")}
    return "text/html" in media_types


def _render(request: Request, status_code: int, user=None, headers=None):
    return templates.TemplateResponse(
        request,
        "error.html",
        {"current_user": user, "locale": get_locale(request), "status_code": status_code},
        status_code=status_code,
        headers=headers,
    )


def server_error_response(request: Request):
    """처리되지 않은 예외의 응답 — 화면 요청이면 `error.html`, 아니면(그리다 실패해도) 기본 글자 응답.

    DB 장애로 난 오류일 수 있어 사용자를 다시 조회하지 않는다 — 비로그인 nav 로 그린다.
    Response for an unhandled exception: `error.html` for a page request, otherwise (or if rendering fails) the
    default plain text. The user is not looked up again, since the database may be what failed.
    """
    if wants_error_page(request):
        try:
            return _render(request, 500)
        except Exception:  # pylint: disable=broad-exception-caught
            logger.warning("error page: rendering failed", exc_info=True)
    return PlainTextResponse("Internal Server Error", status_code=500)


async def html_aware_http_exception_handler(request: Request, exc: StarletteHTTPException):
    """404·403·5xx 화면 요청 → `error.html`(상태 코드 유지). 나머지 → FastAPI 기본 JSON."""
    server_error = exc.status_code >= 500
    if not (server_error or exc.status_code in _PAGE_STATUSES) or not wants_error_page(request):
        return await http_exception_handler(request, exc)
    if server_error:
        return _render(request, exc.status_code, headers=getattr(exc, "headers", None))
    try:
        # 세션 조회는 동기 DB — 루프 밖에서. / Session lookup is sync DB work; keep it off the loop.
        user = await run_in_threadpool(get_current_user, request)
    except Exception:  # pylint: disable=broad-exception-caught
        # 오류 화면을 그리다 또 실패하면 안 된다 — 비로그인 nav 로 그린다.
        # Rendering the error page must not fail again; fall back to the anonymous nav.
        logger.warning("error page: current user lookup failed", exc_info=True)
        user = None
    return _render(request, exc.status_code, user, getattr(exc, "headers", None))
