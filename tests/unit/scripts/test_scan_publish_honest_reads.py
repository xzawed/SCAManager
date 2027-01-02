"""게시 전 검사 — 정직한 네 꼴을 통과시킨다: 숫자뿐인 반복 변수 · 출력 파일 이름 · GET 을 밝힌 조회 · 게시 앞의 거름 명령
(원장 #2119 P1-4 · P2-78). 꼴마다 비슷하지만 값을 못 재는 것은 계속 막는다.
Publish scan: four honest shapes pass, and their look-alikes stay denied.
"""
import time

import pytest

import scripts.scan_publish as scan
from tests.unit.scripts.test_scan_publish import _HOME, _PLANTED, _denied, _hook, _reason

_COMMENTS = "gh api repos/o/r/issues/$n/comments"


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    return tmp_path


# --- 1. 숫자뿐인 반복 변수 / a loop variable that is only ever a number -------------------------------------------

@pytest.mark.parametrize("command", [
    pytest.param(f"for n in 704 705; do {_COMMENTS} --jq '.[].state'; done", id="literal-numbers"),
    pytest.param(f"for n in $(seq 2120 2138); do {_COMMENTS}; done", id="seq"),
    pytest.param("for n in 704 705; do gh api repos/o/r/issues/${n}/comments; done", id="braces"),
    pytest.param(f"for n in 1 2\ndo\n  {_COMMENTS}\ndone", id="lines"),
    pytest.param(f"for n in 1 2; do echo \"== $n\"; gh pr view $n --json title; {_COMMENTS}; done; git log -n 3", id="other-uses"),
    pytest.param(f"for n in 1 2; do {_COMMENTS}; done; for n in 3 4; do {_COMMENTS}; done", id="two-loops"),
    pytest.param(f"for n in 1 2; do {_COMMENTS} --jq '.[]|\"\\(.id)\\n\"'; done", id="newline-escape-in-jq"),
    pytest.param(f"for n in 1 2; do for m in 3 4; do true; done; {_COMMENTS}; done", id="after-an-inner-loop"),
    pytest.param(f"for n in 1 2; do ({_COMMENTS}) | head -3; done", id="a-subshell-inside-the-loop"),
])
def test_a_numeric_loop_variable_in_an_api_path_passes(command, work, monkeypatch, capsys):
    """값이 숫자뿐이면 플래그도 파일도 될 수 없다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param(f"for n in 1 -Fbody=@dirty.md; do {_COMMENTS}; done", id="a-flag-among-the-items"),
    pytest.param(f"for n in $(cat list.txt); do {_COMMENTS}; done", id="items-from-a-file"),
    pytest.param(f"for n in 1 $X; do {_COMMENTS}; done", id="items-from-a-variable"),
    pytest.param(f"for n in $(seq 5 1); do {_COMMENTS}; done", id="an-empty-sequence-binds-nothing"),
    pytest.param(f"for n in 1 2; do n='1 -F body=@dirty.md'; {_COMMENTS}; done", id="reassigned"),
    pytest.param(f"for n in 1 2; do n=$X; {_COMMENTS}; done", id="reassigned-from-a-variable"),
    pytest.param(f"for n in 1 2; do for n in $X; do {_COMMENTS}; done; done", id="an-inner-loop-over-a-variable"),
    pytest.param(f"for n in 1 2; do read -r n < list.txt; {_COMMENTS}; done", id="read-again"),
    pytest.param(f"for n in 1 2; do printf -v n %s \"$X\"; {_COMMENTS}; done", id="printf-into-it"),
    pytest.param(f"for n in 1 2; do eval \"$X\"; {_COMMENTS}; done", id="eval"),
    pytest.param(f"for n in 1 2; do source env.sh; {_COMMENTS}; done", id="source"),
    pytest.param(f"for n in 1 2; do . env.sh; {_COMMENTS}; done", id="dot"),
    pytest.param(f"for n in 1 2; do read -ran < list.txt; {_COMMENTS}; done", id="name-glued-to-an-option"),
    pytest.param(f"for n in 1 2; do true; done; for n in $X; do {_COMMENTS}; done", id="a-second-loop-over-a-variable"),
    pytest.param(f"{_COMMENTS}; for n in 1 2; do true; done", id="used-before-the-loop"),
    pytest.param(f"echo for n in 1 2; {_COMMENTS}", id="the-loop-is-only-text"),
    pytest.param("for n in 1 2; do gh api repos/o/r/issues/${n:-$X}/comments; done", id="another-expansion-of-it"),
    pytest.param(f"for n in 1 2; do {_COMMENTS} $X; done", id="another-variable-in-the-call"),
    pytest.param(f"for n in 1 2; do if . ./env.sh; then {_COMMENTS}; fi; done", id="dot-after-if"),
    pytest.param(f"for n in 1 2; do ! . ./env.sh; {_COMMENTS}; done", id="dot-after-a-negation"),
    pytest.param(f"for n in 1 2; do builtin . ./env.sh; {_COMMENTS}; done", id="dot-after-builtin"),
    pytest.param("for _ in 1 2; do echo $X; gh api repos/o/r/issues/$_/comments; done", id="the-last-argument-variable"),
    pytest.param("for PWD in 1 2; do cd ..; gh api repos/o/r/issues/$PWD/comments; done", id="a-variable-the-shell-sets"),
    pytest.param(f'for n in 1 2; do export "$X"; {_COMMENTS}; done', id="export-of-a-hidden-name"),
    pytest.param(f"for n in 1 2; do declare a$X; {_COMMENTS}; done", id="declare-of-a-hidden-name"),
    pytest.param(f'for n in 1 2; do trap "$X" DEBUG; {_COMMENTS}; done', id="trap"),
    pytest.param(f"for n in 1 2; do {_COMMENTS}", id="a-loop-that-never-ends"),
    pytest.param(f"true # ;for n in 1 2; do\n{_COMMENTS}\ntrue # ; done", id="a-loop-inside-comments"),
    pytest.param("for n in 1 2; do gh api repos/o/r/issues/$n2>out.txt; done", id="a-longer-name-against-a-redirection"),
    # 푸는 것은 읽기뿐이다 — 반복해서 지우고 고치는 호출은 전처럼 막는다 / only reads are let through
    pytest.param("for n in 1 2; do gh api -X DELETE repos/o/r/issues/comments/$n; done", id="delete"),
    pytest.param("for n in 1 2; do gh api -X PATCH repos/o/r/issues/$n -f state=closed; done", id="patch"),
    pytest.param("for n in 1 2; do gh api -X PUT repos/o/r/pulls/$n/merge; done", id="put"),
    pytest.param(f"for n in 1 2; do {_COMMENTS} -f body='clean text'; done", id="a-literal-comment"),
    # 반복문 밖의 `$n` 은 마지막 값이 아닐 수 있다 — 서브셸 · 파이프 · 백그라운드의 반복 변수는 밖에 남지 않는다
    pytest.param(f"(for n in 1 2; do true; done); {_COMMENTS}", id="after-a-subshell-loop"),
    pytest.param(f"for n in 1 2; do true; done | cat; {_COMMENTS}", id="after-a-piped-loop"),
    pytest.param(f"for n in 1 2; do for m in 3; do true; done; done; {_COMMENTS}", id="after-a-nested-loop"),
    pytest.param(f"# x; for n in 1 2; do\n{_COMMENTS}", id="the-loop-is-in-a-comment"),
    pytest.param(f"cat <<'E'\nfor n in 1 2; do\nE\n{_COMMENTS}", id="the-loop-is-in-a-heredoc"),
    pytest.param(f"echo '\nfor n in 1 2; do\n'; {_COMMENTS}", id="the-loop-is-quoted-text"),
])
def test_a_loop_variable_that_may_be_something_else_is_still_denied(command, work, monkeypatch, capsys):
    """🔴 숫자가 아닐 수 있거나 다시 묶일 수 있으면 — 값이 `-F body=@파일` 이 될 수 있다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


# witness-corpus: 값이 숫자뿐인 정직한 반복이지만 이 검사가 알아보지 못하는 꼴 — 막는 쪽으로 틀린다(경로를 큰따옴표로 감싸면 된다)
_UNSEEN_NUMERIC_LOOPS = ["for n in {1..3}", "for n in $(seq 3)", "for n in $(seq 1 2 9)", "for (( n=1; n<3; n++ ))"]


@pytest.mark.parametrize("head", _UNSEEN_NUMERIC_LOOPS)
def test_other_numeric_loops_stay_denied_until_the_path_is_quoted(head, work, monkeypatch, capsys):
    assert _denied(_hook(monkeypatch, capsys, f"{head}; do {_COMMENTS}; done", work)), head
    assert not _denied(_hook(monkeypatch, capsys, f'{head}; do gh api "repos/o/r/issues/$n/comments"; done', work)), head


# 글자로는 변수 이름이 붙은 것처럼 보이지만 이름을 받지 않는 옵션 묶음 — 값은 그대로다(bash 5.2 실측). 아래 짝은 실제로 바꾼다.
# Option clusters that only look like a glued name: bash keeps the value. The pair below really rebinds it.
_ONLY_OPTIONS = ["typeset -gn", "unset -vn"]
_GLUED_NAMES = ["read -an", "printf -vn 7", "wait -pn"]


@pytest.mark.parametrize("command", _ONLY_OPTIONS)
def test_an_option_cluster_ending_in_the_name_changes_nothing(command, work, monkeypatch, capsys):
    assert not _denied(_hook(monkeypatch, capsys, f"for n in 1 2; do {command}; {_COMMENTS}; done", work)), command


@pytest.mark.parametrize("command", _GLUED_NAMES)
def test_a_name_glued_to_an_option_that_takes_it_is_denied(command, work, monkeypatch, capsys):
    assert _denied(_hook(monkeypatch, capsys, f"for n in 1 2; do {command}; {_COMMENTS}; done", work)), command


def test_a_secret_written_through_a_numeric_loop_is_still_counted(work, monkeypatch, capsys):
    result = _hook(monkeypatch, capsys, f"for n in 1 2; do {_COMMENTS} -f body='{_PLANTED['github-token']}'; done", work)
    assert _denied(result) and "github-token 1" in _reason(result), result


# --- 2. 출력을 저장할 파일 이름 / the file an output is saved to ----------------------------------------------------

_READ = "gh api repos/o/r/issues/1/comments"


@pytest.mark.parametrize("command", [
    pytest.param(f'{_READ} > "$D/c.json"', id="quoted"),
    pytest.param(f"{_READ} >$D/c.json", id="unquoted"),
    pytest.param(f'{_READ} >> "$D/c.json" 2>&1', id="append"),
    pytest.param(f'{_READ} 2> "$D/err.txt" --jq .x', id="in-the-middle"),
    pytest.param("gh api graphql -f query='{viewer{login}}' > \"$D/q.json\"", id="literal-graphql"),
])
def test_an_output_file_name_is_not_an_argument(command, work, monkeypatch, capsys):
    """재지정 대상은 gh 의 인자가 되지 않는다 — 값이 여러 낱말이면 bash 가 오류로 멈춘다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param(f'{_READ} > out.json "$X"', id="an-argument-after-the-target"),
    pytest.param(f'{_READ} -f body="$X" > "$D/c.json"', id="an-unread-body-that-saves-its-output"),
    pytest.param(f'{_READ} -F body=@dirty.md > "$D/c.json"', id="a-body-file-before-the-target"),
    pytest.param(f'{_READ} ">" "$X"', id="a-quoted-angle-bracket"),
    pytest.param(f'{_READ} \\> "$X"', id="an-escaped-angle-bracket"),
    pytest.param(f'{_READ} > "$(cat name.txt)"', id="a-substitution-in-the-target"),
    pytest.param(f'{_READ} > "$D/c.json" -F body=@dirty.md', id="a-body-file-after-the-target"),
])
def test_what_only_looks_like_an_output_file_is_still_denied(command, work, monkeypatch, capsys):
    """🔴 대상 뒤의 낱말과 따옴표 안의 `>` 는 인자다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


def test_quoted_text_is_kept_when_output_files_are_dropped():
    """🔴 따옴표 안의 `>` 는 글자다 — 비교식을 재지정으로 읽으면 뒤의 글자가 사라진다."""
    kept = """repos/o/r/pulls --jq '.[] | select(.a > 1 and .b)' "$X\""""
    assert scan._without_output_files(kept) == kept
    assert scan._without_output_files(kept + ' > "$D/x.json" 2>&1').split() == kept.split()


def test_a_secret_written_beside_an_output_file_is_still_counted(work, monkeypatch, capsys):
    result = _hook(monkeypatch, capsys, f"{_READ} -f body='{_PLANTED['github-token']}' > \"$D/c.json\"", work)
    assert _denied(result) and "github-token 1" in _reason(result), result


# --- 3. GET 을 밝힌 조회 / an explicit GET --------------------------------------------------------------------------

@pytest.mark.parametrize("command", [
    pytest.param('for q in "jest path:test" "vitest"; do gh api -X GET search/code -f q="$q" -f per_page=8; done', id="search"),
    pytest.param('gh api search/code --method GET --raw-field q="$Q"', id="long-flags"),
    pytest.param('gh api search/code --method=GET -fq="$Q" --paginate --jq .items', id="attached-values"),
    pytest.param('gh api -XGET search/code -f q="$Q" | sort -u > list.tsv', id="glued-method"),
    pytest.param('N=$(gh api -X GET search/code -f q="$Q" --jq .total_count); echo "$N"', id="inside-a-substitution"),
    pytest.param('gh api -X GET search/code -f q="$Q" --jq \'.items[]|select(.a)|"#\\(.n)"\'', id="quoted-hash-and-parens"),
])
def test_an_explicit_get_with_fields_passes(command, work, monkeypatch, capsys):
    """GET 의 필드는 주소의 조회 문자열이 된다 — 리포에 글이 남지 않는다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param('gh api repos/o/r/issues/1/comments -f body="$X"', id="no-method-means-post"),
    pytest.param('gh api -X GET -X POST repos/o/r/issues/1/comments -f body="$X"', id="a-later-method-wins"),
    pytest.param('gh api -X GET --method=PATCH repos/o/r/issues/1 -f body="$X"', id="a-later-long-method-wins"),
    pytest.param('gh api repos/o/r/issues/1/comments -q -X GET -f body="$X"', id="the-method-flag-is-another-flags-value"),
    pytest.param('gh api repos/o/r/issues/1/comments -iq -X GET -f body="$X"', id="swallowed-by-a-cluster"),
    pytest.param('gh api repos/o/r/issues/1/comments --unknown -X GET -f body="$X"', id="after-an-unknown-flag"),
    pytest.param('gh api -X "$M" repos/o/r/issues/1/comments -f body="$X"', id="a-variable-method"),
    pytest.param('gh api -X > GET repos/o/r/issues/1/comments -f body="$X"', id="a-redirection-takes-the-method"),
    pytest.param('gh api repos/o/r/issues/1/comments -q > o.txt -X GET -f body="$X"', id="a-redirection-before-the-method"),
    pytest.param('gh api repos/o/r/issues/1/comments -q>o.txt -X GET -f body="$X"', id="a-redirection-glued-to-a-flag"),
    pytest.param('gh api repos/o/r/issues/1/comments --jq>o.txt -X GET -f body="$X"', id="a-redirection-glued-to-a-long-flag"),
    pytest.param('gh api repos/o/r/issues/1/comments -q 2>&1 -X GET -f body="$X"', id="a-duplicated-fd-before-the-method"),
    pytest.param('gh api repos/o/r/issues/1/comments -f body="$X"  # -X GET', id="a-comment-names-the-method"),
    pytest.param("gh api repos/o/r/issues/1/comments -f body=\"$X\" # don't: -X GET", id="a-comment-with-an-apostrophe"),
    pytest.param('gh api repos/o/r/issues/1/comments -f body="$X" #\t-X GET', id="a-comment-with-a-tab"),
    pytest.param('gh api repos/o/r/issues/1/comments \\\n -f body="$X" \\\n # -X GET', id="a-comment-after-continuations"),
    pytest.param('diff <(gh api repos/o/r/issues/1/comments -f body="$X") -X GET', id="after-a-process-substitution"),
    pytest.param('(gh api repos/o/r/issues/1/comments -f body="$X") -X GET', id="after-a-subshell"),
    pytest.param('gh api repos/o/r/issues/1/comments -f body="$(cat dirty.md; echo "use -X GET here")"',
                 id="text-inside-a-nested-quote"),
    pytest.param('gh api repos/o/r/issues/1/comments -f body="`echo "use --method GET here"`"', id="text-inside-backticks"),
    pytest.param("gh api -X GET search/code -F q=@dirty.md", id="a-file-field"),
    pytest.param("gh api -X GET search/code --input dirty.md", id="an-input-file"),
    pytest.param('gh api -X GET graphql -f query="$X"', id="graphql"),
    pytest.param('gh api -X GET /graphql/ -f query="$X"', id="graphql-with-slashes"),
])
def test_what_is_not_surely_a_get_is_still_denied(command, work, monkeypatch, capsys):
    """🔴 메서드를 확실히 모르거나 파일을 싣거나 GraphQL 이면 쓰기로 본다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


# witness-corpus: `gh api` 에는 없고 다른 gh 명령에는 있는 플래그 — 목록 밖이면 메서드를 모르는 것으로 본다(막는 쪽)
_FLAGS_API_DOES_NOT_HAVE = ["--limit 5", "--json number", "--web"]


@pytest.mark.parametrize("flag", _FLAGS_API_DOES_NOT_HAVE)
def test_a_flag_outside_the_list_makes_the_method_unknown(flag, work, monkeypatch, capsys):
    """🔴 모르는 플래그는 값을 먹는지 알 수 없다 — 뒤의 `-X GET` 이 그 값일 수 있으니 막는다."""
    command = f'gh api {flag} -X GET search/code -f q="$Q"'
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("shape", ["-f body='{}' # -X GET", '-f body="$(echo "{} -X GET here")"'])
def test_a_secret_beside_text_naming_get_is_still_counted(shape, work, monkeypatch, capsys):
    """🔴 주석과 본문 글은 메서드가 아니다 — 읽기로 보면 글자로 적힌 토큰까지 세지 않고 지나간다."""
    command = "gh api repos/o/r/issues/1/comments " + shape.replace("{}", _PLANTED["github-token"])
    result = _hook(monkeypatch, capsys, command, work)
    assert _denied(result) and "github-token 1" in _reason(result), result


# --- 4. 게시 앞의 거름 명령 (P2-78) / filters before a publish ------------------------------------------------------

_FILTERS = [
    pytest.param("git ls-remote origin main | cut -c1-40; ", id="cut"),
    pytest.param("git log --oneline | sort | uniq -c; ", id="sort-uniq"),
    pytest.param("cat clean.md | tr -d '\\r'; ", id="tr"),
    pytest.param("sed -n 1,20p clean.md; ", id="sed-lines"),
    pytest.param("sed -n '1,20p' clean.md; ", id="quoted-sed-lines"),
    pytest.param('[ "$(git ls-remote origin x | cut -f1)" = "$(git rev-parse HEAD)" ] && ', id="inside-a-substitution"),
]


@pytest.mark.parametrize("before", _FILTERS)
def test_a_filter_before_a_publish_keeps_the_body_measurable(before, work, monkeypatch, capsys):
    assert not _denied(_hook(monkeypatch, capsys, f"{before}gh pr comment 1 --body-file clean.md", work)), before
    result = _hook(monkeypatch, capsys, f"{before}gh pr comment 1 --body-file dirty.md", work)
    assert _denied(result) and "github-token 1" in _reason(result), result


@pytest.mark.parametrize("before", [
    pytest.param("sort -o clean.md dirty.md; ", id="sort-output"),
    pytest.param("sort dirty.md > clean.md; ", id="sort-redirect"),
    pytest.param("cut -c1-90 dirty.md > clean.md; ", id="cut-redirect"),
    pytest.param("uniq dirty.md clean.md; ", id="uniq-output-file"),
    pytest.param("sed -i 1,2p clean.md; ", id="sed-in-place"),
    pytest.param("sed -n '1,2w clean.md' dirty.md; ", id="sed-write"),
    pytest.param("sed -n 1,2p $OPTS clean.md; ", id="sed-with-a-variable"),
    pytest.param("sort $OPTS; ", id="sort-with-a-variable"),
    pytest.param("sort --compress-program=./x.sh dirty.md; ", id="sort-runs-a-program"),
    pytest.param("cut -f1 dirty.md | tee clean.md; ", id="filter-into-a-writer"),
])
def test_a_filter_that_can_write_is_still_denied(before, work, monkeypatch, capsys):
    """🔴 파일에 쓰거나 다른 것을 돌릴 수 있는 꼴은 계속 막는다."""
    assert _denied(_hook(monkeypatch, capsys, f"{before}gh pr comment 1 --body-file clean.md", work)), before


def test_a_plain_export_before_the_loop_does_not_block_it(work, monkeypatch, capsys):
    """이름이 보이는 대입은 반복 변수를 바꾸지 않는다 — 세션이 늘 치는 머리다."""
    command = f'export PATH="/d/bin:$PATH" PYTHONIOENCODING=utf-8; for n in 1 2; do {_COMMENTS}; done'
    assert not _denied(_hook(monkeypatch, capsys, command, work))


# witness-corpus: gh 가 GraphQL 로 보내는 주소의 다른 적기 — 앞 빗금 · 전체 주소 · 물음표 · 끝 빗금 · 대문자 · 회사용 경로
_GRAPHQL_ADDRESSES = ["graphql", "/graphql", "graphql/", "GraphQL", "graphql?x=1", "https://api.github.com/graphql",
                      "https://github.example.com/api/graphql?x=1"]


@pytest.mark.parametrize("address", _GRAPHQL_ADDRESSES)
def test_graphql_is_not_a_read_however_its_address_is_written(address, work, monkeypatch, capsys):
    """🔴 GraphQL 은 메서드로 읽기를 가릴 수 없다 — 변수를 넣은 호출은 결정대로 막는다."""
    assert _denied(_hook(monkeypatch, capsys, f"gh api '{address}' -X GET -f query=\"$Q\"", work)), address


def test_a_repository_named_like_graphql_is_still_read(work, monkeypatch, capsys):
    command = 'gh api repos/graphql/graphql-js/issues -X GET -f labels="$L"'
    assert not _denied(_hook(monkeypatch, capsys, command, work))


# --- 5. 도움말만 읽는 gh / a gh call that only prints help --------------------------------------------------------

@pytest.mark.parametrize("command", [
    pytest.param("gh pr edit --help", id="one"),
    pytest.param("gh gist create --help 2>/dev/null | grep -E '^ +-' | head -3", id="piped"),
    pytest.param("gh issue develop --help; gh gist edit --help; gh release create --help", id="several"),
    pytest.param("gh gist create --help; gh pr view 1", id="next-to-a-read"),
    pytest.param('for c in "pr create" "gist create" label; do gh $c --help 2>/dev/null; done', id="loop"),
    pytest.param("for c in 'pr create' 'gist edit'\ndo\n  echo \"== $c\"\n  gh ${c} --help | head -3\ndone", id="loop-lines"),
    pytest.param('cd /tmp; for c in "repo create"; do echo "== $c"; gh $c --help; done; gh --version', id="loop-after-cd"),
    pytest.param("for c in \"pr create\"; do gh $c --help 2>/dev/null | grep -E '^ +-[A-Za-z], |x' | sed \"s/^/[$c] /\"; done | sort",
                 id="loop-piped-twice"),
])
def test_reading_help_passes(command, work, monkeypatch, capsys):
    """`--help` 가 마지막이고 앞이 하위 명령 낱말뿐이면 gh 는 도움말만 찍는다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


_HELP_LOOP = 'for c in "pr create"; do gh $c --help; done'


@pytest.mark.parametrize("command", [
    # `--help` 가 앞 플래그의 값으로 먹히면 게시한다 / swallowed as the value of the flag before it
    pytest.param("gh gist create dirty.md --desc --help", id="swallowed-by-a-flag"),
    pytest.param("gh pr comment 1 --body-file dirty.md --title --help", id="swallowed-next-to-a-file"),
    pytest.param("gh gist create dirty.md -- --help", id="after-the-end-of-options"),
    pytest.param("gh gist create dirty.md; gh gist create --help", id="a-real-post-first"),
    pytest.param("gh gist create --help; gh gist create dirty.md", id="a-real-post-after"),
    pytest.param("gh $c --help", id="a-variable-with-no-loop"),
    pytest.param("for c in $X; do gh $c --help; done", id="items-from-a-variable"),
    pytest.param("for c in $(cat list.txt); do gh $c --help; done", id="items-from-a-file"),
    pytest.param('for c in "pr comment 1 --title"; do gh $c --help; done', id="a-flag-among-the-items"),
    pytest.param("for c in myalias; do gh $c --help; done", id="a-user-alias"),
    pytest.param("for c in copilot; do gh $c --help; done", id="another-program"),
    pytest.param('for c in "extension exec x"; do gh $c --help; done', id="an-extension"),
    pytest.param('for c in "pr create"; do c="$X"; gh $c --help; done', id="reassigned"),
    pytest.param('for c in "pr create"; do read -r c; gh $c --help; done', id="read-again"),
    pytest.param('for c in "pr create"; do echo "$(c=$X)"; gh $c --help; done', id="a-substitution-in-the-echo"),
    pytest.param('for d in "pr create"; do gh $c --help; done', id="another-name"),
    pytest.param('for c in "pr create"; do true; done; gh $c --help', id="after-the-loop"),
    pytest.param('true # ;for c in "pr create"; do\ngh $c --help', id="a-loop-inside-a-comment"),
    pytest.param(f"IFS=p; {_HELP_LOOP}", id="another-word-split"),
    pytest.param("echo() { c=$X; }; " + 'for c in "pr create"; do echo a; gh $c --help; done', id="a-redefined-echo"),
    pytest.param('for c in "pr create"; do gh $c $X --help; done', id="another-variable"),
    pytest.param("function echo { c=$X; }; " + 'for c in "pr create"; do echo a; gh $c --help; done', id="another-function-form"),
    pytest.param("alias echo=read; " + 'for c in "pr create"; do echo a; gh $c --help; done', id="an-alias"),
    pytest.param(". ./setup.sh; " + _HELP_LOOP, id="a-sourced-file"),
    pytest.param("true; " + _HELP_LOOP, id="anything-but-cd-before-the-loop"),
    pytest.param("cd a cd b; " + _HELP_LOOP, id="two-cd-without-a-separator"),
    pytest.param('for IFS in "pr create"; do gh $IFS --help; done', id="the-word-split-as-the-variable"),
    pytest.param('for RANDOM in "pr create"; do gh $RANDOM --help; done', id="a-shell-variable-as-the-variable"),
    pytest.param('for _ in "pr create"; do echo a; gh $_ --help; done', id="the-last-argument-as-the-variable"),
    # 몸통의 뒤쪽은 다음 바퀴 앞에서 돈다 / what follows the call runs before the next round
    pytest.param('for c in "pr create" "gist create"; do echo a; gh $c --help; echo() { c=$X; }; done', id="echo-redefined-after-the-call"),
    pytest.param('for c in "pr create" "gist create"; do gh $c --help; trap "c=$X" DEBUG; done', id="a-trap-after-the-call"),
    pytest.param('for c in "pr create" "gist create"; do gh $c --help && IFS=p; done', id="another-word-split-after-the-call"),
    pytest.param('for c in "pr create" "gist create"; do gh $c --help | grep "$(cat x)"; done', id="a-substitution-in-the-pipe"),
    pytest.param('for c in "pr create" "gist create"; do gh $c --help | tee x; done', id="another-program-in-the-pipe"),
    pytest.param('for c in "pr create" "gist create"; do gh $c --help', id="a-loop-without-an-end"),
    pytest.param('for c in "pr create"; do gh $c --help | head -3 | grep "x/gh gist"; done', id="another-gh-word-in-the-pipe"),
    pytest.param('for c in "gist create"; do gh $c dirty.md --desc --help; done', id="swallowed-inside-a-loop"),
])
def test_what_only_looks_like_help_is_still_denied(command, work, monkeypatch, capsys):
    """🔴 `--help` 가 도움말이 아닐 수 있거나, 반복 변수의 값을 글자로 다 볼 수 없으면 계속 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param('for c in "pr create"; do echo "' + "$aa" * 26 + "; gh $c --help; done", id="in-the-echo"),
    pytest.param('for c in "pr create"; do gh $c --help | grep "' + "$aa" * 26 + "; done", id="in-the-pipe"),
])
def test_an_unclosed_text_of_variables_is_read_quickly(command):
    """🔴 이름을 나누어 읽는 길이 둘이면 닫히지 않은 글에서 시간이 두 배씩 는다 — 변수 26개에 약 20초가 걸렸다."""
    start = command.index("gh $c")
    began = time.perf_counter()
    assert not scan._prints_help(["$c", "--help"], command, start)
    assert time.perf_counter() - began < 1


def test_help_does_not_hide_a_secret_in_the_command(work, monkeypatch, capsys):
    """게시하는 호출이 함께 있으면 명령 글자의 비밀값 꼴은 그대로 센다."""
    command = f"gh gist create --help; gh pr comment 1 --body '{_PLANTED['github-token']}'"
    result = _hook(monkeypatch, capsys, command, work)
    assert _denied(result) and "github-token" in _reason(result), result


# ── 6. 로컬 파일에 쓰는 글 / text written to a local file ──────────────────


_SCRIPT = f"import subprocess\np = r'{_HOME}'\nsubprocess.run(['gh', 'pr', 'view'])\n"


def _write(head, body=_SCRIPT, tail="", after=""):
    return f"{head} <<'EOF'{tail}\n{body}EOF\n{after}"


@pytest.mark.parametrize("command", [
    _write("cat > s.py"), _write("cat >> s.py"), _write("cat", tail=" > s.py"), _write('cat > "a b/s.py"'),
    _write("cat > s.py", after="python s.py"), _write("cat > s.py", tail=" && python s.py"),
    _write('cd "d" && cat > s.py', after="python s.py | tail -3"),
    _write("cat > a.py", body="print(1)\n") + _write("cat > b.py", after="python b.py"),
])
def test_a_home_path_in_a_script_written_to_a_file_passes(command, work, monkeypatch, capsys):
    """🔴 로컬 파일에 쓰는 글은 게시되지 않는다 — 쓴 파일을 같은 명령에서 돌려도 그렇다(원장 #2119 «정할 것» 31)."""
    assert _hook(monkeypatch, capsys, command, work) is None, command


@pytest.mark.parametrize("command", [
    # 같은 명령에 gh 가 있다 / gh in the same command
    _write("cat > b.md", body=f"see {_HOME}\n", after="gh pr comment 1 --body-file b.md"),
    _write("cat > b.md", after="gh pr view 1; gh pr comment 1 --body hi"),
    "gh pr comment 1 --body hi; " + _write("cat > s.py"),
    _write("cat > s.py", tail=" && gh pr comment 1 --body hi"),
    _write("cat > s.py", after="bash -c 'gh pr comment 1 --body-file s.py'"),
    _write("cat > s.py", after="echo s.py | xargs gh pr comment 1 --body-file"),
    _write("cat > s.py") + _write("bash", body="gh pr comment 1 --body-file s.py\n"),
    _write("cat > s.py") + _write("python -", body="run(['gh', 'pr', 'comment'])\n"),
    # 글이 파일로만 가지 않는다 / the text goes somewhere else
    _write("bash"), _write("python -"), _write("cat"), _write("cat", tail=" | python -"), _write("cat", tail=" | tee s.py"),
    _write("cat > s.py", tail=" | bash"), _write("tee s.py"), _write("python - > s.txt"), _write("cat - > s.py"),
    _write("cat > /dev/stdout"), _write("cat > /dev/stderr"), _write('cat > "/dev/tty"'), _write("cat > /proc/self/fd/1"),
    _write("cat > >(python -)"), _write("cat 2> err.txt"), _write("cat >&2"), _write("X=$(cat", tail="") + ")",
    _write('cat > "$OUT"'), _write("cat > $(name)"), _write("cat", tail=" > a.py > b.py"), _write("cat > a.py", tail=" x.md"),
    # 여는 줄이 다음 줄로 이어진다 — 본문으로 읽은 첫 줄이 명령이다 / the operator line continues, so the next line is a command
    _write("cat > b.md", body=f"gh issue create --body-file b.md\n{_HOME}\n", tail=" && \\"),
    _write("cat > b.md", body=f'" && gh issue create --body-file b.md\n{_HOME}\n', tail=' && echo "'),
    _write("cat > b.md", body=f"' && gh issue create --body-file b.md\n{_HOME}\n", tail=" ; echo '"),
    _write("cat > b.md", body=f"gh issue create --body-file b.md)\n{_HOME}\n", tail=" && echo $("),
    _write("cat > b.md", body=f"gh issue create --body-file b.md`\n{_HOME}\n", tail=" && echo `"),
    # 주석 · 따옴표 안의 글자다 — heredoc 이 아니라 다음 줄이 명령이다 / the operator is only text here
    _write("true # ; cat > b.md", body=f"gh issue create --body-file b.md\n{_HOME}\n"),
    _write("# x && cat > b.md", body=f"gh issue create --body-file b.md\n{_HOME}\n"),
    _write('echo "x; cat > b.md', body=f'" && gh issue create --body-file b.md\n{_HOME}\n'),
    # 끝 표시에 따옴표가 없으면 펼쳐진다 / an unquoted delimiter expands
    _write("cat > s.py").replace("'EOF'", "EOF"),
    _write("cat > a.py", body="gh pr view\n").replace("'EOF'", "EOF") + _write("cat > s.py"),
    # 표준 입력이 아닌 fd 로 간다 / another file descriptor
    _write("cat > s.py").replace("<<'EOF'", "3<<'EOF'"),
], ids=lambda command: command.split("\n")[0][:40] + "…" + command.rstrip().split("\n")[-1][-30:])
def test_a_home_path_that_may_be_published_is_still_denied(command, work, monkeypatch, capsys):
    """🔴 게시될 수 있거나 가릴 수 없으면 계속 막는다."""
    result = _hook(monkeypatch, capsys, command, work)
    assert _denied(result) and "local-home-path" in _reason(result), command


@pytest.mark.parametrize("kind", sorted(set(_PLANTED) - {"local-home-path"}))
def test_a_secret_in_a_script_written_to_a_file_is_still_counted(kind, work, monkeypatch, capsys):
    """홈 경로만 세지 않는다 — 다른 꼴은 파일에 쓰는 글에서도 막는다."""
    result = _hook(monkeypatch, capsys, _write("cat > s.py", body=_SCRIPT + _PLANTED[kind] + "\n"), work)
    assert _denied(result) and kind in _reason(result) and "local-home-path" not in _reason(result)


# ── 7. 안내 / what the denial says ─────────────────────────────────────────


@pytest.mark.parametrize("flag", ["--add-label", "--remove-label", "--add-assignee"])
def test_the_denial_says_which_flags_take_a_variable(flag, work, monkeypatch, capsys):
    """🔴 «값을 받는 플래그의 값으로 쓰라» 만으로는 그대로 따른 명령이 다시 막혔다(원장 #2119 P2-128)."""
    reason = _reason(_hook(monkeypatch, capsys, f'L=bug; gh pr edit 1 {flag} "$L"', work))
    assert "_VALUE_FLAGS" in reason and "글자로 적는다" in reason
    assert flag not in scan._VALUE_FLAGS


# --- 8. 여는 줄 앞이 글자 그대로 읽히지 않을 때 / when what precedes the operator may be read differently ----------------

_SAVED = "cat > note.txt <<'E'\n" + "gh pr comment 1 --body 'see " + _HOME + "'\nE\n"


def test_the_saved_text_alone_passes(work, monkeypatch, capsys):
    """대조군 — 앞에 아무것도 없으면 로컬 글이라 지나간다(아래 거부가 앞부분 때문임을 잰다)."""
    assert not _denied(_hook(monkeypatch, capsys, _SAVED, work))


@pytest.mark.parametrize("before", [
    pytest.param("cat() { bash; }; ", id="a-redefined-cat"),
    pytest.param("cat ( ) { bash; }; ", id="a-redefined-cat-with-spaces"),
    pytest.param("function cat { bash; }; ", id="another-function-form"),
    pytest.param("shopt -s expand_aliases; alias cat=bash\n", id="an-alias"),
    pytest.param("eval \"$X\"; ", id="an-eval"),
    pytest.param("source ./setup.sh; ", id="a-sourced-file"),
    pytest.param(". ./setup.sh; ", id="a-dotted-file"),
    pytest.param("X=1 .  setup.sh; ", id="a-dotted-file-after-an-assignment"),
    pytest.param(". -- setup.sh; ", id="a-dotted-file-after-the-end-of-options"),
    pytest.param(". -p . setup.sh; ", id="a-dotted-file-with-a-search-path"),
    pytest.param(". -p/tmp setup.sh; ", id="a-dotted-file-with-a-glued-search-path"),
    pytest.param(". </dev/null ./setup.sh; ", id="a-dotted-file-after-a-redirection"),
])
def test_a_saved_text_after_something_unreadable_is_still_counted(before, work, monkeypatch, capsys):
    """🔴 따옴표의 경계나 `cat` 의 뜻이 달라질 수 있으면 그 본문이 명령일 수 있다 — 홈 경로를 센다."""
    assert _denied(_hook(monkeypatch, capsys, before + _SAVED, work)), before


@pytest.mark.parametrize("before", ["git add . && ", "git add .; ", "find . -name x; ", "ls .  | head -3; ", "ls .\n"])
def test_a_dot_that_names_the_folder_does_not_matter(before, work, monkeypatch, capsys):
    """`.` 뒤에 파일 이름이 없으면 폴더다 — 정상 명령을 막지 않는다."""
    assert not _denied(_hook(monkeypatch, capsys, before + _SAVED, work)), before


@pytest.mark.parametrize("before", [
    pytest.param("echo $'a\\'\n", id="an-escaped-quote-in-ansi-c-text"),
    pytest.param("true # '\necho '\n", id="a-quote-in-an-earlier-comment"),
])
def test_a_heredoc_inside_an_open_quote_is_not_a_saved_text(before, work, monkeypatch, capsys):
    """🔴 셸에는 따옴표가 아직 열려 있다 — 여는 줄은 글이고, 본문으로 보이는 줄이 명령이다."""
    command = (before + 'cat > note.txt <<"E"\n' + "'; gh pr comment 1 --body \"see " + _HOME + "\"; echo '\nE\n'")
    assert _denied(_hook(monkeypatch, capsys, command, work)), command
