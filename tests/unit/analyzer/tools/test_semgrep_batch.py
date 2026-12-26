"""semgrep 은 한 분석에 한 번만 뜬다 (회고 2026-12-25 P2-5).

파일마다 띄우면 시작 비용이 파일 수만큼 들어 60초 기한이 약 11개에서 넘쳤다. 한 번에 돌린 결과를 파일별로 나누고,
나눌 수 없으면 전처럼 그 파일만 따로 돌린다 — 판정은 파일마다 돌릴 때와 같아야 한다.
semgrep starts once per analysis; its output is split per file, and a file it cannot be split for runs alone.
"""
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.analyzer.io import static
from src.analyzer.pure import registry
from src.constants import STATIC_ANALYSIS_TIMEOUT
from src.github_client.models import ChangedFile
from src.worker.pipeline import _run_static_with_timeout

_RUN = "src.analyzer.io.tools.semgrep.subprocess.run"
_FILES = [("a.py", "A = 1\n"), ("b.js", "let b = 1;\n"), ("c.py", "C = 1\n")]


class _Semgrep:
    """가짜 semgrep — 받은 대상마다 결과 하나를 낸다. `tamper` 로 묶음 실행의 출력을 바꾼다."""

    def __init__(self, tamper=None):
        self.calls, self._tamper = [], tamper

    def __call__(self, cmd, **_kwargs):
        targets = [a for a in cmd if Path(a).stem == "analyze"]
        self.calls.append(targets)
        body = {
            "results": [{"check_id": "r", "path": t, "start": {"line": 1},
                         "extra": {"severity": "WARNING", "message": Path(t).read_text(encoding="utf-8")}}
                        for t in targets],
            "errors": [], "paths": {"scanned": list(targets)},
        }
        code = 0
        if len(targets) > 1 and self._tamper:
            code = self._tamper(body, targets) or 0
        return subprocess.CompletedProcess(cmd, code, json.dumps(body), "")


@pytest.fixture
def only_semgrep(monkeypatch):
    """다른 분석기를 빼고 semgrep 만 남긴다. / Leave semgrep as the only analyzer."""
    tools = [a for a in registry.REGISTRY if a.name == "semgrep"]
    assert len(tools) == 1
    monkeypatch.setattr(static, "REGISTRY", tools)
    monkeypatch.setattr("src.analyzer.io.tools.semgrep.shutil.which", lambda _n: "semgrep")
    return tools[0]


async def _analyze(fake, files=None, repo_config=None):
    with patch(_RUN, side_effect=fake):
        results, incomplete = await _run_static_with_timeout(
            [ChangedFile(n, c, "@@") for n, c in (files or _FILES)], repo_config=repo_config)
    return {r.filename: r for r in results}, incomplete


async def test_semgrep_starts_once_and_each_file_gets_its_own_findings(only_semgrep):
    """🔴 세 파일에 한 번 — 결과는 제 파일로 간다."""
    fake = _Semgrep()
    results, incomplete = await _analyze(fake)
    assert [len(c) for c in fake.calls] == [3]
    assert {n: [i.message for i in r.issues] for n, r in results.items()} == {n: [c] for n, c in _FILES}
    assert {n: r.issues[0].language for n, r in results.items()} == {"a.py": "python", "b.js": "javascript", "c.py": "python"}
    assert incomplete is False


def _exit_7(body, _targets):
    body["results"] = []
    return 7


def _unknown_path(body, _targets):
    body["results"][0]["path"] = "/elsewhere/analyze.py"


@pytest.mark.parametrize("tamper", [_exit_7, _unknown_path], ids=["실패한 실행", "어느 파일인지 모르는 결과"])
async def test_an_unusable_batch_falls_back_to_one_run_per_file(only_semgrep, tamper):
    """🔴 묶음을 믿을 수 없으면 파일마다 돌린다 — 이슈 0건으로 넘어가지 않는다. 묶음은 다시 시도하지 않는다."""
    fake = _Semgrep(tamper)
    results, incomplete = await _analyze(fake)
    assert [len(c) for c in fake.calls] == [3, 1, 1, 1]
    assert [len(r.issues) for r in results.values()] == [1, 1, 1]
    assert incomplete is False


async def test_a_batch_that_times_out_falls_back_too(only_semgrep):
    class _Slow(_Semgrep):
        def __call__(self, cmd, **kwargs):
            done = super().__call__(cmd, **kwargs)
            if len(self.calls[-1]) > 1:
                raise subprocess.TimeoutExpired(cmd, 30)
            return done
    fake = _Slow()
    results, incomplete = await _analyze(fake)
    assert [len(c) for c in fake.calls] == [3, 1, 1, 1] and incomplete is False
    assert all(r.issues for r in results.values())


async def test_a_file_the_batch_skipped_runs_alone(only_semgrep):
    """묶음이 훑지 않은 파일 하나만 따로 돌린다."""
    def skip_first(body, targets):
        body["paths"]["scanned"].remove(targets[0])
        body["results"].pop(0)
    fake = _Semgrep(skip_first)
    results, _ = await _analyze(fake)
    assert [len(c) for c in fake.calls] == [3, 1]
    assert [i.message for i in results["a.py"].issues] == ["A = 1\n"]


def _rule_timeout(path_of):
    def tamper(body, targets):
        error = {"type": "Timeout", "message": "t"}
        if path_of(targets):
            error["path"] = path_of(targets)
        body["errors"].append(error)
    return tamper


_WHERE = pytest.mark.parametrize(("path_of", "alone"), [
    (lambda targets: targets[1], ["b.js"]), (lambda targets: None, ["a.py", "b.js", "c.py"]),
], ids=["한 파일의 규칙", "어느 파일인지 안 적힘"])


@_WHERE
async def test_a_file_with_an_unfinished_rule_runs_alone(only_semgrep, path_of, alone):
    """🔴 묶음의 규칙 제한은 짧다 — 거기서 못 끝낸 파일만 제 시간을 받아 따로 돈다. 어느 파일인지 모르면 전부다."""
    fake = _Semgrep(_rule_timeout(path_of))
    results, incomplete = await _analyze(fake)
    assert [len(c) for c in fake.calls] == [3] + [1] * len(alone)
    assert all(len(r.issues) == 1 for r in results.values()) and incomplete is False


@_WHERE
async def test_a_rule_unfinished_even_alone_marks_the_right_files(only_semgrep, path_of, alone):
    """🔴 따로 돌려도 못 끝내면 그 파일이 미완료다 — 이슈 0건 · 완전으로 넘어가지 않는다."""
    class _Never(_Semgrep):
        def __call__(self, cmd, **kwargs):
            done = super().__call__(cmd, **kwargs)
            if len(self.calls[-1]) == 1:
                body = json.loads(done.stdout)
                body["errors"].append({"type": "Timeout", "message": "t", "path": self.calls[-1][0]})
                done.stdout = json.dumps(body)
            return done
    results, incomplete = await _analyze(_Never(_rule_timeout(path_of)))
    assert sorted(n for n, r in results.items() if r.incomplete) == alone and incomplete is True


async def test_one_heavy_file_cannot_hold_the_batch(only_semgrep):
    """🔴 772KB 파일 하나가 묶음을 30초 붙잡아 버려지게 했다 — 묶음은 규칙마다 짧게 주고 한 번 넘긴 파일을 놓는다.
    따로 도는 실행은 전처럼 도구 제한을 그대로 받는다."""
    commands = []

    class _Seen(_Semgrep):
        def __call__(self, cmd, **kwargs):
            commands.append(cmd)
            return super().__call__(cmd, **kwargs)
    await _analyze(_Seen(_rule_timeout(lambda targets: targets[1])))
    batch, alone = commands
    limit = [float(c[c.index("--timeout") + 1]) for c in (batch, alone)]
    assert batch.count("--timeout") == alone.count("--timeout") == 1
    assert 0 < limit[0] * 5 <= limit[1] == STATIC_ANALYSIS_TIMEOUT
    assert batch[batch.index("--timeout-threshold") + 1] == "1" and "--timeout-threshold" not in alone


async def test_files_semgrep_does_not_read_are_left_out(only_semgrep):
    fake = _Semgrep()
    await _analyze(fake, [("a.py", "A = 1\n"), ("README.md", "# x\n"), ("blank.py", " \n"), ("b.py", "B = 1\n")])
    assert [len(c) for c in fake.calls] == [2]


async def test_a_disabled_semgrep_never_starts(only_semgrep):
    fake = _Semgrep()
    await _analyze(fake, repo_config=SimpleNamespace(disabled_tools=["semgrep"]))
    assert fake.calls == []


@pytest.mark.skipif(shutil.which("semgrep") is None, reason="semgrep 바이너리 없음 — CI · 이미지에서 잰다")
@pytest.mark.timeout(300)
async def test_the_real_binary_gives_the_same_issues_either_way(only_semgrep):
    """🔴 실물 — 한 번에 돌린 결과가 파일마다 돌린 결과와 같다."""
    files = [
        ("a.py", "import subprocess\n\n\ndef f(x):\n    subprocess.Popen(x, shell=True)\n"),
        ("clean.py", "VALUE = 1\n"),
        ("dir/a.py", "import hashlib\n\n\ndef g(x):\n    return hashlib.md5(x)\n"),
        ("c.js", "function h(x) {\n  eval(x);\n}\n"),
    ]
    alone = {n: static.analyze_file(n, c).issues for n, c in files}
    results, incomplete = await _run_static_with_timeout([ChangedFile(n, c, "@@") for n, c in files])
    assert incomplete is False
    assert {r.filename: r.issues for r in results} == alone
    assert alone["a.py"] and alone["dir/a.py"] and not alone["clean.py"], "전제 붕괴 — 표본이 룰에 안 걸린다"
