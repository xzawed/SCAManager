"""훅 밖 실행 경로 2꼴 — Monitor 도구 · AntiGravity 위임 (원장 #1940 «정할 것» 7 · 11-28 사용자 «둘 다 막기»).
Two execution paths that bypassed the hooks: the Monitor tool and AntiGravity delegation (ledger #1940 item 7).

- Monitor 는 셸 명령(`command`)을 받아 돌리지만 credential · 운영 판정 훅과 게시 전 검사의 matcher 밖이었다 — Bash 와 같은
  판정을 받는다(WebSocket 꼴은 명령이 없어 판정할 것이 없다).
- AntiGravity 위임(delegate_to_antigravity · start_ag_task · ag_session)은 agy 셸을 훅 밖에서 돌린다 — 계획 모드
  (`agyMode: "plan"`)이고 권한 건너뛰기가 아닐 때만 통과한다. agy 설정을 바꾸는 관리 동작(MCP 등록 · 동기화 · 원격 데몬 ·
  갱신)도 막는다. 상태 · 결과 · 산출물 읽기와 되돌리기 · 취소는 둔다.

훅은 배선된 방식대로 subprocess 로 돌린다 — 함수만 재면 main() 이 그 함수를 부르지 않아도 초록이다(«거짓 집행자»).
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.unit.hooks.test_block_credential_dump import pretooluse_commands_for

_ROOT = Path(__file__).resolve().parents[3]
_HOOK = _ROOT / ".claude" / "hooks" / "block_credential_dump.py"
_SCAN = _ROOT / "scripts" / "scan_publish.py"
# 게시 전 검사를 부르는 훅 명령 — 경로 · 모듈(`-m scripts.scan_publish`) · 대소문자 표기 어느 쪽이든(축소 패스 wf_9048dd9c-2b8)
# A hook command that runs the publish scan, however it is spelled (path, module, case).
_PUBLISH_SCAN = re.compile(r"scan_publish", re.I)
_SETTINGS = _ROOT / ".claude" / "settings.json"
_AG = "mcp__plugin_antigravity-delegate_antigravity-delegate__"
_GROK_PLAN = "mcp__plugin_grok_grok-build__grok_build_plan"


@pytest.fixture()
def clean(tmp_path):
    """비밀 파일이 없는 작업 폴더 — 본보기 파일은 있어도 된다 / a working folder without secrets; a template is fine."""
    folder = tmp_path / "worktree"
    (folder / "src").mkdir(parents=True)
    (folder / ".env.example").write_text("KEY=\n", encoding="utf-8")
    return folder.as_posix()


@pytest.fixture()
def secret(tmp_path):
    """하위 폴더에 `.env` 가 든 작업 폴더 / a working folder with a nested `.env`."""
    folder = tmp_path / "checkout"
    (folder / "app").mkdir(parents=True)
    (folder / "app" / ".env").write_text("KEY=placeholder\n", encoding="utf-8")
    return folder.as_posix()


def _decision(script, payload, *args):
    """훅 하나를 배선대로 돌려 (permissionDecision 또는 None) / run one hook as wired."""
    proc = subprocess.run([sys.executable, str(script), *args], input=json.dumps(payload).encode("utf-8"),
                          capture_output=True, timeout=60, check=False, cwd=str(_ROOT))
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None


def _monitor(command):
    return {"tool_name": "Monitor", "tool_input": {"command": command, "description": "watch", "timeout_ms": 60000}}


def _settings():
    return json.loads(_SETTINGS.read_text(encoding="utf-8"))


# --- 1. 배선 — 두 도구가 판정 훅에 닿는다 ------------------------------------------------------------


def test_the_credential_hook_is_wired_for_monitor_and_antigravity():
    """🔴 matcher 가 Monitor 와 위임 도구(AntiGravity · Grok 계획)를 덮는다 — 판정이 맞아도 배선이 없으면 실행 횟수 0 이다."""
    for tool in ("Monitor", _GROK_PLAN, _AG + "delegate_to_antigravity", _AG + "start_ag_task", _AG + "ag_session",
                 _AG + "ag_cli_admin"):
        commands = pretooluse_commands_for(_settings(), tool)
        assert any("block_credential_dump.py" in c for c in commands), f"{tool} 에 credential 훅 배선이 없다: {commands}"


def test_the_publish_scan_is_wired_for_both_shells_and_monitor_only():
    """Monitor 로 도는 gh 도 공개 쓰기다 — 게시 전 검사는 두 셸과 Monitor 에 거름 없이 붙는다(원장 #1963 N01 P1-1).
    그 handler 는 셸 · Monitor 항목에만 있어야 한다 — 공용 항목에 두면 MCP 호출마다 프로세스가 하나 더 뜬다."""
    for tool in ("Bash", "PowerShell", "Monitor"):
        commands = pretooluse_commands_for(_settings(), tool)
        assert any("scan_publish.py --hook" in c for c in commands), (tool, commands)
    for tool in ("mcp__claude_ai_Railway__get-logs", "mcp__railway__list_deployments", _AG + "start_ag_task"):
        commands = pretooluse_commands_for(_settings(), tool)
        assert commands and not [c for c in commands if _PUBLISH_SCAN.search(c)], (tool, commands)


# 게시 전 검사가 판정하는 도구 — 훅은 `tool_input.command` 만 읽는다 / the tools whose `command` the scan reads
_COMMAND_TOOLS = {"Bash", "PowerShell", "Monitor"}


def test_the_publish_scan_matcher_names_only_tools_with_a_command():
    """🔴 게시 전 검사 항목의 matcher 는 command 를 받는 도구 이름만 든다 — command 가 없는 도구로 넓히면 그 페이로드는
    빈 글로 판정돼 통과한다(판정 0 인 초록 가드 · 원장 #1963 N01 P2-6). 넓히려면 그 도구의 추출기가 먼저다."""
    groups = [group for group in _settings()["hooks"]["PreToolUse"]
              if any(_PUBLISH_SCAN.search(hook.get("command", "")) for hook in group.get("hooks", []))]
    assert groups, "게시 전 검사 항목이 없다 — 계기가 비었다"
    for group in groups:
        names = group.get("matcher", "").split("|")
        assert all(re.fullmatch(r"[A-Za-z]+", name) for name in names), group["matcher"]  # 정규식이면 무엇이 드는지 모른다
        assert set(names) <= _COMMAND_TOOLS, group["matcher"]


# --- 2. Monitor — Bash 와 같은 판정 ------------------------------------------------------------------

_MONITOR_DENIED = [
    pytest.param("cat .env", id="dotenv-read"),
    pytest.param("tail -f .env.local", id="dotenv-tail"),
    pytest.param("while true; do printenv; sleep 30; done", id="env-dump-loop"),
    pytest.param("railway variables --set A=1", id="production-variable-write"),
]
_MONITOR_ALLOWED = [
    pytest.param("until test -f build.log; do sleep 2; done", id="wait-for-file"),
    pytest.param("tail -f app.log | grep --line-buffered ERROR", id="log-tail"),
    pytest.param("gh pr checks 1942 --json name,bucket", id="gh-read"),
]


@pytest.mark.parametrize("command", _MONITOR_DENIED)
def test_monitor_gets_the_bash_verdict(command):
    """🔴 Monitor 의 셸 명령도 credential · 운영 판정을 받는다 — 같은 명령을 Bash 로 치면 막히는 꼴이다."""
    assert _decision(_HOOK, {"tool_name": "Bash", "tool_input": {"command": command}}) == "deny", "대조군(Bash)이 안 막혔다"
    assert _decision(_HOOK, _monitor(command)) == "deny", f"Monitor 로는 통과했다: {command!r}"


@pytest.mark.parametrize("command", _MONITOR_ALLOWED)
def test_monitor_keeps_honest_watches(command):
    """대조군 — 정직한 감시 명령은 Monitor 에서도 통과한다."""
    assert _decision(_HOOK, _monitor(command)) is None, command


def test_a_websocket_monitor_has_nothing_to_judge():
    """WebSocket 꼴(명령 없음)은 셸을 돌리지 않는다 — 통과."""
    payload = {"tool_name": "Monitor", "tool_input": {"ws": {"url": "wss://example.com/events"}, "description": "x",
                                                         "timeout_ms": 60000}}
    assert _decision(_HOOK, payload) is None


def test_the_publish_scan_judges_a_monitor_gh_post(tmp_path):
    """🔴 Monitor 로 올리는 gh 공개 쓰기도 본문을 잰다 — 꼴이 든 본문 파일은 막고, gh 가 없는 감시는 조용하다."""
    body = tmp_path / "body.md"
    body.write_text("contact " + "someone.private" + "@" + "mailhost.io\n", encoding="utf-8")
    posting = _monitor(f"gh issue comment 1 --body-file {body.as_posix()}")
    assert _decision(_SCAN, posting, "--hook") == "deny"
    # gh 가 없는 감시는 글자에 주소 꼴이 있어도 게시가 아니다 — 거름이 없으면 막혔다(뒤집기 대조군)
    watch = _monitor("tail -f app.log | grep --line-buffered " + "someone.private" + "@" + "mailhost.io")
    assert _decision(_SCAN, watch, "--hook") is None


# --- 3. AntiGravity — 계획 모드만 ---------------------------------------------------------------------

_RUNNERS = ("delegate_to_antigravity", "start_ag_task")
_BASE_INPUT = {"title": "claim review", "instructions": "Review the diff and list counterexamples."}


@pytest.mark.parametrize("tool", _RUNNERS)
def test_an_antigravity_run_in_plan_mode_passes(tool, clean):
    tool_input = {**_BASE_INPUT, "agyMode": "plan", "workspaceRoot": clean}
    assert _decision(_HOOK, {"tool_name": _AG + tool, "tool_input": tool_input}) is None


@pytest.mark.parametrize("tool", _RUNNERS)
@pytest.mark.parametrize("extra", [
    pytest.param({}, id="mode-missing"),
    pytest.param({"agyMode": "auto"}, id="auto"),
    pytest.param({"agyMode": "accept-edits"}, id="accept-edits"),
    pytest.param({"agyMode": "plan", "dangerouslySkipPermissions": True}, id="plan-but-skip-permissions"),
    pytest.param({"agyMode": "Plan"}, id="mode-case-differs"),
])
def test_an_antigravity_run_outside_plan_mode_is_denied(tool, extra):
    """🔴 계획 모드가 아니거나 권한 건너뛰기면 막는다 — 모르는 값 · 빠진 값도 막는 쪽이다."""
    assert _decision(_HOOK, {"tool_name": _AG + tool, "tool_input": {**_BASE_INPUT, **extra}}) == "deny", extra


@pytest.mark.parametrize(("tool_input", "expected"), [
    pytest.param({"action": "start", "prompt": "x", "agyMode": "plan"}, None, id="session-start-plan"),
    pytest.param({"action": "send", "sessionId": "s1", "prompt": "x", "agyMode": "plan"}, "deny", id="session-send-unknown-folder"),
    pytest.param({"action": "start", "prompt": "x"}, "deny", id="session-start-default-mode"),
    pytest.param({"action": "send", "sessionId": "s1", "prompt": "x"}, "deny", id="session-send-without-mode"),
    pytest.param({"action": "list"}, None, id="session-list"),
    pytest.param({"action": "close", "sessionId": "s1"}, None, id="session-close"),
])
def test_an_antigravity_session_follows_the_same_rule(tool_input, expected, clean):
    payload = {"tool_name": _AG + "ag_session", "tool_input": {**tool_input, "workspaceRoot": clean}, "cwd": clean}
    assert _decision(_HOOK, payload) == expected, tool_input


@pytest.mark.parametrize(("action", "expected"), [
    pytest.param("mcp_list", None, id="list"),
    pytest.param("remote_status", None, id="remote-status"),
    pytest.param("changelog", None, id="changelog"),
    pytest.param("mcp_add", "deny", id="mcp-add"),
    pytest.param("mcp_sync_from_claude", "deny", id="mcp-sync"),
    pytest.param("remote_start", "deny", id="remote-start"),
    pytest.param("update", "deny", id="update"),
    pytest.param("brand_new_action", "deny", id="unknown-action"),
])
def test_antigravity_admin_actions_that_change_agy_are_denied(action, expected):
    """agy 설정 · 데몬 · 바이너리를 바꾸는 관리 동작은 막고 읽기만 둔다 — 모르는 동작은 막는 쪽이다."""
    assert _decision(_HOOK, {"tool_name": _AG + "ag_cli_admin", "tool_input": {"action": action}}) == expected


# witness-corpus: 셸을 돌리지 않는 AntiGravity 도구 — 결과 · 상태 · 산출물 읽기와 취소 · 되돌리기 · 로그인(실행 도구 목록 밖)
_AG_QUIET_TOOLS = ["get_ag_job", "cancel_ag_job", "list_ag_artifacts", "list_ag_capabilities", "check_ag_environment",
                   "get_ag_usage", "ag_auth", "rollback_ag_task"]


@pytest.mark.parametrize("tool", _AG_QUIET_TOOLS)
def test_antigravity_status_tools_pass(tool):
    assert _decision(_HOOK, {"tool_name": _AG + tool, "tool_input": {}}) is None


# witness-corpus: AntiGravity 가 앞으로 도구로 낼 수 있는 기능 — 플러그인 스킬의 기능명(swarm · goal · boost · browser)에서 왔다(허용 목록 밖)
_AG_FUTURE_TOOLS = ["ag_swarm", "ag_goal", "ag_boost", "ag_browser"]


@pytest.mark.parametrize("tool", _AG_FUTURE_TOOLS)
def test_an_unknown_antigravity_tool_is_denied(tool):
    """🔴 플러그인이 새 도구를 더하면 셸을 도는지 모른다 — 계획 모드 인자가 있어도 막는 쪽이다(허용 목록이 닫혀 있다)."""
    assert _decision(_HOOK, {"tool_name": _AG + tool, "tool_input": {"agyMode": "plan"}}) == "deny"


# --- 4. 위임의 작업 폴더 — 계획 모드도 파일은 읽는다 --------------------------------------------------


def _delegated(tool, tool_input, cwd):
    return _decision(_HOOK, {"tool_name": tool, "tool_input": tool_input, "cwd": cwd})


@pytest.mark.parametrize(("tool", "folder_key"), [
    pytest.param(_GROK_PLAN, "cwd", id="grok"),
    pytest.param(_AG + "delegate_to_antigravity", "workspaceRoot", id="antigravity"),
    pytest.param(_AG + "start_ag_task", "workspaceRoot", id="antigravity-task"),
    pytest.param(_AG + "ag_session", "workspaceRoot", id="antigravity-session"),
])
def test_a_delegation_never_works_in_a_folder_with_a_secret_file(tool, folder_key, clean, secret):
    """🔴 계획 모드 위임이 읽은 파일은 다른 회사 모델로 간다 — `.env` 가 든 폴더(하위까지)는 막고, 없는 폴더는 통과한다.
    폴더를 빠뜨리거나 상대 경로로 주면 도구 서버가 제 폴더에서 돈다(세션이 옮겨 간 폴더가 아니다) — 막는다."""
    base = {"prompt": "review"} if tool == _GROK_PLAN else {"action": "start", "prompt": "review", "agyMode": "plan"}
    assert _delegated(tool, {**base, folder_key: clean}, secret) is None
    assert _delegated(tool, {**base, folder_key: secret}, clean) == "deny"
    assert _delegated(tool, base, clean) == "deny"
    for unmeasurable in (clean + "/missing", ".", "src", "", None, ["a"], 3):
        assert _delegated(tool, {**base, folder_key: unmeasurable}, clean) == "deny", unmeasurable


def test_antigravity_extra_folders_are_judged_too(clean, secret):
    """🔴 더하는 폴더(`addDirs`)도 잰다. 절대 경로가 아니면 막는다."""
    tool, base = _AG + "start_ag_task", {**_BASE_INPUT, "agyMode": "plan", "workspaceRoot": clean}
    assert _delegated(tool, {**base, "addDirs": [clean]}, clean) is None
    assert _delegated(tool, {**base, "addDirs": [clean, secret]}, clean) == "deny"
    for odd in (secret, ["src"], [clean, 3]):
        assert _delegated(tool, {**base, "addDirs": odd}, clean) == "deny", odd


# witness-corpus: 플러그인이 받지만 훅의 허용 목록에 없는 인자 — 도구 스키마에서 왔다. 마지막은 아직 없는 이름이다
_AG_ODD_ARGUMENTS = ["project", "newProject", "remoteAgent", "settings", "conversationId", "continueConversation",
                     "modeOverride", "isolateWorktree", "notYetInvented"]


@pytest.mark.parametrize("name", _AG_ODD_ARGUMENTS)
def test_an_antigravity_argument_the_hook_does_not_know_is_denied(name, clean):
    """🔴 아는 인자만 통과한다 — 도는 폴더를 바꾸거나 가리는 인자를 하나씩 세면 빠뜨린다. 꺼 둔 값(false)은 상관없다."""
    tool, base = _AG + "start_ag_task", {**_BASE_INPUT, "agyMode": "plan", "workspaceRoot": clean}
    assert _delegated(tool, {**base, name: "x"}, clean) == "deny"
    assert _delegated(tool, {**base, name: False}, clean) is None


def test_the_review_call_we_really_use_passes(clean):
    """대조군 — 세션 기록에 남은 검토 호출의 인자 여덟은 그대로 통과한다."""
    call = {**_BASE_INPUT, "agyMode": "plan", "workspaceRoot": clean, "effort": "high", "timeoutSec": 900,
            "jsonSchema": "{}"}
    assert _delegated(_AG + "start_ag_task", call, clean) is None


def test_a_subfolder_is_judged_from_its_repository_root(tmp_path, clean, secret):
    """🔴 리포의 하위 폴더를 주면 리포 뿌리부터 잰다 — 뿌리의 `.env` 도 한 칸 위일 뿐이다. 리포가 아니면 그 폴더만 잰다."""
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / ".env").write_text("KEY=placeholder\n", encoding="utf-8")
    src = (root / "src").as_posix()
    assert _delegated(_GROK_PLAN, {"prompt": "x", "cwd": src}, clean) is None
    (root / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")  # 워크트리의 .git 은 파일이다 / a worktree's .git
    assert _delegated(_GROK_PLAN, {"prompt": "x", "cwd": src}, clean) == "deny"


def test_the_given_folder_is_judged_even_where_the_root_walk_skips(tmp_path, clean):
    """🔴 뿌리에서 훑을 때 건너뛰는 폴더(`node_modules` 등)를 직접 주면 그 폴더도 잰다 — 뿌리만 재면 놓친다."""
    root = tmp_path / "repo"
    package = root / "node_modules" / "pkg"
    package.mkdir(parents=True)
    (root / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    assert _delegated(_GROK_PLAN, {"prompt": "x", "cwd": package.as_posix()}, clean) is None
    (package / ".env").write_text("KEY=placeholder\n", encoding="utf-8")
    assert _delegated(_GROK_PLAN, {"prompt": "x", "cwd": package.as_posix()}, clean) == "deny"


@pytest.fixture()
def history(tmp_path, monkeypatch):
    """Grok 실행 기록이 든 가짜 홈 — 줄을 적는 함수를 준다 / a fake home holding Grok's run history."""
    home = tmp_path / "home"
    (home / ".grok-build").mkdir(parents=True)
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))

    def write(*rows):
        lines = [row if isinstance(row, str) else json.dumps(row) for row in rows]
        (home / ".grok-build" / "history.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return write


def test_a_resumed_grok_session_is_judged_where_it_really_runs(history, clean, secret):
    """🔴 이어가기는 이번 `cwd` 가 아니라 세션이 시작된 폴더에서 돈다 — 실행 기록에서 그 폴더를 찾아 잰다.
    기록에 없거나 기록을 못 읽으면 막는다."""
    def resumed(session):
        return _delegated(_GROK_PLAN, {"prompt": "x", "cwd": clean, "resume": session}, clean)

    assert resumed("s-clean") == "deny", "실행 기록이 없는데 통과했다"
    history({"sessionId": "s-clean", "cwd": clean}, {"sessionId": "s-secret", "cwd": secret},
            "{잘린 줄", "[1]",
            {"sessionId": "s-moved", "cwd": clean, "resumedCwd": secret},
            {"sessionId": "s-tree", "cwd": secret, "worktreePath": clean},
            {"sessionId": "s-gone", "cwd": clean + "/removed"}, {"sessionId": "s-blank"})
    assert resumed("s-clean") is None
    assert resumed("s-tree") is None, "격리 워크트리에서 돈 세션은 그 워크트리로 잰다"
    for session in ("s-secret", "s-moved", "s-gone", "s-blank", "s-unknown", ["s-clean"]):
        assert resumed(session) == "deny", session


def test_continuing_an_unnamed_session_is_denied(history, clean):
    """어느 세션을 잇는지 이름이 없으면 도는 폴더를 알 수 없다 — 막는다."""
    history({"sessionId": "s-clean", "cwd": clean})
    assert _delegated(_GROK_PLAN, {"prompt": "x", "cwd": clean, "continue": True}, clean) == "deny"
    assert _delegated(_GROK_PLAN, {"prompt": "x", "cwd": clean, "continue": False}, clean) is None


# witness-corpus: 도구가 받지만 훅의 허용 목록에 없는 인자. 마지막은 아직 없는 이름이다
_GROK_ODD_ARGUMENTS = ["worktree", "best_of_n", "notYetInvented"]


@pytest.mark.parametrize("name", _GROK_ODD_ARGUMENTS)
def test_a_grok_argument_the_hook_does_not_know_is_denied(name, clean):
    """🔴 Grok 도 아는 인자만 통과한다 — 준 폴더가 아닌 곳에서 돌게 하는 인자가 있다. 꺼 둔 값(false)은 상관없다."""
    assert _delegated(_GROK_PLAN, {"prompt": "x", "cwd": clean, name: True}, clean) == "deny"
    assert _delegated(_GROK_PLAN, {"prompt": "x", "cwd": clean, name: False}, clean) is None


def test_the_grok_call_we_really_use_passes(clean):
    """대조군 — 세션 기록의 검토 호출이 쓴 인자는 그대로 통과한다."""
    call = {"prompt": "x", "cwd": clean, "effort": "low", "timeout_ms": 600000, "max_turns": 40, "sandbox": "read-only",
            "model": "grok-4.7"}
    assert _delegated(_GROK_PLAN, call, clean) is None


def test_the_folder_denial_says_what_to_do(secret):
    """막힌 까닭과 다시 부르는 길을 알린다."""
    payload = {"tool_name": _GROK_PLAN, "tool_input": {"prompt": "x", "cwd": secret}}
    proc = subprocess.run([sys.executable, str(_HOOK)], input=json.dumps(payload).encode("utf-8"),
                          capture_output=True, timeout=60, check=False, cwd=str(_ROOT))
    reason = json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert ".env" in reason and "워크트리" in reason


def test_tools_that_run_local_code_outside_the_hooks_are_denied():
    """🔴 셸 훅을 거치지 않고 로컬에서 코드를 돌리는 도구 둘은 금지 목록에 있다."""
    denied = _settings()["permissions"]["deny"]
    assert "mcp__ide__executeCode" in denied
    assert "mcp__plugin_playwright_playwright__browser_run_code_unsafe" in denied


def test_another_plugin_server_is_not_judged_here():
    """대조군 — AntiGravity 가 아닌 MCP 서버는 이 판정의 대상이 아니다(운영 MCP 판정만 그대로)."""
    assert _decision(_HOOK, {"tool_name": "mcp__claude_ai_Notion__notion-search", "tool_input": {}}) is None
