"""게시 전 검사의 셸 모형 — 같은 명령이 다시 만든 본문 · 다시 묶은 변수 · 읽기만 하는 gh · gh 없는 heredoc · `$(gh …)` ·
거부 기록 (원장 #1940 M03 P1-12 · P1-13 · P2-12 · P2-13 · P2-14 · P2-15).
The publish scan's shell model: bodies rewritten in the same command, rebound variables, read-only gh, gh-less heredocs,
`$(gh …)` and the denial record.

검사는 명령이 돌기 «전» 의 본문 파일을 잰다. 그래서 같은 명령 안에서 gh 앞에 파일을 쓰거나 변수를 다시 묶을 수 있는 명령이
돌면 그 gh 의 본문 파일 · `<` 파일은 «못 잰 것» 이다 — 본문 파일을 만드는 명령과 게시를 나눠 부르게 한다. 파일을 쓰지 않는
흔한 명령(`git push` · `echo` · `test` · `cd`)은 그대로 둔다(#1935 가 고친 오탐을 되살리지 않는다).
"""
import json

import pytest

from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook, _reason

_EMAIL_TEXT = _PLANTED["email"]


@pytest.fixture
def bodies(tmp_path):
    """깨끗한 본문 · 꼴이 든 본문 · 이름 목록 파일 / a clean body, a dirty body and a names file."""
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_EMAIL_TEXT + "\n", encoding="utf-8")
    (tmp_path / "names.txt").write_text("dirty.md\n", encoding="utf-8")
    return tmp_path


# --- 1. 같은 명령이 본문을 다시 만든 뒤 게시 (P1-12) -----------------------------------------------------------

_REWRITE_THEN_POST = [
    pytest.param("printf 'x' > clean.md && gh pr comment 1 --body-file clean.md", id="printf-redirect"),
    pytest.param("py -3 gen.py > clean.md; gh pr comment 1 --body-file clean.md", id="script-output"),
    pytest.param("cp dirty.md clean.md && gh pr comment 1 --body-file clean.md", id="copy-over"),
    pytest.param("git show HEAD:README.md > clean.md && gh pr comment 1 --body-file clean.md", id="git-show-redirect"),
    pytest.param("tee clean.md < dirty.md > /dev/null; gh pr comment 1 --body-file clean.md", id="tee"),
    pytest.param("sed -i 's/clean/x/' clean.md && gh pr comment 1 -F clean.md", id="sed-in-place"),
    pytest.param("cp dirty.md clean.md && gh pr comment 1 --body-file - < clean.md", id="stdin-file"),
    pytest.param("git checkout HEAD -- clean.md && gh pr comment 1 --body-file clean.md", id="git-checkout"),
    pytest.param("gh pr checkout 12 && gh pr comment 12 --body-file clean.md", id="gh-pr-checkout"),
    # Cursor Bugbot(#1945) — 파일로 가는 `>&` · 읽기-쓰기 `<>` · git 의 --output
    pytest.param("cat dirty.md >&clean.md && gh pr comment 1 --body-file clean.md", id="redirect-both-streams-to-file"),
    pytest.param("cat dirty.md 1<>clean.md && gh pr comment 1 --body-file clean.md", id="read-write-redirect"),
    pytest.param("git diff --output=clean.md && gh pr comment 1 --body-file clean.md", id="git-diff-output-option"),
    pytest.param("git -c core.fsmonitor=./x.sh status && gh pr comment 1 --body-file clean.md", id="git-config-option"),
    # 치환은 gh 보다 먼저 돈다 — 그 안의 쓰기 / substitutions run before gh
    pytest.param("X=$(py -3 gen.py); gh pr comment 1 --body-file clean.md", id="unlisted-writer-inside-substitution"),
    pytest.param('gh pr comment 1 --body-file clean.md --repo "$(cp dirty.md clean.md; echo x/y)"',
                 id="writer-inside-gh-own-argument"),
    pytest.param("echo `cp dirty.md clean.md` && gh pr comment 1 --body-file clean.md", id="backtick-substitution"),
]

# witness-corpus: 자체 재검토(#1945 머지 전)에서 찾은, gh 보다 먼저 본문 파일을 바꾸는 치환 · 리디렉션 꼴 — 셸이 하는 일로 고른 것
_REWRITES_BEFORE_GH = ['echo "$(cp dirty.md clean.md)"', "X=$(cp dirty.md clean.md)", "cat dirty.md > 1",
                       "cat dirty.md > $null"]


@pytest.mark.parametrize("rewrite", _REWRITES_BEFORE_GH)
def test_a_substitution_or_redirect_that_rewrites_the_body_is_not_measured(rewrite, bodies, monkeypatch, capsys):
    """🔴 치환 안의 쓰기 · fd 처럼 생긴 파일 이름(`> 1`) · bash 의 `$null` 변수 — 셋 다 gh 보다 먼저 파일을 쓴다."""
    result = _hook(monkeypatch, capsys, f"{rewrite} && gh pr comment 1 --body-file clean.md", bodies)
    assert _denied(result), rewrite
    assert "나눠" in _reason(result), _reason(result)


@pytest.mark.parametrize("template", [
    pytest.param("URL=$(gh pr comment 1 --body-file {body})", id="assignment-captures-the-post"),
    pytest.param('echo "$(gh pr comment 1 --body-file {body})"', id="quoted-substitution-around-the-post"),
])
def test_a_post_wrapped_in_a_substitution_is_measured(template, bodies, monkeypatch, capsys):
    """대조군 — gh 를 감싼 치환(`URL=$(gh …)`)은 «닫히지 않은 치환» 이 아니다: 본문을 잰다(Cursor Bugbot #1946 — 막던 오탐)."""
    assert _hook(monkeypatch, capsys, template.format(body="clean.md"), bodies) is None
    result = _hook(monkeypatch, capsys, template.format(body="dirty.md"), bodies)
    assert _denied(result) and "email 1" in _reason(result), result


@pytest.mark.parametrize("command", [
    pytest.param("URL=$(cp dirty.md clean.md; gh pr comment 1 --body-file clean.md)", id="writer-inside-the-wrapper"),
    pytest.param("cp dirty.md clean.md; URL=$(gh pr comment 1 --body-file clean.md)", id="writer-outside-the-wrapper"),
])
def test_a_rewrite_around_a_wrapped_post_is_not_measured(command, bodies, monkeypatch, capsys):
    """🔴 gh 를 감싼 치환의 바깥 · 안에서 gh 보다 먼저 도는 쓰기는 그대로 잡는다."""
    result = _hook(monkeypatch, capsys, command, bodies)
    assert _denied(result) and "나눠" in _reason(result), result


@pytest.mark.parametrize("command", _REWRITE_THEN_POST)
def test_a_body_rewritten_in_the_same_command_is_not_measured(command, bodies, monkeypatch, capsys):
    """🔴 gh 앞에서 파일을 바꿀 수 있는 명령이 돌면, 검사가 읽은 것은 옛 본문이다 — 못 잰 것으로 막고 나눠 부르라고 알린다."""
    result = _hook(monkeypatch, capsys, command, bodies)
    assert _denied(result), command
    assert "나눠" in _reason(result), _reason(result)


@pytest.mark.parametrize("between", [
    pytest.param("git push -u origin fix/x && ", id="git-push"),
    pytest.param("git status --short; ", id="git-status"),
    pytest.param("echo done && ", id="echo"),
    pytest.param("test -f clean.md && ", id="test-f"),
    pytest.param("cd . && ", id="cd"),
    pytest.param("echo hi 2>/dev/null && ", id="stderr-to-devnull"),
    pytest.param("git status 2>&1 && ", id="stderr-to-stdout"),
    pytest.param("echo hi >&2 && ", id="stdout-to-stderr"),
    pytest.param("if test -f clean.md; then ", id="if-test"),
    pytest.param("if test -f clean.md; then true; fi && ", id="closed-if-block"),
    pytest.param('[[ "a" > "b" ]] || ', id="string-comparison"),
    pytest.param("if (( 2 > 1 )); then ", id="arithmetic-comparison"),
    pytest.param("N=$(gh pr view 1 --json number -q .number); ", id="read-only-substitution"),
    pytest.param("N=$(gh pr view 1 --json number -q .number; true); ", id="substitution-with-a-break-inside"),
    pytest.param("N=$(gh pr view 1 --json body -q '.body | length > 0'); ", id="quoted-comparison-inside-substitution"),
    pytest.param('echo "$(date +%F)" && ', id="date-substitution"),
    pytest.param("echo $((1 + 2)) && ", id="arithmetic-expansion"),
])
def test_commands_that_write_no_file_keep_the_body_measurable(between, bodies, monkeypatch, capsys):
    """대조군 — 파일을 쓰지 않는 흔한 명령 뒤의 게시는 미리 만든 본문을 그대로 잰다(깨끗하면 통과 · 꼴이면 막힘)."""
    assert _hook(monkeypatch, capsys, f"{between}gh pr comment 1 --body-file clean.md", bodies) is None
    result = _hook(monkeypatch, capsys, f"{between}gh pr comment 1 --body-file dirty.md", bodies)
    assert _denied(result) and "email 1" in _reason(result), result


def test_the_substitution_end_follows_the_escape():
    """`$(` 의 끝 — `\\` 가 이스케이프다. 백틱 치환은 닫힐 때까지 따라가고, 닫히지 않으면 끝을 모른다."""
    from scripts import scan_publish  # pylint: disable=import-outside-toplevel
    assert scan_publish._substitution_end("echo `)`x)") == 9
    assert scan_publish._substitution_end("echo `)x)") is None
    assert scan_publish._substitution_end("echo \\)x)") == 8


def test_nul_is_a_file_in_bash(bodies, monkeypatch, capsys):
    """🔴 bash(리눅스 · Codespaces)에서 `> NUL` 은 파일 NUL 에 쓴다 — 버리는 곳으로 보지 않는다(Cursor #1946)."""
    assert _denied(_hook(monkeypatch, capsys, "cat dirty.md > NUL && gh pr comment 1 --body-file clean.md", bodies))


# witness-corpus: 파일을 쓰는 흔한 명령 가운데 판정 목록에 이름이 없는 것 — 목록 밖이면 쓰는 쪽으로 본다(막는 쪽)
_UNLISTED_WRITERS = ["unzip bundle.zip", "patch < change.patch", "tar xzf pkg.tgz", "wget page.html"]


@pytest.mark.parametrize("writer", _UNLISTED_WRITERS)
def test_an_unlisted_command_before_a_post_is_treated_as_writing(writer, bodies, monkeypatch, capsys):
    """🔴 목록 밖 명령은 파일을 쓰는지 모른다 — gh 앞에 오면 본문 파일을 못 잰 것으로 본다(허용 목록이 닫혀 있다)."""
    assert _denied(_hook(monkeypatch, capsys, f"{writer} && gh pr comment 1 --body-file clean.md", bodies)), writer


# --- 2. 사이 명령이 변수를 다시 묶는 꼴 (P1-13) ------------------------------------------------------------------

_REBIND_THEN_POST = [
    pytest.param('S=clean.md; export S=dirty.md; gh pr comment 1 --body-file "$S"', id="export"),
    pytest.param('S=clean.md; declare S=dirty.md; gh pr comment 1 --body-file "$S"', id="declare"),
    pytest.param('S=clean.md; read S < names.txt; gh pr comment 1 --body-file "$S"', id="read"),
    pytest.param("S=clean.md; printf -v S '%s' dirty.md; gh pr comment 1 --body-file \"$S\"", id="printf-v"),
    pytest.param('S=clean.md; for S in dirty.md; do gh pr comment 1 --body-file "$S"; done', id="for-loop"),
    pytest.param('S=clean.md; mapfile -t S < names.txt; gh pr comment 1 --body-file "$S"', id="mapfile"),
    pytest.param('S=clean.md; (( S = 2 )); gh pr comment 1 --body-file "$S"', id="arithmetic-assignment"),
]


@pytest.mark.parametrize("command", _REBIND_THEN_POST)
def test_a_path_variable_rebound_in_between_is_not_measured(command, bodies, monkeypatch, capsys):
    """🔴 대입 뒤 사이 명령이 그 변수를 다시 묶으면 검사가 푼 경로는 옛 경로다 — 못 잰 것으로 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, bodies)), command


# --- 3. 아무것도 게시하지 않는 gh · gh 없는 heredoc (P2-12 · P2-13) ---------------------------------------------

# witness-corpus: 게시하지 않는 gh 읽기 명령 — 글자에 주소 꼴이 있어도 공개 글이 생기지 않는다(쓰기 하위 명령 밖)
_READ_ONLY_GH = [
    f"gh pr view 1 --json body --jq '.body | test(\"{_EMAIL_TEXT}\")'",
    f"gh issue list --search '{_EMAIL_TEXT}' --json number",
    f"gh api repos/xzawed/SCAManager/issues --jq '.[] | select(.body | contains(\"{_EMAIL_TEXT}\")) | .number'",
    f"gh run list --json headSha --jq '.[] | select(.headSha == \"{_EMAIL_TEXT}\")'",
]


@pytest.mark.parametrize("command", _READ_ONLY_GH)
def test_a_read_only_gh_command_is_not_blocked_for_its_text(command, bodies, monkeypatch, capsys):
    """읽기만 하는 gh 는 게시가 아니다 — 명령 글자의 꼴로 막지 않는다(P2-12)."""
    assert _hook(monkeypatch, capsys, command, bodies) is None, command


@pytest.mark.parametrize("command", [
    pytest.param(f"gh issue comment 1 --body '{_EMAIL_TEXT}'", id="comment-body"),
    pytest.param(f"gh api repos/x/y/issues/1/comments -f body='{_EMAIL_TEXT}'", id="api-field-write"),
    pytest.param(f"gh label create bug --description '{_EMAIL_TEXT}'", id="unmodelled-write-keeps-text-scan"),
])
def test_posting_gh_commands_are_still_scanned(command, bodies, monkeypatch, capsys):
    """대조군 — 게시하는(또는 쓰기인지 모르는) gh 는 명령 글자를 그대로 잰다."""
    assert _denied(_hook(monkeypatch, capsys, command, bodies)), command


@pytest.mark.parametrize("tool", ["Bash", "Monitor"])
@pytest.mark.parametrize("command", [
    pytest.param(f"/usr/bin/gh issue comment 1 --body '{_EMAIL_TEXT}'", id="path-qualified-gh"),
    pytest.param("/usr/bin/gh issue comment 1 --body-file dirty.md", id="path-qualified-body-file"),
    pytest.param('"C:/Program Files/GitHub CLI/gh.exe" issue comment 1 --body-file dirty.md', id="quoted-windows-path"),
    pytest.param("\\gh issue comment 1 --body-file dirty.md", id="backslash-gh"),
    pytest.param(f"$(which gh) issue comment 1 --body '{_EMAIL_TEXT}'", id="gh-from-which"),
    pytest.param("G=$(command -v gh); $G issue comment 1 --body-file clean.md", id="gh-path-by-lookup"),
    pytest.param(f"gh pr view 1 && $(which gh) issue comment 1 --body '{_EMAIL_TEXT}'", id="read-only-then-unrecognized"),
    pytest.param(f"gh pr view 1 && bash -c \"gh issue comment 1 --body '{_EMAIL_TEXT}'\"", id="read-only-then-gh-in-a-string"),
    # Grok 3차(42e755c9) — Windows 는 `GH` 도 gh.exe 로 돈다 / Windows runs `GH` as gh.exe
    pytest.param(f"GH pr create --title t --body '{_EMAIL_TEXT}'", id="uppercase-gh"),
    pytest.param("GH pr create --title t --body-file clean.md", id="uppercase-gh-body-file"),
    pytest.param("bash -c \"gh issue comment 1 --body-file clean.md\"", id="body-file-inside-a-string"),
])
def test_a_gh_called_by_path_is_not_treated_as_gh_less(command, tool, bodies, monkeypatch, capsys):
    """🔴 경로 · 따옴표 · `\\gh` · `$(which gh)` 로 부른 gh 도 «gh 없음» · «읽기만» 이 아니다 — 본문을 재거나, 어떤 인자가
    게시되는지 모르면 막는다(Cursor 보안 검토 #1945)."""
    assert _denied(_hook(monkeypatch, capsys, command, bodies, tool=tool)), (tool, command)


@pytest.mark.parametrize("tool", ["Bash", "Monitor"])
def test_a_path_qualified_gh_is_measured_not_blanket_denied(tool, bodies, monkeypatch, capsys):
    """대조군 — 경로로 부른 gh 도 본문을 잰다: 깨끗하면 통과한다(경로라서 막는 것이 아니다)."""
    assert _hook(monkeypatch, capsys, "/usr/bin/gh issue comment 1 --body-file clean.md", bodies, tool=tool) is None


def test_a_monitor_command_that_only_mentions_gh_is_not_a_publish(bodies, monkeypatch, capsys):
    """대조군 — gh 낱말이 인자에만 있는 Monitor 명령은 게시가 아니다(넓힌 gh 판정이 감시 명령을 막지 않는다)."""
    assert _hook(monkeypatch, capsys, 'tail -f build.log | grep --line-buffered "gh"', bodies, tool="Monitor") is None


@pytest.mark.parametrize("command", [
    pytest.param('gh pr create --title "fix: GH Actions cache" --body-file clean.md', id="title-mentions-GH"),
    pytest.param('gh issue comment 1 --body "see GH docs"', id="body-mentions-GH"),
])
def test_an_uppercase_gh_in_quoted_text_is_not_read_as_a_call(command, bodies, monkeypatch, capsys):
    """대조군 — 호출 판정은 대소문자를 가린다: 제목 · 본문 속 «GH» 를 gh 호출로 읽어 정직한 게시를 막지 않는다
    (대소문자를 무시하면 둘 다 «낱말로 나누지 못했다» 로 막혔다 — 실측)."""
    assert _hook(monkeypatch, capsys, command, bodies) is None, command


def test_an_uppercase_gh_word_inside_a_read_only_call_keeps_it_read_only(bodies, monkeypatch, capsys):
    """대조군 — 대소문자를 가리지 않는 gh 낱말 판정이 읽기 호출의 인자(`"GH Actions"`)를 다른 gh 로 읽지 않는다."""
    command = f"gh pr list --search 'GH Actions {_EMAIL_TEXT}' --json number"
    assert _hook(monkeypatch, capsys, command, bodies) is None


def test_a_heredoc_command_without_gh_is_not_a_publish(bodies, monkeypatch, capsys):
    """gh 가 없는 명령의 heredoc 본문은 게시될 글이 아니다(P2-13) — gh 가 든 heredoc 게시는 그대로 잰다(대조군)."""
    local = "py -3 - <<'EOF'\nprint('" + _EMAIL_TEXT + "')\nEOF"
    assert _hook(monkeypatch, capsys, local, bodies) is None
    posting = "gh issue comment 1 --body-file - <<'EOF'\n" + _EMAIL_TEXT + "\nEOF"
    assert _denied(_hook(monkeypatch, capsys, posting, bodies))


# --- 4. `$(gh …)` 의 끝 (P2-15) ----------------------------------------------------------------------------------

@pytest.mark.parametrize("command", [
    pytest.param('echo "$(gh pr view 1 --json title -q .title)"', id="double-quoted-substitution"),
    pytest.param("N=$(gh pr view 1 --json number -q .number); echo $N", id="assignment-substitution"),
    pytest.param('git log -1 --format=%s "$(gh pr view 1 --json headRefName -q .headRefName)"', id="argument-substitution"),
])
def test_a_gh_read_inside_command_substitution_is_not_blocked(command, bodies, monkeypatch, capsys):
    """🔴 `$(gh …)` 의 닫는 괄호 · 바깥 큰따옴표를 gh 인자로 읽어 정직한 읽기가 막혔다 — 치환의 끝에서 자른다."""
    assert _hook(monkeypatch, capsys, command, bodies) is None, command


def test_a_gh_post_inside_command_substitution_is_still_scanned(bodies, monkeypatch, capsys):
    """대조군 — 치환 안의 게시도 잰다."""
    command = f"""echo "$(gh issue comment 1 --body '{_EMAIL_TEXT}')" """
    assert _denied(_hook(monkeypatch, capsys, command, bodies))


# --- 5. 거부 기록 (P2-14) ----------------------------------------------------------------------------------------

def test_a_denial_is_recorded_without_values(bodies, monkeypatch, capsys, tmp_path):
    """🔴 막은 게시는 값 없는 한 줄로 남는다(시각 · 종류 · 사유 범주 · 명령 sha256 · 길이) — 회고의 정밀도 계기가 본다."""
    log = tmp_path / "denials.jsonl"
    monkeypatch.setenv("SCAMANAGER_HOOK_LOG", str(log))
    command = f"gh issue comment 1 --body '{_EMAIL_TEXT}'"
    assert _denied(_hook(monkeypatch, capsys, command, bodies))
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 1 and records[0]["kind"] == "publish", records
    assert {"ts", "kind", "reason", "sha256", "len"} <= set(records[0])
    assert _EMAIL_TEXT not in log.read_text(encoding="utf-8"), "기록에 값이 실렸다"


def test_a_pass_writes_no_record(bodies, monkeypatch, capsys, tmp_path):
    log = tmp_path / "denials.jsonl"
    monkeypatch.setenv("SCAMANAGER_HOOK_LOG", str(log))
    assert _hook(monkeypatch, capsys, "gh pr comment 1 --body-file clean.md", bodies) is None
    assert not log.exists()


# --- 6. 거부 기록의 하네스 표지 (원장 #1963 «정할 것» 16) ---------------------------------------------------------
# credential 훅(.claude/hooks/block_credential_dump.py)과 같은 표지 — 하네스의 session_id · tool_use_id 가 식별자 꼴이면
# `session` · `tool_use`, 둘 다 없으면 `synthetic`. 회고는 synthetic 줄을 훅 정밀도의 분자 · 분모에서 뺀다.

_SESSION = "8aca4dc6-6666-415c-80c6-1873319f5c03"
_TOOL_USE = "toolu_01TWgciRkutaMuuqsjGZ6WNw"


def _hook_with(monkeypatch, capsys, stdin_text):
    import io
    import sys

    import scripts.scan_publish as scan
    monkeypatch.setattr(sys, "stdin", io.StringIO(stdin_text))
    assert scan.main(["--hook"]) == 0
    return capsys.readouterr().out


def _records(log):
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def test_a_harness_publish_denial_carries_its_ids_and_a_bare_one_is_synthetic(bodies, monkeypatch, capsys, tmp_path):
    log = tmp_path / "denials.jsonl"
    monkeypatch.setenv("SCAMANAGER_HOOK_LOG", str(log))
    command = f"gh issue comment 1 --body '{_EMAIL_TEXT}'"
    harness = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(bodies),
               "session_id": _SESSION, "tool_use_id": _TOOL_USE, "transcript_path": "SYNTHETIC_MARKER_t"}
    _hook_with(monkeypatch, capsys, json.dumps(harness))
    _hook_with(monkeypatch, capsys, json.dumps({k: v for k, v in harness.items()
                                                if k not in ("session_id", "tool_use_id")}))
    _hook_with(monkeypatch, capsys, "not json gh issue comment 1")
    called, bare, unjudged = _records(log)
    # 키 순서까지 credential 훅과 같다 — 두 기록기의 줄이 한 파일에 섞인다.
    assert list(called) == ["ts", "kind", "reason", "session", "tool_use", "sha256", "len"], called
    assert called["session"] == _SESSION and called["tool_use"] == _TOOL_USE, called
    assert bare.get("synthetic") is True and "session" not in bare, bare
    assert unjudged.get("synthetic") is True and unjudged["reason"] == "판정 불가", unjudged
    assert "SYNTHETIC_MARKER" not in log.read_text(encoding="utf-8")


@pytest.mark.parametrize("odd", [
    {"tool_input": ["gh issue comment 1"]},          # tool_input 이 객체가 아니다
    {"tool_input": "gh issue comment 1"},
    {"tool_input": {"command": 1}},                    # command 가 글자가 아니다
    {"tool_input": {"command": ["gh", "issue"]}},
])
def test_an_unjudged_harness_call_still_carries_its_ids(odd, monkeypatch, capsys, tmp_path):
    """판정 불가 길도 하네스 호출이면 표지를 남긴다 — synthetic 으로 찍히면 회고가 그 거부를 아무 신호 없이 뺀다."""
    log = tmp_path / "denials.jsonl"
    monkeypatch.setenv("SCAMANAGER_HOOK_LOG", str(log))
    out = _hook_with(monkeypatch, capsys, json.dumps({"tool_name": "Bash", "session_id": _SESSION,
                                                      "tool_use_id": _TOOL_USE, **odd}))
    assert '"deny"' in out, out
    (record,) = _records(log)
    assert record["reason"] == "판정 불가" and record.get("session") == _SESSION, record
    assert record.get("tool_use") == _TOOL_USE and "synthetic" not in record, record


def _hook_module():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[3] / ".claude" / "hooks" / "block_credential_dump.py"
    spec = importlib.util.spec_from_file_location("block_credential_dump_for_origin", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# 두 기록기에 같은 입력을 넣는다 — 하네스 꼴 · 한쪽만 · 식별자가 아닌 값 · 객체가 아닌 입력.
_ORIGIN_CORPUS = [
    {"session_id": _SESSION, "tool_use_id": _TOOL_USE}, {"session_id": _SESSION}, {"tool_use_id": _TOOL_USE}, {},
    {"session_id": None}, {"session_id": ""}, {"session_id": 1}, {"session_id": "has space"}, {"session_id": "a" * 129},
    {"session_id": "a/b"}, {"session_id": "a:b"}, {"session_id": "a.b"}, {"session_id": "세션"},
    {"tool_use_id": ["x"]}, {"session_id": _SESSION, "tool_use_id": "bad id"}, None, [], "text",
    # 끝 개행 · 앞뒤 공백 · ASCII 가 아닌 숫자 — `$` 앵커 · strip · `\d` 로 규칙이 한쪽만 갈리면 여기서 걸린다(패스 wf_c4ef3d00-aa6).
    {"session_id": "abc\n"}, {"session_id": " abc"}, {"session_id": "abc "}, {"session_id": "١٢٣"},
    {"tool_use_id": "toolu_1\n"}, {"session_id": "ａｂｃ"},
]


@pytest.mark.parametrize("payload", _ORIGIN_CORPUS)
def test_the_publish_scan_marks_origin_exactly_like_the_credential_hook(payload):
    """같은 거부 기록 파일의 두 기록기는 같은 표지 규칙을 쓴다 — 규칙이 갈리면 회고가 두 훅의 줄을 다르게 센다."""
    import scripts.scan_publish as scan
    hook = _hook_module()
    hook._set_origin(payload)
    assert scan._harness_origin(payload) == dict(hook._ORIGIN), payload


# --- 7. «못 읽은 본문» 거부의 갈래 (원장 #1963 N06 P1-18) -----------------------------------------------------------
# 사용자 결정 12-04 — 판정은 막는 쪽 그대로 두고 거부 기록에 갈래만 붙인다. 회고는 이 갈래로 «못 재면 막는다» 의 오탐을
# 셀 수 있다(그 전에는 세션 기록의 명령을 판정 함수에 다시 태워야 했다). 갈래는 고정 어휘라 명령 글자 · 경로가 실리지 않는다.
# Decision 12-04: the verdict stays; the record only gains a fixed-vocabulary branch per unread reason.

@pytest.mark.parametrize(("command", "branch"), [
    pytest.param('gh issue comment 1 --body "$X"', "inline-variable", id="inline-variable"),
    pytest.param("gh pr comment 1 --body-file missing-body.md", "path", id="missing-body-file"),
    pytest.param('printf x > clean.md && gh pr comment 1 --body-file clean.md', "rewritten-file", id="rewritten-file"),
    pytest.param("gh api repos/o/r/issues/$N", "api-expansion", id="api-expansion"),
    pytest.param('git commit -m "x gh pr create --body-file y" && git push', "unsplittable", id="unsplittable"),
])
def test_an_unread_denial_records_its_branch(command, branch, bodies, monkeypatch, capsys, tmp_path):
    log = tmp_path / "denials.jsonl"
    monkeypatch.setenv("SCAMANAGER_HOOK_LOG", str(log))
    assert _denied(_hook(monkeypatch, capsys, command, bodies)), command
    (record,) = _records(log)
    assert record["reason"] == "못 읽은 본문" and branch in record["branches"], record
    assert "missing-body" not in log.read_text(encoding="utf-8"), "기록에 명령 글자가 실렸다"


def test_a_count_denial_carries_no_branches(bodies, monkeypatch, capsys, tmp_path):
    """꼴이 나온 거부는 갈래가 없다 — 키 순서도 credential 훅 기록과 같은 채로 남는다."""
    log = tmp_path / "denials.jsonl"
    monkeypatch.setenv("SCAMANAGER_HOOK_LOG", str(log))
    assert _denied(_hook(monkeypatch, capsys, f"gh issue comment 1 --body '{_EMAIL_TEXT}'", bodies))
    (record,) = _records(log)
    assert "branches" not in record, record


def _unread_notes():
    """scan_publish 가 «못 읽음» 에 넣는 모든 사유 글자 — `unread.append(…)` 의 글자 · 모듈 상수 · f-string 머리."""
    import ast
    from pathlib import Path

    import scripts.scan_publish as scan
    tree = ast.parse(Path(scan.__file__).read_text(encoding="utf-8"))
    notes = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "rewritten_note" for t in node.targets):
            # `(f"…") if rewriter else None` 꼴 — 조건식의 참 갈래가 f-string 이다(고정 검토 wf_1abb9611-954: 조건식을 못 봐
            # 이 갈래가 한 번도 안 돌았다) / the value is a conditional whose true branch is the f-string
            value = node.value.body if isinstance(node.value, ast.IfExp) else node.value
            if isinstance(value, ast.JoinedStr):
                notes.add(value.values[0].value)  # f-string 의 앞 글자 / the literal head of the f-string
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "append"
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "unread" and node.args):
            continue
        arg = node.args[0]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            notes.add(arg.value)
        elif isinstance(arg, ast.Name) and arg.id.startswith("_"):
            notes.add(getattr(scan, arg.id))  # 모듈 상수 / a module constant
    return notes


def test_every_unread_reason_has_a_named_branch():
    """🔴 사유 글자마다 이름 있는 갈래가 있다 — 새 사유를 더하고 갈래를 안 붙이면 회고가 «other» 로만 센다."""
    import scripts.scan_publish as scan
    notes = _unread_notes()
    assert len(notes) >= 1, "모은 사유가 없다 — 이 시험이 아무것도 재지 않는다"
    # 수집기 자기검사 — 글자 · 상수 · f-string 머리 세 갈래가 모두 실제로 모였다 / every collector branch really collected
    assert any(note.startswith("(같은 명령에서 gh 앞의") for note in notes), "f-string 머리를 못 모았다"
    assert scan._POWERSHELL_GH in notes, "모듈 상수를 못 모았다"
    unnamed = sorted(note for note in notes if scan._unread_branch(note) in ("other", "path"))
    assert not unnamed, unnamed
    assert scan._unread_branch("some/missing/path.md") == "path"
