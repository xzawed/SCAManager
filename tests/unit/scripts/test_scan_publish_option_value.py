"""게시 전 검사 — 값으로 쓰인 `--` 와 묶인 짧은 플래그 뒤의 본문 파일을 잰다.
Publish scan: a body file after a `--` that is a flag value, and after a clustered write flag, is measured.

pflag 는 값을 받는 플래그의 다음 낱말이 `--` 여도 그것을 값으로 먹고, 그 뒤 플래그를 그대로 읽는다.
묶인 `-iF` 는 `-i` 와 `-F` 다. 둘 다 파일을 게시하는데 검사가 그 파일을 읽지 않으면 통과한다.
"""
import pytest

from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(("command", "tool"), [
    pytest.param("gh issue create -t -- -F dirty.md", "Bash", id="title-dashdash-then-body-file"),
    pytest.param("gh pr create --title -- --body-file dirty.md", "Bash", id="long-title-dashdash"),
    pytest.param("gh pr create -dt -- -F dirty.md", "Bash", id="clustered-draft-title"),
    pytest.param("gh pr create -dl -- -F dirty.md", "Bash", id="clustered-draft-label"),
    pytest.param("gh pr create -a -- -F dirty.md", "Bash", id="assignee-dashdash"),
    pytest.param("gh issue create -l -- -F dirty.md", "Bash", id="label-dashdash"),
    pytest.param("gh issue create --assignee -- -F dirty.md", "Bash", id="long-assignee-dashdash"),
    pytest.param("gh issue create -R -- -F dirty.md", "Bash", id="repo-dashdash"),
    pytest.param("gh release create v1 -dt -- -F dirty.md", "Bash", id="release-clustered-title"),
    pytest.param("gh gist edit abc123 -d -- -a dirty.md", "Bash", id="gist-desc-dashdash-then-add"),
    pytest.param("gh api -t -- --input dirty.md repos/o/r/issues", "Bash", id="api-template-dashdash-then-input"),
    pytest.param("gh api -X -- repos/o/r/issues --input dirty.md", "Bash", id="api-method-dashdash-then-input"),
    pytest.param("gh api -H -- --input dirty.md repos/o/r/issues", "Bash", id="api-header-dashdash-then-input"),
    pytest.param("gh api --template -- --input dirty.md repos/o/r/issues", "Bash", id="api-long-template"),
    pytest.param("gh api -iF 'body=@dirty.md' repos/o/r/issues/1/comments", "Bash", id="api-clustered-include-field"),
    pytest.param("gh api graphql -iF 'query=@dirty.md'", "Bash", id="api-graphql-clustered-field"),
    pytest.param("gh pr create -dt -- -F dirty.md", "PowerShell", id="powershell-clustered-title"),
])
def test_a_body_file_after_a_value_dashdash_or_a_cluster_is_denied(command, tool, work, monkeypatch, capsys):
    """🔴 값인 `--` 뒤의 본문 파일 · 묶인 `-iF` 의 파일에 꼴이 있으면 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, work, tool=tool)), command


@pytest.mark.parametrize("command", [
    pytest.param("gh issue create -t -- -F clean.md", id="clean-file-after-a-value-dashdash"),
    pytest.param("gh api -iF 'body=@clean.md' repos/o/r/issues/1/comments", id="clean-file-behind-clustered-field"),
    pytest.param("gh pr create -d -- -F dirty.md", id="boolean-draft-then-real-end-of-options"),
    pytest.param("gh pr create -- -F dirty.md", id="real-end-of-options-before-a-flag-shaped-word"),
    pytest.param("gh pr create -t title -- -F dirty.md", id="dashdash-after-a-real-title"),
    pytest.param("gh api -i -- --input dirty.md repos/o/r/issues", id="boolean-include-then-real-end"),
])
def test_clean_files_and_a_real_end_of_options_pass(command, work, monkeypatch, capsys):
    """대조군 — 깨끗한 파일은 통과하고, 불 플래그 뒤의 `--` 는 여전히 옵션 끝이라 그 뒤 `-F` 는 파일이 아니다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command
