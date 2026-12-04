"""MCP 서버 등록 · 사용자 범위 Claude 설정(`~/.claude.json`) 변경과 내용 읽기는 사용자 `!` 몫
(원장 #1963 N04 P2-41 · N06 P2-85 · 12-04 결정).
MCP server registration, edits and content reads of the user-scope Claude settings file are the user's to run with `!`.

`claude mcp add|remove …` 는 이 PC 의 모든 프로젝트가 쓰는 운영 접속 채널을 바꾼다 — 운영 접근 훅이 셸 명령(래퍼 · `.cmd` 안까지)을,
편집 훅이 파일 도구의 쓰기를 막는다. 그 파일에는 MCP 서버의 env · 헤더 값이 실릴 수 있어 내용을 내는 읽기(cat · jq ·
`claude mcp get` · 파일 도구 Read)도 막는다. 있는지 · 크기 같은 메타데이터와 `claude mcp list` 는 통과한다.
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
    ("Set-Content -Path $HOME\\.claude.json* -Value '{}'", "powershell"),  # Grok a6ca80da — 와일드카드 쓰기
]


@pytest.mark.parametrize("command,shell", _CHANGES)
def test_registration_change_is_users(command, shell):
    """MCP 등록 · ~/.claude.json 쓰기는 막는다(사용자 `!` 로)."""
    reason = _CRED.decide_production_access(command, shell=shell)
    assert reason, f"사용자 몫 설정 변경이 통과했다: {command!r}"


_CONTENT_READS = [
    ("claude mcp get railway", "bash"),
    ("claude --model haiku mcp get railway", "bash"),
    ("jq '.mcpServers | keys' ~/.claude.json", "bash"),
    ("cat ~/.claude.json | jq '.mcpServers | keys'", "bash"),
    ("grep -c mcpServers ~/.claude.json", "bash"),
    ("more < ~/.claude.json", "bash"),
    ("python -c \"print(open('/home/x/.claude.json').read())\"", "bash"),
    ("Get-Content $HOME\\.claude.json | ConvertFrom-Json", "powershell"),
    ("Format-Hex $HOME\\.claude.json", "powershell"),
    ("[IO.File]::ReadAllText(\"$HOME/.claude.json\")", "powershell"),
    ("cmd /c type %USERPROFILE%\\.claude.json", "powershell"),
    # Claude Code 가 남기는 백업도 같은 내용이다 / the backups Claude Code keeps hold the same content
    ("cat ~/.claude.json.backup", "bash"),
    ("cat ~/.claude/backups/.claude.json.backup.1733000000000", "bash"),
    # Grok a6ca80da — 끝 와일드카드 · 메타데이터를 읽기로 넘기는 파이프 · 변수에 담은 .NET 호출
    ("cat ~/.claude.json*", "bash"),
    ("cat ~/.claude*", "bash"),
    ("Get-Content $HOME\\.claude.json*", "powershell"),
    ("Get-Item $HOME\\.claude.json | Get-Content", "powershell"),
    ("ls ~/.claude.json | xargs cat", "bash"),
    ("$p = \"$HOME\\.claude.json\"; [IO.File]::ReadAllText($p)", "powershell"),
    # Grok a6ca80da 재판정 — 변수에 담기 · 백업 와일드카드 · `./` 와일드카드 · ForEach-Object 블록
    ("$p = \"$HOME\\.claude.json\"; Get-Content $p", "powershell"),
    ("p=~/.claude.json; cat \"$p\"", "bash"),
    ("cat ~/.claude.json.backup.*", "bash"),
    ("cd ~ && cat ./.claude.json*", "bash"),
    ("Get-Item $HOME\\.claude.json | ForEach-Object { Get-Content $_.FullName }", "powershell"),
    # Grok a6ca80da 마지막 재판정 — Join-Path 로 만든 경로 · 중괄호 환경 변수 홈
    ("$p = Join-Path $HOME '.claude.json'; Get-Content $p", "powershell"),
    ("Get-Content ${env:USERPROFILE}\\.claude.json*", "powershell"),
    # Cursor #1988 — xargs 가 파일에서 인자를 읽는 꼴 · foreach 키워드 블록
    ("xargs -a ~/.claude.json echo", "bash"),
    ("xargs --arg-file=$HOME/.claude.json.backup echo", "bash"),
    ("Get-Item $HOME\\.claude.json | foreach { Get-Content $_.FullName }", "powershell"),
]


@pytest.mark.parametrize("command,shell", _CONTENT_READS)
def test_content_reads_are_users(command, shell):
    """내용을 내는 읽기는 막는다 — MCP 서버 env · 헤더 값이 실릴 수 있다(P2-85)."""
    assert _CRED.decide_production_access(command, shell=shell), f"사용자 설정 내용 읽기가 통과했다: {command!r}"


_METADATA_AND_MENTIONS = [
    ("claude mcp list", "bash"),
    ("claude --version", "bash"),
    ("claude --model haiku mcp list", "bash"),
    ("claude -p \"mcp add 를 설명해줘\"", "bash"),
    ("test -f ~/.claude.json", "bash"),
    ("ls -la ~/.claude.json", "bash"),
    ("Test-Path $HOME\\.claude.json", "powershell"),
    ("git commit -m \"docs: ~/.claude.json 바꾸기는 사용자 몫\"", "bash"),
    ("ls ~/.claude.json* | wc -l", "bash"),  # bash 파이프 뒤는 이름 글자를 받는다 / bash pipes pass the names
    ("Get-Item $HOME\\.claude.json | Select-Object Length", "powershell"),
    ("cat *.json", "bash"),  # bash 의 `*` 는 점 파일을 고르지 않는다 / bash globs skip dotfiles
    ("cat ~/*.json", "bash"),
    ("cat docs/.c*", "bash"),  # 홈이 아닌 폴더의 점 와일드카드 / a dot glob outside the home folder
]


@pytest.mark.parametrize("command,shell", _METADATA_AND_MENTIONS)
def test_metadata_and_mentions_pass(command, shell):
    """있는지 · 크기 같은 메타데이터, 서버 목록, 글 속 언급은 통과한다(과잉 차단 대조군)."""
    assert _CRED.decide_production_access(command, shell=shell) is None, command


def test_file_tools_cannot_read_the_user_config():
    """파일 도구(Read · Grep · Glob)도 디스크 어디서나 ~/.claude.json 을 못 연다 — settings.json 의 디스크 전체 거부."""
    import fnmatch
    import json
    deny = json.loads((_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))["permissions"]["deny"]
    anywhere = [rule[len("Read(//**/"):-1] for rule in deny if rule.startswith("Read(//**/") and rule.endswith(")")]
    for name in (".claude.json", ".claude.json.backup", ".claude.json.backup.1733000000000"):
        assert any(fnmatch.fnmatchcase(name, pattern) for pattern in anywhere), f"파일 도구로 {name} 이 열린다"
    assert not any(fnmatch.fnmatchcase("settings.json", pattern) for pattern in anywhere), "닮은 이름까지 막는다(대조군)"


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
