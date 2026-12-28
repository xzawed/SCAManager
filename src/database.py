"""SQLAlchemy engine, session factory, and DB failover logic."""
import concurrent.futures
import logging
import socket
import threading
import time
from urllib.parse import urlparse, parse_qs

from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker, DeclarativeBase, Session
from src.config import settings
from src.shared.alembic_dialect import is_postgresql
from src.shared.rls_context import get_rls_user_id

logger = logging.getLogger(__name__)

# DB liveness probe — 가장 가벼운 쿼리, 4곳에서 사용
_HEALTH_QUERY = text("SELECT 1")


def _ipv4_connect_args(url: str) -> dict:
    """Railway 컨테이너의 기본 IPv6 아웃바운드 미사용(Outbound IPv6 = service별 opt-in·기본 비활성) 대응.
    Python socket으로 IPv4 주소를 조회한 뒤 psycopg2 hostaddr에 전달.
    libpq는 hostaddr로 직접 TCP 연결하고, SSL 인증서는 host(hostname)로 검증.
    SQLite는 hostaddr를 지원하지 않으므로 건너뜀.
    DNS 조회 hang 방지: executor.shutdown(wait=False)로 스레드 완료 대기 없이 반환.

    Handles IPv6 outbound being unavailable by default in Railway containers (outbound IPv6 is opt-in).
    Resolves the hostname to an IPv4 address via Python socket, then passes it as
    psycopg2 hostaddr. libpq connects directly via hostaddr while validating the SSL
    certificate against host (hostname). Skipped for SQLite (no hostaddr support).
    DNS hang prevention: returns without waiting for thread via executor.shutdown(wait=False).
    """
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        if not hostname:  # SQLite (hostname이 None인 경우)
            return {}
        port = parsed.port or 5432
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(socket.getaddrinfo, hostname, port, socket.AF_INET)
            infos = future.result(timeout=3)
        except (concurrent.futures.TimeoutError, socket.gaierror, OSError):  # nosec B110
            return {}
        finally:
            executor.shutdown(wait=False)  # DNS 스레드 완료 대기 없이 즉시 반환
        if infos:
            return {"hostaddr": infos[0][4][0]}
    except (OSError, ValueError):  # nosec B110
        pass
    return {}


def _build_connect_args(url: str) -> dict:
    """환경변수 기반 연결 인수를 구성한다.
    - db_force_ipv4=True: Railway IPv4 강제 (Supabase/Railway 환경)
    - db_sslmode: SSL 모드 명시 설정 (온프레미스 PostgreSQL 등)
    - URL query에 sslmode가 이미 포함된 경우 connect_args에 중복 설정하지 않음
    - options: 세션 TimeZone 을 UTC 로 고정 (URL 의 options 가 있으면 **이어 붙인다**)
    SQLite URL은 어느 것도 미적용.

    Builds connection arguments from environment variables.
    - db_force_ipv4=True: Force IPv4 on Railway/Supabase environments.
    - db_sslmode: Explicit SSL mode for on-premises PostgreSQL etc.
    - Skips adding sslmode to connect_args if the URL query already contains it.
    - options: pins the session TimeZone to UTC, appended to any URL-provided options.
    SQLite URLs: none of these are applied.
    """
    args: dict = {}
    parsed = urlparse(url)
    if not parsed.hostname:  # SQLite
        return args
    if settings.db_force_ipv4:
        args.update(_ipv4_connect_args(url))
    # URL query에 sslmode가 없을 때만 전역 설정 적용 (Supabase URL 중복 방지)
    query = parse_qs(parsed.query)
    url_sslmode = query.get("sslmode")
    if settings.db_sslmode and not url_sslmode:
        args["sslmode"] = settings.db_sslmode
    # 🔴 세션 TimeZone 을 UTC 로 고정한다 — 값을 바꾸는 게 아니라 **해석의 기준**을 고정한다.
    #    이 저장소의 DateTime 컬럼은 **거의 전부** naive(`TIMESTAMP WITHOUT TIME ZONE`)이고
    #    (예외 1개 = `User.telegram_otp_expires_at`, `user.py:36` 은 timestamptz),
    #    모델 default 18곳(`default=` 15 + `onupdate=` 3)은 aware `datetime.now(timezone.utc)` 를
    #    그 naive 컬럼에 넣는다. psycopg2 는 aware 값을 timestamptz 로 보내고 PostgreSQL 은
    #    `timestamp` 로 캐스팅할 때 세션 TimeZone 을 쓴다 — 세션이 UTC 가 아니면 저장값이
    #    오프셋만큼 이동하고, 그 뒤의 naive 비교(윈도우 경계·만료·보존 sweep)가 전부 어긋난다.
    #    실측(DB 기본 TimeZone=Asia/Seoul): UTC 정오가 `21:00:00` 으로 9시간 이동해 저장됐다.
    #    18개 default 를 naive 로 바꾸는 안 대신 이쪽을 택한 이유: 기존 행의 의미가 바뀌지
    #    않는다(마이그레이션 불필요). 다만 **과거에 비-UTC 세션으로 쓰인 행은 복구되지 않는다.**
    #
    # 🔴 URL 의 `options` 를 **덮어쓰지도, 그것 때문에 포기하지도 않는다 — 이어 붙인다.**
    #    libpq 의 `options` 는 문자열 하나뿐이고 connect_args 가 URL/DSN 값을 **대체**한다.
    #    그래서 `sslmode` 규칙(URL 에 있으면 손대지 않는다)을 그대로 가져오면,
    #    `?options=-c statement_timeout=5000` 을 쓴 운영자는 timeout 은 얻고 **타임존 핀은
    #    조용히 잃는다**(Grok claim-review `01a02a03` 적발 — 초판이 그 동작이었고 테스트가
    #    그것을 정답으로 못박고 있었다). 두 값을 합치되 `timezone` 을 **뒤에** 둔다:
    #    같은 GUC 가 반복되면 마지막이 이기므로, URL 이 `-c timezone=Asia/Seoul` 을 주더라도
    #    데이터 정합(UTC)이 최종값이 된다.
    # libpq has a single `options` string and connect_args REPLACE the DSN value, so skipping on
    # a URL-provided `options` would silently drop the pin. Merge instead, timezone last: the
    # last occurrence of a GUC wins, so data integrity is not negotiable by URL.
    url_options = (query.get("options") or [""])[0]
    args["options"] = f"{url_options} -c timezone=utc".strip()
    return args


class Base(DeclarativeBase):  # pylint: disable=too-few-public-methods
    """SQLAlchemy declarative base for all ORM models."""


class FailoverSessionFactory:  # pylint: disable=too-many-instance-attributes
    """Primary DB 장애 시 Fallback DB로 자동 전환하는 세션 팩토리.

    SessionLocal = FailoverSessionFactory(primary_url, fallback_url)
    with SessionLocal() as db:  # 기존 코드와 동일하게 동작
        ...

    fallback_url이 None이면 단일 엔진 모드로 동작 (기존과 동일).

    Session factory that automatically fails over to a fallback DB on primary failure.

    SessionLocal = FailoverSessionFactory(primary_url, fallback_url)
    with SessionLocal() as db:  # works identically to existing code
        ...

    If fallback_url is None, operates in single-engine mode (identical to the original).
    """

    def __init__(self, primary_url, fallback_url: str | None = None):
        self._primary_url = primary_url if isinstance(primary_url, str) else None
        self._fallback_url = fallback_url
        self._lock = threading.Lock()
        self._active = "primary"
        self._probe_thread: threading.Thread | None = None

        # primary_url은 URL 문자열 또는 이미 생성된 Engine 객체 모두 허용
        if isinstance(primary_url, str):
            self._primary_engine = self._create_engine(primary_url)
        else:
            self._primary_engine = primary_url  # Engine 객체 직접 사용 (테스트용)

        self._fallback_engine = (
            self._create_engine(fallback_url) if fallback_url else None
        )

        # Primary/Fallback 각각 독립적인 sessionmaker 유지
        self._primary_maker = sessionmaker(
            autocommit=False, autoflush=False, bind=self._primary_engine
        )
        self._fallback_maker = (
            sessionmaker(autocommit=False, autoflush=False, bind=self._fallback_engine)
            if self._fallback_engine is not None else None
        )

        if self._fallback_engine is not None:
            self._start_probe_thread()

    def _create_engine(self, url: str):
        """URL에 맞는 SQLAlchemy 엔진을 생성한다."""
        is_pg = url.startswith("postgresql")
        kwargs: dict = {"connect_args": _build_connect_args(url)}
        if is_pg:
            kwargs.update({
                "pool_size": settings.db_pool_size,
                "max_overflow": settings.db_max_overflow,
                "pool_timeout": settings.db_pool_timeout,
                "pool_recycle": settings.db_pool_recycle,
                "pool_pre_ping": True,
            })
        return create_engine(url, **kwargs)

    def _start_probe_thread(self) -> None:
        """Primary 복구 감지용 daemon 스레드를 시작한다.
        Starts a daemon thread that monitors primary DB recovery."""
        self._probe_thread = threading.Thread(
            target=self._probe_primary_loop, daemon=True, name="db-failover-probe"
        )
        self._probe_thread.start()

    def _switch_to(self, target: str) -> None:
        """활성 maker를 전환한다. 호출 전 self._lock 획득 필요.
        Switches the active session maker. Caller must hold self._lock."""
        self._active = target
        logger.warning("DB failover: switched to %s", target)

    def _current_maker(self):
        """현재 활성 maker를 반환한다.
        Returns the currently active session maker."""
        if self._active == "fallback" and self._fallback_maker is not None:
            return self._fallback_maker
        return self._primary_maker

    def __call__(self) -> Session:
        """세션을 반환한다. Fallback 설정 시 연결 실패에 대해 자동 전환한다.
        Returns a session. Automatically switches to fallback on connection failure when configured."""
        if self._fallback_maker is None:
            # 단일 엔진 모드 — 기존 동작과 동일
            # Single-engine mode — identical to original behavior
            return self._primary_maker()

        # 이미 fallback 모드면 primary 시도 없이 바로 fallback 사용
        if self._active == "fallback":
            session = self._fallback_maker()
            try:
                session.execute(_HEALTH_QUERY)
                return session
            except Exception:
                session.close()
                raise

        try:
            session = self._primary_maker()
            try:
                session.execute(_HEALTH_QUERY)
                return session
            except OperationalError:
                session.close()
                raise
        except OperationalError:
            with self._lock:
                if self._active == "primary" and self._fallback_maker is not None:
                    self._switch_to("fallback")
            session = self._fallback_maker()
            try:
                session.execute(_HEALTH_QUERY)
                return session
            except Exception:
                session.close()
                raise

    @property
    def active_db(self) -> str:
        """현재 활성 DB: "primary" 또는 "fallback".
        Currently active DB: "primary" or "fallback"."""
        return self._active

    def _probe_primary_loop(self) -> None:
        """Fallback 중에 Primary 복구를 주기적으로 확인하고 자동 복귀한다.
        Periodically probes primary DB recovery during fallback and auto-returns when healthy."""
        interval = settings.db_failover_probe_interval
        while True:
            time.sleep(interval)
            if self._active != "fallback":
                continue
            try:
                with self._primary_engine.connect() as conn:
                    conn.execute(_HEALTH_QUERY)
                with self._lock:
                    if self._active == "fallback":
                        self._switch_to("primary")
            except Exception:  # noqa: BLE001 — probe 실패는 무시  # pylint: disable=broad-exception-caught
                logger.debug("Primary DB probe failed while running on fallback", exc_info=True)


_FALLBACK_URL = settings.database_url_fallback or None
# 세션 팩토리 인스턴스라 상수가 아니다 — UPPER_CASE 개명은 의미상 틀리고 16개 모듈이 이 이름을 쓴다.
# Session-factory instance, not a constant — UPPER_CASE would be wrong and 16 modules import this name.
SessionLocal = FailoverSessionFactory(settings.database_url, _FALLBACK_URL)  # pylint: disable=invalid-name
engine = SessionLocal._primary_engine  # pylint: disable=protected-access  # alembic/env.py 호환


# Phase 3 postlude — RLS 운영 활성화 미들웨어 페어 (alembic 0026 USING 절 활성화).
# 매 query 직전에 contextvars 의 user_id 를 읽고 SET LOCAL app.user_id 발화 (PG only).
# RLSSessionMiddleware 가 request 시작 시 contextvars 설정 → 본 listener 가 query 마다 SET LOCAL → RLS USING 절 활성화.
# Phase 3 postlude — pairs with RLSSessionMiddleware to activate alembic 0026 RLS USING clause.
# Reads contextvars user_id and emits SET LOCAL app.user_id before every query (PG only).
def _set_rls_user_id_per_query(  # pylint: disable=too-many-arguments,too-many-positional-arguments,unused-argument
    conn, cursor, statement, params, context, executemany
):
    """SQLAlchemy before_cursor_execute hook — SET LOCAL app.user_id 발화.

    SQLite dialect 또는 contextvars 조회 실패 시 graceful skip — query 차단 X.
    SQLite dialect or contextvars failure → graceful skip (never break query).
    """
    if not is_postgresql(conn):
        return
    # 🔴 실패한 트랜잭션은 이 문장만 받는다 — 앞에 SET LOCAL 을 끼우면 되돌리기까지 실패한다. 행을 읽지 않고, 다음
    #    문장 앞에서 다시 심는다. / A failed transaction accepts only this statement; the next one sets the user again.
    if statement.startswith("ROLLBACK TO SAVEPOINT"):
        return
    try:
        user_id = get_rls_user_id()
    except Exception:  # pylint: disable=broad-exception-caught  # noqa: BLE001
        # contextvars 조회 자체가 깨져도 query 는 살려둠 (graceful)
        # Even if contextvars introspection fails, keep the query path alive
        return
    val = str(user_id) if user_id else ""
    # f-string SQL 인젝션 방지 — 파라미터화 쿼리로 안전하게 처리
    # Prevent f-string SQL injection — use parameterized query
    cursor.execute("SET LOCAL app.user_id = %s", (val,))


# 운영 engine 에 listener 등록 — PG 환경에서만 실효 (SQLite skip 분기 내장)
# Register on the production engine — only effective on PG (SQLite skip is built-in)
if hasattr(engine, "dialect"):  # 정상 SQLAlchemy Engine 일 때만
    event.listen(engine, "before_cursor_execute", _set_rls_user_id_per_query)


def _build_worker_session_factory(worker_url: str, web_factory):
    """background 전용 세션 팩토리 빌더 — RLS role 분리 옵션 A (Phase 2).

    DATABASE_URL_WORKER 미설정(빈 문자열) 시 웹 팩토리를 그대로 재사용해
    현행 동작을 보존한다. 설정 시 독립 FailoverSessionFactory (단일 엔진 모드,
    fallback 없음) 를 생성 — BYPASSRLS worker role 접속용이므로 RLS SET LOCAL
    listener 는 등록하지 않는다 (worker role 은 RLS 미평가).

    Builds the background-only session factory — RLS role separation Option A (Phase 2).
    Empty worker_url reuses the web factory unchanged (preserves current behavior).
    A non-empty URL creates an independent single-engine FailoverSessionFactory without
    the RLS SET LOCAL listener (the BYPASSRLS worker role never evaluates RLS).
    절차: docs/runbooks/rls-role-separation.md
    """
    if not worker_url:
        return web_factory
    # 오설정 관찰성 — worker 분리 활성 시 시작 로그 1줄 (비-BYPASSRLS role 오지정 진단 단서)
    # Misconfiguration observability — one startup log when the dedicated worker engine activates
    logger.info(
        "WorkerSessionLocal: dedicated worker engine active (no failover, no RLS listener)"
    )
    return FailoverSessionFactory(worker_url)


# background 경로 (webhook/worker/gate/notifier/cron/CLI hook) 전용 세션 팩토리.
# 웹 요청 경로는 SessionLocal (비-BYPASSRLS app role 전환 대상) 을 그대로 사용한다.
# Background-only session factory (webhook/worker/gate/notifier/cron/CLI hook).
# Web request paths keep using SessionLocal (target of the non-BYPASSRLS app role switch).
WorkerSessionLocal = _build_worker_session_factory(  # pylint: disable=invalid-name
    settings.database_url_worker, SessionLocal)


def get_db():
    """FastAPI dependency injection용 세션 제너레이터.
    Session generator for FastAPI dependency injection."""
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
