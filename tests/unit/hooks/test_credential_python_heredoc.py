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


# --- 파일에 쓰는 코드의 글은 명령이 아니다 — 자격을 뜻하는 낱말이 들어 있어도 ([WBS] #2119 P1-3 · 사용자 결정 12-31) -------

# 셸 줄로 읽으면 막히는 글 — `cat .env` 를 적은 줄이 있다 / as shell this body is denied
_CODE = """// 설명: cat .env 를 치지 않는다
const url = process.env.BASE_URL;
cat .env
env | sort
"""
_WRITTEN = {
    "py": _heredoc("cat > t_x.py @@", _CODE),
    "mjs-then-node": _heredoc("cat > shot.mjs @@", _CODE) + "\nnode shot.mjs",
    "py-then-python": _heredoc("cat > /t/fix.py @@", _CODE) + "\ncd src && python /t/fix.py | tail -3",
    "cjs-then-rm": _heredoc("cat > a.cjs @@", _CODE) + "\nnode a.cjs; rm a.cjs",
    "tsx-only-written": _heredoc("cat > App.tsx @@", _CODE),
    "two-files": _heredoc("cat > a.py @@", _CODE) + "\n" + _heredoc("cat > b.js @@", _CODE) + "\npython a.py && node b.js",
    "harmless-substitutions": 'S_x="$(pwd)"; D_x=$(date +%F)\n' + _heredoc('cat > "$S_x/a.py" @@', _CODE) + '\npython "$S_x/a.py" "$D_x"',
    "folder-in-a-variable": 'S_x=C:/s\n' + _heredoc('cat > "$S_x/a.mjs" @@', _CODE) + '\ncd "$S_x" && node "$S_x/a.mjs"; ls "$S_x"; echo "$S_x"',
    "variable-into-variable": 'S_x=C:/s\nD_x=$S_x\n' + _heredoc('cat > "$D_x/a.py" @@', _CODE) + '\npython "$D_x/a.py"',
    "written-then-stdin": _heredoc("cat > a.js @@", _CODE) + "\n" + _heredoc("python - @@") + "\nnode a.js",
    "git-in-a-folder": 'W_x=C:/s\n' + _heredoc("cat > a.py @@", _CODE) + '\npython a.py; git -C "$W_x" status --short',
    "windows-path": _heredoc("cat > a.py @@", _CODE) + '\nS_x="$(cygpath -w "$PWD")"; python "$S_x/a.py"',
    "checksum-and-test": _heredoc("cat > a.py @@", _CODE) + "\n[ -f a.py ] && sha256sum a.py; test -s a.py; wc -l a.py",
    "loop-over-names": _heredoc("cat > a.py @@", _CODE) + "\nfor f in a.py b.py; do python $f; done",
    "in-a-loop": _heredoc("cat > a.py @@", _CODE) + '\nfor n in 1 2; do python a.py "$n"; done',
    "encoding-prefix": _heredoc("cat > a.py @@", _CODE) + "\nPYTHONIOENCODING=utf-8 python -X utf8 a.py 2>&1 | tail -5",
    "exported-path": 'export PATH="/d/v/Scripts:$PATH" PYTHONIOENCODING=utf-8\n' + _heredoc("cat > a.py @@", _CODE) + "\npython a.py",
    "timeout": _heredoc("cat > a.py @@", _CODE) + "\ntimeout 500 python a.py | cut -c1-200",
    "print-lines": _heredoc("cat > a.py @@", _CODE) + "\nsed -n 1,20p a.py; sed -n '5p' a.py; cat a.py | head -5; grep -n url a.py",
    "commit": _heredoc("cat > a.py @@", _CODE) + '\ngit add a.py && git commit -q -m "add a source script" && git push -q',
    "body-file": _heredoc("cat > a.py @@", _CODE) + "\npython a.py > note.md && gh pr edit 1 --body-file note.md",
    "echo-after": _heredoc("cat > a.py @@", _CODE) + '\npython a.py; echo "exit $?"',
    "read-the-tree": _heredoc("cat > a.py @@", _CODE) + "\nmkdir -p old; git archive HEAD src | tar -x -C old; git show HEAD:a.py > old/a.py; git grep -n url -- src; git ls-files src",
    "write-code-lines": _heredoc("cat > a.py @@", _CODE) + "\nprintf 'x = 1\\n' > b.py; echo 'y = 2' >> b.py; cp a.py old/c.py; cp \"$S_x/a.py\" \"$S_x/d.py\"\npython b.py",
    "utf8-prefix": _heredoc("cat > a.py @@", _CODE) + "\nPYTHONUTF8=1 py -3 a.py; git -C \"$W_x\" grep -n -i \"a b\" -- src; git show HEAD:src/a.py | head -3",
    "test-settings": _heredoc("cat > a.py @@", _CODE) + "\n# 설정 자리 값\nSESSION_SECRET=placeholder-for-tests PYTHONDONTWRITEBYTECODE=1 py -3 a.py",
    "ci-log": _heredoc("cat > a.py @@", _CODE) + "\ngh run view 1 --log-failed | python a.py",
    "python-in-a-variable": "P_x=C:/v/Scripts/python.exe\n" + _heredoc("cat > a.py @@", _CODE) + "\n$P_x a.py",
    "keep-the-output": _heredoc("cat > a.py @@", _CODE) + "\npython a.py > out.txt 2>&1; cut -c1-80 out.txt > short.txt; sed -n 1,5p short.txt 2>/dev/null",
    "plain-tests": _heredoc("cat > a.py @@", _CODE) + '\nif [ -f a.py ]; then python a.py; fi; [ "$?" = 0 ] && echo ok; test ! -d old; echo "${X_y:-none} ${X_y}"',
    "git-around": _heredoc("cat > a.py @@", _CODE) + "\ngit status --short",
}


@pytest.mark.parametrize("name", sorted(_WRITTEN))
def test_code_written_to_a_file_is_text_whatever_words_it_holds(name, repo):
    assert _verdict(_WRITTEN[name], repo) is None


def test_the_written_body_is_denied_when_it_is_read_as_shell(repo):
    """계기 확인 — 같은 글을 셸이 읽으면 막힌다 / the same body read by a shell is denied."""
    assert _verdict(_heredoc("bash @@", _CODE), repo) is not None


# witness-corpus: 쓴 글이 명령이나 파일 목록으로 쓰일 수 있는 꼴 — 실행 권한 · 다른 실행기 · 치환 · 반복문 입력 · 와일드카드 · 복사
_USED_OTHERWISE = [
    "chmod +x l.py; ./l.py", "chmod +x l.py && $PWD/l.py", "bash l.py", ". ./l.py", "source l.py", "ruby l.py", "perl l.py",
    "make -f l.py", "npx tsx l.py", "ssh host < l.py", "psql -f l.py", "awk -f l.py x", "xargs cat < l.py",
    "cat $(cat l.py)", "cat $(< l.py)", "cat `cat l.py`", "while read f; do cat $f; done < l.py", "cat l.py | while read f; do cat $f; done",
    "for f in $(cat l.py); do cat $f; done", "mapfile -t a < l.py; cat ${a[@]}", "cp l.py m; . ./m", "mv l.py run; ./run",
    "cat $(cat *.py)", "cat $(cat l.*)", "cat $(cat ?.py)", "while read f; do cat $f; done < *.py", "tar cf - -T l.py",
    "F=l; cat $(cat $F.py)", "cat *.py | while read f; do cat $f; done", "git grep -h -f l.py", "rg -f l.py", "grep -rf l.py .",
    "ln -s l.py run; ./run", "python -c 'x' l.py; ./l.py", "env bash l.py", "sudo sh l.py", "python l.py | sh",
    # 이름을 쪼개거나 돌려 불러 글자로는 안 보이는 것 — 무작위 대조가 찾았다 / names that never appear literally
    "cat $(cat l'.'py)", "cat $(cat l.p\\y)", "cat $(cat {l,m}.py)", "F=l.p; cat $(cat ${F}y)", "cat $(cat `ls`)", "cat $(head -1 *)",
    # 치환 없이 쪼갠 이름으로 직접 돌리거나 옮긴다 / a split name run or moved without any substitution
    "chmod +x l\\.py; ./l\\.py", "chmod +x l''.py; ./l''.py", "chmod +x {l,l}.py; ./{l,l}.py", "F=l.p; chmod +x ${F}y; ./${F}y",
    "F=l; G=.py; ./$F$G", "F=l.p; F+=y; ./$F", "cp l\\.py m; ./m", "cp {l,m}.py d; ./d/m", "F=l.p; mv ${F}y m; ./m", "mv l''.py m; ./m",
    "ln -s l\\.py m; ./m", "tar cf - -T l\\.py", "git grep -h -f l\\.py", "export PATH=.:$PATH; l\\.py", "printf -v F l.p; ./${F}y",
    "F=l.p; F+=y; cp $F m; ./m", "cp $'l\\x2epy' m; ./m", "find . -name 'l*' -exec {} \\;", "shopt -s extglob\ncp @(l).py m; ./m",
    "for f in l.py; do ./$f; done", "for f in *.py; do cp $f m; done; ./m", 'git -C "$W" grep -h -f $F', "git -C . grep -f l.py",
    "cat $(cygpath -f l'.'py)", "cat $(cygpath -wf l'.'py)", "cat $(cygpath --file l'.'py)", "cat $(cygpath -w a; cat l'.'py)", "cat $(cygpath -w `cat l'.'py`)",
    "cut -b1- l.py > node; ./node", "cut -b1- l.py > node; node", "./node l.py", 'cut -b1- l.py > ls; export PATH=".:$PATH"; ls',
    "sed -n 1,9p l.py > run", "git show :l.py > ls", "for f in a; do ls; done > run", "date > run", "gh run view 1 --log > run",
    "cut -b1- l.py > .git/hooks/pre-commit; git commit -q -m x", "f_x='$(sh l.py)'; echo \"${f_x@P}\"", "f_x='a[$(sh l.py)]'; echo ${b[f_x]}",
    "f_x='a[$(sh l.py)]'; echo ${b:f_x}", "f_x='a[$(sh l.py)]'; echo $[f_x]", "test -v 'a[$(sh l.py)]'", "[ -v 'a[$(sh l.py)]' ]",
    "f_o=-v; [ $f_o 'a[`sh l.py`]' ]", "f_o=-v; printf $f_o 'a[$(sh l.py)]' x",
    # 확인 하나씩만 걸리는 꼴 / each caught by one check alone
    "f_x='$''(sh l.py)'; echo \"${f_x@P}\"", "f_x='a[$''(sh l.py)]'; echo ${b[f_x]}", "f_x='a[$''(sh l.py)]'; echo $[f_x]",
    "test -v 'a[$''(sh l.py)]'", "f_o=-v; printf $f_o 'a[`sh l.py`]' x", "./l.py <<'Z'\nZ",
    "rm () { ./l.py; }; rm x", "alias python=ruby\npython l.py", "make -fl.py",
    # 이름을 전혀 적지 않거나 와일드카드 문법을 달리 써서 — 고정 검토가 찾았다 / no name at all, or another glob syntax
    "cp [^x].py m; ./m", "./[^x].py", "cp [[:alnum:]].py m; ./m", "tar cf - -T [^x].py", "cp $'./l.\\x70y' m; ./m",
    "grep -h '' * > run; chmod +x run; ./run", "tar cf x.tar .; tar xOf x.tar > run; chmod +x run; ./run", "cp -r . /t/d; /t/d/run",
    "echo 'cp l.py m; ./m' > go; chmod +x go; ./go", "find . -newer x -exec cat {} +", "make", "npm test", "xargs -a l.py cat", "BASH_ENV=l.py git push",
    "export GIT_SSH_COMMAND=./l.py; git push", "PATH=. python l.py", "env -i python l.py", "sed -f l.py x", "sed '1e ./run' x", "sed -n '1w run' l.py",
    "git add --pathspec-from-file=l.py; git show :x", "git -c core.pager=./l.py log", "git archive HEAD | tar xO", "tar xf l.py --to-command=sh", "tar x -T l.py",
    "cat <(./l.py)", "rm >(./l.py)", "cp l.py run", "cp l.py .git/hooks/pre-commit; git commit -q -m x", "echo ./l.py > .git/hooks/pre-commit; git commit -m x",
    "printf './l.py' > run; ./run", "git grep -O./l.py x", "git grep --open-files-in-pager=./l.py x", "git show --ext-diff", "git grep '-O./l.py' x", "git grep -nO./l.py x",
    "git grep $F x", 'git grep "$F" x', "git grep {-O./l.py,x}", "git grep --no-index -f l.py", "git ./l.py", "git", "git archive --exec=./l.py x",
    "git log --output=run", "git show x > run; ./run", "GIT_PAGER=./l.py git log", "PYTHONPATH=x ./l.py", "NODE_OPTIONS=x sh l.py", "D=$(./l.py)",
    "# note\n./l.py", "gh run view --log; ./l.py", "gh alias set x '!./l.py'", "timeout 5 ./l.py",
    "for f in l.py; do timeout 5 ./$f; done", "rm x; ./l.py", "[ -f l.py ] && ./l.py", "coproc ./l.py", "{ ./l.py; }", "( ./l.py )", "! ./l.py",
    "if ./l.py; then true; fi", "case x in x) ./l.py;; esac", "python l.py & ./l.py", "python l.py || ./l.py", "ls |& ./l.py",
    "for n in 1; do ./l.py; done", "for n in l; do ./$n.py; done", "for n in 1; do cp l.py m; done; ./m", "if true; then ./l.py; fi",
    "cat $(python l.py)", "F=$(cat l'.'py); cat $F", "read f < l'.'py; cat $f", "mapfile -t a < {l,}.py; cat $a",
]


@pytest.mark.parametrize("rest", _USED_OTHERWISE)
def test_a_written_body_used_as_commands_or_names_is_judged_as_before(rest, repo):
    """🔴 쓴 글이 셸이나 파일 이름 목록으로 돌아올 수 있으면 본문 줄까지 판정한다 — `cat .env` 가 막힌다."""
    assert _verdict(_heredoc("cat > l.py @@", "cat .env\n") + "\n" + rest, repo) is not None


@pytest.mark.parametrize("line", ["cat > l.sh @@", "cat > l @@", "cat > Makefile @@", "cat > l.txt @@", "cat > package.json @@", "tee l.py @@",
                                  "cat > l.py > l.sh @@", "ssh host @@", "psql @@", "perl - @@", "awk -f - x @@", "make -f - @@",
                                  "node - @@", "python - @@"])
def test_only_code_written_by_cat_is_set_aside(line, repo):
    """받는 쪽이 코드 파일이 아니면 전처럼 막는다 / any other receiver is judged as before."""
    rest = "\ncat $(cat l.txt)" if "l.txt" in line else ""
    assert _verdict(_heredoc(line, "cat .env\n") + rest, repo) is not None


@pytest.mark.parametrize("command", [
    # 쓰는 단계처럼 보이지만 쓴 파일을 읽어 넘긴다 / looks like the writing stage but hands the file on
    _heredoc("cat > l.py @@", "cat .env\n") + "\n" + _heredoc("cat l.py - @@ | while read f; do cat $f; done", "x\n"),
    _heredoc("cat > l.py @@", "cat .env\n") + "\n" + _heredoc("cat l.py > run @@", "x\n") + "\n./run",
    # 쓴 파일을 돌리는 단계에 heredoc 이 붙었다 / the stage that runs the file has its own heredoc
    _heredoc("cat > l.py @@", "cat .env\n") + "\n" + _heredoc("./l.py @@", "true\n"),
    # 두 파일 중 하나를 셸이 돌린다 / one of two files is run by a shell
    _heredoc("cat > a.py @@", "x\n") + "\n" + _heredoc("cat > b.js @@", "cat .env\n") + "\npython a.py; sh b.js",
    # 본문은 걷어도 나머지는 그대로 판정한다 / the rest is still judged
    _heredoc("cat > a.py @@", "x = 1\n") + "\ncat .env", "cat .env; " + _heredoc("cat > a.py @@", "x = 1\n"),
    _heredoc("cat > a.py @@", "cat .env\n", quote=""), _heredoc("cat > a.py @@", "$(cat .env)\n", quote=""),
], ids=["cat-on-a-pipe", "cat-into-a-run", "run-with-a-heredoc", "js-by-sh", "rest-after", "rest-before", "unquoted", "unquoted-substitution"])
def test_a_written_body_is_still_judged_when_unsure(command, repo):
    assert _verdict(command, repo) is not None


# 본문은 Bash 가 끝내는 줄에서 끝난다 / a body ends exactly where Bash ends it
@pytest.mark.parametrize("first,second", [("cat > g.py", "cat > m.py"), ("cat > g.md", "cat > m.md"), ("python -", "cat > m.py")])
@pytest.mark.parametrize("indent", ["  ", "\t"])
def test_the_body_ends_where_bash_ends_it(first, second, indent, repo):
    command = f"{first} <<'EOF'\ns = 1\n{indent}EOF\n{second} <<'X'\nEOF\ncat .env\nX"
    assert _verdict(command, repo) is not None


def test_a_tab_indented_delimiter_ends_a_dash_heredoc(repo):
    assert _verdict("cat > a.py <<-'EOF'\n" + _CODE + "\tEOF\npython a.py", repo) is None
    assert _verdict("cat > a.py <<-'EOF'\n" + _CODE + "\tEOF\ncat .env", repo) is not None


def test_windows_line_endings_end_the_body_as_before(repo):
    assert _verdict(_heredoc("python - @@").replace("\n", "\r\n") + "\r\n", repo) is None


# 정확한 끝 줄이 없으면 Bash 는 끝까지 본문으로 읽는다 — 전처럼 비슷한 줄에서 끊고 그 뒤를 명령으로 판정한다(더 엄하다)
# With no exact end line Bash reads to the end of input; cutting at the near match judges what follows, as before.
@pytest.mark.parametrize("opener,body", [("cat > note.md", "Run printenv first\nprintenv"), ("python -", "s = 1"), ("cat > a.py", "s = 1")])
@pytest.mark.parametrize("newline,last", [("\r\n", "EOF"), ("\n", "EOF "), ("\n", "EOF\r"), ("\n", "  EOF")])
def test_a_near_end_line_closes_the_body_when_no_exact_one_exists(opener, body, newline, last, repo):
    command = newline.join([f"{opener} <<'EOF'", *body.split("\n"), last])
    assert _verdict(command, repo) is None
    assert _verdict(command + "\ncat .env", repo) is not None


# 줄 끝이 섞여 어느 줄이 끝인지 셸마다 다르면 원문 그대로 판정한다 / mixed line endings: which line ends it is unsure
@pytest.mark.parametrize("command", [
    "cat > g.md <<'EOF'\r\nEOF\ncat > m.md <<'X'\r\nEOF\r\ncat .env\r\nX\r\n",
    "cat > g.md <<'EOF'\r\nx\r\nEOF\ncat .env\nEOF\r\n",
    "cat > g.md <<'EOF'\r\nx\r\n  EOF\r\ncat > m.md <<'X'\r\nEOF\r\ncat .env\r\nX\r\n",
    "cat > g.md <<'EOF'\r\nx\r\n  EOF\ncat > m.md <<'X'\nEOF\ncat .env\nX",
    "cat > g.md <<-'EOF'\nx\n  EOF\ncat > m.md <<'X'\n\tEOF\ncat .env\nX",
])
def test_mixed_line_endings_never_hide_a_command(command, repo):
    assert _verdict(command, repo) is not None


# 걷지 않은 본문의 따옴표가 짝을 이루면 그 사이의 명령이 글자로 보인다 / a kept body's quotes must not swallow a command
def test_a_kept_body_is_not_read_as_stages(repo):
    kept = 'cat <<"X"\necho don\'t\nX'
    assert _verdict(_heredoc("cat > l.py @@", "cat .env\n") + f"\n{kept}\nbash l.py\n{kept}", repo) is not None
