"""게시 전 검사 — 겹친 따옴표와 이어 적은 플래그 ([WBS] #2119 P2-105 — 상세는 작성자 메모).
Publish scan: nested quotes in an expansion, and flags written back to back.
"""
import pytest

import scripts.scan_publish as scan
from tests.unit.scripts.test_scan_publish import _denied, _hook


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    return tmp_path


_NESTED = [
    """gh api repos/o/r/issues/1/comments -f body="${X:-"a b"}\"""",
    """gh api repos/o/r/issues/1/comments -f body="${X:-"$Y"}\"""",
    """gh api repos/o/r/issues/1/comments -f body="a ${X:-"b"} c\"""",
    """gh pr comment 1 --body "${X:-"a b"}\"""",
    """gh issue create -t t -b "${X:-"a"}\"""",
    """gh issue create -t "${X:-"a b"}" -b hi""",
    """gh pr comment 1 --body "${X:-${Y:-"a b"}}\"""",
    """gh issue create -t t -b b -l "${X//'}'/"a b"}\"""",
]


@pytest.mark.parametrize("command", _NESTED)
def test_quotes_nested_in_an_expansion_are_not_measured(command, work, monkeypatch, capsys):
    """🔴 큰따옴표 안의 펼침이 따옴표를 또 열면 글자로 나눈 낱말은 셸의 낱말과 다르다 — 못 잰 것으로 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


_BACK_TO_BACK = [
    'gh api search/code -q -q "$Y"',
    'gh api repos/o/r/issues/1/comments --jq --jq "$Y"',
    'gh api repos/o/r/issues/1/comments -H -q "$Y"',
    'gh api repos/o/r/issues/1/comments -p -q "$Y"',
    'gh api repos/o/r/issues/1/comments --cache -q "$Y"',
    'gh api repos/o/r/issues/1/comments -f -q "$Y"',
    'gh api repos/o/r/issues/1/comments -q a -q -q "$Y"',
    'gh issue create -t -b "$Y"',
    'gh pr create --title --base "$Y"',
    'gh issue create -t t -b b -- -l "$Y"',
    # 묶은 짧은 플래그 · 하위 명령에만 있는 값 플래그 / clustered short flags, and flags only that subcommand has
    'gh api repos/o/r/issues -iq -q "$Y"', 'gh issue create -t t -b b -m -l "$Y"', 'gh pr edit 1 --add-label -b "$Y"',
    'gh pr merge 5 -r "$Y"', 'gh issue close 1 -c -R "$Y"', 'gh pr create -t t -b b -dl -a "$Y"',
]


@pytest.mark.parametrize("command", _BACK_TO_BACK)
def test_a_flag_taken_as_a_value_does_not_take_one(command, work, monkeypatch, capsys):
    """🔴 앞 플래그의 값으로 먹힌 낱말은 플래그가 아니다 — 그 뒤의 펼침은 인자가 될 수 있다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    'gh api repos/o/r/issues -q "$Q"', 'gh api repos/o/r/issues --paginate -q "$Q"', 'gh api repos/o/r/issues -H "$H" -q "$Q"',
    'gh api repos/o/r/issues -i --jq "$Q" --cache 1h', 'gh api "repos/o/r/issues/$N" --jq .title',
    'B=hi; gh pr create --draft -b "$B" -t t', 'B=hi; gh issue create --title x --body "$B" --label "$L"',
    'B=hi; gh pr review 1 --approve -b "$B"', 'B=hi; gh pr review 1 -a -b "$B"', 'B=hi; gh pr review 1 -r -b "$B"',
    'gh pr merge 5 -r -R "$R"', 'B=hi; gh pr merge 5 -r -b "$B"', 'B=hi; gh pr merge 5 -sd -b "$B"', 'gh issue develop 1 -l -R "$R"',
    'gh cache delete -a -R "$R"', 'gh run list -a -R "$R"', 'B=hi; gh pr review 1 -c -b "$B"', 'gh api repos/o/r/issues -iq.title -H "$H"',
    'gh api repos/o/r/issues -qi -q "$Q"',
    'gh pr comment 1 --body-file "clean.md"', 'gh pr create -t t -b hi -r "$R" -a "$A"',
    """gh api repos/o/r/issues -q '.[] | "\\(.number) \\(.title)"'""",
])
def test_ordinary_values_still_pass(command, work, monkeypatch, capsys):
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("text,expected", [
    ('"${X:-a}"', False), ('"${X:-"a"}"', True), ('"${X:-\'a\'}"', False), ('"${X}" "b"', False), ('"$X" "${Y}"', False),
    ('"${X:-${Y}}" "z"', False), ('"${X:-${Y:-"a"}}"', True), ('"${X:-${Y}"a"}"', True), ("'${X:-\"a\"}'", False), ('"${X//\'}\'/"a"}"', True), ('"${X:-don\'t}"', True), ('"${X:-$(echo })"a"}"', True), ('"${X:-`echo }`"a"}"', True), ('"${X}$(pwd)"', False), ('"\\${X" "a"', False), ('"${X:-\\"}"', False),
])
def test_only_quotes_inside_the_braces_count(text, expected):
    assert scan._unquoted_expansion(text) is expected


# --- 큰따옴표 안의 치환이 따옴표를 또 여는 꼴 — 셸처럼 치환 전체를 낱말 하나로 읽는다 --------------------------------
# A substitution that reopens quotes inside double quotes is one word, as the shell reads it

@pytest.mark.parametrize("command", [
    'gh issue create -t t -l "$(echo "a -- b")" -F "planted.md"', 'gh issue create -t t -l "`echo "a -- b"`" -F "planted.md"',
    'gh pr create -t t --head "$(git log -1 --format="%h -- %an")" --body-file "planted.md"',
    'gh api repos/o/r/issues --jq "$(echo "a -- b")" --input "planted.md"',
    'gh issue create -t t -l "$(echo "a; b")" -F "planted.md"', 'gh issue create -t t -l "$(echo "a | b")" -F "planted.md"',
    'gh issue create -t t -l "$(echo "x" "$(echo "a -- b")")" -F "planted.md"', 'gh issue create -t t -l "x$(echo "a -- b")y" -F "planted.md"',
    'gh issue create -t t -b b -l "$(echo \'"\')" "$Y"',
    'gh issue create -t t -l "$(echo "a; b" "$(cat planted.md > clean.md)")" -F "clean.md"',
    'gh issue create -t \'a b\' -l "$(echo "a -- b")" -F "planted.md"',
    'URL=$(gh issue create --title "t" --label "$(echo "1) bug")" -F planted.md)',
    'URL="$(gh issue create -t t -l "$(echo "bug :)")" -F planted.md)"',
    'URL=$(gh pr create -t t --head "$(git log -1 --format="%h) %an")" -F planted.md)',
    'URL=$(gh issue create -t t -l "$(echo "a" | sed "s/)//")" -F planted.md)',
    'gh issue create -t t --label "$(echo "a -- b" # it\'s the label\n)" -F planted.md',
    'gh issue create -t t -l "$(case x in x) echo "a -- b";; esac)" -F planted.md',
    'gh issue create -t t -l "$( (echo "a -- b") )" -F planted.md', 'gh issue create -t t -l "$( (echo "a"); echo "c -- d")" -F planted.md',
    "gh issue create -t t -l \"$(echo $'it\\'s' \"a -- b\")\" -F planted.md",
    "gh issue create -t t -l \"$(echo \"a; b\" $'it\\'s')\" -F planted.md -a \"$(echo it\\'s)\"",
    'gh issue create -t t -l "$(cat > x "planted.md" )" -l "$(echo "a; b" "c")" 2>&1 -F planted.md',
    'gh issue create -t t -l "`echo "a -- b" # x`" -F planted.md',  # 끝을 모른다 / its end is unknown
    'gh issue create -t t -l "$(if true; then case x in x) echo "a -- b";; esac; fi)" -F planted.md',
    'gh issue create -t t -l "$(echo "a; b")" -l "$(cp "planted.md" "clean.md")" -F clean.md', 'gh issue create -t t -l "$(echo \\" "a -- b" \\")" -F planted.md',
    'gh issue create -t t -l "$(case x in x) echo a;; esac; echo "1) b" "c -- d")" -F planted.md',
    'URL=$(gh issue create -t t -l "$(echo "1) x")" $(echo) -F planted.md)', 'gh issue create -t t -l "$(echo "a -- b" # c) d"\n)" -F planted.md',
    'URL=$(gh issue create -t t $(echo "a -- b") -l "$(echo "c")" -F planted.md)', 'gh issue create -t t -l "$(echo "`echo "a -- b"`")" -F planted.md',
    'gh issue create -t t -b b -l "$(echo "a; b" "$(Gh pr comment 1 -F planted.md)")"',
    # 주석 · `$'…'` 뒤에서 본문 파일을 바꾸는 명령 — 처음 읽기가 막던 것 / the first reading already blocked these
    "gh issue create -t t -l \"$(echo z # it's\ncp planted.md clean.md)\" -F clean.md", "gh issue create -t t -l \"$(echo $'it\\'s'; cp planted.md clean.md)\" -F clean.md",
    # `${…}` 안의 괄호 · `#`, 백틱 안의 짝 없는 따옴표 / parentheses and `#` inside an expansion, odd quotes in backticks
    'gh issue create -t t -l "$(echo ${x%)} "a -- b")" -F planted.md', 'gh issue create -t t -l "$(echo ${x# #} "a -- b")" -F planted.md',
    'gh issue create -t t -l "$(cat <<\\EOF\n)\nEOF\necho "a -- b")" -F planted.md',
    'gh issue create -t t -l "$(case x in x) echo a;; esac; case y in y) echo "a -- b";; esac)" -F planted.md',
    'gh issue create -t t -l "$(echo a | time -p case x in x) echo "a -- b";; esac)" -F planted.md',
    'gh issue create -t t -l "$(case x in x) true;; esac|cat; echo "a -- b")" -F planted.md', 'gh issue create -t t -l "$(echo "a; b")" &>log -F planted.md',
    # `case` 와 `in` 사이의 따옴표 · 치환 · 줄바꿈, 함수 몸통 안의 case / quotes, substitutions, newlines before `in`; function bodies
    'gh issue create -t t -l "$(case "a -- b" in *) echo x;; esac)" -F planted.md',
    'gh issue create -t t -l "$(case $(echo a; echo b) in *) echo "a -- b";; esac)" -F planted.md',
    'gh issue create -t t -l "$(case x\n in *) echo "a -- b" "c";; esac)" -F planted.md',
    'gh issue create -t t -l "$(function f { case x in x) echo "a -- b";; esac; }; f)" -F planted.md',
])
def test_a_substitution_that_reopens_quotes_hides_nothing(command, work, monkeypatch, capsys):
    (work / "planted.md").write_text("gh" + "p_" + "A1b2C3d4" * 5, encoding="utf-8")
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    'gh issue create -t t -b b -l "$(cat "my file")"', 'gh issue create -t t -l "$(echo "a -- b")" -F "clean.md"',
    'gh pr create -t t -b b --head "$(git log -1 --format="%h -- %an")"', 'gh api repos/o/r/issues --jq "$(echo "a -- b")"',
    'gh issue create -t t -b b -l "`echo "a b"`"', 'gh release download v1 -Ddist -R "$R"', 'gh release download v1 -pdist -R "$R"',
    'gh issue create -t t -l "x$(echo \'a > b\')" -F "clean.md"', 'gh issue create -t t -l "$(echo "a | b")" -F "clean.md"',
    # 치환 안의 인자를 따옴표로 감싼 보통 명령 / ordinary commands whose substitution quotes its own arguments
    'gh pr create -t "t" -F "clean.md" -l "$(head -1 labels.csv | cut -d \',\' -f1)"', 'gh pr create -t "t" -F "clean.md" -l "$(sed -n \'1p\' labels.txt)"',
    'gh pr create -t "t" -F "clean.md" --head "$(git -C "/d/My Repo" branch --show-current)"',
    # `case` 라는 인자 · gh 뒤의 다른 명령과 주석은 그 호출과 상관없다 / none of these belongs to the call
    'gh issue create -t "t" -b "b" -l "$(grep -o case labels.txt)"', 'gh issue create -t "t" -b "b" -l "$(grep incase labels.txt)"',
    'gh issue create -t "t" -b "b" -l "$(grep "x" do case)"', 'gh issue create -t "t" -b "b" -l "$(grep -w in case)"', 'gh pr view 5 --json state; n=$(grep -c case run.log); echo "$n"',
    'gh pr create -t "t" -b "b"\n# it\'s done, count the ticks\ngrep -c \'`\' notes.md', 'gh pr create -t "t" -F clean.md 2>&1 | cat',
    'gh issue create -t t -l "$(echo "(")" -F "clean.md"', 'gh pr create -t t -F clean.md --head "$(git branch --show-current | grep "feat\\|fix")"',
    'gh pr create -t t -F clean.md -l "$(grep -o "bug\\|fix" clean.md)"', 'gh pr create -t t -F clean.md -l "$(echo "cost \\$5 > 3")"',
    'gh pr create -t t -F clean.md -l "$(grep -c \\> clean.md)"', 'URL=$(gh issue create -t t -l "$(echo "1) bug")" -F clean.md)',
    'gh run download 1 -Dout -R "$R"', 'gh repo create o/r -sout -R "$R"', 'gh label create x -dget -R "$R"',
    # 가린 글자가 `$` 뒤에서 `$_` 로 읽히지 않는다 / masking never forms `$_`
    'gh pr list --head "$(git branch | grep -E "(main|feat)$" | head -1)" --json number', 'gh pr list --head "$(echo $#)"',
    'gh issue create -t "t" -b "b" -l "$(grep -oE "^bug$|^o/r$" labels.txt)"',
    # 주석 안의 gh — 괄호 · 백틱이 다음 줄로 넘어가도 호출이 아니다 / a gh in a comment is no call
    "# gh pr view 5 (상태를 본다 -\n# 열린 것만)\ngh pr view 5 --json state", "git fetch -q  # 다음에 `GH_REPO=o/r gh pr checks 5` 로 확인\ngh pr view 5 --json state",
    "# gh pr view 5 :(\ngh pr view 5 --json state",
    '# a ` tick\ngh run list --branch "`git branch --show-current`"', 'gh run list --branch "`git branch --show-current # now`"',
    'gh pr list --head "$(echo ${b%%(*})"', 'gh pr create -t t -F clean.md -l "$(echo ${#})"',
    'gh issue create -t t -b b -l "$(echo $((1 << 2)) "a b")"', 'gh issue create -t t -b b -l "$(diff <(echo "a") <(echo "b"))"',
    'gh issue create -t t -b b -l \'"$(\' -l "x)"', 'D=`date`; gh issue create -t t -b b -l "`echo "a b"`"',
])
def test_ordinary_substitutions_and_glued_values_pass(command, work, monkeypatch, capsys):
    (work / "clean.md").write_text("hello", encoding="utf-8")
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


_POST = 'gh issue create --title "t" --body "b" --label "bug"'
_READ = "gh pr view 5 --json state"


@pytest.mark.parametrize("command", [
    f"({_POST})", f"( {_POST} )", f"(sleep 5 && {_POST}) &", f"URL=$(git push -q && {_POST})", f"URL=$(GH_REPO=o/r {_POST})", f"cat <({_POST})",
    f"URL=$(({_POST}) 2>&1)", f"URL=$(cd `pwd` && {_POST})", '(cd sub && gh pr comment 5 --body "hi")', "f() (gh pr merge 5 --squash); f",
    f"URL=`cd sub && {_READ}`", f"D=`date`; URL=`cd sub && {_READ}`", f"URL=`cd $(pwd) && {_READ}`",
])
def test_what_follows_the_enclosing_group_is_not_an_argument(command, work, monkeypatch, capsys):
    """gh 를 감싼 괄호 · 백틱이 닫히면 그 호출은 끝난다 — 뒤 명령의 변수는 gh 인자가 아니다 / the call ends with its group."""
    command += '; echo "$URL" | head -1'
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("before", ["", "(", "URL=$(cd sub && ", "URL=`cd sub && ", "D=`date`; ", "grep -c '`' a.md; ", "URL=`cd $(pwd; ", "URL=$(cd `pwd` && "])
@pytest.mark.parametrize("value", ['"$(echo "a -- b")"', '"`echo "a -- b"`"'])
def test_a_wrapped_call_still_shows_its_body_file(before, value, work, monkeypatch, capsys):
    (work / "planted.md").write_text("gh" + "p_" + "A1b2C3d4" * 5, encoding="utf-8")
    command = f"{before}gh issue create -t t -l {value} -F planted.md"
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("before,expected", [
    ("", False), ("x=`", True), ("x=`date`; ", False), ("x=`date`; y=`cd a && ", True), ("x=$(a `b && ", True), ("x=`a $(b && ", False),
    ("grep '`' a; ", False), ("grep '`' a; grep '`' b; ", False), ("grep '`' a; x=`", True), ("echo \\`; ", False), ("x=`" + "$(" * 3000, False),
    ("# a ` tick\n", False), ("echo \"\\`\"; ", False), ("x=\"`cd a && ", True), ("x=`(cd a; ", True), ("x=`case a in a) ", True), ("x=`echo '`; ", False),
])
def test_an_open_backtick_directly_around_the_call(before, expected):
    assert scan._places_of_calls(before + "gh", [len(before)]) == {len(before): "`" if expected else ""}


def test_calls_inside_comments_are_marked():
    text = "gh a # gh b (gh c\ngh d #gh\necho a#gh; echo \" #gh"
    starts = [i for i in range(len(text)) if text.startswith("gh", i)]
    assert list(scan._places_of_calls(text, starts).values()) == ["", "#", "#", "", "#", "", ""]
    assert len(scan._gh_segments("# gh pr view 5 (a\ngh pr view 5", [])) == 2


@pytest.mark.parametrize("command", ['gh pr reopen 1 -c -R "$Y"', 'gh issue reopen 1 --comment -R "$Y"', 'gh release download v1 -D -R "$Y"'])
def test_a_flag_after_a_listed_value_flag_is_its_value(command, work, monkeypatch, capsys):
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


def test_nesting_too_deep_to_follow_is_blocked(work, monkeypatch, capsys):
    assert _denied(_hook(monkeypatch, capsys, 'gh issue create -t t -l "' + "$(" * 3000, work))


@pytest.mark.parametrize("text,ticked,expected", [
    (' -l $(echo "a b") x', False, ' -l $(echo "a b") x'),  # 따옴표 밖의 치환은 그대로 / unquoted ones are untouched
    (' -l "$(echo "a b")" x', False, ' -l "$(echo +a b+)" x'),
    (" -F <(echo x) -l y) z", False, " -F <(echo x) -l y"),
    (' -l "$(echo "1) x")" -F p) z', False, ' -l "$(echo +1+ x+)" -F p'),
    (' -l "$(echo "a"', False, None), (' -l "$(echo "a`; x`")" y', True, None), (' -l "$(echo "a" # $(b\n)" y', False, ' -l "$(echo +a+ +++++\n)" y'),
    (' -l "$(echo "a")"`; echo "$x"', True, ' -l "$(echo +a+)"'), (" -l '`' x`", True, None), (' -l "`echo "a"`" x', False, ' -l "`echo +a+`" x'),
    (' -l "$(echo "a")" >&2 2>|x | y', False, ' -l "$(echo +a+)" >&2 2>|x '),
    (' -l "$(echo "a")"; y', False, ' -l "$(echo +a+)"'), (' -l "$(echo "a")" && y', False, ' -l "$(echo +a+)" '),
    (" -l 'a; b' <(a; b) x\ny", False, " -l 'a; b' <(a; b) x"), (' -l a#b "c" # it\'s', False, ' -l a#b "c" '),
    (" -l \"$(echo '\"$(')\" y", False, ' -l "$(echo +++++)" y'),
    (' -l "$(grep case "a")" y', False, ' -l "$(grep case +a+)" y'), (' -l "`echo ) "a"`" y', False, ' -l "`echo ) +a+`" y'),
    (' -l "$(case x in x) case y in y) echo "a";; esac;; z) echo "b";; esac)" y', False, ' -l "$(case x in x) case y in y) echo +a+;; esac;; z) echo +b+;; esac)" y'),
    (' -l "$(case x in esac; echo ")")" y', False, ' -l "$(case x in esac; echo +++)" y'), (' -l "$(case x in x) esac; echo ")")" y', False, ' -l "$(case x in x) esac; echo +++)" y'),
    (' -l "$(for i in 1; do case $i in 1) echo "a";; esac; done)" y', False, ' -l "$(for i in 1; do case $i in 1) echo +a+;; esac; done)" y'),
    (' -l "$(! time case x in x) echo "a";; esac)" y', False, ' -l "$(! time case x in x) echo +a+;; esac)" y'),
    (' -l "$(case x in x) echo "a";; esac)" y', False, ' -l "$(case x in x) echo +a+;; esac)" y'),
])
def test_the_text_is_followed_as_the_shell_does(text, ticked, expected):
    assert scan._as_one_word(text, ticked) == expected


def _read_all(text):
    reader = scan._ShellReader(text)
    while reader.i < len(text):
        reader.step()
    return reader


@pytest.mark.parametrize("text,expected", [
    ("echo a", ""), ("x=$(cat", "$("), ('x="$(cat', '" $('), ("x=$(a) ", ""), ("x=`cat", "`"), ("x=`a` ", ""), ("(a; (b", "( ("), ("(a) b", ""),
    ("cat <(a", "$("), ("cat <(a) ", ""), ("cat >(a", "$("), ('echo "<(', '"'),
    ('echo \\" ', ""), ('echo "a\\"b', '"'), ("echo 'a\\' ", ""), ("echo $'it\\'s' ", ""), ("echo $'it\\'s", "$'"), ("echo \"$'", '"'),
    ('x=`echo "`', ""), ("x=`echo 'a` '", "'"), ('x=$(a `b "$(c` d', "$("), ("x=`a # b` '", "'"),
    ("echo ${x:-", "{'"), ("echo ${x:-'a", "{' '"), ("echo \"${x:-'a", '" {'), ("echo \"${x:-$'a", '" {'), ("echo \"${x%'a", "\" {' '"),
    ("echo \"$(echo ${x:-'a", "\" $( {' '"), ("echo ${#x} ", ""), ("echo ${x%%(*} ", ""), ("echo ${x#)} ", ""), ("echo \"${a[1]#'(' } ", '"'),
    ("echo $((1 + (2 * 3) << 1)) ", ""), ("echo $((1 << 2", "$( ("), ("echo $((a); b", "$("), ("((x)) ", ""), ("((x # 1)) '", "'"), ("((a); b", "("),
    ("(( (x) + 1 )) ", ""), ("echo $[ a[0", "S S"), ("echo $[ a[0] ] ", ""), ("echo $[ 'a' ", "S"), ("a[1 << (", "("), ("a[1 << (]=2 ", ""), ("[ x ", ""), ("[a]=( ", "("), ("[ (a ]=2 ", "("), ("$(esac ", "$("), ("echo $(((1) + (2) # 3)) '", "'"),
    ("echo a # it's\n(", "("), ("echo a#'b", "'"), ("echo a\\ #'", "'"), ("echo $(date)#'", "'"), ("(a)#'", ""), ("a\\\n#'", "'"), ("a \\\n#'", ""),
])
def test_the_open_shell_contexts(text, expected):
    """글자 끝에서 열려 있는 문맥 / the contexts still open at the end."""
    assert " ".join(_read_all(text).stack) == expected


@pytest.mark.parametrize("before", [
    "", "true; ", "true | ", "true & ", "true\n", "(", "(true) ", "x=$(", "x=`", "if ", "if true; then ", "else ", "elif ", "while ", "until ", "do ", "{ ", "! ",
    "time ", "time -p ", "coproc ", "f() ", "true; # c\n", "true; \\\n", "function f { ", "coproc N { ",
])
def test_a_case_command_starts_where_a_command_does(before):
    assert _read_all(before + "case x in ").top == "case"


@pytest.mark.parametrize("before", ["echo ", "grep -w ", "x=$(a) ", "echo do ", "echo a\\; ", '"a" ', "$x "])
def test_a_case_argument_opens_nothing(before):
    assert _read_all(before + "case x in ").stack == []


@pytest.mark.parametrize("text,closed", [
    ("case x in x) a;; esac ", True), ("case x in x) echo esac ", False), ("case x in x) a;; esac|", True), ("case x in x) a;; esac;", True),
    ("case x in x) a;; \\\nesac ", True), ("case x in (x) a;; ", False), ("case x in x) esacs ", False), ("case x in x) (a) ;; esac ", True), ("case x in esac ", True), ("case $(a; b) in x) a;; esac ", True), ("case 'x in y' in x) a;; esac ", True), ("case x\nin x) a;; esac ", True), ("case esac ", False),
])
def test_where_a_case_command_ends(text, closed):
    assert (not any(mark.startswith("case") for mark in _read_all(text).stack)) is closed
