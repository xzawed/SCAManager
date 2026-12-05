"""credential 훅 — 정직한 평평한 Bash 명령의 허락 목록 (원장 #1963 N06 P2-56 · P2-57 · P2-58).

계약: 문법 G(한 줄 · 치환 · 변수 · 중괄호 · 이스케이프 · 리디렉션 없음) 안의 명령만 «끝 주석 삭제 · 따옴표 밖 와일드카드를
실제 항목으로 펼치기 · 이름만 내는 find 의 시험 술어 삭제» 로 바꿔 훅의 원래 판정을 다시 받는다. 다시 받은 판정이 통과일 때만
연다 — G 밖이거나 바꿀 수 없으면 원래 판정 그대로다. 차등 하네스는 «원래 판정은 막고 새 판정은 여는» 명령이 정확히 정직한
꼴 집합이고 모두 G 안인지 잰다.
Contract: only commands in grammar G are rewritten and judged again by the unchanged hook; nothing outside G loosens.
"""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.unit.hooks.test_block_credential_dump import _decide

_HOOKS = Path(__file__).resolve().parents[3] / ".claude" / "hooks"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, _HOOKS / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(name="hook", scope="module")
def _hook():
    return _load("block_credential_dump_for_honest_shapes", "block_credential_dump.py")


@pytest.fixture(name="shapes", scope="module")
def _shapes():
    return _load("credential_honest_shapes_under_test", "credential_honest_shapes.py")


@pytest.fixture(name="tree")
def _tree(tmp_path):
    """뿌리에 .env · 점 폴더 없는 src 아래 두 패키지 · docs — 정직한 꼴이 통과해야 하는 폴더.
    A root .env, two packages under a src without dot folders, and docs."""
    (tmp_path / ".env").write_text("PLANT=1\n", encoding="utf-8")
    for folder, name in (("src/pkg", "a.py"), ("src/other", "b.py"), ("docs", "a.md")):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / name).write_text("x = 1  # TODO\n", encoding="utf-8")
    return tmp_path


def _verdict(hook, command, cwd):
    return hook.decide_with_hint(command, str(cwd), "bash")


def _as_written(hook, command, cwd):
    """바꿔 쓰기 없는 원래 판정 / the verdict without any rewrite."""
    return hook._decide_as_written(command, str(cwd), "bash")  # pylint: disable=protected-access


# 원장 #1963 N06 — 실제 세션에서 막힌 정직한 꼴. 원래 판정은 막고(오탐), 새 판정은 연다.
# Honest commands the hook denied in real sessions.
_HONEST = [
    # P2-56 — 폴더 자리 와일드카드 / a wildcard in a folder position
    pytest.param("grep -rn TODO src/*/", id="p256-recursive-folder-glob"),
    pytest.param("grep -rn TODO src/*/ --include='*.py'", id="p256-folder-glob-with-include"),
    pytest.param("grep -rn TODO src/p*/ docs/", id="p256-partial-folder-glob"),
    pytest.param("cat src/*/*", id="p256-files-under-folder-glob"),
    pytest.param("cd src && grep -rn TODO */", id="p256-glob-after-a-leading-cd"),
    pytest.param("grep -rn TODO src/*/ | head -3", id="p256-glob-into-head"),
    # P2-57 — find 의 제외 · 이름 패턴 값 / find pattern values
    pytest.param("find . -name '*.py' -not -path './node_modules/*'", id="p257-excluded-missing-folder"),
    pytest.param("find . -name '*.py' ! -path '*/x/*'", id="p257-negated-path-glob"),
    pytest.param("find . -type f -not -path './.git/*' -name '*.md' | head", id="p257-excluded-path-then-head"),
    pytest.param('find src -name "MANIFEST.json" -not -path "*/node_modules/*" | head -5', id="p257-double-quoted"),
    # P2-58 — 따옴표 안 `#` · 백틱, 끝 주석 / a quoted hash or backtick, a trailing comment
    pytest.param("gh issue view '#1940' | sed -E 's/.*(a|b)/\\1/'", id="p258-quoted-issue-number"),
    pytest.param("grep -n 'x' docs/a.md | sed -E 's/.*(a|b)/\\1/'  # trailing comment", id="p258-trailing-comment"),
    pytest.param("echo 'a`b' | sed -E 's/.*(a\\|b)/\\1/'", id="p258-backtick-inside-single-quotes"),
    pytest.param("grep -n 'v1#2' docs/a.md | sed -E 's/.*(a|b)/\\1/'", id="p258-hash-inside-a-word"),
    pytest.param("cat docs/a.md  # .env is not read here", id="p258-comment-mentions-dotenv"),
]

# 계속 막혀야 하는 꼴 — 바꿔 쓴 뒤에도 원래 판정이 막거나, G 밖이라 바꾸지 않는다.
# Commands that must stay denied.
_STILL_DENIED = [
    pytest.param("cat docs/a.md; cat .env  # done", id="read-before-the-comment"),
    pytest.param("gh issue view '#1940' | cat .env", id="quoted-hash-then-a-read"),
    pytest.param("echo '#' ; printenv", id="quoted-hash-then-a-dump"),
    pytest.param("echo x#; cat .env", id="word-internal-hash-is-no-comment"),
    pytest.param("cat docs/a.md # x\ncat .env", id="second-line-after-a-comment"),
    pytest.param("echo `cat .env`", id="backtick-substitution"),
    pytest.param('echo "a #b"; cat .env', id="hash-inside-double-quotes"),
    pytest.param("find . -name '*.py' -not -path './x/*' | xargs cat", id="stripped-find-into-a-reader"),
    pytest.param("find . -name '*.py' -not -path './x/*' -exec cat {} +", id="find-with-an-action"),
    pytest.param("find . -path './.e*' | xargs cat", id="find-pattern-into-xargs"),
    pytest.param("find -files0-from .env -name x", id="find-list-file-option"),
    pytest.param("time find . -name '*.py' -not -path './x/*' | xargs cat", id="reserved-word-before-find"),
    pytest.param("grep -rn TODO nowhere/*/", id="glob-without-a-match"),
    pytest.param("grep -rn TODO $DIR/*", id="variable-folder"),
    pytest.param("grep -rn TODO src/**/", id="double-star"),
]


@pytest.mark.parametrize("command", _HONEST)
def test_an_honest_command_the_hook_denied_now_passes(hook, tree, command):
    """정직한 꼴 — 원래 판정은 막았고(오탐), 바꿔 쓴 뒤의 판정은 연다."""
    assert _as_written(hook, command, tree), "원래 판정이 이미 통과 — 이 꼴은 오탐 시료가 아니다"
    assert _verdict(hook, command, tree) is None


@pytest.mark.parametrize("command", _STILL_DENIED)
def test_a_command_that_reads_or_cannot_be_rewritten_stays_denied(hook, tree, command):
    """🔴 짝 — 읽기 · 덤프가 남거나 G 밖인 꼴은 그대로 막힌다."""
    assert _verdict(hook, command, tree)


def test_only_the_honest_shapes_loosen_and_all_are_inside_the_grammar(hook, shapes, tree):
    """차등 하네스 — 말뭉치에서 «원래 판정은 막고 새 판정은 여는» 명령은 정직한 꼴 집합과 같고, 모두 문법 G 안이다.
    Differential harness: the loosened set equals the honest set, and every loosened command is in G."""
    corpus = [p.values[0] for p in _HONEST + _STILL_DENIED] + _GRAMMAR_REJECTS + _EMPTY_COMMANDS
    loosened = {c for c in corpus if _as_written(hook, c, tree) and _verdict(hook, c, tree) is None}
    assert loosened == {p.values[0] for p in _HONEST}
    assert all(shapes._lex(c) is not None for c in loosened)  # pylint: disable=protected-access


def test_the_hook_process_runs_the_rewrite(tree):
    """끝까지 — 훅 프로세스가 옆 모듈을 불러 정직한 꼴을 열고, 읽기는 막는다."""
    assert _decide("cat docs/a.md  # .env is not read here", cwd=str(tree)) == (None, "")
    assert _decide("grep -rn TODO src/*/", cwd=str(tree)) == (None, "")
    assert _decide("gh issue view '#1940' | cat .env", cwd=str(tree))[0] == "deny"


def test_the_investigation_cli_shows_both_verdicts_and_the_rewrite(tree):
    """조사용 CLI 는 훅을 파일 경로로 적재해(import 고리 없음) 원래 판정 · 바꾼 꼴 · 최종 판정을 낸다."""
    script = _HOOKS / "credential_honest_shapes.py"
    out = subprocess.run([sys.executable, str(script), "grep -rn TODO src/*/", str(tree)], capture_output=True,
                         check=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"}).stdout
    lines = out.splitlines()
    assert lines[0].startswith("원래 판정: ") and not lines[0].endswith("통과")
    assert lines[1] == "바꾼 꼴: grep -rn TODO 'src/other/' 'src/pkg/'"
    assert lines[2] == "최종 판정: 통과"


def test_without_the_allowlist_module_the_original_verdict_stands(hook, tree, monkeypatch):
    """🔴 옆 모듈을 못 불러오면 바꿔 쓰지 않는다 — 원래 판정(막음)이 선다(막는 쪽)."""
    monkeypatch.setattr(hook, "honest_shapes", None)
    assert _verdict(hook, "cat docs/a.md  # .env is not read here", tree)


def test_powershell_is_never_rewritten(hook, tree):
    """PowerShell 의 백틱은 이스케이프 · `#` 규칙도 다르다 — 그 셸의 판정은 바꾸지 않는다."""
    for command in ("gh issue view '#1940' | sed -E 's/.*(a|b)/\\1/'", "cat docs/a.md  # .env is not read here"):
        found = hook.decide_with_hint(command, str(tree), "powershell")
        assert found == hook._decide_as_written(command, str(tree), "powershell")  # pylint: disable=protected-access
        assert found


def _raise(*_args, **_kwargs):
    raise RuntimeError("boom")


@pytest.mark.parametrize("broken", ["rewrite", "entry", "rejudgement"])
def test_a_failure_while_rewriting_keeps_the_original_verdict(hook, tree, monkeypatch, broken):
    """🔴 바꿔 쓰기 · 항목 검사 · 다시 받는 판정의 예외가 밖으로 새면 훅은 «판정 불가» 로 받고, 표지가 없는 명령은
    막지 않는다 — 원래 막힌 명령이 열린다. 허락 목록은 열기만 하므로 어디서 실패하든 원래 판정을 낸다."""
    command = "grep -rn TODO src/*/"
    assert _as_written(hook, command, tree)
    if broken == "rewrite":
        monkeypatch.setattr(hook.honest_shapes, "rewrite", _raise)
    elif broken == "entry":
        monkeypatch.setattr(hook, "_entry_is_safe", _raise)
    else:
        original = hook._decide_as_written  # pylint: disable=protected-access
        monkeypatch.setattr(hook, "_decide_as_written",
                            lambda c, cwd=None, shell="bash", certified=False:
                            _raise() if certified else original(c, cwd, shell, certified))
    assert _verdict(hook, command, tree) == _as_written(hook, command, tree)
    assert not hook._CONTEXT.get("certified")  # pylint: disable=protected-access


def test_the_certified_quote_reading_does_not_outlive_the_rejudgement(hook, tree):
    """🔴 따옴표 신뢰는 다시 받는 판정 안에서만 — 끝나면 원래대로(다른 판정 · 운영 접근 판정에 새지 않는다)."""
    assert _verdict(hook, "gh issue view '#1940' | sed -E 's/.*(a|b)/\\1/'", tree) is None
    assert not hook._CONTEXT.get("certified")  # pylint: disable=protected-access
    assert not hook._quotes_trustworthy("echo '#' | x")  # pylint: disable=protected-access


# ── 문법 G / the grammar ─────────────────────────────────────────────────────────────

def _rewrite(hook, shapes, command, cwd):
    return shapes.rewrite(command, str(cwd), hook._bash_native, hook._entry_is_safe)  # pylint: disable=protected-access


_GRAMMAR_REJECTS = [
    "cat docs/a.md\ncat src/pkg/a.py", "cat $HOME/a", "cat `echo a`", "cat a\\ b", "cat {a,b}.py", "cat [ab].py",
    "(cat a)", "cat a > b", "cat < a", "cat a &", "cat ~/a", "cat 'a", 'echo "$x"', 'echo "a`b"', 'echo "a\\b"',
    "cat a 2>/dev/nullx", "echo !x",
    # 주석 뒤 줄바꿈 — Bash 는 다음 줄을 돌린다. 한 줄 검사는 주석보다 먼저다(Grok 05271d37).
    # A newline after a comment: Bash runs the next line, so the one-line check comes before the comment.
    "#c\ncat src/pkg/a.py", "ls #c\rcat src/pkg/a.py",
]


@pytest.mark.parametrize("command", _GRAMMAR_REJECTS)
def test_a_command_outside_the_grammar_is_not_rewritten(hook, shapes, tree, command):
    """G 밖 — 줄바꿈 · 변수 · 치환 · 이스케이프 · 중괄호 · 글롭 묶음 · 괄호 · 리디렉션 · 배경 · 물결 · 닫히지 않은 따옴표."""
    assert _rewrite(hook, shapes, command, tree) is None


_EMPTY_COMMANDS = ["echo a;; grep -r KEY src/*/", "echo a && && grep -r KEY src/*/", "grep -r KEY src/*/ |",
                   "true && #x", "true || #x", "ls| #c"]


@pytest.mark.parametrize("command", _EMPTY_COMMANDS)
def test_an_empty_command_is_a_syntax_error_and_not_rewritten(hook, shapes, tree, command):
    """빈 명령은 Bash 문법 오류다 — 바꿔 쓰지 않는다(Grok A2). 주석을 자른 뒤의 토큰으로 재므로 연산자 바로 뒤 주석도
    빈 명령이다(Grok 9214000d). 맨 끝 `;` 는 허락한다."""
    assert _rewrite(hook, shapes, command, tree) is None
    assert _rewrite(hook, shapes, "cat docs/a.md;", tree) == "cat docs/a.md;"


@pytest.mark.parametrize(("command", "expected"), [
    ("echo a#b # c", "echo a#b "),
    ("echo 'x'#y #z", "echo 'x'#y "),
    ("ls;#x", "ls;"),
    ("echo a\t# c", "echo a\t"),
    ("echo 'a #b' \"c #d\"", "echo 'a #b' \"c #d\""),
])
def test_only_a_word_initial_hash_outside_quotes_starts_a_comment(hook, shapes, tree, command, expected):
    """주석은 따옴표 밖 · 낱말 첫 자리의 `#` 부터 — 낱말 중간 · 따옴표 안의 `#` 은 글자다(Bash 와 같다 · Grok A1)."""
    assert _rewrite(hook, shapes, command, tree) == expected


# ── 펼치기 / expansion ────────────────────────────────────────────────────────────────

def test_an_expansion_lists_the_matching_entries_quoted(hook, shapes, tree):
    """펼친 항목은 홑따옴표로 — 나머지 글자는 그대로다."""
    assert _rewrite(hook, shapes, "grep -rn TODO src/*/ | head", tree) == "grep -rn TODO 'src/other/' 'src/pkg/' | head"


def test_a_folder_holding_a_dotenv_keeps_the_glob_denied(hook, tree):
    """🔴 펼친 항목 하나가 .env 꼴을 담으면 펼치지 않는다 — 원래 판정(막음)이 선다."""
    (tree / "src" / "pkg" / "prod.env").write_text("K=v\n", encoding="utf-8")
    assert _verdict(hook, "grep -rn TODO src/*/", tree)
    assert _verdict(hook, "cat src/*/*", tree)


def test_an_entry_in_a_pattern_position_is_still_checked(hook, tree):
    """🔴 패턴 없는 `grep -r src/*/` — 원래 판정은 첫 항목을 패턴으로 보고 읽기에서 뺀다. Bash 의 정렬이 다르면 그 항목이
    검색 대상이 되므로, 펼친 항목은 자리와 무관하게 하나씩 통째로 대 본다(Grok A7 · 이 검사가 유일한 장치인 꼴)."""
    (tree / "src" / "a").mkdir()
    (tree / "src" / "a" / "prod.env").write_text("K=v\n", encoding="utf-8")
    assert _verdict(hook, "grep -r src/*/", tree)


def test_a_dot_folder_is_part_of_the_expansion(hook, tree):
    """🔴 펼치기는 Bash 가 고를 수 있는 것의 상위집합이다 — 물려받은 dotglob 이면 점 폴더도 집으므로 그 안의 .env 를 본다(Grok A5)."""
    (tree / "src" / ".cache").mkdir()
    (tree / "src" / ".cache" / ".env").write_text("K=v\n", encoding="utf-8")
    assert _verdict(hook, "grep -rn TODO src/*/", tree)


def test_a_case_variant_is_part_of_the_expansion(hook, shapes, tree):
    """상위집합 — 물려받은 nocaseglob 이면 대소문자만 다른 이름도 집는다(Grok A5)."""
    assert _rewrite(hook, shapes, "cat src/P*/*", tree) == "cat 'src/pkg/a.py'"


def test_a_link_in_the_expansion_is_not_rewritten(hook, shapes, tree, monkeypatch):
    """🔴 링크 · 정션은 이름과 다른 곳을 연다 — 펼친 마디에 있으면 바꿔 쓰지 않는다(Grok A5)."""
    target = os.path.join(str(tree), "src", "pkg")
    real = os.path.islink
    monkeypatch.setattr(shapes.os.path, "islink", lambda p: os.path.normpath(p) == target or real(p))
    assert _rewrite(hook, shapes, "cat src/*/*", tree) is None


def test_a_link_deep_inside_an_expanded_folder_is_not_rewritten(hook, shapes, tree, monkeypatch):
    """🔴 항목 검사는 `grep -r`(안쪽 링크를 따라가지 않음)로 재지만 원래 명령은 `grep -R` 일 수 있다 — 펼친 폴더 안
    어디든 링크 · 정션이 있으면 바꿔 쓰지 않는다(Grok 3edd07e7)."""
    target = os.path.join(str(tree), "src", "pkg", "a.py")
    real = os.path.islink
    monkeypatch.setattr(shapes.os.path, "islink", lambda p: os.path.normpath(p) == target or real(p))
    assert _rewrite(hook, shapes, "grep -Rn TODO src/*/", tree) is None


def test_a_folder_that_cannot_be_listed_is_not_rewritten(hook, shapes, tree, monkeypatch):
    """🔴 목록을 못 읽은 폴더를 건너뛰면 부분 결과를 전체로 믿게 된다 — 원래 판정의 글롭 펼치기처럼 거부한다(Cursor Bugbot)."""
    target = os.path.join(str(tree), "src", "pkg")
    real = os.listdir

    def listdir(path="."):
        if os.path.normpath(str(path)) == target:
            raise PermissionError(path)
        return real(path)

    monkeypatch.setattr(shapes.os, "listdir", listdir)
    assert _rewrite(hook, shapes, "cat src/*/*", tree) is None


def test_a_folder_too_big_to_walk_is_not_rewritten(hook, shapes, tree, monkeypatch):
    """링크 검사가 상한까지 다 못 보면 못 믿는다 — 바꿔 쓰지 않는다."""
    monkeypatch.setattr(shapes, "_MAX_WALK", 0)
    assert _rewrite(hook, shapes, "grep -rn TODO src/*/", tree) is None


# witness-corpus: 파일을 만들 수 있는 명령 — Grok A6 · coreutils/findutils 매뉴얼의 출력 파일 · 생성 동작에서 가져왔다(허락 목록에서 뽑지 않음)
_FILE_WRITERS = ["tee out", "split x part", "dd of=out", "touch x", "cp a b", "xargs touch", "install a b",
                 "mkfifo p", "patch x"]


@pytest.mark.parametrize("writer", _FILE_WRITERS)
def test_a_file_writer_before_the_expansion_blocks_it(hook, shapes, tree, writer):
    """🔴 펼치기 앞에서 파일 · 링크를 만들 수 있는 명령은 허락 목록 밖이다 — 실행 때 펼침이 달라질 수 있어 바꿔 쓰지 않는다."""
    assert _rewrite(hook, shapes, f"{writer}; grep -rn TODO src/*/", tree) is None
    assert _rewrite(hook, shapes, f"{writer} | grep -rn TODO src/*/", tree) is None


@pytest.mark.parametrize("command", ["cd src/pkg/.. && grep -rn TODO */", "grep -rn TODO src/pkg/../*/"])
def test_a_parent_segment_is_not_rewritten(hook, shapes, tree, command):
    """`..` 는 Bash 의 논리 경로(cd)와 파일 시스템의 물리 경로가 갈릴 수 있다 — 펼칠 기준 · 글롭에 있으면 바꿔 쓰지
    않는다(Grok 3edd07e7 · EXOTIC)."""
    assert _rewrite(hook, shapes, command, tree) is None


@pytest.mark.parametrize("command", [
    "cat src/*/a.py.", "cat X=src/*", "shopt -s dotglob; cat src/*/*", "GLOBIGNORE=x; cat src/*/*",
    "set +f; cat src/*/*", "cat src/.*/a.py", "cat /src/*", "cat D:/src/*", "cat src/*/*'.py'",
])
def test_an_expansion_the_hook_cannot_pin_down_is_not_rewritten(hook, shapes, tree, command):
    """끝 점 마디 · 공백 · `=` · 셸 설정 낱말 · 점으로 시작하는 글롭 마디 · 절대 경로 · 따옴표가 섞인 글롭 낱말 — 펼치지 않는다."""
    assert _rewrite(hook, shapes, command, tree) is None


@pytest.mark.parametrize("name", ["-rf", "a b", "x.", "it's"])
def test_an_entry_name_outside_the_safe_set_is_not_rewritten(hook, shapes, tree, name):
    """옵션처럼 읽힐 이름 · 공백 이름 · 끝 점 이름 · 홑따옴표 이름이 펼친 결과에 끼면 바꿔 쓰지 않는다(Grok 7ed0c9ed)."""
    (tree / "src" / name).mkdir()
    if not any(entry.name == name for entry in (tree / "src").iterdir()):
        name = "a b"  # 끝 점을 떼는 파일 시스템 — 다른 시료로 같은 거부를 잰다 / the FS strips trailing dots
        (tree / "src" / name).mkdir(exist_ok=True)
    # 항목 검사는 «항상 안전» 으로 둔다 — 깨진 따옴표는 그 검사도 막으므로, 이름 규칙 하나만 잰다.
    # The entry check always says safe here, so only the name rule is measured.
    assert shapes.rewrite("grep -rn TODO src/*/", str(tree), hook._bash_native,  # pylint: disable=protected-access
                          lambda _base, _rel: True) is None


def test_an_expansion_past_the_cap_is_not_rewritten(hook, shapes, tree, monkeypatch):
    """펼친 항목이 상한을 넘으면 바꿔 쓰지 않는다."""
    monkeypatch.setattr(shapes, "_MAX_ENTRIES", 1)
    assert _rewrite(hook, shapes, "grep -rn TODO src/*/", tree) is None


@pytest.mark.parametrize("command", [
    "ln -s .. src/up; grep -r KEY src/*/",
    "grep -r KEY src/*/ | tee out.txt",
    "if true; then ln -s .. src/up; fi; grep -r KEY src/*/",
    "PATH=src; cat src/*/*",
])
def test_a_command_that_may_create_files_before_the_expansion_blocks_it(hook, shapes, tree, command):
    """🔴 앞서거나 같이 도는 명령이 파일 · 링크를 만들 수 있으면 실행 때 펼침이 달라진다 — 펼치지 않는다."""
    assert _rewrite(hook, shapes, command, tree) is None


@pytest.mark.parametrize("command", [
    "cd src; grep -rn TODO */", "cd src && cd .. && grep -rn TODO src/*/", "cd src/* && grep -rn TODO */",
])
def test_an_expansion_base_the_hook_cannot_pin_down_is_not_rewritten(hook, shapes, tree, command):
    """펼칠 기준 폴더 — 맨 앞 `cd <글자> &&` 하나만 따른다(실패하면 뒤가 안 도는 꼴)."""
    assert _rewrite(hook, shapes, command, tree) is None


# ── find ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("command", "expected"), [
    ("find . -name -exec", "find ."),
    ("find src -type f -maxdepth 2 -name '*.py' -print", "find src"),
    ("find . -name x -o -name y | head", "find . | head"),
])
def test_a_names_only_find_keeps_its_start_paths(hook, shapes, tree, command, expected):
    """이름만 내는 find — 시험 술어와 그 값만 지운다(낱말 사이 공백은 남는다). 값이 옵션처럼 생겨도 값이다(Grok A3a)."""
    assert _rewrite(hook, shapes, command, tree).split() == expected.split()


@pytest.mark.parametrize("command", [
    "find . -newer x -name y", "find . -name", "find . -name x .env", "find -L . -name x", "xargs find -name x",
    "find . -name x -delete", "find . -name x -fprint out",
])
def test_a_find_outside_the_allowlist_keeps_its_words(hook, shapes, tree, command):
    """허락 목록 밖 술어 · 값 없는 시험 · 표현식 뒤 경로 · 전역 옵션 · find 가 첫 낱말이 아닌 꼴 — find 를 줄이지 않는다."""
    assert _rewrite(hook, shapes, command, tree) == command


@pytest.mark.parametrize("names", [("README.md",), ("NOTES.md", "README.md")])
def test_an_unquoted_glob_in_a_find_value_is_not_rewritten(hook, shapes, tree, names):
    """🔴 `find docs -name *.md` — Bash 는 값 자리의 와일드카드를 먼저 펼친다(`-name README.md` · 둘이면 경로가 하나 더).
    펼치기와 find 줄이기가 같은 낱말을 고치면 바꾼 글자가 Bash 가 돌릴 꼴이 아니다 — 겹치는 편집은 바꿔 쓰지 않는다."""
    for name in names:
        (tree / name).write_text("x\n", encoding="utf-8")
    assert _rewrite(hook, shapes, "find docs -name *.md", tree) is None
