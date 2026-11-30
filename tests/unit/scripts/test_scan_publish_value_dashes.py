"""게시 전 검사 — 값으로 쓴 `--` 와 묶은 짧은 플래그 (원장 #1963 N01 — 상세는 작성자 메모).
Publish scan: a `--` taken as a flag's value, and clustered shorthands in the read-only check.

pflag 는 값을 받는 플래그 바로 뒤의 `--` 를 그 값으로 먹는다 — 옵션 끝이 아니다. 묶은 짧은 플래그(`-iF`)는 앞 글자가 불 플래그면
뒤 글자가 플래그다.
"""
import pytest

import scripts.scan_publish as scan
from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook, _reason

_AMBIGUOUS = "옵션 끝인지"


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("command", [
    pytest.param("gh issue create -t -- -F dirty.md", id="short-value-flag"),
    pytest.param("gh issue create --title -- --body-file dirty.md", id="long-value-flag"),
    pytest.param("gh pr create -dt -- -F dirty.md", id="clustered-value-flag"),
    pytest.param("gh pr edit 1 -t -- --body-file dirty.md", id="pr-edit"),
    pytest.param("gh release edit v1 -t -- -F dirty.md", id="release-edit"),
    pytest.param("gh gist edit abc123 -d -- -a dirty.md", id="gist-edit-add"),
    pytest.param("gh api -t -- --input dirty.md repos/o/r/issues", id="api-input"),
    # 재지정 낱말은 argv 에서 빠진다 — 플래그와 `--` 사이에 끼어도 gh 에게는 맞붙어 있다
    pytest.param("gh pr create -t >/dev/null -- -F dirty.md", id="redirection-between"),
    pytest.param("gh issue create -t <clean.md -- --body-file dirty.md", id="input-redirection-between"),
    pytest.param("gh pr create -t 2> /dev/null -- -F dirty.md", id="separate-redirection-target"),
    pytest.param("gh pr create -t <<EOF -- -F dirty.md\nhi\nEOF", id="heredoc-between"),
    pytest.param("gh gist edit abc123 -d >/dev/null -- -a dirty.md", id="gist-edit-redirection-between"),
    # 재지정 대상은 한 낱말이다 — 대상이 연산자 꼴(`'>'`)이어도 다음 `--` 를 삼키지 않는다(Cursor #1966)
    pytest.param("gh pr create -t > '>' -- -F dirty.md", id="operator-looking-redirection-target"),
])
def test_a_double_dash_right_after_a_flag_is_not_taken_as_the_end_of_options(command, work, monkeypatch, capsys):
    """🔴 값을 받는 플래그 뒤의 `--` 는 그 값일 수 있다(pflag) — 뒤의 본문 파일 플래그가 살아 있으니 못 잰 것으로 막는다."""
    assert _denied(_hook(monkeypatch, capsys, command, work)), command
    _counts, unread = scan.judge_command(command, str(work), "bash")
    assert any(_AMBIGUOUS in note for note in unread), unread


# witness-corpus: 값이 붙은 플래그 낱말이지만 `=` 가 없어 이 검사가 붙은 값으로 알아보지 못하는 꼴(pflag 짧은 플래그의 붙은 값)
_ATTACHED_WITHOUT_EQUALS = ["-tTitle", "-Rowner/repo"]


@pytest.mark.parametrize("word", _ATTACHED_WITHOUT_EQUALS)
def test_an_attached_value_without_equals_is_still_ambiguous_by_decision(word):
    """결정(막는 쪽 오탐) — `-tTitle --` 의 `--` 는 실은 옵션 끝이지만, 불 플래그 묶음(`-dt`)과 글자로 가릴 수 없어 모호로 본다."""
    assert scan._ambiguous_end_of_options(["issue", "create", word, "--"])


@pytest.mark.parametrize("command", [
    pytest.param("gh api -iF 'body=@dirty.md' repos/o/r/issues/1/comments", id="boolean-then-field"),
    pytest.param("gh api -iF'body=@dirty.md' repos/o/r/issues/1/comments", id="attached-field"),
    pytest.param("gh api repos/o/r/issues/1/comments -iF 'body=@dirty.md'", id="field-after-endpoint"),
    pytest.param("gh api graphql -iF 'query=@dirty.md'", id="graphql-query-file"),
    pytest.param(f"gh api repos/o/r/issues/1/comments -ifbody={_PLANTED['github-token']}", id="raw-field-inline"),
])
def test_a_write_flag_inside_a_cluster_is_not_a_read(command, work, monkeypatch, capsys):
    """🔴 `-iF` · `-if` 는 `-i` 다음 쓰기 플래그다 — 읽기 지름길로 빠지지 않고 본문을 잰다."""
    result = _hook(monkeypatch, capsys, command, work)
    assert _denied(result) and "github-token 1" in _reason(result), result


@pytest.mark.parametrize(("words", "read_only"), [
    pytest.param(["api", "repos/o/r", "-iXPOST"], False, id="method-in-a-cluster"),
    pytest.param(["api", "repos/o/r", "-iX", "POST"], False, id="method-after-a-cluster"),
    pytest.param(["api", "repos/o/r", "-iXGET"], True, id="get-in-a-cluster"),
    pytest.param(["api", "repos/o/r", "-i"], True, id="boolean-alone"),
    pytest.param(["api", "repos/o/r", "-q.foo"], True, id="attached-jq-expression"),
])
def test_read_only_api_reads_clusters_like_pflag(words, read_only):
    """함수 계약 — api 의 읽기 판정은 묶은 짧은 플래그 안의 쓰기 · 메서드 플래그를 본다."""
    assert scan._is_read_only_gh(words) is read_only


@pytest.mark.parametrize("command", [
    pytest.param("gh issue create -t title -F clean.md", id="value-then-body-file"),
    pytest.param("gh issue create -R o/r -t x -- ", id="double-dash-after-a-value"),
    pytest.param("gh issue create --title=x -- ", id="double-dash-after-an-attached-value"),
    pytest.param("gh issue create -R o/r >/dev/null -- ", id="redirection-after-a-value"),
    pytest.param("gh issue create -t x -- --", id="double-dash-after-a-double-dash"),
    pytest.param("gh pr view 1 --web -- && gh pr comment 1 --body-file clean.md", id="read-call-beside-a-publish"),
    pytest.param("gh api -i repos/o/r/pulls", id="include-alone"),
    pytest.param("gh api repos/o/r/pulls --jq .title", id="jq-read"),
    pytest.param("gh pr view 1 -- 2", id="read-only-call-with-a-double-dash"),
])
def test_plain_forms_pass(command, work, monkeypatch, capsys):
    """대조군 — 값 뒤의 `--` · 읽기 호출 · 깨끗한 본문은 그대로 통과한다."""
    assert not _denied(_hook(monkeypatch, capsys, command, work)), command
