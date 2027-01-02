"""프로그램 글 속의 gh 호출 — 실행할 수 있는 식이면 못 잰 것으로 막고, 글을 찾고 바꾸는 식은 통과한다.
gh calls inside another command's program text: denied when the text can run them, allowed when it only matches or edits."""
import time

import pytest

import scripts.scan_publish as scan
from tests.unit.scripts.test_scan_publish import _denied, _hook


@pytest.fixture(name="work")
def _work(tmp_path):
    return tmp_path


_CALL = "gh gist create x"
_RUNS_IT = [
    f"gh pr view 1 | sed 's/.*/{_CALL}/e'",
    f"gh pr create --help | sed 's/.*/{_CALL}/e'",
    f"echo a | sed 's/.*/{_CALL}/e'",
    f"echo a | sed -e 's/.*/{_CALL}/ge'",
    f"echo a | sed -E 's=.*={_CALL}=Ie; p'",
    f"echo a | LC_ALL=C sed \"s/.*/{_CALL}/e\"",
    f"echo a | sed 's/a\\/b/x/; s/x/{_CALL}/e'",
    f"echo a | sed 's_.*_{_CALL}_e'",
    f"echo a | sed 'sQ.*Q{_CALL}Qe'",
    f"echo a | sed 's/a[/]b/{_CALL}/ e'",
    f"echo a | sed 's/.*/{_CALL}/w out.txt\ns/x/y/e'",
    f"echo a | sed -e 's/.*/{_CALL}/' -e 'e'",
    f"echo a | sed -n --expression='s/.*/{_CALL}/;e'",
    f"echo a | sed -Ee 's/.*/{_CALL}/;$!e'",
    f"echo a | sed ':z;/x/bz;\\,a,Ie ./{_CALL}'",
    f"echo a | sed 's/.*/{_CALL}/;k'",
    f"echo a | sed '# x\\\ne ./{_CALL}'",
    f"echo a | /usr/bin/sed 's/.*/{_CALL}/e'",
    f"echo a | sed $'s/.*/{_CALL} \\'y\\'/e'",
    f"x=$(sed 's/.*/{_CALL}/e' notes.txt)",
    f"echo $(sed 's/.*/{_CALL}/e' notes.txt)",
    f"echo <(sed 's/.*/{_CALL}/e' notes.txt)",
    f"cat notes.txt > >(sed 's/.*/{_CALL}/e')",
    f"echo `sed 's/.*/{_CALL}/e' notes.txt`",
    f"echo \"echo a | sed 's/.*/{_CALL}/e'\" | bash",
    f"git commit -m \"$(sed 's/.*/{_CALL}/e' notes.txt)\"",
    f"git grep -O\"sed 's/.*/{_CALL}/e'\" x",
    f"cat <<< \"$(env sed \"s/.*/{_CALL}/e\" notes.txt)\"",
    f"test -n \"$(echo a | sed \"s/.*/{_CALL}/e\")\"",
    f"echo \"$(perl -e 'open(P, \"./bin/{_CALL} |\")')\"",
    f"echo \"$(echo \"$(sed \"s/.*/{_CALL}/e\" notes.txt)\")\"",
    f"echo \"`sed 's/.*/{_CALL}/e' notes.txt`\"",
    f"bash <<E\nsed 's_.*_{_CALL}_e' notes.txt\nE",
    f"cat <<'E' | sh\nsed 's_.*_{_CALL}_e' notes.txt\nE",
    f"echo \"$(case a in a) sed \"s/.*/{_CALL}/e\" notes.txt;; esac)\"",
    f"echo $'it\\'s' \"$(sed \"s/.*/{_CALL}/e\" notes.txt)\"",
    f"GIT_EDITOR=\"sed 's/.*/{_CALL}/e'\" git commit",
    f"echo $'it\\'s' \"$(sed 'sQ.*Q{_CALL}Qe' notes.txt)\"",
    f"(sed 's/.*/{_CALL}/e' notes.txt)",
    f"case a in a)sed 's/.*/{_CALL}/e' notes.txt;; esac",
    f"perl -pe 's/x/system \"\\/usr\\/bin\\/{_CALL}\"/e' notes.txt",
    f"git rebase --exec=\"sed 's/.*/{_CALL}/e' a\" x",
    f"sed 's/.*/{_CALL}/e' -- -e",
    f"perl -ne 'print if /@{{[system \"\\/usr\\/bin\\/{_CALL}\"]}}/' notes.txt",
    f"echo a | \"sed\" 's/.*/{_CALL}/e'",
    f"echo a | s\\ed 's/.*/{_CALL}/e'",
    f"echo a | SED.exe 's/.*/{_CALL}/e'",
    f"echo a | gsed 's/.*/{_CALL}/e'",
    f"echo a | sudo -u me sed 's/.*/{_CALL}/e'",
    f"find . -exec sed 's/.*/{_CALL}/e' {{}} +",
    f"bash -c \"echo a | sed 's/.*/{_CALL}/e'\"",
    f"eval \"echo a | sed 's/.*/{_CALL}/e'\"",
    f"x=$(echo a | sed 's/.*/{_CALL}/e')",
    f"echo \"$(echo a | sed 's/.*/{_CALL}/e')\"",
    f"sed $(true) 's/.*/{_CALL}/e' notes.txt",
    "echo a | sed 's/.*/gh -R o\\/r gist create x/e'",
    "echo a | sed 's/.*/gh\\tgist create x/e'",
    f"f=e; echo a | sed \"s/.*/{_CALL}/$f\"",
    f"f=e; echo a | sed \"s/.*/{_CALL}/${{f}}p\"",
    f"echo a | sed --expr='s/.*/{_CALL}/e'",
    f"echo a | sed -l 5 's/.*/{_CALL}/e'",
    f"echo a | sed -- 's/.*/{_CALL}/e'",
    f"ruby -ropen3 -e 'Open3.capture2(\"/usr/bin/{_CALL}\")'",
    f"perl -pe 's/x/@{{[system \"\\/usr\\/bin\\/{_CALL}\"]}}/' notes.txt",
    f"perl -ne 's/.*/{_CALL}/; system $_' notes.txt",
    f"awk -v c='/usr/bin/{_CALL}' '{{ print | c }}' notes.txt",
    f"echo a | sed ':x;t x s/.*/{_CALL}/e'",
    f"echo a | sed ':a;t a s/.*/{_CALL}/e'",
    f"echo a | sed ': x s/.*/{_CALL}/e'",
    f"echo a | awk '{{ print | \"/usr/bin/{_CALL}\" }}'",
    f"perl -e 'open(P, \"/usr/bin/{_CALL}|\")'",
    f"perl -e 'exec \"/usr/bin/{_CALL}\"'",
    f"echo a | sed 'r x\\\ne ./{_CALL}'",
    f"echo a | sed '1e /usr/bin/{_CALL}'",
    f"echo a | sed '/a/e ./{_CALL}'",
    f"echo a | perl -ne 'print qx/{_CALL}/'",
    f"gh pr view 1 | perl -pe 's/x/`x`/; system q/{_CALL}/'",
    f"ruby -e 'puts %x/{_CALL}/'",
    # 이름만 식이 만들고 인자는 입력이 준다 / the script only makes the name; the input supplies the arguments
    "echo 'a gist create x' | sed 's/a/gh/e'",
    "echo 'a gist create x' | sed 'sQaQghQe'",
    "f=e; echo 'a gist create x' | sed \"s/a/gh/$f\"",
    f"sed $(true) 'sQ.*Q{_CALL}Qe' notes.txt",
    f"echo \"$(case a in a) sed \"s/a/b/;s/.*/{_CALL}/e\" notes.txt;; esac)\"",
    f"echo a#b; sed 'sQ.*Q{_CALL}Qe' notes.txt",
    "echo $(" * 9 + f"sed 'sQ.*Q{_CALL}Qe' notes.txt" + ")" * 9,
    "echo 'bin/gh gist create x' | sed 's/^/.\\//e'",
    "echo 'a gist create x' | perl -ne 's/a/gh/; system $_'",
    # 띄워 쓴 재지정의 대상은 식이 아니다 / a spaced redirection target is not the script
    f"sed > p 's/.*/{_CALL}/e' notes.txt",
    f"sed 2> p 's/.*/{_CALL}/e' notes.txt",
    f"sed <<< p 's/.*/{_CALL}/e'",
    # `$'…'` · `$"…"` 로 적은 이름 / names written with special quoting
    f"$'sed' 's/.*/{_CALL}/e' notes.txt",
    f"$'\\x73ed' 's/.*/{_CALL}/e' notes.txt",
    f"$\"sed\" 's/.*/{_CALL}/e' notes.txt",
    f"echo \"$($'sed' 's/.*/{_CALL}/e' notes.txt)\"",
    f"echo \\$'a' | sed 'sQ.*Q{_CALL}Qe'",
    f"bash -c \"\\$'sed' 's/.*/{_CALL}/e' notes.txt\"",
    f"bash -c \"\\$'\\\\x73ed' 's/.*/{_CALL}/e' notes.txt\"",
    "echo 'a gist create x' | bash -c \"sed \\$'s/a/\\\\x67h/e'\"",
    f"bash -c \"echo \\$(sed 'sQ.*Q{_CALL}Qe' notes.txt)\"",
    # 주석 속 따옴표는 짝이 아니다 / quotes inside a comment pair with nothing
    f"true # it's\nsed 'sQ.*Q{_CALL}Qe' notes.txt",
    f"# say \"hi\nsed 'sQ.*Q{_CALL}Qe' notes.txt",
    f"echo \"$(true # it's\nsed 'sQ.*Q{_CALL}Qe' notes.txt)\"",
    f"echo `true # it's` `sed 'sQ.*Q{_CALL}Qe' notes.txt`",
    f"echo ${{u:- # }}; sed 'sQ.*Q{_CALL}Qe' notes.txt",
    f"echo ${{#u}} a#b; sed 'sQ.*Q{_CALL}Qe' notes.txt",
    # 글 자리의 셸 변수가 줄바꿈이면 그 뒤가 명령이 된다 / a newline in a shell value ends the text
    f"sed \"a x${{n}}s/.*/{_CALL}/e\" notes.txt",
    f"sed \"# x$n s/.*/{_CALL}/e\" notes.txt",
    f"sed \"w o$(x)s/.*/{_CALL}/e\" notes.txt",
    f"sed \":a$n s/.*/{_CALL}/e\" notes.txt",
    f"sed \"a x$1 s/.*/{_CALL}/e\" notes.txt",
    f"sed \"a x${{n:-${{m}}}}s/.*/{_CALL}/e\" notes.txt",
    f"sed \"# x`cat n` s/.*/{_CALL}/e\" notes.txt",
    # `--` 뒤의 재지정 / a redirection after `--`
    "echo 'a gist create x' | sed -- > p 's/a/gh/e'",
    "echo 'a gist create x' | sed -e > p 's/a/gh/e'",
    # 글 자리에 값이 있어도 그 뒤의 명령은 돈다 — 부를 것은 입력이 준다 / the commands after such a value still run, on the input
    "echo './bin/gh gist create x' | sed -e 'i $1' -e e",
    "echo './bin/gh gist create x' | sed -e 'a `' -e e",
    "echo './bin/gh gist create x' | sed -e '# $1' -e 's/x/y/e'",
    "echo './bin/gh gist create x' | sed -e 'r f$' -e e",
    "echo './bin/gh gist create x' | sed ':a$;e'",
    "echo './bin/gh gist create x' | sed -e \"i $v\" -e e",
    # `${…}` 가 있는 줄의 `#` 은 주석일 수도 글자일 수도 있다 / a `#` on such a line may be either
    f"echo ${{HOME}} # don't\nsed 'sQ.*Q{_CALL}Qe' notes.txt",
    f"echo }} ${{u:- # }}; sed 'sQ.*Q{_CALL}Qe' notes.txt",
    f"echo ${{HOME}} # don't\nsed 's_a_b_;sQ.*Q{_CALL}Qe' notes.txt # it's",
    f"# a 'b\necho ${{u:- # }}; sed 's_a_b_;sQ.*Q{_CALL}Qe' notes.txt # it's",
]
_ONLY_TEXT = [
    "sed -n '/gh pr create/p' notes.txt",
    "sed -n '/gh pr create/,$p' notes.txt",
    "sed -e 's/gh pr view/done/g' notes.txt",
    "sed 's/gh pr view/see/' notes.txt",
    "sed 's/gh pr view/item 1e extra/' notes.txt",
    "sed 's/gh pr view/a;e b/' e.txt",
    "sed '/gh pr view/a 1;e text' notes.txt",
    "sed '/gh pr view/d # e x' notes.txt",
    "sed 's/gh pr view/x/w e.txt' notes.txt",
    "/usr/bin/sed 's/gh pr view/x/' notes.txt",
    "sed 's/[/]a.gh pr view/y/' notes.txt",
    "sed -l 5 's/gh pr view/x/' notes.txt",
    "echo sed 's/x/gh pr view/e'",
    "grep -n \"sed 's/x/gh pr view/e'\" notes.txt | head -3",
    "perl -pe 's/gh pr view/done/r' notes.txt",
    "echo 'the used docs/gh pages' && cat notes.txt",
    "cat notes.txt # it's based on a.gh pages",
    "python tool.py --note='based on a.gh pages'",
    "x=$(sed -n '/gh pr view/p' notes.txt)",
    "x=\"$(sed -n \"/gh pr view/p\" notes.txt)\"",
    "echo \"$(sed \"s/gh pr view/x/\" notes.txt) $(date)\"",
    "bash -c \"sed -n '/gh pr view/p' notes.txt\"",
    "sed -fe.sed 'docs/gh notes.txt'",
    "sed --file=e.sed 'docs/gh notes.txt'",
    'n=3; sed -n "/gh pr view/,$((n+1))p" notes.txt',
    "git commit -m \"sed 's/x/gh pr view/e' note\"",
    "echo \"sed 's/x/gh pr view/e'\"",
    "perl -ne 'print if /a.gh pr view/' notes.txt",
    "perl -i.bak -pe 's/gh pr view/done/g; s/a$/b/' notes.txt",
    "perl -e 'print \"through the high gate\"'",
    "awk -F: '/gh pr view/ && !/x/ {print $1, $2}' notes.txt",
    "sed '/gh pr view/Id' notes.txt",
    "sed -n -e '/gh pr view/{p;q5}' -e '2,4!p' e",
    "sed -ie '/gh pr view/d' notes.txt",
    'm=9; sed -n "/gh pr view/,${m}p" notes.txt',
    'sed -n "/gh pr view/,$m p" notes.txt',
    "perl -pe 's/gh pr view/done/' notes.txt",
    "perl -pe 's/gh pr view/a|b/' notes.txt",
    "perl -pe 's/gh pr view/open/' notes.txt",
    "awk '/gh pr view|item/ {print $1}' notes.txt",
    "gh pr view 1 | sed 's/^/  /'",
    "gh pr view 1 | sed -n '1,20p'",
    "ls ~/.config/gh && perl -v",
    "perl -ne 'print if /error/' ~/.config/gh/notes.txt",
    "sed 's/a/gh/' notes.txt",
    "sed -n 's/high/low/p' docs/gh/notes.txt",
    "sed 's/a/b/' notes.txt > through.txt",
    "sed -n '/a/p' notes.txt > p 2> /dev/null",
    "echo through | sed \"$x\"",
    "sed \"$1\" docs/gh/notes.txt",
    "echo a | sed 's/a/date/e'",
    "echo $(" * 9 + "echo used a.gh pages" + ")" * 9,
    "ruby tool.rb ~/.config/gh/notes.txt",
    "perl tool.pl docs/gh/notes.txt",
    "awk -v a=1 -va=2 '/a.gh pr view/ {print $1}' notes.txt",
    "true # sed 's/x/gh pr view/e'",
    "bash -c \"awk '/a.gh pr view/ {print \\$1}' notes.txt\"",
    "O=/tmp; cat > $O/a.py <<'E'\nsed 'sQxQghQe' " + "C:/Us" + "ers/somebody/x.txt\nE\npython $O/a.py",
    "sed 's/gh pr view/x/' notes.txt # it's done",
    "sed 's/gh pr view/x/' ${f} # done",
    "sed -- 's/gh pr view/x/' notes.txt > p",
    "echo './bin/gh gist create x' | sed -e 'i $1' -e p",
    "echo './bin/gh gist create x' | sed -e \"# $v\" -e 's/e/f/'",
]


@pytest.mark.parametrize("command", _RUNS_IT)
def test_program_text_that_can_run_gh_is_denied(command, work, monkeypatch, capsys):
    assert _denied(_hook(monkeypatch, capsys, command, work)), command
    _counts, unread = scan.judge_command(command, str(work), "bash")
    assert any(note.startswith("(알아보지 못한 꼴로 부른 gh") for note in unread), command


@pytest.mark.parametrize("command", [f"echo a | sed 's|.*|{_CALL}|e'", f"echo a | sed 's,.*,{_CALL},e'", f"echo a | sed 'e {_CALL}'",
                                     f"cat <<E\n$(sed 's_.*_{_CALL}_e' notes.txt)\nE"])
def test_what_another_rule_already_denies_stays_denied(command, work, monkeypatch, capsys):
    """대조군 — 낱말로 선 gh 와 펼쳐지는 heredoc 은 이 규칙이 아니라 다른 규칙이 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", _ONLY_TEXT)
def test_program_text_that_only_matches_or_edits_passes(command, work, monkeypatch, capsys):
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("filler", ["s/a\\\\", "s/", "s/a/b/;", "s=\\=", "p;", "[", "[[:", "[]", "/[a]/,", "$1", "${", "$(", "(", "`", "\\\"", "sed ", "# ", "${ # ", "$'"])
def test_long_program_text_is_judged_quickly(filler, work, monkeypatch, capsys):
    began = time.perf_counter()
    _hook(monkeypatch, capsys, f"echo a | sed '{filler * 2000} /{_CALL}'", work)
    assert time.perf_counter() - began < 5, filler


# witness-corpus: 무작위로 만든 식에 GNU sed 4.9 `--sandbox` 가 «셸을 부른다» 며 거절한 것 — 답은 우리 코드가 아니라 sed 가 냈다
_SED_SAYS_IT_RUNS = [
    'l 3\n{p;e}',
    '2,4els\n$q',
    '$be; 5!els',
    '1~2e; 2,4}',
    'e\n$s,a,,Me',
    '1els; \\,e,}',
    '$els :x;b x',
    '5!z;/e/Iels',
    '5!=; 1s___ee',
    '{p}\n0,/x/els',
    '/a/e\n/e/Ib e',
    '/a/{p;e}\n5!t',
    'e ls $:a;t a',
    '1,+2e ls : x',
    '${p;e} :x;t x',
    '5!N;P;D;\\,e,e',
    '5!t;s_ee_\\na_e',
    '/e/Iels\n0,/x/}',
    ': x;/e/IsxexxeM',
    '1,+2s/// e;/a/z',
    '/e/Is,[/],,pe\np',
    'els;5!{s/a/b/;d}',
    's_{1e_e\\/\\n_eI;t',
    '1,+2e ls;$ ! els',
    'i $1\ne',
    'a `\n$e',
    '# $1\ns/x/y/e',
    ':a$;e ls',
]
# witness-corpus: 같은 방법으로 만든 식 가운데 GNU sed 가 셸 없이 받아들인 것 — e 글자가 글 · 이름표 · 주석에만 있다
_SED_SAYS_IT_DOES_NOT = [
    'v 4.2# e ls',
    'b x# e\n:x',
    '=; # e x',
    'sQ}eQ\\\\Q;t',
    '5!q5; \\,e,F',
    '\\,e,q5\n\\,e,l',
    ':x;tx; \\,e,q',
    'i\\\ne x;1~2e ls',
    '0,/x/z\n5!a e x',
    'sx;e;e}xxgp;1n',
    '/e/Ii\\\ne x;5!t',
    's|e|\\\\$x|I2\n: w',
    '/e/I=\n1s=\\n==2M',
    '1~2i\\\ne x; \\,e,q',
    '\\,e,n;1~2s##{# g',
    ':e\n$s:;ea:\\/.*: p',
    '\\,e,F\n1{s/a/b/;d}',
    '1q; 1c\\\n1e x\\\ne y',
    's#.*#;e$[^]/]#Mp\nl',
    '5!s:{::M; 5!i\\\ne x',
    '1~2i\\\ne x 1sQ\\\\Q1eQ',
    '0,/x/s::1e:22;1,+2v',
    '0,/x/a e x\n2,4s___2 ',
    '\\,e,s_a_{\\n e _ g; t',
    '5!s#\\/ex#ee# M\n$ ! =',
    '/a/a e x;0,/x/:s;T s',
]


@pytest.mark.parametrize("program", ["/a/ && ", "{ ", "s/a/b/;", "print ", "$1", "if /a/ ", "  ", ";"])
@pytest.mark.parametrize("head", ["awk", "perl -ne"])
def test_long_perl_and_awk_text_is_judged_quickly(head, program, work, monkeypatch, capsys):
    began = time.perf_counter()
    _hook(monkeypatch, capsys, f"{head} '/gh pr view/ {program * 4000}@' notes.txt", work)
    assert time.perf_counter() - began < 5, program


@pytest.mark.parametrize("piece", ["$(", "`", "\"$(", "(", "case a in ", "$(case a in a) ", "esac ", "$(x) ", "\"`", "<(\"", ")"])
def test_long_nesting_is_judged_quickly(piece, work, monkeypatch, capsys):
    """🔴 치환을 깊이 겹치거나 많이 늘어놓아도 판정이 느려지지 않는다."""
    began = time.perf_counter()
    _hook(monkeypatch, capsys, f"echo {piece * 6000} sed 's/.*/{_CALL}/e'", work)
    assert time.perf_counter() - began < 5, piece


@pytest.mark.parametrize(("script", "runs"), [(s, True) for s in _SED_SAYS_IT_RUNS] + [(s, False) for s in _SED_SAYS_IT_DOES_NOT])
def test_the_reader_agrees_with_real_sed(script, runs):
    """🔴 해석기의 답이 진짜 sed 의 답과 같다 — 못 읽음(None)도 다른 답이다."""
    assert scan._sed_runs_a_command(script) is runs, script  # pylint: disable=protected-access


@pytest.mark.parametrize("script", ["i $1", "a `\np", "# $1\ns/e/f/", "r f$\n$!d", "i $1\na x"])
def test_a_value_in_text_stays_unread_when_nothing_after_it_runs(script):
    """값이 줄바꿈이면 그 뒤가 명령이 되므로 «아니다» 라고 답하지 않는다."""
    assert scan._sed_runs_a_command(script) is None, script  # pylint: disable=protected-access
