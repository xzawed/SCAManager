"""E2E 샤드 — 나눠 돌려도 «전부 한 번씩 돌았다» 를 잰다 ([WBS] #2027 P2-37).
Sharded E2E: the collecting job proves that every collected test ran exactly once.

샤드 하나가 비거나, 보고가 빠지거나, 샤드마다 모은 시험이 다르면 red 다(못 재면 red).
An empty shard, a missing report, or shards that collected different tests are all red.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scripts import e2e_shards as es

_ROOT = Path(__file__).resolve().parents[3]
_ALL = [f"test_a.py::test_{i}" for i in range(7)]


def _report(shard, of=3, collected=None, ran=None):
    collected = _ALL if collected is None else collected
    return {"shard": shard, "of": of, "collected": collected,
            "ran": collected[shard - 1::of] if ran is None else ran}


def _good():
    return [_report(1), _report(2), _report(3)]


# --- 1. 판정 -----------------------------------------------------------------------------


def test_every_test_ran_exactly_once_is_green():
    code, line = es.judge(_good(), baseline=7)
    assert code == 0 and "7" in line, line


@pytest.mark.parametrize("reports,why", [
    ([], "보고"),
    ([_report(1), _report(2)], "빠진 샤드"),
    ([_report(1), _report(2), _report(2)], "샤드 번호"),
    ([_report(1), _report(2), _report(3, of=4)], "전체 수"),
    ([_report(1), _report(2), _report(3, collected=_ALL[:6])], "서로 다르다"),
    ([_report(1), _report(2), _report(3, ran=[])], "돌지 않은"),
    ([_report(1), _report(2), _report(3, ran=[_ALL[2]])], "돌지 않은"),
    ([_report(1), _report(2), _report(3, ran=[_ALL[0], _ALL[2], _ALL[5]])], "두 번"),
    ([_report(1), _report(2), _report(3, ran=[_ALL[2], _ALL[5], "test_b.py::test_x"])], "모으지 않은"),
    ([_report(i, collected=[]) for i in (1, 2, 3)], "0건"),
    ([_report(1), _report(2), {"shard": 3}], "꼴"),
    ([_report(1), _report(2), []], "꼴"),
    ([_report(1), _report(2), {**_report(3), "shard": True}], "꼴"),
    ([_report(1), _report(2), {**_report(3), "ran": [1]}], "꼴"),
])
def test_anything_missing_or_doubled_is_red(reports, why):
    code, line = es.judge(reports, baseline=1)
    assert code == 1 and why in line, line


def test_fewer_than_the_baseline_or_no_baseline_is_red():
    assert es.judge(_good(), baseline=8)[0] == 1
    assert es.judge(_good(), baseline=None)[0] == 1


def test_main_reads_every_report_in_the_folder(tmp_path):
    for report in _good():
        (tmp_path / f"shard-{report['shard']}.json").write_text(json.dumps(report), encoding="utf-8")
    lines = []
    assert es.main([str(tmp_path)], baseline=7, out=lines.append) == 0, lines
    (tmp_path / "shard-3.json").write_text("{", encoding="utf-8")
    assert es.main([str(tmp_path)], baseline=7, out=lines.append) == 1, lines
    assert es.main([str(tmp_path / "absent")], baseline=7, out=lines.append) == 1, lines


# --- 2. conftest 의 나누기 — 실제 pytest 로 ----------------------------------------------------


def _pytest(folder, *args):
    # 이 리포의 훅만 옮긴 작은 스위트 — 브라우저 없이 같은 코드가 나눈다 / the same hook code, no browser
    return subprocess.run([sys.executable, "-m", "pytest", str(folder), "-q", "-p", "no:asyncio", "-p", "no:cacheprovider",
                           "--rootdir", str(folder), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False, cwd=str(folder))


@pytest.fixture(name="suite")
def _suite(tmp_path):
    source = (_ROOT / "e2e" / "conftest.py").read_text(encoding="utf-8")
    start = source.index("_SKIP_ALLOWLIST = ")
    end = source.index("# ── admin 도달")
    (tmp_path / "conftest.py").write_text(
        "import json\nimport re\nfrom pathlib import Path\n\nimport pytest\n\n" + source[start:end], encoding="utf-8")
    (tmp_path / "SKIP_ALLOWLIST").write_text("test_a.py::test_skipped  # 사유\n", encoding="utf-8")
    (tmp_path / "test_a.py").write_text(
        "import pytest\n\n@pytest.mark.parametrize('n', range(6))\ndef test_n(n):\n    assert n >= 0\n\n"
        "@pytest.mark.skip(reason='x')\ndef test_skipped():\n    pass\n", encoding="utf-8")
    return tmp_path


def test_three_shards_together_run_the_whole_suite(suite):
    reports = []
    for shard in (1, 2, 3):
        path = suite / f"shard-{shard}.json"
        proc = _pytest(suite, f"--e2e-shard={shard}/3", f"--e2e-shard-report={path}", "--e2e-strict-skips")
        assert proc.returncode == 0, proc.stdout
        reports.append(json.loads(path.read_text(encoding="utf-8")))
    assert [len(r["ran"]) for r in reports] == [3, 2, 2]
    code, line = es.judge(reports, baseline=7)
    assert code == 0, line


@pytest.mark.parametrize("value", ["0/3", "4/3", "1", "a/3", "1/0", "1/3/5", ""])
def test_an_unreadable_shard_stops_the_run(suite, value):
    """꼴이 틀리면 «나누지 않고 전부» 도 «0건» 도 아니라 멈춘다."""
    proc = _pytest(suite, f"--e2e-shard={value}")
    assert proc.returncode not in (0, 5), proc.stdout
    assert "passed" not in proc.stdout


def test_a_shard_that_would_be_empty_is_red(suite):
    proc = _pytest(suite, "--e2e-shard=9/9")
    assert proc.returncode != 0, proc.stdout


def test_an_unexpected_skip_is_still_red_inside_a_shard(suite):
    (suite / "SKIP_ALLOWLIST").write_text("", encoding="utf-8")
    codes = [_pytest(suite, f"--e2e-shard={s}/3", "--e2e-strict-skips").returncode for s in (1, 2, 3)]
    assert sorted(codes) == [0, 0, 1], codes


@pytest.mark.parametrize("body", ["assert False", "pass"], ids=["fails", "passes"])
def test_an_expected_failure_needs_an_allowlist_entry_too(suite, body):
    """xfail 은 깨진 시험을 초록으로 만든다 — skip 과 같은 목록으로 막는다 / xfail goes through the same allowlist."""
    (suite / "test_b.py").write_text(
        f"import pytest\n\n@pytest.mark.xfail(reason='x')\ndef test_x():\n    {body}\n", encoding="utf-8")
    proc = _pytest(suite, "--e2e-strict-skips")
    assert proc.returncode == 1 and "test_b.py::test_x" in proc.stdout, proc.stdout
    (suite / "SKIP_ALLOWLIST").write_text("test_a.py::test_skipped  # 사유\ntest_b.py::test_x  # 사유\n", encoding="utf-8")
    assert _pytest(suite, "--e2e-strict-skips").returncode == 0


# --- 3. CI 배선 ----------------------------------------------------------------------------


def _jobs():
    return yaml.safe_load((_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]


def test_the_shard_total_comes_from_the_matrix():
    """전체 수를 따로 적지 않는다 — matrix 를 늘리거나 줄여도 나누기와 모으기가 같은 수를 본다."""
    job = _jobs()["e2e-shard"]
    shards = job["strategy"]["matrix"]["shard"]
    assert shards == list(range(1, len(shards) + 1)) and len(shards) >= 2, shards
    assert job["strategy"]["fail-fast"] is False, "한 샤드의 실패가 다른 샤드의 결과를 지운다"
    run = next(s["run"] for s in job["steps"] if s.get("name") == "Run E2E suite")
    assert "--e2e-shard=${{ matrix.shard }}/${{ strategy.job-total }}" in run, run


def test_the_required_job_judges_the_shards():
    """🔴 필수 검사 «E2E (Playwright)» 는 샤드가 실패 · 취소 · 건너뜀이면 red 다 — 건너뜀은 성공으로 취급되기 때문이다."""
    job = _jobs()["e2e"]
    assert job["name"] == "E2E (Playwright)"
    assert job["needs"] == ["e2e-shard"] and job["if"] == "always()"
    first = job["steps"][0]
    assert first["env"] == {"SHARDS": "${{ needs.e2e-shard.result }}"} and "if" not in first
    assert first["run"].strip() == '[ "$SHARDS" = "success" ]'
    assert not any("if" in s or s.get("continue-on-error") for s in job["steps"]), "모으는 스텝은 건너뛰지 않는다"
    assert "continue-on-error" not in job and "continue-on-error" not in _jobs()["e2e-shard"]
    last = job["steps"][-1]["run"]
    assert re.fullmatch(r"python3 scripts/e2e_shards\.py e2e-shards", last.strip()), last


def test_the_shard_reports_reach_the_collecting_job():
    jobs = _jobs()
    upload = [s for s in jobs["e2e-shard"]["steps"] if s.get("with", {}).get("name") == "e2e-shard-report-${{ matrix.shard }}"]
    download = [s for s in jobs["e2e"]["steps"] if str(s.get("uses", "")).startswith("actions/download-artifact@")]
    assert len(upload) == 1 and len(download) == 1
    assert upload[0]["with"]["if-no-files-found"] == "error" and upload[0]["with"]["overwrite"] is True
    assert download[0]["with"] == {"pattern": "e2e-shard-report-*", "path": "e2e-shards", "merge-multiple": True}
