"""credential 훅 — 값을 내는 검색 (원장 #1963 N04 P2-42 · 사용자 결정 #1917-7).
Credential hook: searches whose pattern is shaped like a secret value print the value.

패턴이 비밀값 꼴(알려진 토큰 머리 · 16자 이상 반복)인 검색은 일치한 글자 = 비밀값을 낸다. 개수 · 파일 · 커밋 목록만 내는
꼴(grep -c · -l · git grep -l · git log --format=%H · 다음 단계 wc)만 통과시키고, 막을 때 그 꼴을 안내한다.
판정 표는 판정 함수를 부르고, 안내는 배선된 훅을 subprocess 로 돌려 확인한다.
"""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_HOOK = _ROOT / ".claude" / "hooks" / "block_credential_dump.py"


def _load_hook():
    spec = importlib.util.spec_from_file_location("block_credential_dump_for_value_search_tests", _HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MOD = _load_hook()


def _verdict(command, cwd, shell="bash"):
    """빈 폴더에서 판정 — 저장소의 .env 꼴 파일로 다른 규칙(재귀 검색)이 먼저 막지 않게 / judged in an empty folder."""
    return _MOD.decide_with_hint(command, cwd=str(cwd), shell=shell)


def _run(command, tool="Bash", cwd=_ROOT):
    payload = {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(cwd)}
    proc = subprocess.run([sys.executable, str(_HOOK)], input=json.dumps(payload).encode("utf-8"),
                          capture_output=True, timeout=30, check=False, cwd=str(_ROOT))
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    text = proc.stdout.decode("utf-8", "replace").strip()
    if not text:
        return None, ""
    out = json.loads(text)["hookSpecificOutput"]
    return out["permissionDecision"], out["permissionDecisionReason"]


# 값을 내는 검색 — 일치한 줄 · 조각이 그대로 나온다 / the matched text is printed
_VALUE_SEARCHES = [
    ("grep -oE 'ghp_[A-Za-z0-9]{36}' notes.md", "bash"),
    ("grep -E '^ghp_[A-Za-z0-9]+' notes.md", "bash"),
    ("grep '\\bAKIA' notes.md", "bash"),
    ("grep -n 'xoxb-' notes.md", "bash"),
    ("grep -o '[A-Za-z0-9]\\{40\\}' notes.md", "bash"),
    ("grep --regexp='sk-ant-[A-Za-z0-9_-]+' notes.md", "bash"),
    ("grep -oesk-ant- notes.md", "bash"),
    ("grep -e '-----BEGIN' notes.md", "bash"),
    ("git grep -n 'AIza[0-9A-Za-z_-]{35}'", "bash"),
    ("git log --all -p -G'ghp_[A-Za-z0-9]{36}'", "bash"),
    ("git log --all -E --grep='[0-9]{8,12}:[A-Za-z0-9_-]{30,}'", "bash"),
    ("git log --all --oneline -S 'ghp_'", "bash"),
    ("git diff HEAD~3 -G'sk-[A-Za-z0-9]{20,}'", "bash"),
    ("git -C . show -G'xoxp-' HEAD", "bash"),
    ("gh api repos/o/r/commits/abc --jq .commit.message | grep -oE '[0-9]{8,12}:[A-Za-z0-9_-]{30,}'", "bash"),
    ("grep -oE 'ghp_[A-Za-z0-9]{36}' notes.md | sort -u", "bash"),
    ("findstr /r \"ghp_[A-Za-z0-9]*\" notes.md", "powershell"),
    ("sls 'ghp_[A-Za-z0-9]{36}' notes.md", "powershell"),
    ("Select-String -Path notes.md -Pattern 'AKIA[0-9A-Z]{16}'", "powershell"),
    ("Get-Content notes.md | Select-String 'sk-ant-'", "powershell"),
    # 안전한 형식이어도 패치 · 메시지가 나오면 값이 나온다 / a safe format still prints values with patches or messages
    ("git log -p -G'ghp_[A-Za-z0-9]{36}' --format=%H", "bash"),
    ("git log -S 'ghp_' --format='%h %s'", "bash"),
    ("git show -G'xoxp-' --format=%H HEAD", "bash"),
    ("Select-String 'AKIA[0-9A-Z]{16}' notes.md | Measure-Object -Maximum", "powershell"),
    # Cursor #1987 — 꺼진 Quiet · 패치를 켜는 git 옵션 / Quiet turned off, git options that turn patches on
    ("sls -Quiet:$false 'ghp_' notes.md", "powershell"),
    ("Select-String -q:0 -Pattern 'AKIA[0-9A-Z]{16}' notes.md", "powershell"),
    ("git log -L1,9:config.py -G'ghp_[A-Za-z0-9]{36}' --format=%H", "bash"),
    ("git log --word-diff-regex . -G'ghp_[A-Za-z0-9]{36}' --format=%H", "bash"),
    ("git log -up -G'ghp_[A-Za-z0-9]{36}' --format=%H", "bash"),
    ("git log --remerge-diff -G'ghp_[A-Za-z0-9]{36}' --format=%H", "bash"),
    ("git log --dd -S 'ghp_' --format=%H", "bash"),
]


@pytest.mark.parametrize("command,shell", _VALUE_SEARCHES)
def test_value_search_is_denied(command, shell, tmp_path):
    """비밀값 꼴 패턴의 일치 글자를 내는 검색은 막는다."""
    found = _verdict(command, tmp_path, shell)
    assert found, f"값을 내는 검색이 통과했다: {command!r}"
    assert found[0].startswith("값을 내는 검색"), found


# 개수 · 파일 · 커밋 목록만 — 값이 나오지 않는다 / counts, file names or commit ids only
_COUNT_OR_LIST = [
    ("grep -c 'ghp_[A-Za-z0-9]{36}' notes.md", "bash"),
    ("grep -rlE 'ghp_[A-Za-z0-9]{36}' src", "bash"),
    ("git grep -l 'sk-ant-'", "bash"),
    ("git grep -c 'AIza[0-9A-Za-z_-]{35}'", "bash"),
    ("git log --all -E --grep='[0-9]{8,12}:[A-Za-z0-9_-]{30,}' --format=%H", "bash"),
    ("git log --all -E -G'[0-9]{8,12}:[A-Za-z0-9_-]{30,}' --format=%H", "bash"),
    ("git log --all -S 'ghp_' --pretty=format:'%h %ad %an'", "bash"),
    ("git diff HEAD~3 --name-only -G'sk-[A-Za-z0-9]{20,}'", "bash"),
    ("grep -oE 'ghp_[A-Za-z0-9]{36}' notes.md | wc -l", "bash"),
    ("gh api repos/o/r/commits/abc --jq .commit.message | grep -cE '[0-9]{8,12}:[A-Za-z0-9_-]{30,}'", "bash"),
    ("findstr /m /r \"ghp_[A-Za-z0-9]*\" notes.md", "powershell"),
    ("sls -Quiet 'ghp_' notes.md", "powershell"),
    ("Select-String -Qui:$true 'ghp_' notes.md", "powershell"),
    ("git log -n5 -iE -G'ghp_[A-Za-z0-9]{36}' --format=%H", "bash"),
    ("Select-String 'AKIA[0-9A-Z]{16}' notes.md | Measure-Object", "powershell"),
]


@pytest.mark.parametrize("command,shell", _COUNT_OR_LIST)
def test_count_or_list_search_passes(command, shell, tmp_path):
    """개수 · 파일 이름 · 커밋 id 만 내는 꼴은 통과한다(막을 때 안내하는 그 꼴)."""
    assert _verdict(command, tmp_path, shell) is None, command


# 비밀값 꼴이 아닌 검색 — 낱말 속 `sk-` · 짧은 반복은 값 꼴이 아니다 / not value-shaped
_ORDINARY = [
    ("grep -n 'task-runner' notes.md", "bash"),
    ("grep -n 'mask-image' notes.md", "bash"),
    ("grep -nE '[0-9]{4}-[0-9]{2}-[0-9]{2}' notes.md", "bash"),
    ("git log --oneline -S 'disk-usage'", "bash"),
    ("git log -p -G'risk-score' -- src", "bash"),
    ("sls 'skip-' notes.md", "powershell"),
    ("grep -n 'Asia/Seoul' notes.md", "bash"),
]


@pytest.mark.parametrize("command,shell", _ORDINARY)
def test_ordinary_search_still_passes(command, shell, tmp_path):
    """비밀값 꼴이 아닌 검색은 그대로 통과한다(과잉 차단 대조군)."""
    assert _verdict(command, tmp_path, shell) is None, command


# witness-corpus: 머리 목록에 없는 공급자 토큰 꼴 — 길이 반복으로 써도 비밀값 꼴로 잡혀야 한다(npm · Hugging Face · DigitalOcean · SendGrid 발급 형식)
_OTHER_PROVIDER_PATTERNS = [r"npm_\w{36}", r"hf_\w{34}", r"dop_v1_\w{64}", r"SG\.\w{22}\.\w{43}"]


@pytest.mark.parametrize("pattern", _OTHER_PROVIDER_PATTERNS)
def test_other_provider_token_search_is_denied(pattern, tmp_path):
    """머리 목록 밖 공급자의 토큰 꼴도 길이 반복으로 비밀값 꼴이다 — 목록에 맞춘 판정이 아님을 잰다."""
    found = _verdict(f"grep -oE '{pattern}' notes.md", tmp_path)
    assert found and found[0].startswith("값을 내는 검색"), (pattern, found)


def test_rg_value_search_is_judged():
    """rg — 파일 하나를 주는 rg 는 이미 재귀 검색 규칙이 먼저 막아(main 과 같다) 이 판정을 직접 잰다."""
    assert _MOD._value_search("rg -o 'glpat-[A-Za-z0-9_-]{20}' notes.md")
    assert not _MOD._value_search("rg -c 'glpat-[A-Za-z0-9_-]{20}' notes.md")


def test_hex_digest_search_is_denied_too(tmp_path):
    """알려진 오탐 — 40자 16진 커밋 SHA 찾기도 막는다(비밀값도 16진이 많아 16진은 면제하지 않는다)."""
    assert _verdict("grep -oE '[0-9a-f]{40}' out.txt", tmp_path)


def test_denial_teaches_count_and_list_forms(tmp_path):
    """배선된 훅이 막고, 개수 · 파일 · 커밋 목록 꼴과 «커밋 목록에서 멈춘다» 를 안내한다."""
    decision, reason = _run("grep -oE 'ghp_[A-Za-z0-9]{36}' notes.md", cwd=tmp_path)
    assert decision == "deny"
    assert "grep -c" in reason and "git grep -l" in reason and "--format=%H" in reason, reason
    assert "git show" in reason, reason


def test_recursive_search_guidance_prints_no_lines(tmp_path):
    """재귀 검색 차단의 안내도 줄을 찍는 검색(`grep -rn`)을 권하지 않는다 — 파일 · 개수 꼴만."""
    (tmp_path / ".env").write_text("K=placeholder\n", encoding="utf-8")
    decision, reason = _run("grep -r KEY .", cwd=tmp_path)
    assert decision == "deny"
    assert "-rn" not in reason and "-rl" in reason, reason
