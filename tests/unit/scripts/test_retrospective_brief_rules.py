"""회고 워크플로의 분석 에이전트 브리프가 실행 제약을 싣고, 동의한 상한을 에이전트 수로 받는다 (원장 #1963 N03 P1-5 ·
P1-6 · P1-8 · P1-9 · P2-18 · P2-20 · P2-21).

## 사고 (11-30 회고)

- 결정 1 이 «다음 회고 전» 에 고치기로 한 M01 을 고치지 않은 채 회고가 떴고, 분석관 브리프에 운영 접근 · 비밀값 인용 ·
  쓰기 금지가 또 빠졌다(P1-5).
- 분석관이 훅을 실제 셸에서 재현해 실제 거부 기록에 탐침 줄이 쌓였다(P2-18 · P2-21). 분석관 전원이 scratchpad
  한 곳을 나눠 써서 계기 파일이 덮였다(P2-20).
- 사용자가 동의한 상한이 워크플로로 넘어가지 않았다(P1-6 · P1-8 · P1-9). 워크플로는 하위 에이전트 총 토큰을 잴 수
  없어(budget.spent() 는 턴 전체의 출력 토큰) 상한은 에이전트 수로 받는다.

## 계기

1. 순수 함수(`runRules` · 프롬프트 빌더 · `agentCap`)를 꺼내 node 로 부른다.
2. 워크플로 본문 전체를 런타임 전역(`agent` · `parallel` · `log` · `phase` · `args` · `budget`)을 흉내 낸 채 node 로
   돌려, 실제로 띄워지는 에이전트마다 브리프 · 폴더 · 상한 동작을 본다 — 호출 자리에서 인자를 빠뜨려도 여기서 걸린다.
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

# 분석 에이전트에게 가는 빌더 다섯 — (이름, 폴더 자리 `FOLDER` 를 둔 호출식)
_BUILDERS = {
    "finderPrompt": "finderPrompt({id: 'code', focus: 'f'}, 'ctx', 1, [], FOLDER)",
    "verifyPrompt": f"verifyPrompt({json.dumps(_F)}, 'ctx', FOLDER)",
    "completenessPrompt": "completenessPrompt([{id: 'code'}], [], 'scope', FOLDER)",
    "groupPrompt": f"groupPrompt([{json.dumps(_F)}, {json.dumps(_F)}], FOLDER)",
    "gapFinderPrompt": "gapFinderPrompt({domain: 'code', modality: 'm', why: 'w'}, 'ctx', FOLDER)",
}


def _function_source(text: str, name: str) -> str:
    m = re.search(rf"^function {name}\(.*?^\}}", text, re.S | re.M)
    assert m, f"`function {name}` 을 찾지 못했다 — 워크플로 구조가 바뀌었다"
    return m.group(0)


def _node(program: str):
    node = shutil.which("node")
    assert node, "node 가 없다 — 최초 설정(`npm install`)을 할 것. 못 잰 것은 통과가 아니다"
    # 프로그램은 stdin 으로 — 명령줄(`-e`)은 Windows 길이 한도에 걸린다 / stdin avoids the Windows command-line limit
    out = subprocess.run([node, "-"], input=program, capture_output=True, text=True, encoding="utf-8",
                         check=False, timeout=120)
    assert out.returncode == 0, out.stderr[-1500:]
    return json.loads(out.stdout)


def _js(names: list[str], expr: str):
    text = _WF.read_text(encoding="utf-8")
    src = "\n".join(_function_source(text, n) for n in names)
    return _node(f"{src}\nconsole.log(JSON.stringify({expr}))")


# ── 1. 순수 함수 ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("builder", sorted(_BUILDERS))
def test_every_analysis_brief_carries_the_run_rules_for_its_folder(builder):
    """🔴 다섯 빌더가 돌려주는 브리프에 실행 제약 전부가 실제로 들어간다 — 넘긴 폴더로 만든 줄까지."""
    folder = "007-retro:code:r1"
    rules, prompt = _js(["priorList", "runRules", builder],
                        f"[runRules({json.dumps(folder)}), {_BUILDERS[builder].replace('FOLDER', json.dumps(folder))}]")
    assert len(rules) >= 5, rules
    missing = [rule for rule in rules if rule not in prompt]
    assert not missing, f"{builder} 브리프에 빠진 실행 제약: {missing}"


@pytest.mark.parametrize("builder", sorted(_BUILDERS))
def test_a_brief_without_a_folder_is_refused(builder):
    """폴더를 빠뜨린 호출은 브리프를 만들지 않는다 — 기본 폴더로 조용히 겹치면 P2-20 이 그대로다."""
    got = _js(["priorList", "runRules", builder],
              f"(() => {{ try {{ {_BUILDERS[builder].replace('FOLDER', 'undefined')}; return 'built' }} "
              "catch (e) { return 'refused' } })()")
    assert got == "refused"


def test_the_folder_name_keeps_only_safe_characters():
    line = _js(["runRules"], "runRules('012-verify:code:같은 제목 a/b').at(-1)")
    m = re.search(r"`([^`]*)/`", line)
    assert m and m.group(1) == "012-verify-code-a-b", line


def test_the_probe_rule_redirects_both_hook_logs():
    """탐침 규칙이 거부 · 감사 기록 둘 다를 scratch 로 돌리게 한다 — 하나만 돌리면 다른 하나가 실제 기록에 쌓인다."""
    rules = _js(["runRules"], "runRules('x')")
    assert [("SCAMANAGER_HOOK_LOG" in r, "SCAMANAGER_HOOK_AUDIT_LOG" in r) for r in rules].count((True, True)) == 1, rules


@pytest.mark.parametrize("raw, want", [
    (None, {"cap": None, "unreadable": False}),          # 오지 않았다
    (80, {"cap": 80, "unreadable": False}),
    ("80", {"cap": 80, "unreadable": False}),            # args 가 JSON 문자열로 와도
    (" 90 ", {"cap": 90, "unreadable": False}),
    (0, {"cap": None, "unreadable": True}), (-5, {"cap": None, "unreadable": True}),
    (2.5, {"cap": None, "unreadable": True}), (True, {"cap": None, "unreadable": True}),
    ("1,600만", {"cap": None, "unreadable": True}), ("16M", {"cap": None, "unreadable": True}),
    ("abc", {"cap": None, "unreadable": True}),
])
def test_the_agent_cap_accepts_only_a_positive_integer_and_says_when_it_could_not_read_one(raw, want):
    assert _js(["agentCap"], f"agentCap({json.dumps(raw)})") == want


# ── 2. 워크플로 본문 전체 ─────────────────────────────────────────────────────────

# 차례는 워크플로가 관점을 도는 차례(code → docs → tooling)와 같다 — 묶기 번호가 이 목록의 차례다.
# 같은 관점에 제목 앞 24자가 같은 한글 finding 둘 · 다른 관점 · 같은 관점의 gap 둘 — 라벨만으로는 폴더가 겹치는 꼴(패스 반례).
_SAME_PREFIX = "게시 전 검사의 배선 범위와 이 창에서 더한 "
_FINDINGS = [
    {"domain": "code", "severity": "P1", "title": _SAME_PREFIX + "첫째", "claim": "c1"},
    {"domain": "code", "severity": "P2", "title": _SAME_PREFIX + "둘째", "claim": "c2"},
    {"domain": "code", "severity": "P2", "title": "README 시드 하나", "claim": "c3"},
    {"domain": "docs", "severity": "P2", "title": "문서 하나", "claim": "c5"},
    {"domain": "tooling", "severity": "P2", "title": "훅 기록 하나", "claim": "c4"},
]
_ROUND2 = [{"domain": "process", "severity": "P2", "title": "둘째 라운드 하나", "claim": "c6"}]
_GAPS = [{"domain": "process", "modality": "m1", "why": "w"}, {"domain": "process", "modality": "m2", "why": "w"}]

_HARNESS = r"""
const SRC = __SRC__
const S = __SCENARIO__
__RUN_RULES__
const AF = Object.getPrototypeOf(async function () {}).constructor
const body = new AF('agent', 'parallel', 'log', 'phase', 'args', 'budget', SRC.replace(/^export const meta/m, 'const meta'))
const calls = []
const logs = []
let gapN = 0
async function agent(prompt, o) {
  const m = /scratchpad 안 `([^`]*)\/`/.exec(prompt)
  calls.push({ label: o.label, folder: m ? m[1] : null, prompt })
  if (o.label.startsWith('scope:')) return { ok: true, pr_count: 0, prs: [], head: 'h', raw: '', unmeasured: [] }
  if (o.label.startsWith('retro:')) {
    const [, d, r] = o.label.split(':')
    const pool = r === 'r1' ? S.findings : r === 'r2' ? S.round2 : []
    return { findings: pool.filter((f) => f.domain === d) }
  }
  if (o.label.startsWith('group:')) {
    if (S.groupFails) throw new Error('no structured output')
    return { groups: S.groups[o.label] ?? [] }
  }
  const scripted = S.verdicts.find((v) => o.label.startsWith('verify:') && prompt.includes(`] ${v.title} (`))
  if (scripted) return { reason: 'scripted', ...scripted.verdict }
  if (o.label.startsWith('verify:')) {
    if (S.failAllVerify) return null
    if (S.failFirstVerify && !o.label.includes(':retry')) return null
    return { verdict: 'CONFIRMED', reason: 'ok' }
  }
  if (o.label === 'completeness') return { items: S.gaps }
  if (o.label.startsWith('gap:')) return { findings: [{ domain: 'process', severity: 'P2', title: 'gap ' + (gapN++), claim: 'g' }] }
  return null
}
const parallel = (fns) => Promise.all(fns.map((f) => f()))
;(async () => {
  const result = await body(agent, parallel, (s) => logs.push(String(s)), () => {}, S.args,
                            { total: null, spent: () => 12345, remaining: () => Infinity })
  const analysis = calls.filter((c) => !c.label.startsWith('scope:'))
  const missing = analysis.filter((c) => !c.folder || runRules(c.folder).some((r) => !c.prompt.includes(r))).map((c) => c.label)
  console.log(JSON.stringify({ calls: calls.map(({ label, folder }) => ({ label, folder })), missing, logs, result }))
})()
"""


def _run_workflow(**scenario):
    text = _WF.read_text(encoding="utf-8")
    full = {"findings": _FINDINGS, "round2": _ROUND2, "gaps": _GAPS, "failFirstVerify": False, "failAllVerify": False,
            "groups": {}, "groupFails": False, "verdicts": [], "args": {}, **scenario}
    program = (_HARNESS.replace("__SRC__", json.dumps(text)).replace("__SCENARIO__", json.dumps(full))
               .replace("__RUN_RULES__", _function_source(text, "runRules")))
    return _node(program)


def test_every_spawned_analysis_agent_gets_all_rules_and_its_own_folder():
    """🔴 실제로 띄워지는 분석 에이전트(finder · verify · 재시도 · completeness · gap)마다 실행 제약 전부와 자기 폴더를 받는다.
    같은 관점의 제목 앞 24자가 같은 한글 finding 둘, 같은 관점의 gap 둘도 폴더가 갈린다. 재시도는 첫 시도의 폴더를 쓴다."""
    out = _run_workflow(failFirstVerify=True, args={"agent_cap": 500})
    assert not out["missing"], f"실행 제약이나 폴더가 빠진 에이전트: {out['missing']}"
    analysis = [c for c in out["calls"] if not c["label"].startswith("scope:")]
    retry_label = re.compile(r".*:retry[0-9]+")  # crossVerify 가 재시도 라벨 끝에 붙이는 꼴 / the retry suffix crossVerify adds
    first = [c for c in analysis if not retry_label.fullmatch(c["label"])]
    retries = [c for c in analysis if retry_label.fullmatch(c["label"])]
    assert len({c["folder"] for c in first}) == len(first), [c["folder"] for c in first]
    # 모든 폴더는 순번으로 시작한다 — 라벨만으로 만든 폴더는 지금 유일해도 라벨 꼴이 바뀌면 겹친다.
    assert all(re.fullmatch(r"[0-9]{3}-[A-Za-z0-9_-]+", c["folder"]) for c in first), [c["folder"] for c in first]
    assert retries and all(r["folder"] in {c["folder"] for c in first} for r in retries), retries
    gap_folders = [c["folder"] for c in first if c["label"].startswith("gap:")]
    assert len(gap_folders) == 2 and len(set(gap_folders)) == 2, gap_folders
    assert out["result"]["budget"]["agents_used"] == len(out["calls"]), out["result"]["budget"]


def test_without_an_agreed_cap_the_run_says_so_and_reports_no_cap():
    out = _run_workflow()
    budget = out["result"]["budget"]
    assert budget["agent_cap"] is None and budget["cap_unreadable"] is False and budget["skipped_by_cap"] == [], budget
    assert any("상한이 넘어오지 않았다" in line for line in out["logs"]), out["logs"]


@pytest.mark.parametrize("cap", [1, 3])  # 1 = 범위 산출 에이전트만으로 이미 상한
def test_a_cap_stops_later_rounds_the_gap_round_and_the_boost_but_never_round_one(cap):
    """상한이 첫 라운드보다 작아도 첫 라운드는 돈다(0 라운드 회고는 회고가 아니다) — 그 뒤 단계는 건너뛰고 반환에 남긴다."""
    out = _run_workflow(failFirstVerify=False, args={"agent_cap": cap})
    result, budget = out["result"], out["result"]["budget"]
    assert result["rounds"] == 1 and result["findings_total"] == len(_FINDINGS), result
    assert budget["cap_reached"] is True and "discover-round-2" in budget["skipped_by_cap"], budget
    assert "completeness" in budget["skipped_by_cap"], budget
    assert not any(c["label"] == "completeness" for c in out["calls"]), "상한에 닿았는데 completeness 를 띄웠다"
    # 첫 라운드는 끝까지 돌아 상한을 넘긴다 — 그 사실을 로그와 반환에 남긴다(상한은 새 단계를 띄울지만 막는다).
    assert budget["agents_over_cap"] == budget["agents_used"] - cap > 0, budget
    assert any(re.search(r"라운드 1 이 상한을 넘겼다", line) for line in out["logs"]), out["logs"]


def test_a_cap_large_enough_lets_the_whole_run_through():
    """대조군 — 상한이 넉넉하면 2라운드 · gap 라운드까지 돌고 건너뛴 단계가 없다."""
    out = _run_workflow(args={"agent_cap": 500})
    budget = out["result"]["budget"]
    assert budget["skipped_by_cap"] == [] and budget["cap_reached"] is False, budget
    assert budget["agents_over_cap"] == 0, budget
    assert any(c["label"] == "completeness" for c in out["calls"])
    assert out["result"]["rounds"] >= 2, out["result"]


# 첫 라운드 뒤 띄운 에이전트 = 범위 산출 1 + finder 5 + 겹침 묶기 1 + verify 5(_FINDINGS) = 12.
_AFTER_ROUND_ONE = 1 + 5 + 1 + len(_FINDINGS)


@pytest.mark.parametrize("cap, round_two_starts", [(_AFTER_ROUND_ONE, False), (_AFTER_ROUND_ONE + 1, True)])
def test_the_cap_boundary_is_exact(cap, round_two_starts):
    """경계 — 띄운 수가 상한과 같으면 새 단계를 띄우지 않고, 하나 모자라면 띄운다(`<` 를 `<=` 로 바꾸면 갈린다)."""
    out = _run_workflow(args={"agent_cap": cap})
    started = any(c["label"].endswith(":r2") for c in out["calls"])
    assert started is round_two_starts, [c["label"] for c in out["calls"]]
    assert ("discover-round-2" in out["result"]["budget"]["skipped_by_cap"]) is (not round_two_starts)


@pytest.mark.parametrize("cap, boost_runs", [(3, False), (1000, True)])
def test_the_coverage_boost_respects_the_cap_and_says_when_it_was_skipped(cap, boost_runs):
    """검증이 모두 실패해 UNVERIFIED 가 남으면 보강 재검증이 뜬다 — 상한에 닿았으면 건너뛰고 그 사실을 남긴다."""
    out = _run_workflow(failAllVerify=True, args={"agent_cap": cap})
    budget = out["result"]["budget"]
    assert ("coverage-boost" in budget["skipped_by_cap"]) is (not boost_runs), budget
    assert any(re.search(r"coverage 보강 1회", line) for line in out["logs"]) is boost_runs, out["logs"]
    assert out["result"]["verdict_coverage"] == 0, out["result"]


def test_a_cap_equal_to_the_whole_run_reports_that_nothing_was_stopped():
    """상한이 끝까지 막은 것이 없으면 cap_reached 는 거짓이다 — 마지막 범위 산출 에이전트로 수가 상한에 닿아도."""
    whole = _run_workflow()["result"]["budget"]["agents_used"]
    budget = _run_workflow(args={"agent_cap": whole})["result"]["budget"]
    assert budget["agents_used"] == whole and budget["skipped_by_cap"] == [], budget
    assert budget["cap_reached"] is False and budget["agents_over_cap"] == 0, budget


def test_an_unreadable_cap_is_reported_not_silently_dropped():
    out = _run_workflow(args={"agent_cap": "1,600만"})
    budget = out["result"]["budget"]
    assert budget["cap_unreadable"] is True and budget["agent_cap"] is None, budget
    assert any("상한 값을 읽지 못했다" in line for line in out["logs"]), out["logs"]


def test_the_result_names_the_token_figure_for_what_it_is():
    """반환의 토큰 수는 턴 전체의 출력 토큰이라는 이름을 단다 — 하위 에이전트 총 토큰과 나란히 놓으면 단위가 섞인다."""
    budget = _run_workflow(args={"agent_cap": 500})["result"]["budget"]
    assert budget["output_tokens_spent"] == 12345 and "spent" not in budget, budget


# ── 3. 한 라운드의 겹침 묶기 (원장 #2027 P2-39) ────────────────────────────────────
#
# 관점들이 동시에 돌아 같은 결함을 다른 말로 내면 글자 키가 못 거르고 저마다 검증을 받았다. 검증 전에 한 번 묶는다 —
# 묶기는 비용을 줄일 뿐 결함을 지우지 못한다: 확정이 아니거나 검증관이 다르다고 한 보고는 따로 검증한다.


def _verified(out) -> list[str]:
    return [c["label"] for c in out["calls"] if c["label"].startswith("verify:")]


def _titles(items) -> list[str]:
    return sorted(f["title"] for f in items)


def test_the_same_defect_from_two_lenses_is_verified_once_at_the_higher_severity():
    """🔴 본체 — 묶인 둘은 검증 한 번이고, 심각도가 높은 쪽이 대표이며, 다른 보고는 결과에 남는다."""
    out = _run_workflow(groups={"group:r1": [[2, 1, 3]]}, round2=[], gaps=[])   # P2 · P1 · P2
    assert len(_verified(out)) == len(_FINDINGS) - 2, _verified(out)
    confirmed = out["result"]["confirmed"]
    rep = next(f for f in confirmed if f["also_reported"])
    assert (rep["title"], rep["severity"]) == (_FINDINGS[0]["title"], "P1")
    assert _titles(rep["also_reported"]) == _titles([_FINDINGS[1], _FINDINGS[2]])
    assert out["result"]["roi"]["grouped"] == 2, out["result"]["roi"]
    assert out["result"]["findings_total"] == len(_FINDINGS) - 2


@pytest.mark.parametrize("verdict", ["FALSE_POSITIVE", None])
def test_a_representative_that_is_not_confirmed_does_not_bury_the_others(verdict):
    """🔴 대표가 기각되거나 판정을 못 받으면 묶였던 보고를 저마다 검증한다 — 대표의 오류가 다른 보고를 지우지 않는다."""
    out = _run_workflow(groups={"group:r1": [[1, 4]]}, round2=[], gaps=[],
                        verdicts=[{"title": _FINDINGS[0]["title"], "verdict": {"verdict": verdict}}])
    assert _FINDINGS[3]["title"] in _titles(out["result"]["confirmed"]), out["result"]["confirmed"]
    assert out["result"]["roi"]["grouped"] == 0, out["result"]["roi"]
    assert out["result"]["findings_total"] == len(_FINDINGS)


def test_the_verifier_can_split_a_report_that_is_a_different_defect():
    """검증관이 «다른 결함» 이라고 한 번호만 따로 검증한다 — 나머지는 묶인 채다."""
    out = _run_workflow(groups={"group:r1": [[1, 4, 5]]}, round2=[], gaps=[],
                        verdicts=[{"title": _FINDINGS[0]["title"], "verdict": {"verdict": "CONFIRMED", "not_same": [2]}}])
    rep = next(f for f in out["result"]["confirmed"] if f["also_reported"])
    assert _titles(rep["also_reported"]) == [_FINDINGS[3]["title"]]
    assert _FINDINGS[4]["title"] in _titles(out["result"]["confirmed"])


@pytest.mark.parametrize("extra", [{"also_reported": []}, {"title": "문서 하나", "not_same": [1]}, {"severity": "P2", "claim": "x"}])
def test_a_verdict_cannot_rewrite_the_finding_it_judges(extra):
    """🔴 검증 답에 섞인 다른 칸은 버린다 — 보고의 제목 · 묶음을 덮으면 묶인 보고가 결과에서 사라진다."""
    out = _run_workflow(groups={"group:r1": [[1, 4]]}, round2=[], gaps=[],
                        verdicts=[{"title": _FINDINGS[0]["title"], "verdict": {"verdict": "CONFIRMED", **extra}}])
    confirmed = out["result"]["confirmed"]
    seen = _titles(confirmed) + [f["title"] for c in confirmed for f in c["also_reported"]]
    assert sorted(seen) == _titles(_FINDINGS)
    first = next(f for f in confirmed if f["title"] == _FINDINGS[0]["title"])
    assert (first["severity"], first["claim"]) == ("P1", "c1")


@pytest.mark.parametrize("scenario", [
    {"groupFails": True},
    {"groups": {"group:r1": [[1], [], [0, 2], [2, 99], [3, 3], ["1", 2], "12", None]}},   # 하나뿐 · 범위 밖 · 되풀이 · 글자
    {"groups": {"group:r1": None}},
])
def test_an_unusable_grouping_verifies_every_finding(scenario):
    """🔴 묶기가 실패하거나 못 쓸 답이면 묶지 않는다 — 전건 검증이 기본값이다."""
    out = _run_workflow(round2=[], gaps=[], **scenario)
    assert len(_verified(out)) == len(_FINDINGS), _verified(out)
    assert _titles(out["result"]["confirmed"]) == _titles(_FINDINGS)


def test_a_finding_belongs_to_one_group_only():
    """두 묶음에 든 번호는 먼저 온 묶음에만 든다 — 뒤 묶음은 버리고 따로 검증한다(빠지는 것이 없다)."""
    out = _run_workflow(groups={"group:r1": [[1, 2], [2, 3]]}, round2=[], gaps=[])
    result = out["result"]
    seen = _titles(result["confirmed"]) + [f["title"] for c in result["confirmed"] for f in c["also_reported"]]
    assert sorted(seen) == _titles(_FINDINGS)


@pytest.mark.parametrize("n", [1, len(_FINDINGS)])
def test_a_finder_cannot_bring_its_own_grouping(n):
    """관점이 `also_reported` 를 달고 와도 버린다 — 그 칸은 묶기만 쓴다(꼴이 틀리면 워크플로가 멈췄다)."""
    out = _run_workflow(findings=[dict(f, also_reported="x") for f in _FINDINGS[:n]], round2=[], gaps=[])
    assert _titles(out["result"]["confirmed"]) == _titles(_FINDINGS[:n])
    assert out["result"]["roi"]["grouped"] == 0


def test_a_round_with_one_finding_spawns_no_grouping_agent():
    out = _run_workflow(findings=_FINDINGS[:1], round2=[], gaps=[])
    assert not [c for c in out["calls"] if c["label"].startswith("group:")]


def test_the_gap_round_is_grouped_too():
    out = _run_workflow(groups={"group:gap": [[1, 2]]}, round2=[])
    assert out["result"]["roi"]["grouped"] == 1, out["result"]["roi"]


# ── 4. 분석 트리 · 종료 범위 재확인 (원장 #1999 M01) ───────────────────────────────


def _prompts(**scenario) -> dict[str, str]:
    """실제로 띄운 에이전트의 라벨 → 브리프 / label to brief of every spawned agent."""
    text = _WF.read_text(encoding="utf-8")
    full = {"findings": _FINDINGS, "round2": _ROUND2, "gaps": _GAPS, "failFirstVerify": False, "failAllVerify": False,
            "groups": {}, "groupFails": False, "verdicts": [], "args": {}, **scenario}
    harness = _HARNESS.replace("calls.map(({ label, folder }) => ({ label, folder }))", "calls")
    program = (harness.replace("__SRC__", json.dumps(text)).replace("__SCENARIO__", json.dumps(full))
               .replace("__RUN_RULES__", _function_source(text, "runRules")))
    return {f"{i}:{c['label']}": c["prompt"] for i, c in enumerate(_node(program)["calls"])}


def test_every_agent_is_told_which_tree_to_read():
    """🔴 띄우는 에이전트 전부(범위 산출 포함)가 분석 트리 경로를 받는다 — 세션의 작업 폴더가 다른 워크트리여도."""
    tree = "F:/wt/retro-tree"
    prompts = _prompts(args={"tree": tree})
    assert prompts and not [label for label, prompt in prompts.items() if tree not in prompt]
    assert not [label for label, prompt in _prompts().items() if tree in prompt]


def test_a_run_without_a_tree_says_so():
    assert any("분석 트리가 넘어오지 않았다" in line for line in _run_workflow()["logs"])
    out = _run_workflow(args={"tree": "F:/wt/retro-tree"})
    assert not any("분석 트리가 넘어오지 않았다" in line for line in out["logs"])
    assert out["result"]["analysis_tree"] == "F:/wt/retro-tree"
    assert _run_workflow()["result"]["analysis_tree"] is None


_CLOSING = "if (o.label.startsWith('scope:')) return"


def _run_with_closing(answer: str):
    """종료 범위 재확인의 답만 바꾼다 / change only the closing scope answer."""
    text = _WF.read_text(encoding="utf-8")
    full = {"findings": [], "round2": [], "gaps": [], "failFirstVerify": False, "failAllVerify": False,
            "groups": {}, "groupFails": False, "verdicts": [], "args": {}}
    assert _HARNESS.count(_CLOSING) == 1
    harness = _HARNESS.replace(_CLOSING, f"if (o.label === 'scope:closing') {{ {answer} }}\n  {_CLOSING}")
    program = (harness.replace("__SRC__", json.dumps(text)).replace("__SCENARIO__", json.dumps(full))
               .replace("__RUN_RULES__", _function_source(text, "runRules")))
    return _node(program)["result"]


@pytest.mark.parametrize("answer", ["return { ok: false, raw: 'boom' }", "return null", "throw new Error('x')"])
def test_a_failed_closing_check_is_not_the_same_as_no_drift(answer):
    """🔴 종료 재확인을 못 했으면 «범위 이동 없음» 과 다른 값이다."""
    result = _run_with_closing(answer)
    assert result["scope_drift_during_run"] is None and result["scope_recheck"] == "not-measured", result


def test_a_closing_check_that_ran_says_measured_and_names_the_drift():
    ok = "return { ok: true, pr_count: 0, prs: [], head: 'h', raw: '', unmeasured: [] }"
    assert _run_with_closing(ok)["scope_recheck"] == "measured"
    moved = _run_with_closing(ok.replace("prs: []", "prs: [7]").replace("head: 'h'", "head: 'h2'"))
    assert moved["scope_recheck"] == "measured" and moved["scope_drift_during_run"]["added"] == [7], moved


def test_the_result_carries_the_head_the_agents_actually_read():
    """보고서의 분석 `head` 는 시작 때의 것이다 — 도는 동안 머지된 PR 이 다음 창에 든다."""
    moved = _run_with_closing("return { ok: true, pr_count: 1, prs: [7], head: 'h2', raw: '', unmeasured: [] }")
    assert moved["analysis_head"] == "h", moved
