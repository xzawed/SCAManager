"""고정 검토 워크플로(`.claude/workflows/claim-review.mjs`) — Grok 을 못 쓸 때의 외부 판정 대신(원장 #1963 N04 P2-34 · P2-38 · P2-39).

작성자가 판정을 끌 수 없어야 한다 — 인자는 PR 번호와 주장 하나뿐이고(그 밖은 거부), 바뀐 내용은 워크플로가 PR 에서 스스로
읽으며, 위협 모형 · 프롬프트는 파일에 고정된다. 시험은 node 로 그 스크립트를 가짜 `agent` 와 함께 실제로 돌린다.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _ROOT / ".claude" / "workflows" / "claim-review.mjs"


def _run(args: object, tmp_path: Path) -> subprocess.CompletedProcess:
    """워크플로 본문을 async 함수로 감싸 가짜 agent · phase 와 함께 돌린다 — 그 agent 가 받은 프롬프트 · 선택을 찍는다.
    Wrap the workflow body in an async function and run it with a fake agent that echoes what it received."""
    node = shutil.which("node")
    assert node, "node 가 없다 — 워크플로를 못 재면 red 다"
    body = _SCRIPT.read_text(encoding="utf-8").replace("export const meta", "const meta", 1)
    harness = (
        "const calls = [];\n"
        "const agent = async (prompt, opts) => { calls.push({prompt, opts}); "
        "return {verdict: 'WEAKENED', tried: ['a', 'b', 'c'], counterexamples: [], summary: 's'}; };\n"
        "const phase = () => {}; const log = () => {};\n"
        f"const args = {json.dumps(args)};\n"
        f"(async () => {{\n{body}\n}})().then(r => console.log(JSON.stringify({{ok: true, r, calls}})),"
        " e => console.log(JSON.stringify({ok: false, error: String(e && e.message || e)})));\n"
    )
    probe = tmp_path / "probe.mjs"
    probe.write_text(harness, encoding="utf-8")
    return subprocess.run([node, str(probe)], capture_output=True, text=True, encoding="utf-8", timeout=60)


def _result(args, tmp_path):
    done = _run(args, tmp_path)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_workflow_is_named_claim_review():
    meta = re.search(r"export const meta = \{(.*?)\n\}", _SCRIPT.read_text(encoding="utf-8"), re.S)
    assert meta and re.search(r"name:\s*'claim-review'", meta.group(1))


def test_a_valid_call_spawns_one_reviewer_that_reads_the_pr_itself(tmp_path):
    out = _result({"pr": 1985, "claim": "위임 머지는 원장 항목 없이는 막힌다"}, tmp_path)
    assert out["ok"], out
    assert len(out["calls"]) == 1
    prompt = out["calls"][0]["prompt"]
    assert "gh pr diff 1985" in prompt and "위임 머지는 원장 항목 없이는 막힌다" in prompt
    assert out["calls"][0]["opts"]["schema"]["properties"]["verdict"]["enum"] == ["SURVIVES", "WEAKENED", "BROKEN"]


def test_args_given_as_a_json_string_are_read(tmp_path):
    """런타임은 args 를 JSON 문자열로도 넘긴다 — 다른 워크플로처럼 풀어 읽는다(Cursor #1986)."""
    out = _result(json.dumps({"pr": 1985, "claim": "위임 머지는 원장 항목 없이는 막힌다"}), tmp_path)
    assert out["ok"], out
    assert len(out["calls"]) == 1 and "gh pr diff 1985" in out["calls"][0]["prompt"]


@pytest.mark.parametrize("args", [
    pytest.param("{pr: 1985", id="broken-json-string"),
    pytest.param(json.dumps([1985, "주장"]), id="json-array-string"),
    pytest.param({"pr": 1985, "claim": "주장", "excerpt": "작성자가 고른 발췌"}, id="author-picked-excerpt"),
    pytest.param({"pr": 1985, "claim": "주장", "threat": "EXOTIC 만"}, id="author-picked-threat-model"),
    pytest.param({"claim": "주장"}, id="no-pr"),
    pytest.param({"pr": "1985; rm -rf /", "claim": "주장"}, id="pr-is-not-a-number"),
    pytest.param({"pr": 1985, "claim": "  "}, id="empty-claim"),
    pytest.param(None, id="no-args"),
])
def test_anything_but_a_pr_number_and_one_claim_is_refused(args, tmp_path):
    out = _result(args, tmp_path)
    assert not out["ok"] and not out.get("calls"), out
