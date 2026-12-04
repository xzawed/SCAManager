"""MCP 서버 등록 · 사용자 범위 Claude 설정(`~/.claude.json`) 변경은 사용자 `!` 몫 (원장 #1963 N04 P2-41 · 12-04 결정).
MCP server registration and edits of the user-scope Claude settings file are the user's to run with `!`.

`claude mcp add|remove …` 는 이 PC 의 모든 프로젝트가 쓰는 운영 접속 채널을 바꾼다 — 운영 접근 훅이 셸 명령(래퍼 · `.cmd` 안까지)을,
편집 훅이 파일 도구의 쓰기를 막는다. 읽기(`claude mcp list` · `cat` · `jq`)는 결정 범위 밖이라 통과한다.
"""
import importlib.util
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_CRED = _load("block_credential_dump_for_user_config_tests", _ROOT / ".claude" / "hooks" / "block_credential_dump.py")
_EDIT = _load("check_edit_allowed_for_user_config_tests", _ROOT / ".claude" / "hooks" / "check_edit_allowed.py")

_CHANGES = [
    ("claude mcp add railway -s user -- cmd /c railway mcp", "bash"),
    ("claude mcp remove railway -s user", "bash"),
    ("MSYS_NO_PATHCONV=1 claude mcp add railway -s user -- cmd /c railway mcp", "bash"),
    ("claude mcp add-from-claude-desktop", "bash"),
    ("claude mcp reset-project-choices", "bash"),
    ("bash -c \"claude mcp remove railway -s user\"", "bash"),
    ("claude.cmd mcp add-json x '{}'", "powershell"),
    # Cursor #1987 — 전역 옵션 값이 동사 자리를 밀어내도 / a global option value before the subcommand
    ("claude --model haiku mcp add railway -- cmd /c railway mcp", "bash"),
    ("claude --debug api config set -g theme dark", "bash"),
    ("python3.12 -c \"open('C:/Users/x/.claude.json', 'w').write('{}')\"", "bash"),
    ("cmd /c claude mcp remove railway", "powershell"),
    ("echo '{}' > ~/.claude.json", "bash"),
    ("sed -i 's/a/b/' ~/.claude.json", "bash"),
    ("cp backup.json \"$HOME/.claude.json\"", "bash"),
    ("jq '.x=1' ~/.claude.json > /tmp/c.json && mv /tmp/c.json ~/.claude.json", "bash"),
    ("python -c \"import os; open(os.path.expanduser('~/.claude.json'), 'w')\"", "bash"),
    ("Set-Content -Path $HOME\\.claude.json -Value '{}'", "powershell"),
]


@pytest.mark.parametrize("command,shell", _CHANGES)
def test_registration_change_is_users(command, shell):
    """MCP 등록 · ~/.claude.json 쓰기는 막는다(사용자 `!` 로)."""
    reason = _CRED.decide_production_access(command, shell=shell)
    assert reason, f"사용자 몫 설정 변경이 통과했다: {command!r}"


_READS = [
    ("claude mcp list", "bash"),
    ("claude mcp get railway", "bash"),
    ("claude --version", "bash"),
    ("claude --model haiku mcp list", "bash"),
    ("claude -p \"mcp add 를 설명해줘\"", "bash"),
    ("jq '.mcpServers | keys' ~/.claude.json", "bash"),
    ("cat ~/.claude.json | jq '.mcpServers | keys'", "bash"),
    ("test -f ~/.claude.json", "bash"),
    ("Get-Content $HOME\\.claude.json | ConvertFrom-Json", "powershell"),
    ("git commit -m \"docs: ~/.claude.json 바꾸기는 사용자 몫\"", "bash"),
]


@pytest.mark.parametrize("command,shell", _READS)
def test_reads_and_mentions_pass(command, shell):
    """읽기 · 글 속 언급은 통과한다(결정 범위 밖 — 과잉 차단 대조군)."""
    assert _CRED.decide_production_access(command, shell=shell) is None, command


# witness-corpus: 읽기 목록에도 등록 동사에도 없는 파일 쓰기 명령 — 경로 인자로 사용자 설정 파일을 받으면 막혀야 한다
_OTHER_WRITERS = ["install", "rsync", "tee"]


@pytest.mark.parametrize("head", _OTHER_WRITERS)
def test_other_writer_heads_are_denied(head):
    """목록에 없는 쓰기 명령도 ~/.claude.json 을 경로 인자로 받으면 막는다 — 읽기 목록 밖은 쓰기로 본다."""
    assert _CRED.decide_production_access(f"{head} backup.json ~/.claude.json", shell="bash"), head


@pytest.mark.parametrize("path", ["C:/Users/someone/.claude.json", "C:\\Users\\someone\\.claude.json",
                                  "/home/someone/.claude.json"])
@pytest.mark.parametrize("tool", ["Write", "Edit", "MultiEdit"])
def test_file_tool_edit_is_denied(tool, path):
    """파일 도구로 ~/.claude.json 을 쓰면 테스트 환경이어도 막는다."""
    out = _EDIT.decide({"tool_name": tool, "tool_input": {"file_path": path}})
    assert out and out["hookSpecificOutput"]["permissionDecision"] == "deny", (tool, path)
    assert "`! " in out["hookSpecificOutput"]["permissionDecisionReason"]  # 사용자 `!` 실행 안내 / the `!` guidance


@pytest.mark.parametrize("path", ["D:/Source/x/settings.claude.json", "D:/Source/x/.claude/settings.json",
                                  "D:/Source/x/notes/claude.json"])
def test_other_files_pass(path):
    """이름이 비슷한 다른 파일은 통과한다(대조군)."""
    assert _EDIT.decide({"tool_name": "Edit", "tool_input": {"file_path": path}}) is None, path
