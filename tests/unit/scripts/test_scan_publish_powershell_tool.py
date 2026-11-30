"""게시 전 검사 — PowerShell 도구의 gh 는 통째로 막는다 (원장 #1963 결정 5).
Publish scan: any gh word in a PowerShell-tool command is refused; gh is called from the Bash tool.

PowerShell 의 인자 전달을 흉내 내는 모델은 적대 패스 3회마다 새 꼴(따옴표 조각 · 5.1 의 다시 나누기 · 백틱 · here-string ·
멤버 접근 …)에 깨졌다. 이 검사는 PowerShell 을 재지 않고, gh 낱말이 든 PowerShell 명령은 읽기까지 모두 막는다.
"""
import pytest

import scripts.scan_publish as scan
from tests.unit.scripts.test_scan_publish import _PLANTED, _denied, _hook, _reason


@pytest.fixture
def work(tmp_path):
    (tmp_path / "clean.md").write_text("clean body\n", encoding="utf-8")
    (tmp_path / "dirty.md").write_text(_PLANTED["github-token"] + "\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("command", [
    pytest.param("gh pr view 1 --json title", id="read"),
    pytest.param("gh pr comment 1 --body-file clean.md", id="clean-publish"),
    pytest.param("gh pr comment 1 --body-file dirty.md", id="dirty-publish"),
    pytest.param("& gh pr comment 1 --body-file clean.md", id="call-operator"),
    pytest.param("GH api user", id="upper-case-name"),
    pytest.param('Write-Output "use gh pr view"', id="gh-only-in-text"),
    # 앞선 PowerShell 모델을 깬 꼴의 표본 — 통째로 막으니 모두 막힌다(상세는 #1965 · 작성자 메모)
    pytest.param('gh api repos/o/r/issues/1/comments -F body="@./dirty.md"', id="quoted-field-file"),
    pytest.param("gh pr comment 1 @'\n--body-file\n'@ dirty.md", id="here-string"),
    pytest.param("gh issue comment 1 <#c#>-F dirty.md", id="block-comment"),
    pytest.param("gh api repos/o/r/issues -H 'x:a\"b' 'c\" -X POST -F body=@dirty.md'", id="windows-powershell-resplit"),
])
def test_any_gh_word_in_a_powershell_command_is_refused(command, work, monkeypatch, capsys):
    """🔴 PowerShell 도구에서 gh 낱말이 든 명령은 읽기 · 깨끗한 본문까지 막고, Bash 도구로 부르라고 알린다."""
    result = _hook(monkeypatch, capsys, command, work, tool="PowerShell")
    assert _denied(result) and "Bash 도구로 부른다" in _reason(result), result


def test_the_judgement_names_the_powershell_refusal(work):
    """함수 계약 — 판정은 PowerShell 을 재지 않는다: 꼴을 세지 않고 그 사유 하나만 낸다."""
    assert scan.judge_command("gh pr comment 1 --body-file dirty.md", str(work), "powershell") == ({}, [scan._POWERSHELL_GH])


@pytest.mark.parametrize("command", [
    pytest.param("git status --short", id="git"),
    pytest.param("Get-ChildItem -Path . -Filter *.md", id="cmdlet"),
    pytest.param("Write-Output 'no publishing here'", id="text"),
])
def test_powershell_commands_without_gh_pass(command, work, monkeypatch, capsys):
    """대조군 — gh 낱말이 없는 PowerShell 명령은 게시가 아니다."""
    assert _hook(monkeypatch, capsys, command, work, tool="PowerShell") is None


def test_the_same_publish_from_bash_is_still_measured(work, monkeypatch, capsys):
    """대조군 — 같은 게시를 Bash 도구로 부르면 본문을 잰다(깨끗하면 통과 · 꼴이면 개수로 막힘)."""
    assert _hook(monkeypatch, capsys, "gh pr comment 1 --body-file clean.md", work) is None
    result = _hook(monkeypatch, capsys, "gh pr comment 1 --body-file dirty.md", work)
    assert _denied(result) and "github-token 1" in _reason(result), result
