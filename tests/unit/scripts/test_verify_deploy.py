"""머지 커밋의 운영 배포를 상태 · 로그까지 확인하는 스크립트 (원장 #1963 N05 P1-17 · P2-48).
Verify a merge commit's production deploy by status and logs (ledger #1963 N05 P1-17 · P2-48).

가짜 실행기로 railway · gh 를 흉내 낸다 — 실제 명령은 부르지 않는다. 로그 줄은 모두 어떤 꼴로 분류되고, 분류 못 한
줄은 문제로 센다(fail-closed). 줄 본문은 출력하지 않는다.
A fake runner stands in for railway and gh. Every log row is classified; an unclassified row counts as a problem.
"""
import contextlib
import json
import logging
import subprocess
from datetime import datetime, timezone

import pytest

from scripts import verify_deploy as vd

_SHA = "c6d2eea8" + "2" * 32
_ID = "04d658bc-0000-4000-8000-000000000001"
_NOW = datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc)
_MERGED_AT = "2026-12-03T14:40:00Z"          # 20분 전 / 20 minutes before _NOW
_LONG_AGO = "2026-12-03T13:30:00Z"           # 90분 전 / 90 minutes before _NOW

# witness-corpus: 2026-12-03 운영 배포 12개의 로그에서 잰 꼴(본문은 바꿨다) — 정상 배포는 이 꼴만 냈다(분류 못 한 줄 0)
_STARTUP = "INFO:     Application startup complete."
_HEALTHY = [
    "Starting Container",
    "INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.",
    "INFO  [alembic.runtime.migration] Will assume transactional DDL.",
    "INFO:     Started server process [1]",
    "INFO:     Waiting for application startup.",
    "/opt/venv/lib/python3.12/site-packages/starlette/config.py:57: UserWarning: Config file '' not found.",
    "  warnings.warn(f\"Config file '{env_file}' not found.\")",
    "2026-12-03 14:45:01 INFO    [src.main] startup: scheduler on",
    _STARTUP,
    "INFO:     Uvicorn running on http://0.0.0.0:8080 (Press CTRL+C to quit)",
    'INFO:     100.64.0.2:41234 - "GET /health HTTP/1.1" 200 OK',
    'INFO:     100.64.0.3:41235 - "GET /favicon.ico HTTP/1.1" 404 Not Found',
    'INFO:     100.64.0.3:41236 - "GET /login HTTP/1.1" 307 Temporary Redirect',
    "2026-12-03 14:46:10 WARNING [src.auth.github] oauth state mismatch",
    "sending signal SIGTERM to container",
    "Stopping Container",
]


def _row(message, level="info"):
    return {"timestamp": "2026-12-03T14:45:00.000Z", "message": message, "level": level}


def _jsonl(messages, level="info"):
    return "\n".join(json.dumps(_row(m, level)) for m in messages) + "\n"


def _deployment(status="SUCCESS", *, sha=_SHA, ident=_ID, created="2026-12-03T14:42:00.000Z", skipped=None):
    meta = {"commitHash": sha, "branch": "main"}
    if skipped is not None:
        meta["skippedReason"] = skipped
    return {"id": ident, "status": status, "createdAt": created, "meta": meta}


class _Fake:
    """명령 꼴로 답을 고르는 가짜 실행기 — 부른 명령을 모두 적는다 / a fake runner that records every call."""

    def __init__(self, *, deployments=None, logs=None, merged_at=_MERGED_AT, fail=None, files=("src/main.py",),
                 logs_of=None, relations=None):
        self.deployments = [_deployment()] if deployments is None else deployments
        self.logs = _jsonl(_HEALTHY) if logs is None else logs
        self.merged_at, self.fail, self.files, self.files_end = merged_at, fail, files, "\n"
        self.logs_of, self.relations = logs_of or {}, relations or {}
        self.calls = []

    def __call__(self, args):
        self.calls.append(list(args))
        if self.fail and self.fail in args:
            raise vd.CommandFailed(args, 1)
        if args[1:3] == ["deployment", "list"]:
            return json.dumps(self.deployments)
        if args[1] == "logs":
            return self.logs_of.get(args[2], self.logs)
        if args[:2] == ["gh", "api"] and "/compare/" in args[2]:
            return self.relations.get(args[2].rsplit("...", 1)[1], "") + "\n"
        if args[:2] == ["gh", "api"] and ".files" in args[-1]:
            return "\n".join(self.files) + self.files_end
        if args[:2] == ["gh", "api"]:
            return (self.merged_at or "") + "\n"
        raise AssertionError(f"모르는 명령: {args}")


# 앞 커밋 · 뒤 커밋의 배포 — GitHub 비교의 답은 «그 커밋이 확인할 커밋보다 앞(ahead) · 뒤(behind)» 다
# Deployments of an older and a newer commit; the comparison says where that commit stands from the one being verified.
_OLD_SHA, _NEW_SHA, _OLD_ID, _NEW_ID = "a" * 40, "b" * 40, "old-id", "new-id"
_ORDER = {_OLD_SHA: "behind", _NEW_SHA: "ahead"}
_OLDER = _deployment(sha=_OLD_SHA, ident=_OLD_ID, created="2026-12-03T14:41:00.000Z")
_NEWER = _deployment(sha=_NEW_SHA, ident=_NEW_ID, created="2026-12-03T14:43:00.000Z")


def _started_at(clock, *more):
    return "\n".join(json.dumps({"timestamp": f"2026-12-03T{clock}Z", "message": m}) for m in (_STARTUP, *more)) + "\n"


def _main(fake, *extra, sha=_SHA):
    lines = []
    code = vd.main([sha, *extra], run=fake, out=lines.append, now=_NOW, railway_exe="railway")
    return code, "\n".join(lines)


# --- 1. 줄 분류 — 정상 배포의 꼴은 모두 알려진 꼴이다 ------------------------------------------


@pytest.mark.parametrize("message", _HEALTHY)
def test_every_measured_healthy_line_is_classified(message):
    kind, _detail = vd.classify(message)
    assert kind != "unclassified", message


def _app_lines():
    """앱의 실제 포매터(src.logging_config)로 만든 줄 — 정규식을 손으로 맞춘 줄이 아니다."""
    from src import logging_config  # pylint: disable=import-outside-toplevel
    formatter = logging.Formatter(logging_config._FORMAT, datefmt=logging_config._DATEFMT)  # pylint: disable=protected-access
    out = {}
    for level in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        record = logging.LogRecord("src.worker.pipeline", getattr(logging, level), __file__, 1, "본문", None, None)
        out[level] = formatter.format(record)
    return out


@pytest.mark.parametrize("level", ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"])
def test_the_apps_own_formatter_output_is_read_with_its_level_and_logger(level):
    """계약 시험 — 앱 포매터(%(levelname)-7s 의 공백 채움 포함)가 낸 줄을 그 수준 · 로거로 읽는다."""
    assert vd.classify(_app_lines()[level]) == ("app", (level, "src.worker.pipeline"))


# witness-corpus: 분류 못 하면 문제로 세야 하는 꼴 — Grok ffef91f2 반례(점 소수 초 ERROR) · uvicorn 의 오류 · 스택 · 처음 보는 줄
_PROBLEM_LINES = [
    ("2026-12-03 01:02:03.123456 ERROR [app.main] db down", ("app", ("ERROR", "app.main"))),
    ("2026-12-03T01:02:03,123 CRITICAL [src.database] pool exhausted", ("app", ("CRITICAL", "src.database"))),
    ("ERROR:    Exception in ASGI application", ("unclassified", None)),
    ("Traceback (most recent call last):", ("unclassified", None)),
    ('  File "/app/src/main.py", line 10, in lifespan', ("unclassified", None)),
    ("WARNING:  Invalid HTTP request received.", ("unclassified", None)),
    ("ERROR [alembic.util.messaging] Can't locate revision", ("unclassified", None)),
    ("something new", ("unclassified", None)),
]


@pytest.mark.parametrize(("message", "expected"), _PROBLEM_LINES)
def test_problem_shapes_are_read_as_errors_or_unclassified(message, expected):
    assert vd.classify(message) == expected


def test_a_server_error_access_line_is_read_with_its_status():
    assert vd.classify('INFO:     100.64.0.2:1 - "POST /webhooks/github HTTP/1.1" 500 Internal Server Error') == \
        ("access", 500)


# --- 2. 로그 판정 — 기동 줄을 보고, 오류 · 분류 못 한 줄이 없을 때만 0 ------------------------------


def test_a_clean_deploy_with_its_startup_line_is_confirmed():
    code, out = _main(_Fake())
    assert code == 0, out
    assert "기동 완료" in out and "WARNING 1" in out, out


def _stage_lines(stage, *, fails=False):
    """앱의 진짜 단계 기록기와 포매터가 낸 줄 / rows from the app's real stage timer and formatter."""
    from src import logging_config  # pylint: disable=import-outside-toplevel
    from src.shared import stage_metrics  # pylint: disable=import-outside-toplevel
    lines = []
    handler = logging.Handler()
    formatter = logging.Formatter(logging_config._FORMAT, datefmt=logging_config._DATEFMT)  # pylint: disable=protected-access
    handler.emit = lambda record: lines.append(formatter.format(record))
    level = stage_metrics.logger.level
    stage_metrics.logger.addHandler(handler)
    stage_metrics.logger.setLevel(logging.INFO)
    try:
        with contextlib.suppress(ValueError), stage_metrics.stage_timer(stage):
            if fails:
                raise ValueError("x")
    finally:
        stage_metrics.logger.removeHandler(handler)
        stage_metrics.logger.setLevel(level)
    assert len(lines) == 1
    return lines


def test_a_deploy_without_an_analysis_only_confirms_the_startup():
    """🔴 기동 직후에 재면 분석은 아직 돈 적이 없다 — «확인» 이 아니라 «기동만 확인» 이다."""
    code, out = _main(_Fake())
    last = out.splitlines()[-1]
    assert code == 0 and "기동만 확인" in last and "분석 0건" in out, out


def test_a_finished_analysis_is_counted():
    code, out = _main(_Fake(logs=_jsonl(_HEALTHY + (_stage_lines("score_and_save") + _stage_lines("notify")) * 2)))
    last = out.splitlines()[-1]
    assert code == 0 and "기동만 확인" not in last and "분석 2건" in out, out


@pytest.mark.parametrize("lines", [_stage_lines("score_and_save", fails=True), _stage_lines("score_and_save"),
                                   ["2026-12-03 12:00:01 INFO    [src.other] pipeline_stage stage=notify status=success"],
                                   ["2026-12-03 12:00:01 INFO    [src.worker.pipeline] Skipping "
                                    "[src.shared.stage_metrics] pipeline_stage stage=notify x"],
                                   ["2026-12-03 12:00:01 INFO    [src.shared.stage_metrics] pipeline_stage stage=notify_x a=1"]],
                         ids=["not-saved", "nothing-to-save", "another-logger", "quoted", "longer-name"])
def test_only_a_saved_analysis_counts(lines):
    """저장 단계는 저장할 것이 없어도(동시 저장 · 저장소 없음) 성공으로 끝난다 — 저장된 뒤에만 도는 단계를 센다."""
    code, out = _main(_Fake(logs=_jsonl(_HEALTHY + lines)))
    assert code == 0 and "분석 0건" in out and "기동만 확인" in out.splitlines()[-1], out


def test_the_pipeline_still_has_the_stage_that_is_counted():
    """세는 단계 이름이 바뀌거나 «저장 안 됨» 반환보다 앞으로 가면 수가 틀린다 / renamed or moved, the count is wrong."""
    import inspect  # pylint: disable=import-outside-toplevel
    from src.worker import pipeline  # pylint: disable=import-outside-toplevel
    source = inspect.getsource(pipeline)
    stage = f'stage_timer("{vd.ANALYSIS_STAGE}"'
    assert source.count(stage) == 1 and source.count("if result_dict is None:") == 1
    assert source.index("if result_dict is None:") < source.index(stage)


def test_the_measured_span_and_request_count_are_printed():
    rows = [dict(_row(m), timestamp=f"2026-12-03T14:{45 + i}:00.000Z") for i, m in enumerate(_HEALTHY[:12])]
    code, out = _main(_Fake(logs="".join(json.dumps(r) + "\n" for r in reversed(rows))))
    assert code == 0 and "14:45Z ~ 12-03 14:56Z" in out and "요청 2건" in out, out


@pytest.mark.parametrize("stamp", [None, "", "어제", 5])
def test_an_unreadable_timestamp_is_said_not_guessed(stamp):
    rows = [dict(_row(m), timestamp=stamp) for m in _HEALTHY]
    code, out = _main(_Fake(logs="".join(json.dumps(r) + "\n" for r in rows)))
    assert code == 0 and "구간 모름" in out, out


def test_no_message_body_is_printed():
    """줄 본문은 출력하지 않는다 — 운영 로그에는 주소 · 쿼리 · 개인 정보가 섞인다."""
    code, out = _main(_Fake())
    assert code == 0 and "oauth state mismatch" not in out and "100.64.0.2" not in out, out


@pytest.mark.parametrize(("message", "level"), [(m, "info") for m, _ in _PROBLEM_LINES] + [
    ('INFO:     100.64.0.2:1 - "GET /x HTTP/1.1" 502 Bad Gateway', "info"),
    ("ERROR:    Exception in ASGI application", "error"),
])
def test_one_problem_line_makes_the_deploy_not_confirmed(message, level):
    """Grok ffef91f2 1차 반례 — info 수준으로 온 점 소수 초 ERROR 줄이 0 을 냈다. 모든 줄을 분류하고 못 하면 문제다."""
    logs = _jsonl(_HEALTHY) + json.dumps(_row(message, level)) + "\n"
    code, out = _main(_Fake(logs=logs))
    assert code == 1, out


@pytest.mark.parametrize("message", [
    '2026-12-03 12:00:01 INFO    [uvicorn.access] 10.0.0.8:443 - "POST /api HTTP/1.1" 500',
    '2026-12-03 12:00:01 INFO    [src.webhook] upstream said "GET /repos/x HTTP/1.1" 503 Service Unavailable',
    # Grok ffef91f2 3차(EXOTIC) — 한 줄에 요청 줄이 둘이고 뒤쪽이 5xx
    '2026-12-03 12:00:00 INFO    [proxy] "GET /a HTTP/1.1" 200 upstream "GET /b HTTP/1.1" 502',
])
def test_a_server_error_status_counts_whatever_shape_carries_it(message):
    """Grok ffef91f2 2차 반례 — 접근 줄이 앱 포매터를 타면 앱 INFO 로 읽혀 500 이 빠졌다. 상태 코드는 꼴과 따로 찾는다."""
    code, out = _main(_Fake(logs=_jsonl(_HEALTHY + [message])))
    assert code == 1 and "5xx" in out, out


def test_a_success_status_inside_an_app_line_is_not_a_problem():
    message = '2026-12-03 12:00:01 INFO    [uvicorn.access] 10.0.0.8:443 - "GET /health HTTP/1.1" 200'
    code, out = _main(_Fake(logs=_jsonl(_HEALTHY + [message])))
    assert code == 0, out


def test_a_missing_startup_line_in_a_short_log_is_a_problem():
    logs = _jsonl([m for m in _HEALTHY if m != _STARTUP])
    code, out = _main(_Fake(logs=logs))
    assert code == 1 and "기동 완료" in out, out


def test_a_missing_startup_line_in_a_full_log_cannot_be_judged():
    """요청한 줄 수를 다 채웠는데 기동 줄이 없으면 밀려난 것이다 — 거짓 «문제 없음» 도, 거짓 «문제» 도 아니다."""
    logs = _jsonl(['INFO:     100.64.0.2:1 - "GET /health HTTP/1.1" 200 OK'] * vd.LOG_LINES)
    code, out = _main(_Fake(logs=logs))
    assert code == 2 and "밀려" in out, out


@pytest.mark.parametrize("logs", ["", "\n", "Deployment not found\n", _jsonl(_HEALTHY) + "not json\n",
                                  json.dumps(["not", "an", "object"]) + "\n"])
def test_unreadable_logs_cannot_be_judged(logs):
    """짧은 id 의 «Deployment not found» 한 줄 · 빈 출력은 «오류 0» 이 아니다(11-04 거짓 0)."""
    code, out = _main(_Fake(logs=logs))
    assert code == 2, out


def test_logs_are_read_by_the_full_id_with_enough_lines():
    fake = _Fake()
    _main(fake)
    log_call = next(c for c in fake.calls if c[1] == "logs")
    assert log_call == ["railway", "logs", _ID, "--deployment", "--lines", str(vd.LOG_LINES), "--json"], log_call


def test_secret_shaped_lines_are_counted_never_printed():
    email = "someone.private" + "@" + "mailhost.io"
    logs = _jsonl(_HEALTHY + [f"2026-12-03 14:47:00 INFO    [src.auth] login {email}"])
    code, out = _main(_Fake(logs=logs))
    assert "email 1" in out and "mailhost" not in out, out
    assert code == 0, out


# --- 3. 배포 찾기 · 상태 — 아직(5) 과 판정 불가(2) 가 영원히 머물지 않는다 -----------------------------


@pytest.mark.parametrize("status", ["WAITING", "QUEUED", "INITIALIZING", "BUILDING", "DEPLOYING"])
def test_an_unfinished_deploy_is_not_yet(status):
    code, out = _main(_Fake(deployments=[_deployment(status)]))
    assert code == 5, out


@pytest.mark.parametrize("status", ["WAITING", "BUILDING"])
def test_an_unfinished_deploy_past_the_wait_is_a_problem(status):
    code, out = _main(_Fake(deployments=[_deployment(status)], merged_at=_LONG_AGO))
    assert code == 1 and "분" in out, out


def test_a_skipped_deploy_is_a_problem_and_says_why():
    code, out = _main(_Fake(deployments=[_deployment("SKIPPED", skipped="CI check suite failed")]))
    assert code == 1 and "CI check suite failed" in out, out


# witness-corpus: 배포에 닿지 않는 경로(이미지에서 빼는 폴더 · 맨 위 .md)와 닮은꼴(다른 폴더의 .md · 비슷한 이름 · 섞임 · 빈 목록)
@pytest.mark.parametrize(("files", "code"), [
    (("docs/workflow/deploy.md", "README.md", "CLAUDE.md"), 0),
    (("scripts/a.py", "tests/unit/test_a.py", "e2e/test_b.py", ".github/workflows/ci.yml", ".claude/hooks/x.py"), 0),
    (("scripts/a.py", "requirements.txt"), 1), (("src/tests/a.py",), 1), (("github/x.yml",), 1), (("package-lock.json",), 1),
    (("src/scripts/README.md",), 1), (("docsite/x.html",), 1), (("docs/a.md", "src/main.py"), 1), ((), 1),
])
def test_a_skipped_merge_the_app_does_not_use_is_not_a_problem(files, code):
    """앱이 쓰지 않는 파일만 바뀐 머지는 배포하지 않는다(#2053 «정할 것» 24) — 하나라도 다른 파일이 있거나 목록이 비면 문제다."""
    got, out = _main(_Fake(deployments=[_deployment("SKIPPED", skipped="No changes to watched files")], files=files))
    assert got == code and "No changes to watched files" in out, out


def test_every_folder_that_needs_no_deploy_is_left_out_of_the_image():
    """🔴 이미지에 드는 폴더를 «배포할 것이 없다» 에 넣으면 빠진 배포를 정상이라고 한다."""
    ignored = (vd.Path(vd.__file__).resolve().parents[1] / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert vd.NOT_IN_IMAGE and set(vd.NOT_IN_IMAGE) <= set(ignored)
    back = [line for line in ignored if line.startswith("!") and line[1:].strip("/").split("/")[0] in vd.NOT_IN_IMAGE]
    assert back == [], "뺀 폴더의 파일을 다시 넣으면 그 파일만 바뀐 머지도 배포해야 한다"


def test_a_docs_only_merge_skipped_for_a_ci_failure_is_still_a_problem():
    """CI 가 실패해 건너뛴 것은 문서만 바뀌었어도 문제다 — main 이 빨갛다."""
    code, out = _main(_Fake(deployments=[_deployment("SKIPPED", skipped="CI check suite failed")], files=["docs/a.md"]))
    assert code == 1, out


# witness-corpus: 건너뛴 까닭 — 감시 경로라고 적힌 것만 정상 · 없음 · 다른 글자 · 소문자 ci
@pytest.mark.parametrize(("reason", "code"), [
    ("No changes to watched files", 0), ("Watch paths did not match", 0),
    (None, 1), ("ci checks failed", 1), ("Deployment superseded", 1), ("watchdog failure", 1),
    ("CI check suite failed; no changes to watched files", 1), ("Watched files changed but the build failed", 1),
])
def test_a_docs_only_merge_is_fine_only_when_the_reason_names_the_watch_paths(reason, code):
    """까닭을 모르면 문서만 바뀌었어도 문제로 알린다 — 다른 이유로 건너뛴 배포를 정상이라고 하지 않는다."""
    got, out = _main(_Fake(deployments=[_deployment("SKIPPED", skipped=reason)], files=["docs/a.md"]))
    assert got == code, out


def test_the_file_list_includes_the_old_name_of_a_moved_file():
    """코드를 문서 폴더로 옮긴 머지는 문서만 바뀐 것이 아니다 — 옛 이름도 함께 묻는다."""
    fake = _Fake(deployments=[_deployment("SKIPPED", skipped="No changes to watched files")], files=["docs/a.md", "src/a.py"])
    assert _main(fake)[0] == 1
    asked = [call[-1] for call in fake.calls if call[:2] == ["gh", "api"] and ".files" in call[-1]]
    assert len(asked) == 1 and ".filename" in asked[0] and ".previous_filename // empty" in asked[0]


def test_a_long_or_unreadable_file_list_is_not_docs_only():
    """GitHub 은 한 쪽에 100개까지만 준다 — 꽉 찬 목록과 못 읽은 목록은 문서뿐이라고 하지 않는다. 명령이 실패하면 판정 불가다."""
    skipped = [_deployment("SKIPPED", skipped="No changes to watched files")]
    assert _main(_Fake(deployments=skipped, files=["docs/a.md"] * 300))[0] == 1
    code, out = _main(_Fake(deployments=skipped, files=["docs/a.md"], fail="gh"))
    assert code == 2 and "바뀐 파일을 못 읽었다" in out, out
    cut = _Fake(deployments=skipped, files=["docs/a.md", "src/main.py"])
    cut.files_end = ""  # 중간에 끊긴 출력 / output cut short
    assert _main(cut)[0] == 1


@pytest.mark.parametrize(("status", "needles"), [
    # 빌드 실패면 빌드 로그, 빌드가 됐는데 헬스체크에서 졌으면 배포 로그 — 둘 다 가리킨다
    ("FAILED", ("--build", "--deployment")),
    # 크래시는 실행 중에 났다 — 스택은 배포 로그에 있다(Cursor #1982: 빌드 로그를 가리켰다)
    ("CRASHED", ("--deployment",)),
])
def test_a_failed_deploy_is_a_problem_and_points_at_the_right_logs(status, needles):
    code, out = _main(_Fake(deployments=[_deployment(status)]))
    assert code == 1 and all(needle in out for needle in needles), out
    if status == "CRASHED":
        assert "--build" not in out, out


def test_an_unknown_status_cannot_be_judged():
    code, out = _main(_Fake(deployments=[_deployment("SLEEPING")]))
    assert code == 2, out


def test_a_replaced_deploy_is_still_judged_by_its_logs():
    code, out = _main(_Fake(deployments=[_deployment("REMOVED"), _NEWER], relations=_ORDER))
    assert code == 0, out


def test_no_deploy_yet_for_a_fresh_merge_is_not_yet():
    code, out = _main(_Fake(deployments=[_deployment(sha="a" * 40)]))
    assert code == 5, out


def test_no_deploy_long_after_the_merge_is_a_problem():
    """«아직» 이 영원히 머물지 않는다 — 머지 뒤 기다릴 만큼 지났는데 배포가 없으면 문제다."""
    code, out = _main(_Fake(deployments=[_deployment(sha="a" * 40)], merged_at=_LONG_AGO))
    assert code == 1, out


def test_a_deploy_pushed_out_of_a_full_list_cannot_be_judged():
    """Grok ffef91f2 2차 반례 — 새 배포가 목록을 채우면 그 커밋은 영원히 «아직» 이었다. 꽉 찬 목록에 없으면 판정 불가다."""
    others = [_deployment(sha="a" * 40, ident=f"id-{n}") for n in range(vd.LIST_LIMIT)]
    code, out = _main(_Fake(deployments=others, merged_at=_LONG_AGO))
    assert code == 2 and "밀려" in out, out


class _Turns(_Fake):
    """목록을 읽을 때마다 다음 상태로 넘어가는 실행기 / moves to the next status on each listing."""

    def __init__(self, *statuses, late_after=None):
        super().__init__()
        self.statuses, self.late_after, self.listed = list(statuses), late_after, 0

    def __call__(self, args):
        if args[1:3] == ["deployment", "list"]:
            self.deployments = [_deployment(self.statuses[min(self.listed, len(self.statuses) - 1)])]
            self.listed += 1
            if self.late_after is not None and self.listed > self.late_after:
                self.merged_at = _LONG_AGO
        return super().__call__(args)


def _watch(fake, *extra):
    lines, naps = [], []
    code = vd.main([_SHA, *extra], run=fake, out=lines.append, now=_NOW, railway_exe="railway", sleep=naps.append)
    return code, "\n".join(lines), naps


def test_watch_waits_until_the_deploy_can_be_judged():
    """`--watch` 는 «아직» 인 동안만 기다리고, 판정이 나오면 그 코드로 끝난다."""
    code, out, naps = _watch(_Turns("WAITING", "BUILDING", "SUCCESS"), "--watch")
    assert code == 0 and "기동" in out, out
    assert naps == [vd.WATCH_SECONDS] * 2


def test_without_watch_the_answer_is_given_once():
    code, _, naps = _watch(_Turns("WAITING", "SUCCESS"))
    assert code == 5 and not naps


@pytest.mark.parametrize("fake,code", [
    (_Turns("WAITING", "CRASHED"), 1),
    (_Turns("WAITING", "SLEEPING"), 2),
    (_Turns("WAITING", late_after=3), 1),   # 계속 대기면 --wait-minutes 가 끝낸다 / the wait limit ends it
])
def test_watch_stops_at_the_first_other_verdict(fake, code):
    """🔴 기다림은 끝난다 — 문제 · 판정 불가 · 시간 초과면 바로 그 코드로 나온다."""
    got, out, naps = _watch(fake, "--watch")
    assert got == code, out
    assert 1 <= len(naps) <= 3


def test_an_unreadable_merge_time_cannot_be_judged_when_it_is_needed():
    code, out = _main(_Fake(deployments=[_deployment("WAITING")], merged_at=""))
    assert code == 2, out
    code, out = _main(_Fake(deployments=[_deployment("WAITING")], fail="api"))
    assert code == 2, out


def test_the_newest_deploy_of_the_commit_is_judged():
    old = _deployment("FAILED", ident="old-id", created="2026-12-03T14:41:00.000Z")
    new = _deployment("SUCCESS", ident=_ID, created="2026-12-03T14:50:00.000Z")
    code, out = _main(_Fake(deployments=[old, new]))
    assert code == 0, out


def test_the_list_is_read_wide_enough():
    fake = _Fake()
    _main(fake)
    assert ["railway", "deployment", "list", "--limit", str(vd.LIST_LIMIT), "--json"] in fake.calls, fake.calls


@pytest.mark.parametrize("sha", ["c6d2eea8", "z" * 40, ""])
def test_only_a_full_commit_sha_is_accepted(sha):
    code, out = _main(_Fake(), sha=sha)
    assert code == 2, out


def test_an_unreadable_deployment_list_cannot_be_judged():
    code, out = _main(_Fake(fail="list"))
    assert code == 2, out


_REPLACED = "2026-12-03 12:00:01 INFO    [src.worker.pipeline] Superseded a stored analysis (sha=abc, id=5)"


def test_a_replaced_analysis_also_shows_that_analysis_ran():
    """🔴 push 결과를 교체한 PR 분석은 알림 단계를 건너뛴다 — 따로 세지 않으면 «기동만 확인» 으로 남는다."""
    code, out = _main(_Fake(logs=_jsonl(_HEALTHY + [_REPLACED])))
    assert code == 0 and "저장된 결과를 교체한 분석 1건" in out and "기동만 확인" not in out.splitlines()[-1], out


@pytest.mark.parametrize("line", [_REPLACED.replace("src.worker.pipeline", "src.other"),
                                  _REPLACED.replace("Superseded", "Not Superseded")])
def test_only_the_pipelines_own_line_counts_as_a_replacement(line):
    code, out = _main(_Fake(logs=_jsonl(_HEALTHY + [line])))
    assert code == 0 and "기동만 확인" in out.splitlines()[-1], out


def test_the_pipeline_still_writes_the_line_that_counts_replacements():
    import inspect  # pylint: disable=import-outside-toplevel
    from src.worker import pipeline  # pylint: disable=import-outside-toplevel
    assert inspect.getsource(pipeline).count(f'"{vd.REPLACED_LINE}') == 1


# --- 배포 순서 — 연달아 머지하면 CI 가 끝난 순서로 뜬다 (회고 2026-12-29 P1-2) -------------------


def test_the_deploy_waits_while_an_older_commit_is_still_building():
    """🔴 앞 커밋이 나중에 뜰 수 있다 — 그 전에 «확인» 이라 하면 뒤집힌 것을 못 본다."""
    building = _deployment("BUILDING", sha=_OLD_SHA, ident=_OLD_ID)
    code, out = _main(_Fake(deployments=[_deployment(), building], relations=_ORDER))
    assert code == 5 and _OLD_ID in out, out
    building = _deployment("BUILDING", sha=_NEW_SHA, ident=_NEW_ID)
    code, out = _main(_Fake(deployments=[_deployment(), building], relations=_ORDER))
    assert code == 0, out


@pytest.mark.parametrize(("clock", "code"), [("14:30:00", 0), ("14:46:00", 1)], ids=["교체되는 중", "늦게 떴다"])
def test_an_older_commit_that_started_later_is_a_problem(clock, code):
    """방금 교체된 앞 배포도 한동안 SUCCESS 다 — 기동 시각으로 가른다."""
    fake = _Fake(deployments=[_deployment(), _OLDER], relations=_ORDER, logs_of={_OLD_ID: _started_at(clock)})
    got, out = _main(fake)
    assert got == code and ("늦게" in out) == bool(code), out


@pytest.mark.parametrize(("others", "code"), [([_NEWER], 0), ([_OLDER], 1), ([_NEWER, _OLDER], 0), ([], 2)],
                         ids=["뒤 커밋", "앞 커밋", "둘 다", "없음"])
def test_a_replaced_deploy_needs_its_commit_in_what_is_running(others, code):
    """🔴 밀려난 배포의 로그가 깨끗해도, 지금 떠 있는 것이 옛 커밋이면 이 머지는 운영에 없다."""
    got, out = _main(_Fake(deployments=[_deployment("REMOVED"), *others], relations=_ORDER))
    assert got == code, out


@pytest.mark.parametrize("mine", ["SUCCESS", "REMOVED"])
def test_a_late_older_commit_is_seen_even_beside_a_newer_one(mine):
    """🔴 A → B → C 를 이어 머지하고 B 를 잴 때 — C 가 떠 있어도 늦게 뜬 A 는 함께 돈다."""
    logs = {_NEW_ID: _started_at("14:44:00"), _OLD_ID: _started_at("14:50:00")}
    code, out = _main(_Fake(deployments=[_deployment(mine), _NEWER, _OLDER], relations=_ORDER, logs_of=logs))
    assert code == 1 and "늦게" in out, out


def _cut(clock):
    """기동 줄이 밀려난 로그 — 남은 첫 줄이 clock 이다 / a full log whose startup row was pushed out."""
    row = {"timestamp": f"2026-12-03T{clock}Z", "message": 'INFO:     100.64.0.2:41234 - "GET /health HTTP/1.1" 200 OK'}
    return "\n".join([json.dumps(row)] * vd.LOG_LINES) + "\n"


@pytest.mark.parametrize(("logs", "code"), [
    ({_OLD_ID: _cut("14:30:00")}, 0),                               # 이 커밋보다 먼저 돌고 있었다 / running before ours
    ({_OLD_ID: _cut("14:50:00")}, 2),                               # 언제 떴는지 모른다 / no evidence either way
    ({_OLD_ID: _cut("14:30:00"), _ID: _cut("14:20:00")}, 2),        # 이쪽의 기동을 모른다 / our own start is unknown
    ({_OLD_ID: _started_at("14:50:00"), _ID: _cut("14:20:00")}, 1),  # 이쪽이 돌던 중에 떴다 / it started while ours ran
], ids=["먼저 돌았다", "모른다", "이쪽을 모른다", "나중에 떴다"])
def test_a_startup_row_pushed_out_of_the_log_is_decided_by_evidence(logs, code):
    """🔴 «오래 돌았으니 먼저 떴겠지» 라고 짐작하지 않는다 — 남은 첫 줄의 시각으로만 가른다."""
    rows = [_deployment("REMOVED"), _NEWER, _OLDER] if _ID in logs else [_deployment(), _OLDER]
    logs = {_NEW_ID if ident == _ID else ident: text for ident, text in logs.items()}
    got, out = _main(_Fake(deployments=rows, relations=_ORDER, logs_of=logs))
    assert got == code, out


def test_a_failed_deploy_with_an_unreadable_order_cannot_be_judged():
    code, out = _main(_Fake(deployments=[_deployment("FAILED"), _NEWER]))
    assert code == 2 and "순서" in out, out


@pytest.mark.parametrize(("status", "code"), [("SLEEPING", 2), ("새 상태", 2), ("REMOVING", 0), ("NEEDS_APPROVAL", 0)])
def test_another_deploy_in_a_state_that_may_run_is_not_passed_over(status, code):
    other = _deployment(status, sha=_OLD_SHA, ident=_OLD_ID)
    got, out = _main(_Fake(deployments=[_deployment(), other], relations=_ORDER))
    assert got == code and (status in out) == bool(code), out


def test_a_deploy_that_lost_to_a_newer_commit_is_judged_by_that_one():
    """뒤 커밋이 먼저 떠서 꺼진 배포는 FAILED 로 남는다 — 이 커밋은 그 뒤 배포에 들어 있다."""
    failed = [_deployment("FAILED"), _NEWER]
    code, out = _main(_Fake(deployments=failed, relations=_ORDER))
    assert code == 0 and _NEW_ID in out, out
    code, out = _main(_Fake(deployments=failed, relations=_ORDER, logs_of={_NEW_ID: _jsonl([_STARTUP, "Traceback"])}))
    assert code == 1, out


@pytest.mark.parametrize(("status", "other"), [("FAILED", _OLDER), ("CRASHED", _NEWER)])
def test_other_failures_stay_problems(status, other):
    code, out = _main(_Fake(deployments=[_deployment(status), other], relations=_ORDER))
    assert code == 1, out


@pytest.mark.parametrize("deployments", [
    [_deployment(), _OLDER], [_deployment("REMOVED"), _NEWER], [_deployment(), _deployment("BUILDING", sha=_OLD_SHA)],
])
def test_an_unreadable_commit_order_cannot_be_judged(deployments):
    code, out = _main(_Fake(deployments=deployments))
    assert code == 2, out


def test_an_older_deploy_with_unreadable_logs_cannot_be_judged():
    code, out = _main(_Fake(deployments=[_deployment(), _OLDER], relations=_ORDER, logs_of={_OLD_ID: "nope\n"}))
    assert code == 2, out


# --- 앞 배포를 끝까지 잰다 — 기동 직후에는 분석이 없어 «기동만 확인» 으로 끝난다 (회고 2026-12-29 P2-12) ---


def test_the_previous_deploy_is_measured_over_its_whole_life():
    before = _deployment("REMOVED", sha=_OLD_SHA, ident=_OLD_ID, created="2026-12-03T14:00:00.000Z")
    older_still = _deployment("REMOVED", sha="d" * 40, ident="older-still", created="2026-12-03T13:00:00.000Z")
    logs = {_OLD_ID: _started_at("14:05:00", *_stage_lines("notify"))}
    code, out = _main(_Fake(deployments=[_deployment(), older_still, before], relations=_ORDER, logs_of=logs))
    line = next(text for text in out.splitlines() if text.startswith("앞 배포"))
    assert code == 0 and _OLD_ID in line and "분석 1건" in line and "문제 없음" in line, out
    assert out.splitlines()[-1].startswith("✅"), out


def test_a_problem_in_the_previous_deploy_is_said_but_does_not_judge_this_one():
    before = _deployment("REMOVED", sha=_OLD_SHA, ident=_OLD_ID, created="2026-12-03T14:00:00.000Z")
    for logs, needle in ((_started_at("14:05:00", "Traceback"), "분류 못 한 줄 1"), ("nope\n", "못 읽었다")):
        code, out = _main(_Fake(deployments=[_deployment(), before], relations=_ORDER, logs_of={_OLD_ID: logs}))
        line = next(text for text in out.splitlines() if text.startswith("앞 배포"))
        assert code == 0 and needle in line, out


def test_a_cut_or_startless_log_of_the_previous_deploy_is_not_called_clean():
    """🔴 못 읽은 앞 구간의 오류를 «문제 없음» 이라 하지 않는다."""
    before = _deployment("REMOVED", sha=_OLD_SHA, ident=_OLD_ID, created="2026-12-03T14:00:00.000Z")
    access = 'INFO:     100.64.0.2:41234 - "GET /health HTTP/1.1" 200 OK'
    for logs, needle in ((_jsonl([access] * vd.LOG_LINES), "잘렸다"), (_jsonl([access]), "기동 완료 줄")):
        _, out = _main(_Fake(deployments=[_deployment(), before], relations=_ORDER, logs_of={_OLD_ID: logs}))
        line = next(text for text in out.splitlines() if text.startswith("앞 배포"))
        assert needle in line and "문제 없음" not in line, out


def test_merges_in_a_row_still_measure_the_deploy_that_ran_before_them():
    """🔴 A 가 오래 돈 뒤 B · C 를 이어 머지하고 C 만 재도 A 를 끝까지 잰다 — 그보다 앞은 이미 쟀다."""
    def _before(ident, letter, clock):
        return _deployment("REMOVED", sha=letter * 40, ident=ident, created=f"2026-12-03T{clock}:00.000Z")

    rows = [_deployment(), _before("b-id", "e", "14:40"), _before("a-id", "f", "09:00"), _before("z-id", "d", "08:00")]
    _, out = _main(_Fake(deployments=rows))
    assert [text.split("(")[0] for text in out.splitlines() if text.startswith("앞 배포")] == ["앞 배포 b-id", "앞 배포 a-id"], out


def test_a_crashed_previous_deploy_is_said_and_does_not_hide_the_one_before_it():
    """🔴 크래시한 배포는 오래 돈 배포가 아니다 — 그 앞에서 실제로 돈 배포까지 잰다."""
    crashed = _deployment("CRASHED", sha=_OLD_SHA, ident=_OLD_ID, created="2026-12-03T12:00:00.000Z")
    ran = _deployment("REMOVED", sha="f" * 40, ident="ran-id", created="2026-12-03T09:00:00.000Z")
    code, out = _main(_Fake(deployments=[_deployment(), crashed, ran], relations=_ORDER))
    lines = [text for text in out.splitlines() if text.startswith("앞 배포")]
    assert code == 0 and len(lines) == 2 and "🔴 CRASHED" in lines[0] and "ran-id" in lines[1], out


# --- 앞 배포가 정말 끝났는가 · 목록을 한 번 못 읽은 기다림 (원장 #2119 P2-53 · P2-56 · P2-75) ---

_ENDED = "INFO:     Finished server process [1]"


def _before(status="REMOVED"):
    return _deployment(status, sha=_OLD_SHA, ident=_OLD_ID, created="2026-12-03T14:00:00.000Z")


def _previous_line(out):
    return next(text for text in out.splitlines() if text.startswith("앞 배포"))


@pytest.mark.parametrize("status", ["SUCCESS", "REMOVING", "REMOVED"])
def test_a_previous_deploy_without_its_last_line_is_said_to_be_partly_measured(status):
    """🔴 종료 줄이 없으면 끝까지 잰 것이 아니다 — 지워지는 중(REMOVING)이어도 줄을 빼지 않는다."""
    for more, partly in (((), True), ((_ENDED,), False)):
        logs = {_OLD_ID: _started_at("14:05:00", *more), _ID: _started_at("14:45:00")}
        _, out = _main(_Fake(deployments=[_deployment(), _before(status)], relations=_ORDER, logs_of=logs))
        assert ("덜 셌을 수 있다" in _previous_line(out)) is partly, out


def test_a_crashed_previous_deploy_is_not_expected_to_have_a_last_line():
    _, out = _main(_Fake(deployments=[_deployment(), _before("CRASHED")], logs_of={_OLD_ID: _started_at("14:05:00")}))
    assert "CRASHED" in _previous_line(out) and "덜 셌을" not in out, out
    _, _, naps = _watch(_Fake(deployments=[_deployment(), _before("CRASHED")]), "--watch")
    assert not naps  # 죽은 배포는 기다려도 종료 줄이 나오지 않는다 / a crashed one never writes it


def test_secret_shapes_in_the_previous_deploy_are_counted_never_printed():
    """🔴 앞 배포의 줄도 비밀값 · 개인정보 꼴의 개수를 알린다 — 값은 싣지 않는다."""
    secret = "2026-12-03 14:10:00 INFO    [src.main] mail someone.real@company-mail.com"
    logs = {_OLD_ID: _started_at("14:05:00", secret, _ENDED)}
    code, out = _main(_Fake(deployments=[_deployment(), _before()], relations=_ORDER, logs_of=logs))
    assert code == 0 and "email 1" in _previous_line(out) and "someone.real" not in out, out


class _Ending(_Fake):
    """앞 배포의 로그를 `reads` 번 읽은 뒤에야 종료 줄이 나온다 / the last line appears after some reads."""

    def __init__(self, reads):
        super().__init__(deployments=[_deployment(), _before()], relations=_ORDER)
        self.reads = reads

    def __call__(self, args):
        if args[1] == "logs" and args[2] == _OLD_ID:
            self.reads -= 1
            self.logs_of[_OLD_ID] = _started_at("14:05:00", *([] if self.reads >= 0 else [_ENDED]))
        return super().__call__(args)


def test_watch_lets_the_previous_deploy_finish_before_measuring_it():
    code, out, naps = _watch(_Ending(2), "--watch")
    assert code == 0 and "덜 셌을" not in out and naps == [vd.WATCH_SECONDS] * 2, (out, naps)


def test_watch_does_not_wait_forever_for_a_last_line_and_without_it_never_waits():
    """🔴 강제로 꺼진 배포에는 종료 줄이 없다 — 정한 만큼만 기다리고, 덜 셌다고 말한다."""
    code, out, naps = _watch(_Ending(99), "--watch")
    assert code == 0 and "덜 셌을" in out and len(naps) == vd.TRIES, (out, naps)
    _, out, naps = _watch(_Ending(99))
    assert "덜 셌을" in out and not naps


def test_a_deploy_that_dies_while_watch_waits_is_not_called_healthy():
    """🔴 기다린 뒤에는 목록부터 다시 읽는다 — 기다리기 전의 목록으로 «떠 있다» 고 하지 않는다."""
    fake = _Ending(1)

    def nap(_seconds):
        fake.deployments = [_deployment("CRASHED"), _before()]

    lines = []
    code = vd.main([_SHA, "--watch"], run=fake, out=lines.append, now=_NOW, railway_exe="railway", sleep=nap)
    assert code == 1 and "CRASHED" in "\n".join(lines), lines


class _Flaky(_Turns):
    """목록 조회가 정한 차례에 실패한다 / the listing fails on the given turns."""

    def __init__(self, fails, *statuses):
        super().__init__(*statuses)
        self.fails, self.asked = set(fails), 0

    def __call__(self, args):
        if args[1:3] == ["deployment", "list"]:
            self.asked += 1
            if self.asked in self.fails:
                raise vd.CommandFailed(args, 1)
        return super().__call__(args)


@pytest.mark.parametrize("fails", [{1}, {2}, {1, 2}, {1, 2, 4, 5}])
def test_watch_survives_a_listing_that_fails_now_and_then(fails):
    code, out, _naps = _watch(_Flaky(fails, "WAITING", "WAITING", "SUCCESS"), "--watch")
    assert code == 0, out


def test_watch_gives_up_when_the_listing_keeps_failing():
    """🔴 계속 못 읽으면 판정 불가로 끝난다 — 기다리지 않는 호출은 한 번에 끝난다."""
    code, out, naps = _watch(_Flaky(range(1, 99), "SUCCESS"), "--watch")
    assert code == 2 and len(naps) == vd.TRIES - 1 and "링크된 폴더" in out, (out, naps)
    code, _, naps = _watch(_Flaky({1}, "SUCCESS"))
    assert code == 2 and not naps


# --- 고정 검토가 찾은 것: 멈춘 명령 · 기다리는 사이의 교체 · 다시 시작한 배포 -------------------

class _Stuck(_Ending):
    """`what` 이 든 명령이 `turn` 번째에 시간을 넘긴다 / the matching command times out on that turn."""

    def __init__(self, what, turn, reads=1):
        super().__init__(reads)
        self.what, self.turn, self.seen = what, turn, 0

    def __call__(self, args):
        if self.what in " ".join(args):
            self.seen += 1
            if self.seen == self.turn:
                raise subprocess.TimeoutExpired(args, 120)
        return super().__call__(args)


@pytest.mark.parametrize(("what", "turn"), [("deployment list", 1), ("deployment list", 2), (f"logs {_OLD_ID}", 1)])
def test_a_command_that_hangs_once_does_not_fail_a_healthy_deploy(what, turn):
    """🔴 멈춘 명령 하나가 트레이스백(종료 1 = «문제»)이 되면 멀쩡한 배포를 고장으로 읽는다."""
    code, out, _naps = _watch(_Stuck(what, turn), "--watch")
    assert code == 0 and "기동 완료" in out, out


@pytest.mark.parametrize("what", ["deployment list", f"logs {_ID}"])
def test_a_command_that_hangs_without_watch_is_unmeasured_not_a_problem(what):
    code, _ = _main(_Stuck(what, 1))
    assert code == 2


@pytest.mark.parametrize("answer", ['{"error": "try again"}', '["x"]'])
def test_watch_reads_again_when_the_listing_is_not_a_list(answer):
    fake = _Ending(-1)
    answers = [answer]

    def run(args):
        return answers.pop() if args[1:3] == ["deployment", "list"] and answers else fake(args)

    code, out, naps = _watch(run, "--watch")
    assert code == 0 and len(naps) == 1, out
    answers.append(answer)
    assert _main(run)[0] == 2


def test_a_deploy_replaced_while_watch_waits_is_judged_by_its_logs():
    """🔴 기다리는 사이 다음 머지가 이 배포를 교체했다 — 지워지는 중(REMOVING)은 모르는 상태가 아니다."""
    fake = _Ending(1)
    newer = "e" * 40

    def nap(_seconds):
        fake.deployments = [_deployment(sha=newer, ident="newer-id", created="2026-12-03T14:50:00.000Z"),
                            _deployment("REMOVING"), _before()]
        fake.relations = {**_ORDER, newer: "ahead"}

    lines = []
    code = vd.main([_SHA, "--watch"], run=fake, out=lines.append, now=_NOW, railway_exe="railway", sleep=nap)
    assert code == 0 and "REMOVING" in "\n".join(lines), lines


def test_a_previous_deploy_that_started_again_has_not_finished():
    """🔴 종료 줄은 마지막 기동 뒤에 있어야 한다 — 다시 시작한 배포는 아직 돈다."""
    again = "INFO:     Application startup complete."
    logs = {_OLD_ID: _started_at("14:05:00", _ENDED, again), _ID: _started_at("14:45:00")}
    _, out = _main(_Fake(deployments=[_deployment(), _before()], relations=_ORDER, logs_of=logs))
    assert "덜 셌을 수 있다" in _previous_line(out), out


# witness-corpus: Railway 가 문서에 적은 다른 상태(잠듦 · 승인 대기)와 앞으로 생길 수 있는 이름 — 로그로 «정상» 이라 하면 안 된다
_UNKNOWN_STATUSES = ["SLEEPING", "NEEDS_APPROVAL", "removing", "REMOVE_FAILED"]


@pytest.mark.parametrize("status", _UNKNOWN_STATUSES)
def test_a_status_we_do_not_know_is_never_judged_by_its_logs(status):
    """🔴 건강한 로그가 있어도 모르는 상태는 판정 불가다."""
    code, out = _main(_Fake(deployments=[_deployment(status)]))
    assert code == 2 and "모른다" in out, out


def test_a_docs_only_merge_is_not_a_problem_when_the_file_list_hangs():
    """🔴 멈춘 `gh` 하나로 문서만 바꾼 머지를 «문제» 로 읽지 않는다 — 못 읽은 것은 판정 불가다."""
    fake = _Stuck("per_page=100", 1)
    fake.deployments, fake.files = [_deployment("SKIPPED", skipped="No changes to watched files")], ["docs/a.md"]
    assert _main(fake)[0] == 2
    assert _main(fake)[0] == 0


@pytest.mark.parametrize("rising", [("Starting Container",), ("Starting Container", "INFO:     Started server process [1]"),
                                    ("INFO:     Started server process [1]",)])
def test_a_previous_deploy_that_is_coming_up_again_has_not_finished(rising):
    """🔴 다시 뜨는 중이면 기동 완료 줄이 아직 없어도 끝난 것이 아니다."""
    logs = {_OLD_ID: _started_at("14:05:00", _ENDED, *rising), _ID: _started_at("14:45:00")}
    _, out = _main(_Fake(deployments=[_deployment(), _before()], relations=_ORDER, logs_of=logs))
    assert "덜 셌을 수 있다" in _previous_line(out), out


def test_a_deploy_pushed_out_before_it_started_cannot_be_judged():
    """🔴 뜨기 전에 뒤 배포에 밀려 지워지는 중이면 기동 줄이 없는 것이 고장은 아니다 — 판정 불가로 남긴다."""
    logs = {_ID: _jsonl(["Starting Container"])}
    code, out = _main(_Fake(deployments=[_deployment("REMOVING"), _NEWER], relations=_ORDER, logs_of=logs))
    assert code == 2 and "기동하기 전" in out, out
