"""GitHub 이 파일을 돌려주지 못할 때 — 로컬 HTTP 서버와 진짜 PyGithub · 재시도 객체로 잰다.

PyGithub 는 5xx 재시도를 다 쓰면 `GithubException` 이 아니라 `requests` 의 예외를 낸다. 예외를 더블로 지어내면
그 사실이 시험에 안 보이므로 응답만 지어낸다.
When GitHub cannot return a file, measured with a local HTTP server and the real PyGithub client and retry object:
exhausted 5xx retries raise a `requests` exception, which a hand-made exception double would hide.
"""
import base64
import functools
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

import pytest
from github import Github

from src.github_client import diff


class _FakeGitHub:
    """리포 하나 · PR 하나. `answers` 는 파일 이름 → (상태, 헤더, 본문) 목록이고 마지막 것을 되풀이한다."""

    def __init__(self):
        self.answers, self.files, self.asked = {}, [], []
        self.release = threading.Event()
        owner = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 — http.server 가 정한 이름
                owner.answer(self)

            def log_message(self, *args):  # pylint: disable=arguments-differ
                """시험 출력에 요청 로그를 남기지 않는다."""

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()

    def answer(self, handler):
        path = unquote(urlparse(handler.path).path)
        repo = f"{self.url}/repos/o/r"
        status, headers = 200, {}
        if path == "/repos/o/r":
            body = {"url": repo, "full_name": "o/r"}
        elif path == "/repos/o/r/pulls/1":
            body = {"url": f"{repo}/pulls/1", "number": 1, "head": {"sha": "abc123"}}
        elif path == "/repos/o/r/pulls/1/files":
            body = [{"filename": n, "patch": "@@"} for n in self.files]
        else:
            name = path.removeprefix("/repos/o/r/contents/")
            self.asked.append(name)
            queue = self.answers.get(name, [_ok("x = 1\n")])
            status, headers, body = queue.pop(0) if len(queue) > 1 else queue[0]
            if status == "hang":
                self.release.wait(20)
                return
        raw = json.dumps(body).encode()
        try:
            handler.send_response(status)
            for key, value in {"Content-Type": "application/json", "Content-Length": str(len(raw)), **headers}.items():
                handler.send_header(key, value)
            handler.end_headers()
            handler.wfile.write(raw)
        except OSError:
            pass  # 시간 초과로 먼저 끊은 클라이언트 / the client gave up first


def _ok(text):
    return 200, {}, {"type": "file", "encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


_BAD_GATEWAY = (502, {}, {"message": "Server Error"})
_HANG = ("hang", {}, {})


def _rate_limited(seconds):
    return 403, {"X-RateLimit-Reset": str(int(time.time()) + seconds)}, {"message": "API rate limit exceeded for user"}


def _retry_after(status, seconds):
    return status, {"Retry-After": str(seconds)}, {"message": "You have exceeded a secondary rate limit"}


@pytest.fixture
def hub(monkeypatch):
    """제품이 만드는 클라이언트의 주소만 로컬 서버로 돌린다 / only the client's address is redirected."""
    fake = _FakeGitHub()
    monkeypatch.setattr(diff, "Github", functools.partial(Github, base_url=fake.url, seconds_between_requests=0))
    yield fake
    fake.close()


@pytest.fixture(autouse=True)
def slept(monkeypatch):
    """재시도 사이의 대기를 자지 않고 적는다 / record waits instead of sleeping."""
    waits = []
    monkeypatch.setattr("time.sleep", waits.append)
    return waits


def _collect(hub, *names):
    hub.files = list(names)
    return {f.filename: f for f in diff.get_pr_files("token", "o/r", 1)}


@pytest.mark.parametrize("answer", [
    _BAD_GATEWAY, _HANG, _rate_limited(3600), _retry_after(403, 3600), _retry_after(429, 3600), _retry_after(503, 3600),
], ids=["bad-gateway", "timeout", "rate-limit", "retry-after-403", "retry-after-429", "retry-after-503"])
def test_one_unreachable_file_is_unanalyzed_and_the_rest_are_read(hub, slept, monkeypatch, answer):
    """그 파일만 «미분석» 이고 나머지는 읽는다. 한 시간을 기다리라는 응답을 기다리지 않는다."""
    monkeypatch.setattr(diff, "HTTP_CLIENT_TIMEOUT", 1)
    hub.answers["src/bad.py"] = [answer]
    got = _collect(hub, "src/a.py", "src/bad.py", "src/b.py")
    assert {n: (f.content, f.fetch_failed) for n, f in got.items()} == {
        "src/a.py": ("x = 1\n", False), "src/bad.py": ("", True), "src/b.py": ("x = 1\n", False)}
    assert sum(slept) < 60


def test_a_short_outage_is_retried(hub, slept):
    """부정 통제 — 금방 낫는 장애는 간격을 두고 다시 물어 읽는다."""
    hub.answers["src/a.py"] = [_BAD_GATEWAY, _BAD_GATEWAY, _ok("y = 2\n")]
    got = _collect(hub, "src/a.py")["src/a.py"]
    assert (got.content, got.fetch_failed) == ("y = 2\n", False)
    assert sum(slept) > 0


def test_a_short_wait_github_asks_for_is_respected(hub, slept):
    """부정 통제 — 상한 안의 `Retry-After` 는 그만큼 기다렸다 다시 묻는다."""
    hub.answers["src/a.py"] = [_retry_after(403, 5), _ok("y = 2\n")]
    assert _collect(hub, "src/a.py")["src/a.py"].content == "y = 2\n"
    assert 5 in slept


def test_an_outage_stops_asking_for_the_remaining_files(hub):
    """잇달아 실패하면 남은 파일은 묻지 않고 «미분석» 으로 둔다 — 파일 수만큼 기다리지 않는다."""
    names = [f"src/f{i}.py" for i in range(12)]
    hub.answers.update({n: [_BAD_GATEWAY] for n in names})
    got = _collect(hub, *names)
    assert [got[n].fetch_failed for n in names] == [True] * 12
    assert set(hub.asked) == set(names[:2])


def test_scattered_failures_do_not_stop_the_reading(hub):
    """부정 통제 — 사이에 읽힌 파일이 있으면 잇달은 실패가 아니다 / a success in between resets the count."""
    for name in ("src/b1.py", "src/b2.py", "src/b3.py"):
        hub.answers[name] = [_BAD_GATEWAY]
    got = _collect(hub, "src/b1.py", "src/a.py", "src/b2.py", "src/b.py", "src/b3.py", "src/c.py")
    assert [n for n, f in got.items() if not f.fetch_failed] == ["src/a.py", "src/b.py", "src/c.py"]


def test_deleted_files_are_not_an_outage(hub):
    """부정 통제 — 404 가 이어져도(파일을 여럿 지운 PR) 나머지를 읽는다."""
    for name in ("src/d1.py", "src/d2.py", "src/d3.py"):
        hub.answers[name] = [(404, {}, {"message": "Not Found"})]
    got = _collect(hub, "src/d1.py", "src/d2.py", "src/d3.py", "src/a.py")
    assert [f.fetch_failed for f in got.values()] == [False] * 4
    assert got["src/a.py"].content == "x = 1\n"


@pytest.mark.parametrize("name,failed,uncovered", [
    ("src/a.py", True, None),
    ("conf/init.lua", False, "lua"),
    ("run.sc", False, "scala"),
    ("bin/deploy", True, None),
], ids=["analyzed", "no-analyzer", "extension-no-analyzer-reads", "language-unknown"])
def test_an_unreachable_file_blocks_only_when_an_analyzer_would_read_it(hub, name, failed, uncovered):
    """분석기가 없는 언어는 막지 않고 «미커버» 로 드러낸다. 이름으로 언어를 모르면(내용도 못 봤다) 막는 쪽이다."""
    hub.answers[name] = [_BAD_GATEWAY]
    got = _collect(hub, name)[name]
    assert (got.fetch_failed, got.uncovered_language) == (failed, uncovered)
