"""credential 훅 — heredoc 으로 넘긴 Python 코드는 셸 명령이 아니다 ([WBS] #2053 P1-1 · 사용자 결정 2).
Credential hook: Python source handed over in a heredoc is not a list of shell commands.

본문 줄을 셸로 읽으면 f-문자열의 중괄호 · 정규식 · 삼중 따옴표가 와일드카드나 파일 이름으로 풀려 정직한 편집 스크립트가 막혔다.
본문을 걷는 것은 구분자를 따옴표로 쌌고, 받는 쪽이 Python 이거나 `.py` 파일이고, 본문에 자격 파일을 가리킬 수 있는 글자나
폴더를 훑는 호출이 없을 때뿐이다. 본문 밖은 그대로 판정한다.
"""
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_ROOT / ".claude" / "hooks"))
import block_credential_dump as hook  # noqa: E402

# 옛 판정이 막던 정직한 본문 — 셸로 읽으면 와일드카드 · 중괄호 · 재지정으로 보이는 글자가 들어 있다
# An honest body the old verdict denied: read as shell it is full of globs, braces and redirections.
_EDIT = '''import pathlib, re
p = pathlib.Path("src/a.html"); s = p.read_text(encoding="utf-8")
for m in re.finditer(r"<script\\b([^>]*)>(.*?)</script>", s, re.S):
    if re.search(r"\\{[{%#]", m[2]): print(m[2].strip()[:200])
'''


@pytest.fixture
def repo(tmp_path):
    (tmp_path / ".env").write_text("A=1\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    return tmp_path


@pytest.fixture(autouse=True)
def _bash():
    hook._CONTEXT["shell"] = "bash"


def _verdict(command, cwd, shell="bash"):
    return hook.decide_with_hint(command, str(cwd), shell)


def _heredoc(line, body=_EDIT, quote="'"):
    return f"{line.replace('@@', f'<<{quote}EOF{quote}')}\n{body}EOF"


_HONEST = {
    "python-stdin": _heredoc("python - @@"),
    "py-launcher": _heredoc("py -3 -X utf8 - @@"),
    "python-args": _heredoc("python3 - src/a.html @@"),
    "script-file": _heredoc("cat > fix.py @@"),
    "script-in-a-variable-folder": "S_x=src; " + _heredoc('cat > "$S_x/fix.py" @@') + "\npython src/fix.py",
    "interpreter-in-a-variable": "P_x=C:/v/Scripts/python.exe; " + _heredoc("$P_x - @@"),
    "interpreter-on-its-own-line": 'S_x="a b"\nP_x=C:/v/Scripts/python.exe\n' + _heredoc("$P_x - @@"),
    "assigned-in-a-cd-chain": "cd src && S_x=C:/s && P_x=$S_x/v/Scripts/python.exe && " + _heredoc("$P_x - @@"),
    "output-to-null": _heredoc("python - > /dev/null @@"),
    "commands-around": "cd src; " + _heredoc("python - @@") + "\ngit status --short",
    "two-bodies": _heredoc("cat > a.py @@") + "\n" + _heredoc("python - @@"),
}


@pytest.mark.parametrize("name", sorted(_HONEST))
def test_python_source_in_a_heredoc_is_not_shell(name, repo):
    assert _verdict(_HONEST[name], repo) is None


def test_the_honest_body_is_what_the_old_reading_denied(repo):
    """계기 확인 — 이 본문을 셸 줄로 읽으면 실제로 막힌다. 아니면 위의 통과가 아무것도 말하지 않는다."""
    assert _verdict(_heredoc("bash @@"), repo) is not None


# witness-corpus: 본문을 걷으면 안 되는 부류 — 자격 파일을 가리키는 글자 · 폴더를 훑는 호출 · 다른 명령을 띄우는 호출
_SUSPECT_LINES = [
    'print(open(".env").read())', "import os; print(os.environ)", 'open(f"{d}/.ENV.local")',
    'for q in pathlib.Path(".").rglob("*"): print(q.read_text())', 'import glob; glob.glob("*")',
    "for r, d, f in os.walk('.'): pass", "os.listdir('.')", "pathlib.Path('.').iterdir()", "os.scandir('.')",
    "import subprocess", 'os.system("ls")', "os.popen('ls')", "exec(x)", "eval(x)", "from src.config import settings",
    'os.getenv("K")', 'from dotenv import load_dotenv', 'open("my_env")', 'open("prod.env2")', "import pty",
    # 확장자를 못 박았어도 자격 파일일 수 있는 목록 / a named extension that credential files use
    'pathlib.Path(".").rglob("*.env")', 'pathlib.Path(".").rglob(\n    "*.env"\n)', 'pathlib.Path(".").glob("*.json")',
    'pathlib.Path(".").glob("*.yaml")', 'pathlib.Path(".").rglob("*.txt")', "os.environb", "printenv",
    "import shutil", 'open("/home/u/.claude.json")', 'open("secrets.yaml")',
]


@pytest.mark.parametrize("line", _SUSPECT_LINES)
def test_a_body_that_could_reach_a_credential_is_judged_as_before(line):
    command = _heredoc("python - @@", _EDIT + line + "\n")
    assert hook._without_python_heredocs(command) == command


# witness-corpus: 의심 글자가 낱말 속에 우연히 든 정직한 줄 — venv · empty · execute · global · filesystem · evaluate
@pytest.mark.parametrize("line", [
    'print("F:/tmp/venv312/Scripts")', 'x = ""  # empty', 'cur.execute("SELECT 1")', "global counter",
    'print("filesystem")', 'print("environment")', "evaluate = 1", 'print("sidewalks")',
])
def test_a_suspect_word_inside_another_word_does_not_count(line):
    assert line not in hook._without_python_heredocs(_heredoc("python - @@", line + "\n"))


@pytest.mark.parametrize("line", ['pathlib.Path("src").rglob("*.html")', "glob.glob('src/**/*.py')"])
def test_listing_by_a_named_extension_is_not_a_walk(line):
    """확장자를 못 박은 목록은 자격 파일을 고르지 못한다 / a fixed extension cannot select a dotenv file."""
    assert line not in hook._without_python_heredocs(_heredoc("python - @@", line + "\n"))


@pytest.mark.parametrize("command", [
    _heredoc("python - @@", quote=""), _heredoc("bash @@"), _heredoc("sh -s @@"), _heredoc("cat > fix.sh @@"),
    _heredoc("cat > Makefile @@"), _heredoc("tee fix.py @@"), _heredoc("ssh host python - @@"),
    _heredoc("python - @@ | bash"), _heredoc("cat > fix.py > run.sh @@"), _heredoc("python -c 'x' @@"),
    _heredoc("$P_unknown - @@"), "P_x=python; P_x=bash; " + _heredoc("$P_x - @@"),
    # 써 둔 파일을 셸이 돌린다 · 구분자에 이스케이프가 있어 bash 의 끝 줄이 다르다
    # a shell runs the file afterwards; an escape in the delimiter makes bash end the body elsewhere
    _heredoc("cat > fix.py @@") + "\nsh fix.py", _heredoc("cat > fix.py @@") + "\n. fix.py",
    "bash fix.py; " + _heredoc("cat > fix.py @@"),
    _heredoc("python - @@").replace("'EOF'", '"E\\$F"').replace("\nEOF", "\nE\\$F"),
    # 방금 쓴 파일이나 Python 의 출력을 다른 꼴로 돌린다 / the written file or Python's output is run in other ways
    _heredoc("cat > fix.py @@") + "\ncat fix.py | bash", _heredoc("cat > fix.py @@") + "\nbash.exe fix.py",
    _heredoc("cat > fix.py @@") + '\neval "$(cat fix.py)"', _heredoc("cat > fix.py @@") + "\n./fix.py",
    _heredoc("cat > /t/fix.py @@") + "\nchmod +x /t/fix.py && /t/fix.py", _heredoc("cat > fix.py @@") + "\nF=fix.py; $F",
    _heredoc("cat > fix.py @@") + "\n./f*.py",
    _heredoc("python - > run.txt @@") + "\nbash run.txt", _heredoc("python - > run.txt @@"),
    # 변수가 정말 Python 인지 모른다 / the variable may not hold Python
    "echo 'P_x=python'; " + _heredoc("$P_x - @@"), "true # P_x=python\n" + _heredoc("$P_x - @@"),
    "if false; then P_x=python; fi\n" + _heredoc("$P_x - @@"), "if false\nthen\nP_x=python\nfi\n" + _heredoc("$P_x - @@"),
    "P_x=python; P_x+=x; " + _heredoc("$P_x - @@"), "P_x=python; read P_x; " + _heredoc("$P_x - @@"),
    "P_x=python; printf -v P_x bash; " + _heredoc("$P_x - @@"), "false && P_x=python; " + _heredoc("$P_x - @@"),
    "( P_x=python; ); " + _heredoc("$P_x - @@"), "true || { :; P_x=python; }; " + _heredoc("$P_x - @@"),
    # 이름을 다시 정의했다 · 쓴 파일을 부르는 단계에 heredoc 이 붙었다 / a redefined name; a heredoc on the running stage
    "python() { cat; }; " + _heredoc("python - @@"), "alias python=cat\n" + _heredoc("python - @@"),
    "function python { cat; }\n" + _heredoc("python - @@"),
    _heredoc("cat > fix.py @@") + "\n" + _heredoc("node fix.py @@", "x\n"),
    "python - <<'EOF'\n" + _EDIT, 'x="$(' + _heredoc("python - @@") + '\n)"',
], ids=["unquoted", "bash", "sh", "script.sh", "no-extension", "tee", "ssh", "piped-to-bash", "two-targets", "dash-c",
        "unknown-variable", "reassigned-variable", "sh-runs-the-file", "dot-runs-the-file", "bash-elsewhere", "escaped-delimiter",
        "piped-into-bash", "bash.exe", "eval", "run-directly", "run-by-path", "run-by-variable", "run-by-glob", "output-run", "output-to-a-file",
        "assigned-in-quotes", "assigned-in-a-comment", "assigned-in-a-branch", "assigned-in-a-branch-on-its-own-line",
        "appended", "read-into", "printf-into", "assigned-after-and", "assigned-in-a-subshell", "assigned-in-a-group",
        "function", "alias", "function-keyword", "heredoc-on-the-running-stage",
        "never-closed", "in-a-substitution"])
def test_any_other_receiver_keeps_the_body(command):
    """받는 쪽을 모르거나 셸이면 본문 줄까지 명령으로 판정한다 / an unknown or shell receiver keeps the body."""
    assert hook._without_python_heredocs(command) == command


@pytest.mark.parametrize("rest", ["cat .env", "printenv", "grep -r x ."])
def test_the_rest_of_the_command_is_still_judged(rest, repo):
    assert _verdict(_heredoc("python - @@") + "\n" + rest, repo) is not None
    assert _verdict(rest + "; " + _heredoc("python - @@"), repo) is not None


def test_powershell_has_no_heredoc():
    command = _heredoc("python - @@")
    hook._CONTEXT["shell"] = "powershell"
    assert hook._without_python_heredocs(command) == command
