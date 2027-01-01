"""credential 훅 — 글자로만 쓰이는 heredoc 본문은 명령이 아니다 (원장 #1940 M06 P2-30).
Credential hook: a heredoc body that is only kept as text is not a command.

같은 파일의 운영 판정은 heredoc «데이터» 를 걷는데(R-5), credential 판정은 본문 줄을 명령으로 읽었다. 그래서 커밋 메시지 ·
PR 본문 · 메모 파일 속 `printenv` · `.env` · `railway variables` 글자가 정직한 명령을 막았다(세션 기록 재생: 지금 판에서
heredoc 명령 353건 중 19건 거부 — 7건이 `cat > 메모` 꼴, 12건이 인터프리터가 받는 코드).
본문을 걷는 것은 허용 목록이 모두 참일 때만이다 — 하나라도 모르면 지금처럼 본문 줄까지 명령으로 판정한다.
"""
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_ROOT / ".claude" / "hooks"))
import block_credential_dump as hook  # noqa: E402


@pytest.fixture
def repo(tmp_path):
    """`.env` 꼴이 없는 작업 폴더 / a cwd with no .env-like file."""
    (tmp_path / "e2e").mkdir()
    return tmp_path


def _verdict(command, cwd, shell="bash"):
    return hook.decide_with_hint(command, str(cwd), shell)


# --- 1. 정직한 꼴 — 본문은 커밋 메시지 · PR 본문 · 메모 파일의 글자다 ------------------------------------------------

@pytest.mark.parametrize("command", [
    pytest.param("git commit -m \"$(cat <<'EOF'\nfix: printenv 오탐을 고친다\nEOF\n)\"", id="commit-substitution-idiom"),
    pytest.param("git commit -m \"$(cat <<'EOF'\ndocs: .env 를 직접 열지 않는다\nEOF\n)\" && git push",
                 id="commit-substitution-then-push"),
    pytest.param("git commit -F - <<'EOF'\nfix: printenv 오탐\nEOF", id="commit-from-stdin"),
    pytest.param("git add -A && git commit -q -F - <<'EOF'\nfix(hooks): printenv 와 env 나열\n\nbody\nEOF",
                 id="add-and-commit"),
    pytest.param("cd e2e && git commit -F - <<\"EOF\"\nrailway variables 를 읽지 않는다\nEOF", id="cd-then-commit"),
    pytest.param("git commit -F - <<-'EOF'\n\tenv | sort 를 막는다\n\tEOF", id="dash-heredoc-tab-closing"),
    pytest.param("cat > msg.md <<'EOF'\nrailway variables 를 읽지 않는다\nEOF\ngh pr create --title t --body-file msg.md",
                 id="cat-markdown-then-gh"),
    pytest.param("gh pr comment 1 --body-file - <<'EOF'\n.env 읽기는 막힌다\nEOF", id="gh-comment-from-stdin"),
    pytest.param("gh api repos/o/r/issues/1/comments -F body=@- <<'EOF'\nprintenv\nEOF", id="gh-api-from-stdin"),
    pytest.param("cat <<'EOF'\nprintenv 는 막힌다\nEOF", id="cat-to-stdout"),
    pytest.param("tee notes.txt <<'EOF'\nenv | sort\nEOF", id="tee-text-file"),
    pytest.param("S_p230=e2e; cat > \"$S_p230/msg.md\" <<'EOF'\nprintenv\nEOF\ngit commit -F \"$S_p230/msg.md\" 2>&1 | tail -3",
                 id="shell-variable-folder"),
    pytest.param("cat <<'EOF' | wc -l\nprintenv\nEOF", id="piped-into-a-counter"),
    pytest.param("x=e2e; cat > $x/msg.md <<'EOF'\nprintenv\nEOF", id="one-letter-shell-variable-folder"),
    pytest.param("git add -A && git commit -F - <<'EOF'\nprintenv\nEOF\ngit push -u origin fix/x", id="commit-then-push"),
])
def test_a_heredoc_body_kept_as_text_is_not_a_command(command, repo):
    """받는 명령이 글자로만 쓰는 heredoc 본문의 `printenv` · `.env` · `railway variables` 는 실행이 아니다."""
    assert _verdict(command, repo) is None, command


# --- 2. 본문 밖은 그대로 판정한다 -------------------------------------------------------------------------------

@pytest.mark.parametrize("command", [
    pytest.param("git commit -F - <<'EOF'\nmsg\nEOF\nprintenv", id="command-after-the-body"),
    pytest.param("cat .env - <<'EOF'\nmsg\nEOF", id="receiver-reads-dotenv"),
    pytest.param("git commit -m \"$(cat <<'EOF'\nmsg\nEOF\n)\" && printenv", id="command-after-the-substitution"),
])
def test_what_stands_outside_the_body_is_still_judged(command, repo):
    """🔴 대조군 — 본문을 걷어도 본문 밖의 명령(`printenv` · `.env` 읽기)은 막힌다."""
    assert _verdict(command, repo) is not None, command


# --- 3. 본문이 실행되는 꼴 — 걷지 않는다 ---------------------------------------------------------------------------

@pytest.mark.parametrize("command", [
    pytest.param("cat <<'EOF' | bash\nprintenv\nEOF", id="piped-into-a-shell"),
    pytest.param("cat <<EOF\n$(printenv)\nEOF", id="unquoted-delimiter-expands"),
    pytest.param("eval \"$(cat <<'EOF'\nprintenv\nEOF\n)\"", id="substitution-fed-to-eval"),
    pytest.param("$(cat <<'EOF'\nprintenv\nEOF\n)", id="substitution-in-command-position"),
    pytest.param("git commit -m \"$(cat <<'EOF'\nmsg\nEOF\nprintenv\n)\"", id="more-commands-inside-the-substitution"),
    pytest.param("cat > run.sh <<'EOF'\nprintenv\nEOF\nbash run.sh", id="written-script-then-run"),
    pytest.param("cat > memo.txt <<'EOF'\nprintenv\nEOF\ncat memo.txt | sh", id="written-text-piped-into-a-shell"),
    pytest.param("cat > .git/hooks/pre-commit <<'EOF'\nprintenv\nEOF\ngit commit -m x", id="written-into-a-git-hook"),
    pytest.param("cat > memo.txt <<'EOF'\nprintenv\nEOF\ncat memo.txt > .git/hooks/pre-commit; git commit -m x",
                 id="copied-into-a-git-hook"),
    pytest.param("cat > memo.txt <<'EOF'\nprintenv\nEOF\nGIT_EXTERNAL_DIFF=sh git diff", id="assignment-prefix"),
    pytest.param("PATH=.:$PATH; cat > memo.txt <<'EOF'\nprintenv\nEOF\ngit status", id="exported-name-reassigned"),
    pytest.param("S_P230=$(bash memo.txt); cat > memo.txt <<'EOF'\nprintenv\nEOF", id="substitution-in-an-assignment"),
    pytest.param("cat > memo.txt <<'EOF'\nprintenv\nEOF\ngit -c diff.external=sh diff", id="git-config-option"),
    pytest.param("cat > test_doc.txt <<'EOF'\n>>> import os\nprintenv\nEOF\ngit push", id="pytest-doctest-glob"),
    pytest.param("cat <<'EOF' \\\n| bash\nprintenv\nEOF", id="continued-operator-line"),
    pytest.param("cat <<'EOF' \\\n| bash\nprintenv\nEOF\ngit status", id="continued-operator-line-then-more"),
    pytest.param("EDITOR=sh; git commit -F - <<'EOF'\nprintenv\nEOF", id="configuration-variable-assigned"),
    pytest.param("git commit -e -F - <<'EOF'\nprintenv\nEOF", id="editor-option"),
    pytest.param("cat > memo.txt <<'EOF'\nprintenv\nEOF\ngit push --receive-pack=./memo.txt ../other",
                 id="program-taking-git-option"),
    pytest.param("cat > memo.txt <<'EOF'\nprintenv\nEOF\ngit fetch .", id="git-subcommand-outside-the-list"),
    pytest.param("git push --upload-pack=$(\ncat <<'EOF'\nprintenv\nEOF\n)", id="multiline-substitution-option"),
    pytest.param("x=$(\ncat <<'EOF'\nprintenv\nEOF\n)\n$x", id="multiline-substitution-then-run"),
    pytest.param("cat > memo.txt <<'EOF'\nprintenv\nEOF\ngit commit -m \"$(cat <<'X'\nmsg\nX\nbash memo.txt)\"",
                 id="command-glued-after-the-substitution-delimiter"),
    pytest.param("git commit \"$(cat <<'EOF'\nprintenv\nEOF\n)\"", id="substitution-as-a-bare-argument"),
    pytest.param("git commit -m $(cat <<'EOF'\nprintenv\nEOF\n)", id="unquoted-substitution-splits"),
    pytest.param("echo \"x\ncat <<'EOF'\n\" ; printenv\nEOF\necho y\"", id="multiline-quote-balanced-later"),
    pytest.param("cat > memo.txt <<'EOF'\nprintenv\nEOF\ngit push ext::sh", id="transport-helper"),
    pytest.param("cat > \"$N.txt\" <<'EOF'\n>>> printenv\nEOF\ngit push", id="expansion-in-the-file-name"),
    pytest.param("cat <<'EOF' >&run.sh\nprintenv\nEOF", id="redirect-both-streams-into-a-file"),
    pytest.param("tee run.sh <<'EOF'\nprintenv\nEOF", id="tee-into-a-script"),
    pytest.param("cat > memo.txt <<'EOF'\nprintenv\nEOF\necho \"$(bash memo.txt)\"", id="substitution-runs-the-file"),
    pytest.param("cat > memo.txt <<'EOF'\nprintenv\nEOF\nls \"$(cat memo.txt)\"", id="written-text-becomes-an-argument"),
    pytest.param("cat > memo.txt <<'EOF'\nprintenv\nEOF\necho `cat memo.txt`", id="backtick-substitution"),
    pytest.param("printf -v PATH '%s' x; cat > memo.txt <<'EOF'\nprintenv\nEOF", id="printf-assigns-a-variable"),
    # Grok 9cd1a70b 반례 — 본문을 git 설정으로 써서 alias · fsmonitor 로 돌린다: tee 의 파일 인자도 글자 파일만이라 막힌다
    # Grok's counterexamples: the body written as git config; tee's file operands are text files only, so they stay judged
    # Cursor #1951 — 경로가 붙은 글자 명령 이름은 작업 폴더의 다른 실행 파일일 수 있다 / a path-qualified name may be another program
    pytest.param("./cat <<'EOF'\nprintenv\nEOF", id="path-qualified-inert-name"),
    pytest.param("tools/git commit -F - <<'EOF'\nprintenv\nEOF", id="path-qualified-git"),
    # Cursor #1951 — 메시지 옵션이 없으면 git 이 편집기를 띄우고 편집기가 stdin 의 본문을 받는다 / git would open the editor
    pytest.param("git commit <<'EOF'\nprintenv\nEOF", id="commit-without-a-message-option"),
    pytest.param("git notes edit <<'EOF'\nprintenv\nEOF", id="notes-edit-opens-the-editor"),
    pytest.param("cat <<'EOF' | git tag -a v9\nprintenv\nEOF", id="annotated-tag-opens-the-editor"),
    # Cursor #1951 — gh 의 편집기 · 브라우저 옵션 / gh's editor and browser options
    pytest.param("gh pr create --editor <<'EOF'\nprintenv\nEOF", id="gh-editor"),
    pytest.param("gh issue create -e <<'EOF'\nprintenv\nEOF", id="gh-editor-short"),
    pytest.param("gh pr comment 1 --web <<'EOF'\nprintenv\nEOF", id="gh-web"),
    # 치환이 맨 인자면 본문이 옵션(`--editor`)으로 읽힐 수 있다 — 메시지 옵션의 값일 때만 걷는다
    # a substitution as a bare argument could smuggle an option; only a message option's value is taken
    pytest.param("gh pr comment 1 \"$(cat <<'EOF'\nprintenv\nEOF\n)\"", id="gh-substitution-as-a-bare-argument"),
    pytest.param("tee .git/config <<'EOF'\n[alias]\ncommit = !printenv\nEOF\ngit commit -m x", id="body-as-a-git-alias"),
    pytest.param("tee .git/config <<'EOF'\n[core]\nfsmonitor = printenv\nEOF\ngit status", id="body-as-a-git-fsmonitor"),
    # Grok 70759f1f 반례 — 쓰기 대상이 글자로는 .md 로 끝나지만 펼치면 .git/config / the target only looks like .md
    pytest.param("x=.git/config\ncat <<'EOF' >${x:-a.md}\n[core]\nfsmonitor = printenv\nEOF\ngit status",
                 id="expansion-that-only-looks-like-markdown"),
    pytest.param("x=.git/config\ntee ${x:-a.md} <<'EOF'\n[diff]\nexternal = printenv\nEOF\ngit diff",
                 id="tee-expansion-that-only-looks-like-markdown"),
    pytest.param("echo \"x\ncat <<'EOF'\n\" ; printenv\nEOF", id="operator-inside-a-multiline-quote"),
    pytest.param("git commit -m \"$(cat <<'EOF'\nmsg\nEOF)\"\nprintenv", id="closed-by-delimiter-paren"),
    pytest.param("git commit -F - <<'EOF'\nprintenv", id="never-closed"),
    pytest.param("cat <<'A' && bash <<'B'\nx\nA\nprintenv\nB", id="second-heredoc-on-the-line"),
    # bash 실측 — 둘째 본문 속 가짜 연산자가 B 뒤의 실제 명령 줄을 삼킨다 / measured: a fake operator swallows a real line
    pytest.param("cat <<'A' <<'B'\na-body\nA\ncat <<'X'\nB\nprintenv\nX", id="fake-operator-in-the-second-body"),
    # bash 실측 — `${x:-<<'A'}` 는 연산자가 아니다, 다음 줄이 돈다 / measured: no heredoc inside `${…}`
    pytest.param("echo ${x:-<<'A'}\nprintenv\nA", id="operator-text-inside-a-parameter-expansion"),
    pytest.param("echo ${x:-<<'A' }\nprintenv\nA", id="operator-text-then-space-inside-an-expansion"),
    # bash 실측 — 구분자 낱말 `'EO'F` 는 EOF 다: EOF 뒤 줄이 돈다 / measured: the delimiter is the whole word
    pytest.param("cat <<'EO'F\nbody\nEOF\nprintenv\nEO", id="delimiter-word-goes-on"),
    # bash 실측 — 글자 명령 이름을 함수로 덮어 본문을 sh 에 넘긴다 / measured: a function shadows an inert name
    pytest.param("cat() { sh; }; cat <<'A'\nprintenv\nA", id="function-shadows-an-inert-name"),
    pytest.param("git() {\n  sh\n}\ngit commit -F - <<'A'\nprintenv\nA", id="multiline-function-shadows-git"),
])
def test_a_heredoc_body_that_can_run_is_still_judged(command, repo):
    """🔴 본문이 셸 · 실행기로 가거나, 쓴 파일을 같은 명령이 돌릴 수 있거나, 경계를 확신할 수 없으면 본문 줄까지 판정한다.
    계기 뒤집기 — 본문의 낱말만 무해하게 바꾸면 통과해야 한다: 막힘이 본문에서 왔다는 증거다(다른 까닭으로 막히는 대조군은 공허하다).
    The same command with a harmless body word passes, so the denial really comes from the judged body."""
    assert _verdict(command, repo) is not None, command
    assert _verdict(command.replace("printenv", "hello"), repo) is None, command


def test_a_path_written_into_the_body_is_not_read_through_a_substitution(repo):
    """🔴 본문에 적은 경로를 같은 명령의 치환이 인자로 넘기면 그 파일을 읽는다(`cat "$(cat memo.txt)"` → `.env`) — 걷지 않는다.
    걷기 전에는 본문 줄 `.env` 가 판정되어 막혔다. A path written into the body would be read through a substitution."""
    assert _verdict("cat > memo.txt <<'EOF'\n.env\nEOF\ncat \"$(cat memo.txt)\"", repo) is not None
    # Grok 9cd1a70b 셋째 반례 — git alias 로 `cat .env` 를 돌린다 / the alias variant reading .env
    assert _verdict("tee .git/config <<'EOF'\n[alias]\ncommit = !cat .env\nEOF\ngit commit -m x", repo) is not None


def test_a_quoted_git_alias_body_is_not_dropped():
    """🔴 Grok 70759f1f 첫 반례 — 본문을 git 설정으로 써서 따옴표 친 alias 값(`"!cat .env"`)으로 돌리는 꼴은 main 의 원문 판정도
    못 본다(따옴표 안 글자는 명령이 아니다 — 이 PR 밖의 기존 틈). 이 PR 은 그 본문을 걷지 않는다 — 판정이 main 과 같다.
    The quoted-alias variant is a pre-existing gap of the line judge; this change must not drop that body."""
    hook._CONTEXT.update(shell="bash")
    command = "x=.git/config\ncat <<'EOF' >${x:-a.md}\n[alias]\nstatus = \"!cat .env\"\nEOF\ngit status"
    assert hook._without_text_heredocs(command) == command


def test_powershell_never_drops_a_body(repo):
    """🔴 PowerShell 은 heredoc 이 없고(줄마다 명령이다) here-string 은 이 판정 밖이다 — 걷지 않는다."""
    assert _verdict("git commit -F - <<'EOF'\nprintenv\nEOF", repo, shell="powershell") is not None
    assert _verdict("@'\nprintenv\n'@ | git commit -F -", repo, shell="powershell") is not None


def test_a_configuration_looking_name_is_not_a_shell_variable(repo, monkeypatch):
    """🔴 대문자 여러 글자 이름(EDITOR · GIT_* …)의 대입은 환경에 없어도 셸 변수로 받지 않는다 — 프로필이 내보냈을 수 있다."""
    monkeypatch.delenv("EDITOR", raising=False)
    assert _verdict("EDITOR=sh; git commit -F - <<'EOF'\nprintenv\nEOF", repo) is not None
    assert _verdict("EDITOR=sh; git commit -F - <<'EOF'\nhello\nEOF", repo) is None


def test_an_exported_name_is_not_a_shell_variable(repo, monkeypatch):
    """🔴 환경에 있는 이름의 대입은 자식 명령이 받는다 — 한 글자 이름이라도 걷지 않는다."""
    monkeypatch.setenv("S", "x")
    assert _verdict("S=e2e; cat > \"$S/msg.md\" <<'EOF'\nprintenv\nEOF", repo) is not None
    monkeypatch.delenv("S")
    assert _verdict("S=e2e; cat > \"$S/msg.md\" <<'EOF'\nprintenv\nEOF", repo) is None


# witness-corpus: heredoc 을 받아 본문을 코드로 돌리는 명령 — 글자 받는 명령 목록에 넣지 않았다(넣으면 구멍)
_RUNNING_RECEIVERS = ["bash", "python3", "node", "perl", "ruby"]


@pytest.mark.parametrize("receiver", _RUNNING_RECEIVERS)
def test_a_receiver_that_runs_its_stdin_is_not_a_data_receiver(receiver, repo):
    """🔴 stdin 을 코드로 읽는 받는 명령의 본문은 데이터가 아니다 — 본문 줄을 판정한다."""
    assert _verdict(f"{receiver} <<'EOF'\nprintenv\nEOF", repo) is not None, receiver
    assert _verdict(f"{receiver} <<'EOF'\nhello\nEOF", repo) is None, receiver  # 막힘은 본문에서 / from the body


# witness-corpus: 본문을 메시지가 아니라 패치 · 확장 실행으로 쓰는 git · gh 하위 명령
_NON_MESSAGE_SUBCOMMANDS = ["git apply", "git am", "gh extension", "gh myext"]


@pytest.mark.parametrize("command", _NON_MESSAGE_SUBCOMMANDS)
def test_git_and_gh_receive_text_only_as_a_message(command, repo):
    """🔴 git 은 commit · tag · notes, gh 는 pr · issue · api · release 일 때만 본문이 메시지다."""
    assert _verdict(f"{command} <<'EOF'\nprintenv\nEOF", repo) is not None, command
    assert _verdict(f"{command} <<'EOF'\nhello\nEOF", repo) is None, command  # 막힘은 본문에서 / from the body


# witness-corpus: 같은 명령 안에서 쓴 파일을 돌릴 수 있는 다른 명령 — 글자만 다루는 명령 목록에 넣지 않았다
_RUNNING_NEIGHBOURS = ["bash memo.txt", "source memo.txt", "make", "npm run build", "cp memo.txt hooks/pre-push"]


@pytest.mark.parametrize("neighbour", _RUNNING_NEIGHBOURS)
def test_a_neighbour_that_can_run_the_written_file_keeps_the_body(neighbour, repo):
    """🔴 쓴 파일을 같은 명령의 다른 단계가 돌릴 수 있으면 본문을 걷지 않는다."""
    assert _verdict(f"cat > memo.txt <<'EOF'\nprintenv\nEOF\n{neighbour}", repo) is not None, neighbour
    assert _verdict(f"cat > memo.txt <<'EOF'\nhello\nEOF\n{neighbour}", repo) is None, neighbour  # 본문에서 / from the body


# witness-corpus: 글자 파일이 아닌 쓰기 대상 — 돌거나 설정으로 읽힌다(코드 파일은 test_credential_python_heredoc.py 가 본다)
_RUNNABLE_TARGETS = ["run.sh", "tool.rb", "conf.yaml", "hooks/pre-push", "package.json"]


@pytest.mark.parametrize("target", _RUNNABLE_TARGETS)
def test_a_body_written_to_a_runnable_file_is_judged(target, repo):
    """🔴 .md · .txt 도 코드 파일도 아닌 것에 쓰는 본문은 데이터로 보지 않는다(뒤 호출이 돌릴 수 있다)."""
    assert _verdict(f"cat > {target} <<'EOF'\nprintenv\nEOF", repo) is not None, target
    assert _verdict(f"cat > {target} <<'EOF'\nhello\nEOF", repo) is None, target  # 막힘은 본문에서 / from the body


# --- 글로 적은 것을 나중에 명령 · 식으로 읽는 꼴이 곁에 있으면 본문을 걷지 않는다 ---------------------------------
# A literal that the rest of the command could evaluate later keeps the body in the judgement

@pytest.mark.parametrize("rest", [
    "f_x='$(sh l.md)'; echo \"${f_x@P}\"", "f_o=-v; printf $f_o 'a[$(sh l.md)]' x", "f_b='a[$(sh l.md)]'; echo \"${c[f_b]}\"",
    "f_b='a[$(sh l.md)]'; echo $[f_b]", "f_b='a[$(sh l.md)]'; echo \"${!f_b}\"", "f_b='a[$(sh l.md)]'; echo \"${!f_b:-}\"",
    "f_b='a[$(sh l.md)]'; echo \"${c:0:f_b}\"", "f_b='a[$(sh l.md)]'; echo \"${c[@]:f_b}\"", "f_b='a[$(sh l.md)]'; echo \"${c:f_b}\"", "f_x='`sh l.md`'; echo \"${f_x@P}\"",
])
def test_a_body_stays_judged_when_text_may_be_evaluated_later(rest, repo):
    assert _verdict("cat > l.md <<'EOF'\nprintenv\nEOF\n" + rest, repo), rest


@pytest.mark.parametrize("rest", [
    "echo \"${#x}\"", "echo \"${x:-none}\"", "git log -1 --format=%s", "f_x=e2e; ls \"$f_x\"",
    # 제목 · 찾는 글에 백틱이 있거나 배열 · 치환 펼침을 쓴 보통 명령 / ordinary commands with backticks or array expansions
    "gh pr edit 1 --title 'fix: `foo` 고침' --body-file l.md", "gh pr create --title \"fix: \\`foo\\`\" --body-file l.md", "git commit -m 'docs: `l.md` 추가'",
    "grep -c '`' l.md", "f_i=0; echo \"${A[$f_i]}\"", "f_i=HOME; echo \"${!f_i}\"", "echo '`x`' \"${PIPESTATUS[-1]}\" \"${b: -1}\"", "echo '`x`'; printf $'a\\n'", "git commit -m 'docs: `x`' && echo \"${f_x@Q}\"", "echo \"${PIPESTATUS[0]}\"", "echo '`x`' \"${A[@]}\" \"${b//x/y}\" \"${b:-$C}\" \"${b:1:2}\"",
])
def test_plain_expansions_beside_a_text_body_still_pass(rest, repo):
    assert _verdict("cat > l.md <<'EOF'\nprintenv\nEOF\n" + rest, repo) is None, rest


# 펼침의 문법(앞 표지 × 이름 × 첨자 × 연산자)을 조합해 실제 Bash 로 잰 것에서 부류마다 고른 꼴 — 값을 첨자 · 자리 · 이름으로 다시 읽는다
# Picked per class from the full grammar measured in real Bash: each one reads a value again as a subscript, an offset or a name.
_REREADING = [
    # 간접 펼침 — 뒤에 무엇이 붙든 이름 자리의 값을 읽는다 / indirection, whatever follows the name
    "${!f_b-}", "${!f_b#x}", "${!f_b%x}", "${!f_b/x/y}", "${!f_b^}", "${!f_b,,}", "${!f_b@Q}", "${!f_b+x}", "${!f_b=x}", "${!f_b?x}",
    "${!f_a[0]}", "${!f_a[-1]}", "${!f_a[@]:-x}", "${!f_a[@]@Q}", "${!@}", "${!*}",
    # 자리 · 길이 — 숫자가 아닌 것은 식이다 / an offset or a length that is not a number is an expression
    "${c:${f_b}}", "${c: ${f_b}}", "${c:0:${f_b}}", "${c:0:$1}", "${c:$1}", "${c:\"$f_b\"}", "${c:${f_b-0}}", "${c[0]:f_b}", "${c[-1]:0:f_b}",
    "${c[*]:${f_b}}", "${@:f_b}", "${*:${f_b}}", "${?:f_b}", "${#:f_b}", "${-:f_b}", "${$:f_b}", "${!:f_b}", "${c:(f_b)}", "${c:1?f_b:0}",
    "${#c[f_b]}", "${c[${f_b}]}",  # 첨자 / subscripts
]


@pytest.mark.parametrize("expansion", _REREADING)
def test_every_rereading_expansion_keeps_the_body(expansion, repo):
    """🔴 값을 다시 식 · 이름으로 읽는 펼침이 곁에 있으면 글자로 적은 치환이 돌 수 있다 — 본문을 걷지 않는다."""
    rest = f"\nEOF\nf_b='a[$(sh l.md)]'; echo \"{expansion}\""
    assert _verdict("cat > l.md <<'EOF'\nprintenv" + rest, repo), expansion
    assert _verdict("cat > l.md <<'EOF'\nhello" + rest, repo) is None, expansion  # 막힘은 본문에서 / from the body


@pytest.mark.parametrize("rest", [
    # 펼침 밖에서 값을 다시 읽는 자리 — 배열 대입의 첨자 · 서술자 이름의 첨자 · printf 의 옵션 자리
    # Places outside `${…}` that read a value again: array-literal subscripts, descriptor names, the option slot of printf
    "f_b='a[$(sh l.md)]'; c=([f_b]=1)", "f_b='a[$(sh l.md)]'; c=(x [$f_b]+=1)", "f_b='a[$(sh l.md)]'; echo x {c[f_b]}>k.md",
    "f_b='a[$(sh l.md)]'; echo x {c[${f_b}]}>k.md", "f_o=-v; printf ''$f_o 'a[$(sh l.md)]' x", "f_o=v; printf -$f_o 'a[$(sh l.md)]' x",
    "f_o=v; printf '-'\"$f_o\" 'a[$(sh l.md)]' x", "f_o=-v; printf 2>/dev/null $f_o 'a[$(sh l.md)]' x", "f_o=-v; printf >\"k.md\" $f_o 'a[$(sh l.md)]' x",
    "f_o=-v; printf 2>&1 > k.md $f_o 'a[$(sh l.md)]' x", "printf $'-v' 'a[$(sh l.md)]' x", "printf $'\\x2dv' 'a[$(sh l.md)]' x",
    "printf $'\\055v' 'a[$(sh l.md)]' x", "printf $'\\u002dv' 'a[$(sh l.md)]' x", "f_o=-v; printf {f_d}>k.md $f_o 'a[$(sh l.md)]' x", "f_o=-v; printf &>k.md $f_o 'a[$(sh l.md)]' x", "f_o=-v; printf ${f_o} 'a[$(sh l.md)]' x",
    # 첫 낱말의 앞이 빈 따옴표이거나, 재지정이 단순한 파일이 아니다 / empty quotes come first, or the redirection is not a plain file
    "f_o=-v; printf $''$f_o 'a[$(sh l.md)]' x", "f_o=-v; printf $\"\"$f_o 'a[$(sh l.md)]' x", "f_o=-v; printf \"\"$f_o 'a[$(sh l.md)]' x", "printf $''-v 'a[$(sh l.md)]' x",
    "f_o=-v; printf {f_d[0]}>k.md $f_o 'a[$(sh l.md)]' x", "f_o=-v; printf < k.md $f_o 'a[$(sh l.md)]' x", "f_o=-v; printf >k.md 2>k.txt $f_o 'a[$(sh l.md)]' x",
    "f_b='a[$(sh l.md)]'; c=( [f_b]=1 )", "f_b='a[$(sh l.md)]'; c=([0]=a [f_b]=1)", "printf -v\"\" 'a[$(sh l.md)]' x", "f_w=v; printf \"-$f_w\" 'a[$(sh l.md)]' x", "f_w=v; printf -\"$f_w\" 'a[$(sh l.md)]' x",
    "f_o=-v; printf $@ $f_o 'a[$(sh l.md)]' x", "f_o=-v; printf $* $f_o 'a[$(sh l.md)]' x", "f_o=-v; printf $! $f_o 'a[$(sh l.md)]' x",  # 비어서 사라지는 낱말 / a word that vanishes
    "f_o=-v; printf \"$f_o\" 'a[$(sh l.md)]' x", "f_w=v; printf \\-$f_w 'a[$(sh l.md)]' x", "printf '$f_o' 'a[$(sh l.md)]' x",
    "mkdir ./-v; printf [-]v 'a[$(sh l.md)]' x", "mkdir ./-v; printf ?v 'a[$(sh l.md)]' x", "mkdir ./-v; printf >k.md *v 'a[$(sh l.md)]' x",  # 이름이 옵션인 폴더 / a folder named like an option
    "f_o=-v; 'printf' $f_o 'a[$(sh l.md)]' x", "f_o=-v; \"printf\" $f_o 'a[$(sh l.md)]' x", "f_o=-v; pri\"\"ntf $f_o 'a[$(sh l.md)]' x", "f_o=-v; pr\\intf $f_o 'a[$(sh l.md)]' x",
])
def test_rereading_outside_an_expansion_keeps_the_body(rest, repo):
    assert _verdict("cat > l.md <<'EOF'\nprintenv\nEOF\n" + rest, repo), rest
    assert _verdict("cat > l.md <<'EOF'\nhello\nEOF\n" + rest, repo) is None, rest  # 막힘은 본문에서 / from the body


@pytest.mark.parametrize("rest", [
    # 글에 적은 `${…}` 가 Bash 의 펼침이 아니거나, 이름 · 숫자만 읽는 펼침 / not a Bash expansion, or one that reads names and numbers only
    "echo '`x`' \"${!f_*}\" \"${!f_@}\" \"${!A[@]}\" \"${!A[*]}\"", "echo '`x`' \"${A[0]:1:2}\" \"${b:(-2)}\" \"${b: -2:1}\" \"${b::2}\" \"${@:2}\"",
    "git commit -m 'fix: `${user.name}` 자리'", "git commit -m 'docs: `${…}` 설명'", "git commit -m 'docs: `x` [a]=b'", "echo '`x`' \"${b:?none}\" \"${b:=$C}\" \"${#A[@]}\"",
    "printf '%s `x`\\n' \"$b\"", "printf -- \"$b\" '`x`'", "printf > k.md '%s `x`' \"$b\"", "printf $'\\033[1m`x`\\n'", "printf '\\n`x`\\n'", "printf \"\\n%s\" '`x`'", "printf %s '`x`'", "printf $'\\n%s' '`x`'", "printf 2>/dev/null >> k.md '%s' '`x`'",
    "printf -- '- %s' '`x`'", "git commit -m 'docs: `x` printf - 설명'", "git commit -m 'docs: printf `x` — 설명'", "printf $'\\e[1m%s' '`x`'", "c=(\"${A[@]}\"); echo '`x`'", "echo '`x`' ${A[0]} ${A[@]}>k.md", "c=([0]=a); echo '`x`'", "echo '`x` {c[0]}>k.md'",
])
def test_ordinary_text_beside_a_quoted_substitution_still_passes(rest, repo):
    assert _verdict("cat > l.md <<'EOF'\nprintenv\nEOF\n" + rest, repo) is None, rest
