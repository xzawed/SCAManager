"""회고 워크플로의 분석 에이전트 브리프가 실행 제약을 싣고, 동의한 토큰 상한을 받는다 (원장 #1963 N03 P1-5 · P1-6 ·
P1-8 · P1-9 · P2-18 · P2-20 · P2-21).

## 사고 (11-30 회고)

- 결정 1 이 «다음 회고 전» 에 고치기로 한 M01 을 고치지 않은 채 회고가 떴고, 분석관 브리프에 운영 접근 · 비밀값 인용 ·
  쓰기 금지가 또 빠졌다(P1-5).
- 분석관이 훅을 실제 셸에서 재현해 실제 거부 기록에 탐침 줄이 쌓였다(P2-18 · P2-21). 분석관 전원이 scratchpad
  한 곳을 나눠 써서 계기 파일이 덮였다(P2-20).
- 사용자가 동의한 토큰 상한이 워크플로 budget 으로 넘어가지 않았다(P1-6 · P1-8 · P1-9).

## 계기

워크플로는 런타임 전역에 기대므로 통째로 못 돌린다 — 순수 함수(`runRules` · 프롬프트 빌더 · `tokenCap`)만 꺼내
node 로 실제로 부른다(`test_workflow_finder_inputs.py` 와 같은 방식). 글자 존재가 아니라 돌려준 값을 본다.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_WF = Path(__file__).resolve().parents[3] / ".claude" / "workflows" / "retrospective.mjs"
_F = {"severity": "P1", "title": "T", "domain": "code", "claim": "c", "file": "a.py", "line": 1}

# 분석 에이전트에게 가는 빌더 넷 — (이름, label 자리 `LABEL` 을 둔 호출식)
_BUILDERS = {
    "finderPrompt": "finderPrompt({id: 'code', focus: 'f'}, 'ctx', 1, [], LABEL)",
    "verifyPrompt": f"verifyPrompt({json.dumps(_F)}, 'ctx', LABEL)",
    "completenessPrompt": "completenessPrompt([{id: 'code'}], [], 'scope', LABEL)",
    "gapFinderPrompt": "gapFinderPrompt({domain: 'code', modality: 'm', why: 'w'}, 'ctx', LABEL)",
}


def _function_source(text: str, name: str) -> str:
    m = re.search(rf"^function {name}\(.*?^\}}", text, re.S | re.M)
    assert m, f"`function {name}` 을 찾지 못했다 — 워크플로 구조가 바뀌었다"
    return m.group(0)


def _js(names: list[str], expr: str):
    node = shutil.which("node")
    assert node, "node 가 없다 — 최초 설정(`npm install`)을 할 것. 못 잰 것은 통과가 아니다"
    text = _WF.read_text(encoding="utf-8")
    src = "\n".join(_function_source(text, n) for n in names)
    # 프로그램은 stdin 으로 — 명령줄(`-e`)은 Windows 길이 한도에 걸린다 / stdin avoids the Windows command-line limit
    out = subprocess.run([node, "-"], input=f"{src}\nconsole.log(JSON.stringify({expr}))",
                         capture_output=True, text=True, encoding="utf-8", check=False, timeout=60)
    assert out.returncode == 0, out.stderr[-800:]
    return json.loads(out.stdout)


@pytest.mark.parametrize("builder", sorted(_BUILDERS))
def test_every_analysis_brief_carries_the_run_rules_for_its_own_label(builder):
    """🔴 네 빌더가 돌려주는 브리프에 실행 제약 전부가 실제로 들어간다 — 그 에이전트의 label 로 만든 줄까지."""
    label = "retro:code:r1"
    rules, prompt = _js(["priorList", "runRules", builder],
                        f"[runRules({json.dumps(label)}), {_BUILDERS[builder].replace('LABEL', json.dumps(label))}]")
    assert len(rules) >= 5, rules
    missing = [rule for rule in rules if rule not in prompt]
    assert not missing, f"{builder} 브리프에 빠진 실행 제약: {missing}"


def test_each_label_gets_its_own_scratch_folder():
    """두 에이전트가 같은 scratch 폴더를 받으면 계기 파일이 덮인다(P2-20) — label 마다 다르고, 폴더 이름은 안전한 글자만."""
    folders = _js(["runRules"], "['verify:code:같은 제목 a/b', 'verify:docs:x', 'retro:code:r1']"
                                ".map((l) => runRules(l).at(-1))")
    assert len(set(folders)) == 3, folders
    for line in folders:
        m = re.search(r"`([^`]*)/`", line)
        assert m and re.fullmatch(r"[A-Za-z0-9_-]+", m.group(1)), line


def test_the_probe_rule_redirects_both_hook_logs():
    """탐침 규칙이 거부 · 감사 기록 둘 다를 scratch 로 돌리게 한다 — 하나만 돌리면 다른 하나가 실제 기록에 쌓인다."""
    rules = _js(["runRules"], "runRules('x')")
    assert [("SCAMANAGER_HOOK_LOG" in r, "SCAMANAGER_HOOK_AUDIT_LOG" in r) for r in rules].count((True, True)) == 1, rules


@pytest.mark.parametrize("arg_cap, budget_total, want", [
    (None, None, None),        # 둘 다 없으면 상한 없음 — 라운드 상한만 남는다
    (2_000_000, None, 2_000_000),
    ("2000000", None, 2_000_000),  # args 가 JSON 문자열로 와도
    (2_000_000, 1_500_000, 1_500_000),  # 턴 지시(budget.total)가 더 작으면 그쪽
    (1_000_000, 1_500_000, 1_000_000),
    (0, None, None), (-5, None, None), ("abc", None, None),
])
def test_the_token_cap_is_the_smaller_of_the_agreed_cap_and_the_turn_budget(arg_cap, budget_total, want):
    got = _js(["tokenCap"], f"tokenCap({json.dumps(arg_cap)}, {json.dumps(budget_total)})")
    assert got == want


def test_the_discover_loop_and_the_gap_round_stop_at_the_cap_and_the_result_reports_it():
    """배선 — 라운드 루프와 gap 라운드가 상한을 보고, 반환이 상한 · 쓴 토큰을 싣는다(보고서 ROI 표가 옮긴다)."""
    text = _WF.read_text(encoding="utf-8")
    assert re.search(r"^const TOKEN_CAP = tokenCap\(opts\.token_cap, budget\.total\)$", text, re.M), "상한을 args 에서 안 받는다"
    loop = re.search(r"^while \((.*)\) \{$", text, re.M)
    assert loop and "underCap()" in loop.group(1), "라운드 루프가 상한을 안 본다"
    assert re.search(r"^const capReached = !underCap\(\)$", text, re.M), "gap 라운드 앞에서 상한을 안 잰다"
    assert re.search(r"capReached \? null : await agent\(completenessPrompt\(", text), "gap 라운드가 상한을 안 본다"
    ret = text[text.rindex("return {"):]
    assert re.search(r"budget: \{ token_cap: TOKEN_CAP, spent: budget\.spent\(\)", ret), "반환에 상한 · 쓴 토큰이 없다"
