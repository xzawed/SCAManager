"""게시 전 검사 — release 첨부 파일과 파일 인자 없는 gist(stdin)를 잰다 (원장 #1940 M03 «알아본 호출의 파일 측정 빈틈» — 상세는 작성자 메모).
Publish scan: release asset files and a file-less gist (which reads stdin) are measured.

알아본 gh 호출이 위치 인자로 받는 파일 중 gist 파일만 쟀다. `gh release upload <태그> <파일>…` · `gh release create <태그>
<파일>…` 의 첨부 파일은 재지 않았고, 파일 인자 없는 `gh gist create` 가 stdin 을 게시한다는 것도 몰랐다. 이제 release 의
태그 뒤 위치 인자(`파일#표시 이름` 꼴 포함)를 본문 파일처럼 재고, 파일 인자 없는 gist 는 stdin 으로 재 — 파이프처럼 출처를
모르는 stdin 은 못 잰 것이다.
"""
import pytest

from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    (tmp_path / "-dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    (tmp_path / "-clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "-cF.md").write_text("clean body\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("command", [
    # 묶은 짧은 플래그 — pflag 는 F 앞 글자를 불 플래그로, F 를 본문 파일 플래그로 읽는다 / clustered shorthand flags
    pytest.param("gh pr create -dF dirty.md -t x", id="draft-and-body-file"),
    pytest.param("gh pr create -t x -dFdirty.md", id="draft-and-glued-body-file"),
    pytest.param("gh issue comment 1 -eF dirty.md", id="editor-and-body-file"),
    pytest.param("gh release create v9 -dF dirty.md", id="draft-and-notes-file"),
    # `--` 뒤는 `-` 로 시작해도 위치 인자다 / after `--` a leading dash is still a positional
    pytest.param("gh release upload v9 -- -dirty.md", id="asset-after-end-of-options"),
    pytest.param("gh gist create -- -dirty.md", id="gist-file-after-end-of-options"),
])
def test_a_body_file_behind_a_cluster_or_end_of_options_is_measured(command, work, monkeypatch, capsys):
    """🔴 묶은 짧은 플래그 · `--` 뒤 파일 이름의 본문 파일도 잰다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param("gh pr create -t x --template dirty.md", id="pr-template-file"),
    pytest.param("gh pr create -t x -T dirty.md", id="pr-template-short-flag"),
    pytest.param("gh issue create -t x --template dirty.md", id="issue-template-file"),
    pytest.param("gh pr create --recover dirty.md", id="pr-recover-file"),
])
def test_a_create_flag_that_reads_a_file_is_measured(command, work, monkeypatch, capsys):
    """🔴 pr · issue create 가 파일을 읽어 게시할 글로 쓰는 플래그(템플릿 · 복구)도 잰다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


# witness-corpus: 파일을 읽어 게시하는 다른 create 플래그(템플릿 · 복구 목록 밖) — 본문 파일 규칙이 맡는지 잰다
_OTHER_CREATE_FILE_FLAGS = ["--body-file", "-F"]


@pytest.mark.parametrize("flag", _OTHER_CREATE_FILE_FLAGS)
def test_other_create_file_flags_are_measured_by_the_body_file_rule(flag, work, monkeypatch, capsys):
    """🔴 목록 밖의 파일 플래그(본문 파일)는 본문 파일 규칙이 잰다."""
    assert _denied(_hook(monkeypatch, capsys, f"gh issue create -t x {flag} dirty.md", work))


@pytest.mark.parametrize("flag", ["--template", "--recover"])
def test_a_template_or_recover_flag_outside_the_call_is_unread(flag, work, monkeypatch, capsys):
    """🔴 알아본 호출 밖(함수가 `"$@"` 로 넘겨받는 인자)의 템플릿 · 복구 플래그도 호출 밖 본문 파일 플래그로 막는다."""
    command = f'f() {{ gh api user "$@"; }}; f {flag} dirty.md'
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param("gh pr create -t x --template clean.md", id="clean-template-file"),
    pytest.param("gh repo create demo --template owner/base --public", id="repo-template-is-not-a-file"),
])
def test_clean_templates_and_other_template_flags_pass(command, work, monkeypatch, capsys):
    """대조군 — 깨끗한 템플릿 파일과 pr · issue 밖의 `--template`(저장소 템플릿)은 그대로다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize(("command", "tool"), [
    # 묶은 짧은 플래그의 T(템플릿) — Cursor #1957 · 실측 / a clustered T (template)
    pytest.param("gh pr create -t x -dT dirty.md", "Bash", id="draft-and-template"),
    pytest.param("gh pr create -t x -dTdirty.md", "Bash", id="draft-and-glued-template"),
    pytest.param("gh issue create -t x -eT dirty.md", "Bash", id="editor-and-template"),
    # 함수 · 스크립트가 넘겨받은 인자(위치 매개변수) — Cursor #1957 · 실측 / arguments forwarded by a function
    pytest.param('f() { gh release upload "$@"; }; f v9 dirty.md', "Bash", id="function-forwards-release-assets"),
    pytest.param('f() { gh release create "$@"; }; f v9 dirty.md --notes x', "Bash", id="function-forwards-release-create"),
    pytest.param('f() { gh pr create -t x "$1"; }; f --body-file=dirty.md', "Bash", id="function-forwards-one-argument"),
    pytest.param("function f { gh release upload @args }; f v9 dirty.md", "PowerShell", id="powershell-splats-args"),
    # 다른 규칙이 대신 막지 않는 꼴 — 위치 매개변수 갈래(번호 · 중괄호 번호 · PowerShell args)마다 그것만 잡는다(뮤턴트 실측)
    # shapes no other rule catches, one per branch of the positional pattern
    pytest.param('f() { gh release upload $1; }; f "v9 dirty.md"', "Bash", id="unquoted-numbered-parameter-splits"),
    pytest.param('f() { gh release upload ${1}; }; f "v9 dirty.md"', "Bash", id="braced-numbered-parameter"),
    pytest.param("function f { gh release @args }; f upload v9 dirty.md", "PowerShell", id="powershell-args-as-the-action"),
])
def test_clustered_templates_and_forwarded_arguments_are_not_passed(command, tool, work, monkeypatch, capsys):
    """🔴 묶은 T 의 템플릿 파일과, 위치 매개변수로 넘겨받은 gh 인자는 막힌다."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool=tool)), command


@pytest.mark.parametrize(("command", "tool"), [
    # 무리 낱말과 동작 사이의 저장소 플래그 — 무리의 상속 플래그라 gh 가 받는다(`gh release -R o/r upload --help` 실측)
    # the repo flag between the group and the action: an inherited flag gh accepts there
    pytest.param("gh release -R o/r upload v9 dirty.md", "Bash", id="repo-before-release-upload"),
    pytest.param("gh release --repo=o/r upload v9 dirty.md", "Bash", id="repo-equals-before-release-upload"),
    pytest.param("gh release -Ro/r create v9 dirty.md --notes x", "Bash", id="glued-repo-before-release-create"),
    pytest.param("gh pr -R o/r create -t x -T dirty.md", "Bash", id="repo-before-pr-create-template"),
    pytest.param("gh issue --repo o/r create -t x --template dirty.md", "Bash", id="repo-before-issue-create-template"),
    # 넘겨받은 인자의 연산자 꼴 · `set --` 뒤 글 속의 위치 매개변수 · 앞 명령의 마지막 인자(`$_`) · PowerShell 의 대소문자 ·
    # 파이프라인 입력 — 실측으로 통과하던 꼴 / forwarded arguments in every spelling that passed when measured
    pytest.param('f() { gh release upload "${@:1}"; }; f v9 dirty.md', "Bash", id="sliced-all-parameters"),
    pytest.param("f() { gh release upload ${*:1}; }; f v9 dirty.md", "Bash", id="sliced-star-parameters"),
    pytest.param('f() { gh release upload "${!#}"; }; f "v9 dirty.md"', "Bash", id="indirect-last-parameter"),
    pytest.param('set -- "$(cat dirty.md)"; gh pr comment 1 --body "x $1"', "Bash", id="set-then-parameter-in-text"),
    pytest.param('set -- "$(cat dirty.md)"; gh pr comment 1 --body-file - <<EOF\n$1\nEOF', "Bash",
                 id="set-then-parameter-in-unquoted-heredoc"),
    pytest.param('ls "v9 dirty.md" 2>/dev/null; gh release upload $_', "Bash", id="previous-last-argument"),
    pytest.param("function f { gh release @ARGS }; f upload v9 dirty.md", "PowerShell", id="powershell-args-any-case"),
    pytest.param("function f { gh release $input }; 'upload', 'v9', 'dirty.md' | f", "PowerShell",
                 id="powershell-pipeline-input"),
    # 갈래마다 그것만 잡는 꼴 — 별표 · 큰따옴표 안 작은따옴표 · heredoc 안 작은따옴표 · PowerShell 중괄호 · 범위 접두사 ·
    # 파이프라인 현재 값 / one shape per branch of the scan
    pytest.param("f() { gh release upload $*; }; f v9 dirty.md", "Bash", id="star-parameters"),
    pytest.param('ls "v9 dirty.md" 2>/dev/null; gh release upload ${_}', "Bash", id="braced-previous-last-argument"),
    pytest.param('set -- x; gh pr comment 1 --body "it\'s $1"', "Bash", id="apostrophe-inside-double-quotes"),
    pytest.param("set -- x; gh pr comment 1 --body-file - <<EOF\n'$1'\nEOF", "Bash", id="quotes-are-literal-in-a-heredoc"),
    pytest.param("function f { gh release ${args} }; f upload v9 dirty.md", "PowerShell", id="powershell-braced-args"),
    pytest.param("function f { gh release $local:args }; f upload v9 dirty.md", "PowerShell",
                 id="powershell-scoped-args"),
    pytest.param(",('upload', 'v9', 'dirty.md') | ForEach-Object { gh release $_ }", "PowerShell",
                 id="powershell-current-pipeline-item"),
    pytest.param(",('upload', 'v9', 'dirty.md') | ForEach-Object { gh release $PSItem }", "PowerShell",
                 id="powershell-psitem"),
])
def test_repo_flags_before_the_action_and_forwarded_parameters_are_not_passed(command, tool, work, monkeypatch, capsys):
    """🔴 동작 앞 저장소 플래그 뒤의 파일과, 어떤 꼴로든 넘겨받은 인자를 펼치는 gh 호출은 막힌다."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool=tool)), command


@pytest.mark.parametrize("command", [
    # create 의 내장 별칭 `new`(`gh help pr create` 의 ALIASES 실측 · Cursor Bugbot #1957) / the built-in `new` alias
    pytest.param("gh pr new -t x -T dirty.md", id="pr-new-template"),
    pytest.param("gh issue new -t x --template dirty.md", id="issue-new-template"),
    pytest.param("gh pr new --recover dirty.md", id="pr-new-recover"),
    pytest.param("gh gist new dirty.md", id="gist-new-file"),
    pytest.param("gh release new v9 dirty.md --notes x", id="release-new-asset"),
    pytest.param("gh pr --repo o/r new -t x -T dirty.md", id="repo-flag-then-alias"),
])
def test_files_given_to_a_create_alias_are_measured(command, work, monkeypatch, capsys):
    """🔴 별칭(`new`)으로 부른 create 의 템플릿 · 복구 · gist 파일 · 첨부도 create 처럼 잰다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


# witness-corpus: 별칭 목록 밖의 동작 — 위치 인자에 파일 이름이 와도 create 로 읽지 않는다
_NOT_CREATE_ALIASES = ["view", "delete"]


@pytest.mark.parametrize("action", _NOT_CREATE_ALIASES)
def test_other_actions_are_not_read_as_create(action, work, monkeypatch, capsys):
    """대조군 — 별칭이 아닌 동작의 위치 인자(gist 번호 자리)는 게시될 파일이 아니다."""
    assert not _denied(_hook(monkeypatch, capsys, f"gh gist {action} dirty.md", work))


@pytest.mark.parametrize("command", ["gh gist new clean.md", "gh release new v9 clean.md --notes x"])
def test_clean_files_given_to_a_create_alias_pass(command, work, monkeypatch, capsys):
    """대조군 — 별칭으로 부른 create 의 깨끗한 파일은 그대로 통과한다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize(("command", "tool"), [
    pytest.param("gh release -R o/r upload v9 clean.md", "Bash", id="repo-before-the-action-with-a-clean-asset"),
    pytest.param("gh pr -R o/r view 1", "Bash", id="repo-before-a-read-only-action"),
    # 작은따옴표 · 이스케이프 · 따옴표 친 heredoc 안의 위치 매개변수는 글자다 / literal parameters
    pytest.param("gh pr comment 1 --body 'x $1'", "Bash", id="single-quoted-parameter-is-literal"),
    pytest.param('gh pr comment 1 --body "x \\$1"', "Bash", id="escaped-parameter-is-literal"),
    pytest.param("gh pr comment 1 --body-file - <<'EOF'\n$1\nEOF", "Bash", id="quoted-heredoc-parameter-is-literal"),
    pytest.param("gh pr comment 1 --body-file - <<EOF\n\\$1\nEOF", "Bash", id="escaped-heredoc-parameter-is-literal"),
    # `_` 로 시작하는 이름 · args 로 시작하는 이름은 넘겨받은 인자가 아니다 / names that only start like one
    pytest.param('_x=1; gh pr comment 1 --body "$_x"', "Bash", id="a-name-starting-with-underscore"),
    pytest.param("gh pr view $argsList", "PowerShell", id="a-name-starting-with-args"),
    pytest.param("gh pr list --search '$args'", "PowerShell", id="powershell-single-quoted-args-is-literal"),
    pytest.param('gh pr list --search "`$args"', "PowerShell", id="powershell-backtick-escaped-args-is-literal"),
])
def test_clean_repo_flags_and_literal_parameters_pass(command, tool, work, monkeypatch, capsys):
    """대조군 — 깨끗한 첨부 · 읽기 호출의 동작 앞 저장소 플래그와, 펼쳐지지 않는 위치 매개변수 글자는 그대로다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work, tool=tool)), command


# witness-corpus: 위치 매개변수처럼 보이지만 넘겨받은 인자가 아닌 특수 매개변수 — 인자 수 · 프로세스 번호(뒤 글자 포함) ·
# 중괄호 인자 수 · 첫 인자의 길이
_NOT_FORWARDED_ARGUMENTS = ["$#", "$$", "$$1", "${#}", "${#1}"]


@pytest.mark.parametrize("special", _NOT_FORWARDED_ARGUMENTS)
def test_special_parameters_are_not_forwarded_arguments(special, work, monkeypatch, capsys):
    """대조군 — 인자 수 · 프로세스 번호는 넘겨받은 인자가 아니다(읽기 호출 — 넘겨받은 인자 규칙은 읽기 지름길보다 먼저 돈다)."""
    command = f'gh pr list --search "{special}"'
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param("gh pr create -t x -dT clean.md", id="clean-template-behind-a-cluster"),
    pytest.param('L=bug; gh pr list --search "label:$L"', id="a-named-variable-is-not-a-forwarded-argument"),
])
def test_clean_clusters_and_named_variables_pass(command, work, monkeypatch, capsys):
    """대조군 — 깨끗한 템플릿과, 위치 매개변수가 아닌 이름 붙은 변수는 그대로다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param("gh pr create -dF clean.md -t x", id="clean-body-file-behind-a-cluster"),
    pytest.param("gh release upload v9 -- -clean.md", id="clean-asset-after-end-of-options"),
    pytest.param("gh pr create -t x -dFclean.md", id="clean-glued-body-file-behind-a-cluster"),
    # `--` 뒤의 F 품은 이름은 플래그 묶음이 아니라 파일이다 / after `--` a name holding F is a file, not a cluster
    pytest.param("gh release upload v9 -- -cF.md", id="cluster-like-name-after-end-of-options"),
])
def test_clean_files_behind_a_cluster_or_end_of_options_pass(command, work, monkeypatch, capsys):
    """대조군 — 깨끗한 파일이면 통과한다(묶음을 풀어도 오탐이 아니다)."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param("gh release upload v9 dirty.md", id="upload-an-asset"),
    pytest.param("gh release upload v9 clean.md dirty.md --clobber", id="upload-a-second-asset"),
    pytest.param("gh release upload v9 'dirty.md#Release notes'", id="asset-with-a-display-label"),
    pytest.param("gh release create v9 dirty.md --notes x", id="create-with-an-asset"),
    pytest.param("gh release create v9 --notes x dirty.md", id="asset-after-a-value-flag"),
    pytest.param("gh release create v9 -t Title -n x dirty.md", id="asset-after-short-value-flags"),
    pytest.param("cat dirty.md | gh gist create", id="gist-reads-piped-stdin"),
    pytest.param("gh gist create < dirty.md", id="gist-reads-redirected-stdin"),
    pytest.param("gh gist create -d note < dirty.md", id="gist-with-a-description-reads-stdin"),
])
def test_a_secret_in_an_asset_or_stdin_gist_is_not_passed(command, work, monkeypatch, capsys):
    """🔴 release 첨부 파일 · stdin 을 게시하는 gist 의 비밀값은 막힌다(재거나 못 잰 것으로)."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


# witness-corpus: 값을 받지 않는 release 불 플래그 — 뒤 낱말을 값으로 삼키면 첨부 파일을 놓친다
_RELEASE_BOOLEAN_FLAGS = ["--draft", "--clobber", "--prerelease"]


@pytest.mark.parametrize("boolean_flag", _RELEASE_BOOLEAN_FLAGS)
def test_a_boolean_flag_does_not_swallow_the_next_asset(boolean_flag, work, monkeypatch, capsys):
    """🔴 불 플래그 뒤의 낱말은 값이 아니라 첨부 파일이다 — 그 파일을 잰다."""
    action = "upload" if boolean_flag == "--clobber" else "create"
    command = f"gh release {action} v9 {boolean_flag} dirty.md"
    assert _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param("gh gist create clean.md 2>/dev/null", id="glued-redirection-after-a-file"),
    pytest.param("gh gist create clean.md {err}>/dev/null", id="named-fd-redirection"),
    pytest.param("gh gist create - < clean.md", id="explicit-stdin-from-a-redirect"),
    pytest.param("gh gist create clean.md > out.md", id="output-target-is-not-a-file-to-publish"),
    pytest.param("gh release upload v9 'clean.md#Release notes'", id="display-label-names-the-file-before-it"),
])
def test_redirections_are_not_positional_files(command, work, monkeypatch, capsys):
    """대조군 — 재지정 낱말과 그 대상은 gist 파일이 아니다(전에는 `<` 를 파일로 읽어 막았다)."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command


@pytest.mark.parametrize("command", [
    pytest.param("gh release upload v9 clean.md", id="clean-asset"),
    pytest.param("gh release create v9 --notes x", id="create-without-assets"),
    pytest.param("gh release create v9 clean.md --notes x --target main", id="clean-asset-with-flags"),
    pytest.param("gh gist create clean.md", id="gist-with-a-clean-file"),
    pytest.param("gh gist create < clean.md", id="gist-with-clean-stdin"),
    pytest.param("gh release view v9", id="read-only"),
])
def test_clean_assets_and_gists_are_unchanged(command, work, monkeypatch, capsys):
    """대조군 — 깨끗한 첨부 파일 · stdin 과 읽기는 통과한다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command
