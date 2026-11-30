"""게시 전 검사 — 알아보지 못한 꼴로 부른 gh 를 못 잰 것으로 막는다 (원장 #1940 M03 «따옴표 안 · 대문자 gh» — 상세는 작성자 메모).
Publish scan: a call-like gh the call start does not recognise is unread, not silently passed.

호출 판정은 대소문자를 가리고 따옴표 바로 뒤를 호출 자리로 보지 않는다 — 제목 속 «GH Actions» 를 호출로 읽지 않으려고.
그 탓에 대소문자를 바꾸거나(Windows · PowerShell 은 그 이름으로도 gh 를 돌린다) 따옴표 안 글로 셸 · 실행기에 넘긴 gh 는
호출로도, 못 잰 것으로도 잡히지 않았다. 이제 호출처럼 보이는 gh 가 알아본 호출 밖이고 따옴표 «글자» 자리 밖이면 막는다 —
gh 호출 안의 제목 · 본문과 글자 명령(echo · git commit 메시지 등)의 따옴표 인자는 그대로다.

판정식 두 목록(verify.md 「판정식을 쓸 때」 4):
- claimed — 알아본 호출 · 글자 자리 밖의 호출처럼 보이는 gh(대소문자 변형 · 따옴표로 감싼 이름 · 경로 · `.EXE` · 역빗금 ·
  따옴표를 열자마자 오는 gh · `$'gh'`).
- cheap — 소문자 `gh` 뒤에 공백이 오는 자리만 잡는 정규식(지금의 호출 판정과 같은 눈).
- claimed\\cheap(잡혀야): `GH api …` · `bash -c "gh api …"` · `$'gh' api …` — 소문자이거나 공백 뒤가 아니다.
- cheap\\claimed(무시돼야): gh 호출 안 제목 `--title "fix GH Actions cache"` · git 메시지 `-m "fix: GH Actions …"`.
"""
import pytest

from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    (tmp_path / "dirty.json").write_text('{"body": "' + _PLANTED["github-token"] + '"}\n', encoding="utf-8")
    return tmp_path


_API = "api repos/o/r/issues/1/comments"


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
@pytest.mark.parametrize("command", [
    pytest.param(f"GH {_API} -F body=@dirty.md", id="upper-field-file"),
    pytest.param(f"GH {_API} --input dirty.json", id="upper-input-file"),
    pytest.param(f"Gh {_API} -F body=@dirty.md", id="mixed-case"),
    pytest.param(f'"GH" {_API} -F body=@dirty.md', id="quoted-command-name"),
    pytest.param(f"Gh.EXE {_API} -F body=@dirty.md", id="exe-suffix"),
    pytest.param(f"/usr/bin/GH {_API} --input dirty.json", id="path"),
    pytest.param(f"true && GH {_API} -F body=@dirty.md", id="after-a-separator"),
    pytest.param(f'cmd /c "gh {_API} -F body=@dirty.md"', id="cmd-runs-quoted-text"),
    pytest.param(f'cmd /c "gh.exe {_API} --input dirty.json"', id="cmd-runs-quoted-exe"),
])
def test_an_unrecognised_gh_call_is_not_passed(command, tool, work, monkeypatch, capsys):
    """🔴 알아보지 못한 꼴의 gh 게시는 본문 파일을 못 재 통과하던 꼴이다 — 이제 못 잰 것으로 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool=tool)), command


@pytest.mark.parametrize("command", [
    pytest.param(f"X=1 GH {_API} -F body=@dirty.md", id="assignment-prefix"),
    pytest.param(f"\\GH {_API} -F body=@dirty.md", id="backslash"),
    pytest.param(f'("GH" {_API} -F body=@dirty.md)', id="quoted-name-in-a-subshell"),
    pytest.param(f"$'gh' {_API} -F body=@dirty.md", id="ansi-c-quoted-name"),
    pytest.param(f'bash -c "gh {_API} -F body=@dirty.md"', id="shell-runs-quoted-text"),
    pytest.param(f"sh -c 'GH {_API} --input dirty.json'", id="shell-runs-upper-text"),
    pytest.param(f'bash -c "cd x && GH {_API} -F body=@dirty.md"', id="upper-in-the-middle-of-shell-text"),
])
def test_bash_only_unrecognised_forms_are_not_passed(command, work, monkeypatch, capsys):
    """🔴 bash 꼴(대입 앞붙임 · 역빗금 · 서브셸 · ANSI-C 따옴표 · 셸에 넘긴 글)."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param(f'Invoke-Expression "GH {_API} -F body=@dirty.md"', id="invoke-expression-upper"),
    pytest.param(f'iex "gh {_API} -F body=@dirty.md"', id="iex-lowercase"),
    pytest.param(f"& 'GH' {_API} -F body=@dirty.md", id="call-operator"),
    # 괄호로 감싼 이름 — 닫는 따옴표 뒤가 공백이 아니라 `)` 다 / a parenthesised name: `)` follows the quote
    pytest.param(f'&("gh") {_API} -F body=@dirty.md', id="call-operator-on-a-parenthesised-string"),
    pytest.param(f"&('GH') {_API} --input dirty.json", id="call-operator-on-a-parenthesised-upper-string"),
])
def test_powershell_unrecognised_forms_are_not_passed(command, work, monkeypatch, capsys):
    """🔴 PowerShell 꼴(Invoke-Expression · 호출 연산자)."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool="PowerShell")), command


@pytest.mark.parametrize("command", [
    # cheap\claimed — gh 호출 안의 제목 · 본문 글자는 호출 자리가 아니다 / text inside a recognised call
    pytest.param('gh pr create --title "fix GH Actions cache" --body-file clean.md', id="title-mentions-GH"),
    pytest.param('gh pr create --title "GH" --body-file clean.md', id="title-is-GH"),
    pytest.param('gh issue comment 1 --body "the GH api docs"', id="inline-body-mentions-GH"),
    pytest.param(f"gh {_API} -F body=@clean.md", id="lowercase-clean-file"),
    # 글자 명령의 따옴표 인자 / quoted arguments of text-only commands
    pytest.param('git commit -m "fix: GH Actions 캐시를 고친다"', id="commit-message-mentions-GH"),
    pytest.param('echo "GH api is the REST client"', id="echo-starts-with-GH"),
    pytest.param("ls ~/.config/gh | head -3", id="gh-as-a-path-component"),
])
def test_text_that_mentions_GH_and_recognised_calls_are_unchanged(command, work, monkeypatch, capsys):
    """대조군 — 알아본 호출 안의 «GH» 글자 · 글자 명령의 따옴표 인자 · 깨끗한 소문자 게시는 지금처럼 통과한다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize(("command", "tool"), [
    # A — 낱말로 선 gh(뒤가 공백이 아니다) / a standalone gh word with no space after it
    pytest.param("echo pr comment 1 --body hi | xargs gh", "Bash", id="xargs-supplies-every-argument"),
    pytest.param(f"cmd /c gh^ {_API} -F body=@dirty.md", "Bash", id="cmd-caret-after-the-name"),
    pytest.param("Start-Process -ArgumentList api,user,-F,body=@dirty.md -FilePath gh", "PowerShell",
                 id="start-process-names-gh-last"),
    # 경로로 부른 대소문자 변형 — 본문 파일 플래그 없이(그 규칙이 대신 막지 않게) / a path-qualified case variant, no file flag
    pytest.param("/usr/bin/GH pr comment 1 --body hi", "Bash", id="path-qualified-upper-without-a-file"),
    pytest.param(".\\GH.exe pr comment 1 --body hi", "PowerShell", id="relative-upper-exe-without-a-file"),
    # B — 알아본 호출 밖의 본문 파일 플래그: PowerShell 줄 이음 뒤 줄은 호출 밖이다(보이는 호출은 읽기) / flags past a
    # PowerShell line continuation lie outside the recognised (read-only looking) call
    pytest.param(f"gh {_API} `\n-F body=@dirty.md", "PowerShell", id="field-file-after-a-continuation"),
    pytest.param(f"gh {_API} `\n--input dirty.json", "PowerShell", id="input-file-after-a-continuation"),
    pytest.param("gh release create v9 `\n--notes-file dirty.md", "PowerShell", id="notes-file-after-a-continuation"),
    # D — gh 뒤에 인자를 덧붙이는 실행기(보이는 인자로는 읽기여도) / runners that append arguments after gh
    pytest.param(f"xargs -a args.txt gh {_API}", "Bash", id="xargs-reads-arguments-from-a-file"),
    pytest.param(f"printf '%s\\n' -F body=@dirty.md | xargs gh {_API}", "Bash", id="field-file-through-xargs"),
    pytest.param("ls *.md | xargs gh gist create", "Bash", id="xargs-appends-positional-files"),
    pytest.param("ls *.md | parallel gh gist create", "Bash", id="parallel-appends-files"),
    # 실행기 이름의 다른 꼴(Cursor #1956) — 경로 · 따옴표 · 대소문자 · `.exe` / other spellings of the runner
    pytest.param(f"/usr/bin/xargs -a args.txt gh {_API}", "Bash", id="path-qualified-xargs"),
    pytest.param(f'"xargs" -a args.txt gh {_API}', "Bash", id="quoted-xargs"),
    pytest.param(f"XARGS -a args.txt gh {_API}", "Bash", id="upper-case-xargs"),
    pytest.param(f"xargs.exe -a args.txt gh {_API}", "Bash", id="xargs-exe"),
    pytest.param("ls *.md | /usr/bin/parallel gh gist create", "Bash", id="path-qualified-parallel"),
    # `find -exec … {}` — 덧붙일 자리 `{}` 를 못 읽는 본문 파일로 막는다 / unread through its `{}` placeholder
    pytest.param("find . -name '*.md' -exec gh gist create {} +", "Bash", id="find-exec-appends-files"),
    # C — 하위 명령 자리가 평범한 낱말이 아니다 / the subcommand slot is not a plain word
    pytest.param(f"Start-Process gh '{_API} -F body=@dirty.md'", "PowerShell", id="start-process-quoted-arguments"),
    pytest.param(f"Start-Process -FilePath gh -ArgumentList '{_API} -F body=@dirty.md'", "PowerShell",
                 id="start-process-argument-list"),
    pytest.param(f"gh `\n{_API} -F body=@dirty.md", "PowerShell", id="powershell-line-continuation"),
])
def test_arguments_that_reach_gh_another_way_are_not_passed(command, tool, work, monkeypatch, capsys):
    """🔴 인자가 다른 길로 gh 에 닿는 꼴(xargs · Start-Process · cmd 의 `^` · PowerShell 줄 이음)."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool=tool)), command


@pytest.mark.parametrize(("command", "tool"), [
    # 교차 검토가 «통과한다» 고 짚었으나 실측으로 이미 막히는 꼴 — 회귀 입력으로 고정한다
    # cross-review counterexamples measured as already denied; pinned as regressions
    pytest.param("gh gist create `\n./dirty.md", "PowerShell", id="gist-file-after-a-continuation"),
    pytest.param("bash -c 'gh gist create \"$1\"' _ ./dirty.md", "Bash", id="positional-parameter-of-a-shell"),
    pytest.param('gh gist create "${extra[@]}"', "Bash", id="array-expansion"),
    pytest.param("gh gist create $(cat args)", "Bash", id="substitution-builds-the-arguments"),
    pytest.param("Invoke-Command -ScriptBlock { gh gist create $args } -ArgumentList './dirty.md'", "PowerShell",
                 id="script-block-argument-list"),
    pytest.param("gh issue create --title t --body-file=/dev/stdin < dirty.md", "Bash", id="dev-stdin-body-file"),
])
def test_arguments_from_outside_the_visible_call_are_already_unread(command, tool, work, monkeypatch, capsys):
    """🔴 인자가 보이는 호출 밖에서 오는 꼴(위치 매개변수 · 배열 · 치환 · 스크립트 블록 · /dev/stdin)은 막힌다."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool=tool)), command


@pytest.mark.parametrize("command", [
    pytest.param("gh --version", id="top-level-flag"),
    pytest.param("gh --help", id="top-level-help"),
    pytest.param("gh -h", id="top-level-short-help"),
    pytest.param("cat gh.md", id="a-file-named-gh"),
    # 경로의 한 마디 — 뒤가 공백이 아니라 경로 호출로도 안 잡힌다 / a path part not followed by a space
    pytest.param("ls docs/gh/", id="gh-as-a-directory-in-a-path"),
    pytest.param("git log --oneline --grep=gh -1", id="gh-as-a-flag-value"),
    # 다른 단순 명령의 xargs — gh 앞이 아니다 / xargs in another simple command, not in front of gh
    pytest.param("ls | xargs echo; gh pr view 1", id="xargs-in-another-command"),
    pytest.param("gh pr list --search 'xargs parallel'", id="runner-names-inside-a-gh-argument"),
])
def test_gh_words_that_are_not_calls_are_unchanged(command, work, monkeypatch, capsys):
    """대조군 — 최상위 플래그 · gh 라는 파일 이름 · 플래그 값의 gh 는 호출이 아니다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


# witness-corpus: 본문 파일이 보이는 호출 밖에서 gh 에 닿는 다른 길(이 PR 의 플래그 목록 밖) — 다른 규칙이 막는지 잰다
_OTHER_FILE_SOURCES = ["/dev/stdin", "@-"]


@pytest.mark.parametrize("source", _OTHER_FILE_SOURCES)
def test_other_file_sources_are_measured_or_unread(source, work, monkeypatch, capsys):
    """🔴 목록 밖의 파일 경로(stdin 경로 · stdin 필드)도 막힌다 — stdin 을 재는 규칙이 맡는다."""
    command = (f"gh issue create --title t --body-file={source} < dirty.md" if source.startswith("/")
               else f"gh {_API} -F body={source} < dirty.md")
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize(("words", "expected"), [
    (["issue", "create", "--body-file=/dev/stdin"], ["-"]),
    (["pr", "comment", "1", "--body-file", "/dev/fd/0"], ["-"]),
    (["api", "x", "--input", "/proc/self/fd/0"], ["-"]),
    (["api", "x", "-F", "body=@/dev/stdin"], ["-"]),
    (["issue", "create", "--body-file", "notes.md"], ["notes.md"]),
])
def test_paths_naming_stdin_are_measured_as_stdin(words, expected):
    """🔴 함수 계약 — stdin 을 가리키는 경로는 stdin(`-`)이다. 파일로 열면 검사기 자신의 stdin(빈 글)을 읽어 통과시킨다
    (리눅스 CI 실측 — Windows 는 Git Bash 경로 규칙이 못 잰 것으로 막아 가려졌다)."""
    import scripts.scan_publish as scan

    assert scan._targets(words)[0] == expected, words


def test_a_clean_redirected_stdin_path_passes_on_every_platform(work, monkeypatch, capsys):
    """대조군 — `/dev/stdin` 을 stdin 으로 재면 깨끗한 `< f` 는 통과한다(전에는 Windows 에서 못 잰 것으로 막혔다)."""
    assert not _denied(_hook(monkeypatch, capsys, "gh issue create --title t --body-file=/dev/stdin < clean.md", work))


# witness-corpus: gh 뒤에 인자를 붙여 돌리는 다른 실행기(이 PR 의 목록 밖) — 덧붙일 자리가 보이는 인자라 다른 규칙이 막는다
_OTHER_APPENDERS = ["-exec", "-execdir"]


@pytest.mark.parametrize("appender", _OTHER_APPENDERS)
def test_other_appenders_are_unread_through_their_placeholder(appender, work, monkeypatch, capsys):
    """🔴 `find -exec` · `-execdir` 는 덧붙일 자리 `{}` 를 못 읽는 본문 파일로 막는다."""
    command = f"find . -name '*.md' {appender} gh gist create {{}} +"
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


# witness-corpus: 하위 명령 없이 설 수 없는 gh 플래그(최상위 예외 밖) — 하위 명령 자리에 오면 인자를 못 잰다
_NOT_TOP_LEVEL_FLAGS = ["-R", "--repo"]


@pytest.mark.parametrize("flag", _NOT_TOP_LEVEL_FLAGS)
def test_a_flag_in_the_subcommand_slot_is_unread(flag, work, monkeypatch, capsys):
    """🔴 최상위 예외(`--version` · `--help` · `-h`) 밖의 플래그가 하위 명령 자리에 오면 막는다."""
    command = f"gh {flag} o/r pr comment 1 --body hi"
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


# witness-corpus: 내장 명령 밖의 첫 낱말 — 사용자 별칭 · 확장 이름. 무엇을 실행하는지(`gh alias set` 의 저장 글) 못 잰다.
# `prn` · `my-ext` 는 내장 이름(`pr` · `ext`)을 품는다 — 판정이 부분 문자열이 아니라 소속임을 본다.
_NOT_BUILT_IN_FIRST_WORDS = ["prn", "my-ext", "dash", "lgtm", "fzf"]


@pytest.mark.parametrize("first", _NOT_BUILT_IN_FIRST_WORDS)
def test_a_first_word_outside_the_built_in_commands_is_unread(first, work, monkeypatch, capsys):
    """🔴 내장 명령이 아닌 첫 낱말(별칭 · 확장)은 막는다 — `gh alias set prn 'pr create --body-file f'` 뒤의 `gh prn` 은
    보이는 인자가 없어도 그 파일을 게시한다(원장 #1940 M03 «알아본 호출의 첫 낱말 자리»)."""
    assert _denied(_hook(monkeypatch, capsys, f"gh {first}", work))


@pytest.mark.parametrize("command", [
    pytest.param("gh extension exec my-ext --body-file dirty.md", id="extension-exec"),
    pytest.param("gh ext exec my-ext", id="extension-alias-exec"),
    # 원격에서 명령을 실행한다 — 안쪽 gh 는 바깥 호출의 인자로 읽혀 재지 않았다(Grok b037dfb5 · 실측) / runs a remote command
    pytest.param("gh cs ssh -c NAME -- 'gh gist create --public -d x < notes.md'", id="codespace-ssh-remote-command"),
    pytest.param("gh codespace ssh -c NAME ls", id="codespace-ssh-positional-command"),
    # 선택자 플래그가 하위 명령 앞에 와도 gh 는 받는다(`gh cs -c NAME ssh --help` 실측 · Cursor #1959)
    pytest.param("gh cs -c NAME ssh -- 'gh gist create < notes.md'", id="codespace-flag-before-ssh"),
    pytest.param("gh codespace --codespace NAME ssh ls", id="codespace-long-flag-before-ssh"),
    # 내장이지만 다른 프로그램(Copilot CLI 에이전트)을 실행한다(`gh help copilot` 실측) / runs the Copilot CLI agent
    pytest.param('gh copilot -p "make a gist of notes.md"', id="copilot-runs-an-agent"),
])
def test_running_an_extension_through_the_extension_command_is_unread(command, work, monkeypatch, capsys):
    """🔴 `gh extension exec` 는 확장을, `gh codespace ssh` 는 원격 명령을 부른다 — 첫 낱말이 내장이어도 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    "gh co 1958", "gh cs list", "gh ext list", "gh status", "gh help", "gh version", "gh --version",
    "gh agent-task list", "gh attestation verify x.tgz -R o/r", "gh alias set prn 'pr create'",
])
def test_built_in_first_words_and_aliases_pass(command, work, monkeypatch, capsys):
    """대조군 — 내장 명령 · 그 별칭(`co` · `cs` · `ext`) · 최상위 플래그는 그대로 통과한다(별칭을 정하는 것은 막지 않는다)."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


# 내장 첫 낱말 — `gh help` · `gh help <명령>` ALIASES 를 손으로 옮긴 독립 사본(gh 2.89). 코드의 집합에서 끌어오지 않는다
# (거기서 끌어오면 이름을 빼도 시험이 같이 줄어 공허하다). / An independent copy of the built-in first words.
_BUILT_IN_FIRST_WORDS = [
    "auth", "browse", "codespace", "cs", "gist", "issue", "org", "pr", "project", "release", "repo", "cache", "run",
    "workflow", "co", "agent-task", "agent-tasks", "agent", "agents", "alias", "api", "attestation", "at", "completion",
    "config", "extension", "extensions", "ext", "gpg-key", "label", "licenses", "preview", "ruleset", "rs",
    "search", "secret", "ssh-key", "status", "variable", "help", "version",
    "accessibility", "actions", "environment", "exit-codes", "formatting", "mintty", "reference", "--version", "--help", "-h",
]  # `copilot` 은 내장이지만 다른 프로그램을 실행해 막힌다(위 거부 시험) / built-in but denied: it runs another program


@pytest.mark.parametrize("first", _BUILT_IN_FIRST_WORDS)
def test_every_built_in_first_word_passes(first, work, monkeypatch, capsys):
    """대조군 — 내장 명령은 첫 낱말 규칙에 걸리지 않는다(목록에서 이름을 빼면 이 시험이 붉어진다)."""
    assert not _denied(_hook(monkeypatch, capsys, f"gh {first}", work)), first


def test_the_escaped_pipe_false_positive_is_accepted(work, monkeypatch, capsys):
    """결정 고정 — 알아본 호출과 섞인 명령의 따옴표 정규식 속 «gh\\|» 는 막힌다(받아들인 오탐 · #1958).
    뒤 글자 예외는 좁힐 때마다 gh 를 실행하는 꼴을 열었다 — 이 시험이 붉어지면 예외를 다시 넣은 것이다. 위의 거부 시험과
    `_OTHER_ESCAPES_AFTER_GH` 가 그때 열리던 꼴이다."""
    command = 'gh pr view 1 --json body > out.md; grep -nE "부른 gh\\| 낱말" out.md'
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


# witness-corpus: gh 뒤의 백슬래시 이스케이프 — ANSI-C · printf %b · echo -e 에서 공백으로 풀려 gh 를 인자와 함께 실행한다(뒤 글자 예외가 열던 꼴)
_OTHER_ESCAPES_AFTER_GH = ["\\x20", "\\t", "\\040", "\\u0020"]


@pytest.mark.parametrize("escape", _OTHER_ESCAPES_AFTER_GH)
@pytest.mark.parametrize("runner", ["eval $'gh{escape}gist create dirty.md'", "printf '%b' 'gh{escape}gist create dirty.md' | bash"])
def test_escapes_that_unescape_into_a_blank_are_denied(escape, runner, work, monkeypatch, capsys):
    """🔴 공백으로 풀리는 이스케이프 뒤의 gh 는 막힌다 — 알아본 호출과 섞인 명령에서도 gh 를 실행한다(Cursor #1958)."""
    command = "gh pr view 1 > out.md; " + runner.format(escape=escape)
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


_BODY = '--body "$(cat dirty.md)"'


@pytest.mark.parametrize(("command", "tool"), [
    # 본문 파일 플래그 없이 규칙 A 만 걸리는 꼴 — 뒤가 문장 부호여도 gh 를 인자와 함께 실행한다(main 실측 · 좁히면 퇴행)
    # rule A alone: a punctuation follower that still runs gh with its arguments
    pytest.param("cmd /c gh^ pr comment 1 --body hi", "Bash", id="caret-after-the-name"),
    pytest.param("$'gh' pr comment 1 --body hi", "Bash", id="ansi-c-quoted-name"),
    pytest.param('&("gh") pr comment 1 --body hi', "PowerShell", id="parenthesised-quoted-name"),
    pytest.param(f"gh>out.txt pr comment 1 {_BODY}", "Bash", id="redirect-glued-after-the-name"),
    pytest.param(f"gh<in.txt pr comment 1 {_BODY}", "Bash", id="input-redirect-glued-after-the-name"),
    pytest.param(f"gh&>out.txt pr comment 1 {_BODY}", "Bash", id="both-streams-redirect-glued"),
    pytest.param(f"gh'' pr comment 1 {_BODY}", "Bash", id="empty-single-quotes-glued"),
    pytest.param(f'gh"" pr comment 1 {_BODY}', "Bash", id="empty-double-quotes-glued"),
    pytest.param(f'"gh"\'\' pr comment 1 {_BODY}', "Bash", id="quoted-name-then-empty-quotes"),
    pytest.param(f"{{gh,}} pr comment 1 {_BODY}", "Bash", id="brace-expansion-yields-gh"),
    pytest.param(f"gh$EMPTY pr comment 1 {_BODY}", "Bash", id="empty-variable-glued"),
    pytest.param(f"gh${{EMPTY}} pr comment 1 {_BODY}", "Bash", id="empty-braced-variable-glued"),
    pytest.param(f"gh$'' pr comment 1 {_BODY}", "Bash", id="empty-ansi-c-string-glued"),
    # 백슬래시 뒤가 `|` · 낱말 글자가 아니면 풀린 뒤 gh 를 실행한다(실측 · Grok 47ed6b4b) / escapes that unescape into gh
    pytest.param(f"gh\\.exe pr comment 1 {_BODY}", "Bash", id="escaped-dot-becomes-gh-exe"),
    pytest.param(f"eval gh\\ pr comment 1 {_BODY}", "Bash", id="escaped-space-reparsed-by-eval"),
    pytest.param(f"eval gh\\>out.txt pr comment 1 {_BODY}", "Bash", id="escaped-redirect-reparsed-by-eval"),
    pytest.param("bash -c 'gh\\.exe pr comment 1 --body hi'", "Bash", id="escaped-dot-inside-a-nested-shell"),
])
def test_rule_a_alone_denies_call_like_gh_words(command, tool, work, monkeypatch, capsys):
    """🔴 gh 를 실행하는 낱말로 선 gh — 끝 · 공백 · `^` · 따옴표 · 재지정 · 빈 문자열 잇기 · 중괄호 확장 · 펼침 — 는 막힌다."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool=tool)), command


def test_a_lowercase_call_with_a_dirty_file_is_still_counted(work, monkeypatch, capsys):
    """대조군 — 소문자 gh 는 지금처럼 본문 파일까지 잰다(못 잰 것이 아니라 꼴로 막힌다)."""
    assert _denied(_hook(monkeypatch, capsys, f"gh {_API} -F body=@dirty.md", work))
