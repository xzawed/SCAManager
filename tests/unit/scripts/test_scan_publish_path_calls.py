"""경로로 부른 gh 를 다른 명령에 글로 넘기는 꼴과, heredoc 을 명령으로 돌리는 `sed` — 무엇을 게시하는지 못 잰 것으로 막는다.
A path-qualified gh handed to another command as text, and a heredoc that `sed` runs as commands: denied as unmeasured."""
import time

import pytest

import scripts.scan_publish as scan
from tests.unit.scripts.test_scan_publish import _denied, _hook

_CALL = "./bin/gh gist create x"


@pytest.fixture(name="work")
def _work(tmp_path):
    return tmp_path


_RUNS_IT = [
    # 역따옴표 치환 / a backtick substitution
    f"`{_CALL}`",
    f"echo \"`{_CALL}`\"",
    f"x=` {_CALL}`",
    f"echo $(echo `{_CALL}`)",
    f"bash -c \"echo \\`{_CALL}\\`\"",
    f"echo `echo \\`{_CALL}\\``",
    "echo \"`\\\"./bin/gh\\\" gist create x`\"",
    # 따옴표로 묶어 셸에 넘긴 글 / quoted text handed to a shell
    f"bash -c '{_CALL}'",
    f"bash -c \"{_CALL}\"",
    f"bash -c ' {_CALL}'",
    f"bash -c $'{_CALL}'",
    f"eval '{_CALL}'",
    f"trap '{_CALL}' EXIT",
    f"bash <<< '{_CALL}'",
    f"echo '{_CALL}' | bash",
    f"printf '%s\\n' '{_CALL}' | sh -s",
    f"echo '{_CALL}' | xargs -I@ bash -c @",
    f"bash -c \"bash -c '{_CALL}'\"",
    f"echo \"$(bash -c '{_CALL}')\"",
    f"git -c core.pager='{_CALL}' log",
    "bash -c '/usr/bin/gh gist create x'",
    "bash -c '~/bin/gh gist create x'",
    "bash -c 'bin/GH.exe gist create x'",
    "bash -c '\"C:/Program Files/GitHub CLI/gh.exe\" gist create x'",
    "bash -c \"\\\"./bin/gh\\\" gist create x\"",
    "bash -c $'./bin/gh\\tgist create x'",
    "bash -c '$HOME/bin/gh gist create x'",
    # 재지정의 대상은 명령이 아니다 · 찾는 명령 뒤의 셸 / a redirection target is not a command; a shell after a matching one
    f"bash 2> rg -c '{_CALL}'",
    f"echo 2> rg '{_CALL}' | bash",
    # 글만 고치는 `sed` 에 흘려도 막는다 — 경로 없는 이름과 같다 / even piped into an editing `sed`, as the bare name is
    f"echo '{_CALL}' | sed -e 'i $1' -e p",
    f"echo '{_CALL}' | sed -e \"# $v\" -e 's/e/f/'",
    f"bash --rcfile rg -c '{_CALL}'",
    f"xargs -a notes.txt rg x bash -c '{_CALL}'",
    f"trap \"rg x\" EXIT; xargs sed p bash -c '{_CALL}'",
    # 낱말로 나누지 못한 글 / text that cannot be split into words
    f"bash -c '{_CALL}' \"",
    # 입력이 준 글을 돌리는 프로그램 / a program that runs its input
    f"echo '{_CALL}' | sed -e \"i x$1e\"",
    f"echo '{_CALL}' | perl -ne 'system $_'",
]
_HEREDOC_RUNS = [
    "sed e <<'X'\n@\nX",
    "sed -n -e 's/a/b/' -e e <<'X'\n@\nX",
    "/usr/bin/sed e <<'X'\n@\nX",
    "'sed' 'e' <<'X'\n@\nX",
    "env A=1 sed e <<'X'\n@\nX",
    "sed e <<X\n@\nX",
    "sed e <<'X' | cat\n@\nX",
    "cat <<'X' | sed e\n@\nX",
    "cat <<'X' | sort | sed '1e'\n@\nX",
    "sed 's/x/x/e' > out.txt <<'X'\n@\nX",
    "x=$(sed e <<'X'\n@\nX\n)",
    "sed -e \"i x$1e\" <<'X'\n@\nX",
    # `sed` 앞에 재지정 · 다른 명령이 온다 / a redirection or another command stands before it
    "2>&1 sed e <<'X'\n@\nX",
    "2> err.txt sed e <<'X'\n@\nX",
    "timeout 5 sed e <<'X'\n@\nX",
    "cat <<'X' | nice sed e\n@\nX",
    "2>&1 bash <<'X'\n@\nX",
    "2> err.txt bash <<'X'\n@\nX",
    # 묶음에 건 heredoc / a heredoc given to a group
    "{ sed e; } <<'X'\n@\nX",
    "for i in 1; do sed e; done <<'X'\n@\nX",
    "(sed e; cat) <<'X'\n@\nX",
    "{ sed e; (cat); } <<'X'\n@\nX",
    "if true; then { bash; }; fi <<'X'\n@\nX",
    "(if true; then bash; fi) <<'X'\n@\nX",
    "if sed e; then cat; fi <<'X'\n@\nX",
    "cat <<'X' | (time -p bash; true)\n@\nX",
    "case a in a) bash;; esac <<'X'\n@\nX",
    "case a in\n  b)\n    ;;\n  a)\n    bash\n    ;;\nesac <<'X'\n@\nX",
    "case a in (b) cat;; (a) bash;; esac <<'X'\n@\nX",
    "case a in (a) bash;; esac <<'X'\n@\nX",
    "case a in a) (bash);; esac <<'X'\n@\nX",
    "case a in\n(a) {\nbash\n}\n;;\nesac <<'X'\n@\nX",
    "case a in\na) (\nsed e\n)\n;;\nesac <<'X'\n@\nX",
    # `$'…'` 안의 `\\'` 는 따옴표를 닫지 않는다 / an escaped quote does not close `$'…'`
    "x=$'a\\'b'; bash <<'X'\n@\nX",
    "(sed e; [[ a =~ ^(a|b)$ ]]) <<'X'\n@\nX",
    "(bash; echo $(date | wc -l)) <<'X'\n@\nX",
    "cat <<'X' | (x=$(date | wc -l); sed e)\n@\nX",
    "x=$'a\\'b'; (sed e; cat) <<'X'\n@\nX",
    "x=$'a\\'b'; v=`sed e <<'X'\n@\nX\n`",
    "echo \"$'\"; (bash; cat) <<'X'\n@\nX",
    "echo \\$'a\\'; v=`sed -e 'e' <<'X'\n@\nX\n`",
    "echo \\$'a\\'; (bash; cat) <<'X'\n@\nX",
    "case a in b) ;; a) { true; bash; };; esac <<'X'\n@\nX",
    "case a in\n(a)\n(true; sed e)\n;;\nesac <<'X'\n@\nX",
    "case a in a) sed e $(true);; esac <<'X'\n@\nX",
    # 열린 치환이 아니다 — 닫혔거나 글자인 역따옴표 / not an open substitution: closed, quoted or escaped
    "(sed e; echo `date`; cat) <<'X'\n@\nX",
    "(sed e; echo '`'; cat) <<'X'\n@\nX",
    "(sed e; echo \\`; cat) <<'X'\n@\nX",
    "(case a in a) cat;; esac; bash) <<'X'\n@\nX",
    "cat <<'X' | case a in b) ;; a) bash;; esac\n@\nX",
    "cat <<'X' | (case a in b) ;; a) true;; esac; sed e)\n@\nX",
    "case a in a) sed e <<'X'\n@\nX\n;; esac",
    "cat <<'X' | { (true); while true; do sed e; break; done; }\n@\nX",
    "(bash; cat) > out.txt <<'X'\n@\nX",
    "cat <<'X' | (sed e; cat)\n@\nX",
    "cat <<'X' | { true; bash; }\n@\nX",
    # 역따옴표 치환 안 / inside a backtick substitution
    "v=`sed e <<'X'\n@\nX\n`",
    "echo \"`bash <<'X'\n@\nX\n`\"",
    "echo \\\\`sed e <<'X'\n@\nX\n`",
    "echo \"it's `bash <<'X'\n@\nX\n`\"",
    # 식이 파일에 있다 — 무엇을 하는지 못 읽는다 / the script is in a file, so it stays unread
    "sed -f edit.sed <<'X'\n@\nX",
    "sed -n --file=edit.sed <<'X'\n@\nX",
    "case a in a) sed e;; esac <<'X'\n@\nX",
    "( sed e ) <<'X'\n@\nX",
    "if true; then sed e; fi <<'X'\n@\nX",
    "{ bash; } <<'X'\n@\nX",
    # 닫는 낱말로 시작하는 이름의 명령은 묶음을 닫지 않는다 / a command merely named like a closing word closes nothing
    "{ done.sh; bash; } <<'X'\n@\nX",
    "{ fi-tool && sed e; } <<'X'\n@\nX",
    "{ }x; bash; } <<'X'\n@\nX",
    "cat <<'X' | { esac.sh; bash; }\n@\nX",
    # 캐리지 리턴 · NBSP 는 bash 의 빈칸이 아니라 이름의 글자다 / neither is a bash blank, so it is part of the name
    "{ sed e; done\r\n} <<'X'\n@\nX",
    "{ fi\u00a0x; bash; } <<'X'\n@\nX",
    "{ \u00a0done; sed e; } <<'X'\n@\nX",
    "{ true; bash; } <<'X'\n@\nX",
]
_PASSES = [
    f"echo '{_CALL}'",
    f"grep -n '{_CALL}' notes.txt",
    f"grep -n '{_CALL}' notes.txt; python tool.py",
    f"rg '{_CALL}' docs | sort",
    f"git commit -m '{_CALL}'",
    "x=$(./bin/gh pr view 1)",
    "/usr/bin/gh pr view 1 | sed 's/^/  /'",
    "gh pr view 1 | sed \"s/a/$b/\"",
    "bash -c 'ls docs/gh'",
    "bash -c 'cat docs/gh.md notes.txt'",
    "sed -e 's/gh pr view/done/g' notes.txt",
    "bash -c \"sed -e 's/gh pr view/done/' notes.txt\"",
    "sed -n '1,/gh pr view/p' notes.txt",
    "perl -pe 's/gh pr view/open/' notes.txt",
    "awk '/gh pr view/ {print $1}' notes.txt",
    "cat > notes.md <<'X'\nrun ./bin/gh gist create x\nX",
    "sed 's/a/b/' <<'X'\ngh pr view 1\nX",
    "sed 's/a/b/' > notes.md <<'X'\nrun ./bin/gh gist create x\nX",
    "sed e <<'X'\ndate\nX",
    "sed -f edit.sed <<'X'\ndate\nX",
    # heredoc 을 받지 않는 `sed` · 셸 — 묶음 밖이거나 끝난 치환 뒤다 / a `sed` or shell that does not receive the heredoc
    "sed e notes.txt; { cat; } > notes.md <<'X'\nrun ./bin/gh gist create x\nX",
    "(sed e notes.txt); (cat; true) > notes.md <<'X'\nrun ./bin/gh gist create x\nX",
    "sed e notes.txt; case a in a) cat > notes.md <<'X'\nrun ./bin/gh gist create x\nX\n;; esac",
    "cat <<'X' | { cat; true; } > notes.md; sed e notes.txt\nrun ./bin/gh gist create x\nX",
    "cat <<'X' | (cat; true) > notes.md && sed e notes.txt\nrun ./bin/gh gist create x\nX",
    "sed e notes.txt; case a in\na)\n;;\nesac > notes.md <<'X'\nrun ./bin/gh gist create x\nX",
    "echo '`' sed e; cat > notes.md <<'X'\nrun ./bin/gh gist create x\nX",
    "v=`date` sed e notes.txt; cat > notes.md <<'X'\nrun ./bin/gh gist create x\nX",
    # 큰따옴표 밖의 역따옴표는 `\"` 를 풀지 않는다 — 글자 따옴표가 낀 이름이라 gh 가 돌지 않는다
    # backticks outside double quotes keep `\"`: the quote stays in the name, so gh never runs
    "echo `xargs \\\"./bin/gh gist create x\\\"`",
    "(cat; true) > notes.md <<'X'\nrun ./bin/gh gist create x\nX",
    "sed e notes.txt; cat $(echo a) <<'X'\nrun ./bin/gh gist create x\nX",
    "cat <<'X' | tee notes.md; sed e notes.txt\nrun ./bin/gh gist create x\nX",
    "gh pr view 1; sed \"i $v\" <<'X'\ndate\nX",
    "sed e notes.txt 3<<'X'\ngh pr view 1\nX",
    "awk '{print $1}' <<'X'\ngh pr view 1\nX",
    "gh issue list --search './bin/gh gist'",
    "{ cat; } > notes.md <<'X'\nrun ./bin/gh gist create x\nX",
    "sed e cmds.txt; cat > notes.md <<'X'\ngh pr view 1\nX",
    # 닫는 낱말 바로 뒤에 `)` · `>` · `&>` · 역따옴표가 붙어도 묶음은 닫힌다 / a glued `)`, `>`, `&>` or backtick still ends the word
    "cat <<'X' | (if a; then cat; fi) && { bash; }\nrun ./bin/gh gist create x\nX",
    "cat <<'X' | { cat; }>notes.md && { bash; }\nrun ./bin/gh gist create x\nX",
    "cat <<'X' | { cat; }&>notes.md && { bash; }\nrun ./bin/gh gist create x\nX",
    "cat <<'X' | (x=`true; if a; then b; fi`) && { bash; }\nrun ./bin/gh gist create x\nX",
]


@pytest.mark.parametrize("command", _RUNS_IT)
def test_a_path_call_handed_over_as_text_is_denied(command, work, monkeypatch, capsys):
    assert _denied(_hook(monkeypatch, capsys, command, work)), command
    _counts, unread = scan.judge_command(command, str(work), "bash")
    assert any(note.startswith("(알아보지 못한 꼴로 부른 gh") for note in unread), command


@pytest.mark.parametrize("call", ["gh gist create x", _CALL])
@pytest.mark.parametrize("command", _HEREDOC_RUNS)
def test_a_heredoc_that_sed_runs_is_denied(command, call, work, monkeypatch, capsys):
    """🔴 `sed` 의 `e` 는 입력을 명령으로 돌린다 — heredoc 본문의 gh 는 글이 아니라 호출이다."""
    assert _denied(_hook(monkeypatch, capsys, command.replace("@", call), work)), command


@pytest.mark.parametrize("command", _PASSES)
def test_text_that_nothing_runs_still_passes(command, work, monkeypatch, capsys):
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("piece", ["'./bin/gh ", "`./bin/gh ", "'a/", "`", "\"./", "<<'X' ", "| sed e "])
def test_long_text_is_judged_quickly(piece, work, monkeypatch, capsys):
    began = time.perf_counter()
    _hook(monkeypatch, capsys, f"echo {piece * 6000} gh", work)
    assert time.perf_counter() - began < 5, piece


@pytest.mark.parametrize("command", ["nice " + "sed p " * 3300 + "<<'X'\n@\nX", "cat " + ") " * 9000 + "<<'X'\n@\nX",
                                     "case a in a" + ") " * 9000 + "<<'X'\n@\nX", "{ cat; } <<'X'\n@\nX\n" * 200])
def test_a_long_heredoc_command_is_judged_quickly(command, work, monkeypatch, capsys):
    began = time.perf_counter()
    _hook(monkeypatch, capsys, command.replace("@", _CALL), work)
    assert time.perf_counter() - began < 5


# 검사의 셸 · 찾는 명령 목록에 없는 실제 프로그램 — 모르는 이름이면 넘긴 글을 돌린다고 본다
# real programs on neither list: an unknown name counts as one that runs the text
# witness-corpus: 글을 받아 돌리거나 찾는 실제 명령인데 검사의 두 목록에는 없다(셸 넷 · 찾는 명령 셋)
_ON_NEITHER_LIST = ["fish", "elvish", "xonsh", "nu", "ack", "ag", "zgrep"]


@pytest.mark.parametrize("program", _ON_NEITHER_LIST)
def test_an_unknown_program_given_a_call_as_text_is_denied(program, work, monkeypatch, capsys):
    assert program not in scan._SHELLS | scan._MATCHING_HEADS
    assert _denied(_hook(monkeypatch, capsys, f"{program} -c '{_CALL}'", work))
