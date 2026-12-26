"""pylint 도 한 분석에 파일마다 뜨지 않는다 (회고 2026-12-25 P2-5b).

Python 파일 20개짜리 PR 에서 pylint 가 60초 기한의 8할을 썼다. 한 번에 돌린 결과를 파일별로 나누고, 믿을 수 없으면 전처럼
그 파일만 따로 돌린다 — 판정은 파일마다 돌릴 때와 같아야 한다.
pylint starts once per group of files; its output is split per file, and a file it cannot be split for runs alone.
"""
import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from src.analyzer.io import static
from src.analyzer.io.tools import python as tools
from src.analyzer.pure import registry
from src.github_client.models import ChangedFile
from src.worker.pipeline import _run_static_with_timeout

_FILES = [("a.py", "A = 1\n"), ("b.py", "B = 1\n"), ("c.py", "C = 1\n")]


class _Pylint:
    """가짜 pylint — 받은 파일마다 결과 하나를 낸다. `tamper` 로 묶음 실행의 출력을 바꾼다."""

    def __init__(self, tamper=None):
        self.calls, self.disabled, self._tamper = [], [], tamper

    def __call__(self, cmd, **_kwargs):
        targets = [a for a in cmd if Path(a).stem == "analyze"]
        self.calls.append(targets)
        self.disabled.append(next(a for a in cmd if a.startswith("--disable=")))
        texts = {t: Path(t).read_text(encoding="utf-8") for t in targets}
        if "--output-format=json" in cmd:
            items = [{"type": "warning", "line": 1, "path": t, "message": texts[t]} for t in targets]
            return subprocess.CompletedProcess(cmd, 4, json.dumps(items), "")
        template = next(a for a in cmd if a.startswith("--msg-template=")).removeprefix("--msg-template=")
        # 진짜처럼 파일을 보기 시작할 때 한 줄, 그 뒤에 그 파일의 결과 / as the real tool: a start line, then the messages
        run = [(f"{t} ({i} of {len(targets)})", template.format(abspath=t, category="warning", line=1, msg=texts[t].strip()))
               for i, t in enumerate(targets, 1)]
        code = (self._tamper(run, targets) if self._tamper else None) or 4
        out = "\n".join(["Get ASTs.", *(f"AST for {t}" for t in targets), *(line for pair in run for line in pair), ""])
        if code == "timeout":
            raise subprocess.TimeoutExpired(cmd, 30, output=out.encode("utf-8"))
        return subprocess.CompletedProcess(cmd, code, out, "")


@pytest.fixture
def only_pylint(monkeypatch):
    """다른 분석기를 빼고 pylint 만 남긴다. / Leave pylint as the only analyzer."""
    found = [a for a in registry.REGISTRY if a.name == "pylint"]
    assert len(found) == 1
    monkeypatch.setattr(static, "REGISTRY", found)
    monkeypatch.setattr("src.analyzer.io.tools.python.shutil.which", lambda _n: "pylint")


async def _analyze(fake, files=None, repo_config=None):
    with patch("src.analyzer.io.tools.python.subprocess.run", side_effect=fake):
        results, incomplete = await _run_static_with_timeout(
            [ChangedFile(n, c, "@@") for n, c in (files or _FILES)], repo_config=repo_config)
    return {r.filename: r for r in results}, incomplete


def _own(results):
    return {n: [i.message.strip() + "\n" for i in r.issues] for n, r in results.items()}


@pytest.mark.usefixtures("only_pylint")
async def test_pylint_starts_once_and_each_file_gets_its_own_findings():
    """🔴 세 파일에 한 번 — 결과는 제 파일로 간다."""
    fake = _Pylint()
    results, incomplete = await _analyze(fake)
    assert [len(c) for c in fake.calls] == [3]
    assert _own(results) == {n: [c] for n, c in _FILES} and incomplete is False


@pytest.mark.usefixtures("only_pylint")
async def test_test_files_keep_their_own_rules():
    """🔴 시험 파일은 끄는 규칙이 다르다 — 섞어 돌리면 한쪽의 규칙이 다른 쪽에 걸린다."""
    files = [("a.py", "A = 1\n"), ("tests/test_a.py", "T = 1\n"), ("b.py", "B = 1\n"), ("tests/test_b.py", "U = 1\n")]
    fake = _Pylint()
    results, _ = await _analyze(fake, files)
    assert [len(c) for c in fake.calls] == [2, 2] and _own(results) == {n: [c] for n, c in files}
    assert ["W0212" in d for d in fake.disabled] == [False, True]


@pytest.mark.usefixtures("only_pylint")
async def test_a_batch_has_a_size_limit(monkeypatch):
    """묶음도 30초 제한을 받는다 — 파일이 많으면 나눠 돌린다."""
    monkeypatch.setattr(tools, "_PYLINT_BATCH_FILES", 2)
    files = [(f"{c}.py", f"{c.upper()} = 1\n") for c in "abcde"]
    fake = _Pylint()
    results, _ = await _analyze(fake, files)
    assert [len(c) for c in fake.calls] == [2, 2, 1] and _own(results) == {n: [c] for n, c in files}


def _unknown_path(run, targets):
    run[0] = (run[0][0], run[0][1].replace(targets[0], "/elsewhere/analyze.py"))


def _nothing(run, _targets):
    run.clear()
    return 32


@pytest.mark.usefixtures("only_pylint")
@pytest.mark.parametrize("tamper", [_unknown_path, _nothing], ids=["모르는 경로", "사용법 오류"])
async def test_an_unusable_batch_falls_back_to_one_run_per_file(tamper):
    """🔴 묶음을 믿을 수 없으면 파일마다 돌린다 — «이슈 0건» 으로 넘어가지 않는다. 묶음은 다시 시도하지 않는다."""
    fake = _Pylint(tamper)
    results, incomplete = await _analyze(fake)
    assert [len(c) for c in fake.calls] == [3, 1, 1, 1]
    assert _own(results) == {n: [c] for n, c in _FILES} and incomplete is False


def _cut_short(code):
    def tamper(run, _targets):
        run[1] = (run[1][0], "")   # 둘째 파일을 보던 중 / while on the second file
        del run[2:]
        return code
    return tamper


@pytest.mark.usefixtures("only_pylint")
@pytest.mark.parametrize("code", ["timeout", 1, -9, 137], ids=["시간 초과", "죽음", "강제 종료", "셸이 옮긴 강제 종료"])
async def test_a_batch_cut_short_keeps_the_files_it_finished(code):
    """🔴 묶음이 시간을 넘겨도 끝낸 파일의 결과는 쓴다. 보던 파일과 못 본 파일만 따로 돈다 — 보던 파일을 «이슈 0건» 으로
    받지 않는다."""
    fake = _Pylint(_cut_short(code))
    results, incomplete = await _analyze(fake)
    assert [len(c) for c in fake.calls] == [3, 1, 1]
    assert _own(results) == {n: [c] for n, c in _FILES} and incomplete is False


@pytest.mark.usefixtures("only_pylint")
async def test_a_file_the_batch_never_reached_runs_alone():
    """제대로 끝났다고 해도 진행 줄이 없는 파일은 안 본 것이다 / no progress line means not looked at, whatever the exit."""
    fake = _Pylint(lambda run, _targets: run.pop(1) and None)
    results, _ = await _analyze(fake)
    assert [len(c) for c in fake.calls] == [3, 1] and _own(results) == {n: [c] for n, c in _FILES}


@pytest.mark.usefixtures("only_pylint")
async def test_a_file_with_a_fatal_error_runs_alone():
    """치명 오류를 낸 파일만 따로 돌려 그 결과로 정한다 / only the file with a fatal error runs again."""
    def fatal(run, _targets):
        run[1] = (run[1][0], run[1][1].replace("\twarning\t", "\tfatal\t"))
    fake = _Pylint(fatal)
    results, _ = await _analyze(fake)
    assert [len(c) for c in fake.calls] == [3, 1] and _own(results) == {n: [c] for n, c in _FILES}


@pytest.mark.usefixtures("only_pylint")
async def test_a_message_of_several_lines_stays_whole():
    def two_lines(run, _targets):
        run[0] = (run[0][0], run[0][1] + "\n둘째 줄\t탭")
    results, _ = await _analyze(_Pylint(two_lines))
    assert [i.message for i in results["a.py"].issues] == ["A = 1\n둘째 줄\t탭"]
    assert _own(results)["b.py"] == ["B = 1\n"]


# witness-corpus: 우리가 붙이는 파일 이름과 같은 모듈을 가져오는 여러 꼴 — 묶으면 다른 사용자의 파일로 풀린다(Grok 4af104b1 반례에서 넓힘)
_IMPORTS_OUR_NAME = ["import analyze\n", "from analyze import VALUE\n", "import os, analyze as a\n", "import os, \\\n    analyze\n",
                     "def f():\n    import\tanalyze.core\n"]


@pytest.mark.usefixtures("only_pylint")
@pytest.mark.parametrize("source", _IMPORTS_OUR_NAME)
async def test_a_file_that_imports_our_temp_name_runs_alone(source):
    """🔴 묶음의 파일은 모두 `analyze.py` 다 — `analyze` 를 가져오는 파일을 섞으면 남의 파일을 그 모듈로 읽는다."""
    fake = _Pylint()
    await _analyze(fake, [("a.py", "A = 1\n"), ("uses.py", source), ("b.py", "analyzer = 1\n")])
    assert sorted(len(c) for c in fake.calls) == [1, 2]


@pytest.mark.skipif(shutil.which("pylint") is None, reason="pylint 없음")
async def test_the_real_binary_gives_the_same_issues_either_way(monkeypatch):
    """🔴 진짜 pylint — 한 번에 돌려도 파일마다 돌린 것과 이슈가 같다."""
    monkeypatch.setattr(static, "REGISTRY", [a for a in registry.REGISTRY if a.name == "pylint"])
    files = [
        ("a.py", "import os\n\n\ndef f(x=[]):\n    return x\n"),
        ("clean.py", "VALUE = 1\n"),
        ("uses.py", "import analyze  # pylint: disable=import-self\n\n\ndef f():\n    return analyze.VALUE\n"),
        ("broken.py", "def (:\n"),
        ("dir/a.py", "def g(items):\n    for i in range(len(items)):\n        print(items[i])\n    return undefined_name\n"),
        ("tests/test_a.py", "import os\n\n\ndef test_x(obj):\n    assert obj._hidden\n    eval('1')\n"),
        ("tests/test_b.py", "def test_y():\n    try:\n        pass\n    except:\n        pass\n"),
    ]
    real, calls = subprocess.run, []

    def seen(cmd, **kwargs):
        calls.append(sum(Path(a).stem == "analyze" for a in cmd))
        return real(cmd, **kwargs)

    def shape(result):
        return sorted((i.line, i.severity, i.message) for i in result.issues), result.incomplete
    with patch("src.analyzer.io.tools.python.subprocess.run", side_effect=seen):
        together, _ = await _run_static_with_timeout([ChangedFile(n, c, "@@") for n, c in files])
    assert calls == [4, 1, 2], "묶음이 버려지고 파일마다 돌았다"
    alone = [static.analyze_file(n, c) for n, c in files]
    assert {r.filename: shape(r) for r in together} == {r.filename: shape(r) for r in alone}
    assert sum(len(r.issues) for r in alone) >= 5
