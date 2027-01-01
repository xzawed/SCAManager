"""주간 점검 — 사람이 기억해야 했던 의존성 보류 · 엔진 판 · 열린 PR · 열린 경고를 기계가 재서 이슈 하나에 알린다.

The weekly watch measures dependency holds, engine versions, waiting Dependabot PRs and open alerts into one issue.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess

import pytest
import yaml

from scripts import weekly_watch as watch

_ROOT = watch.ROOT
_WORKFLOW = _ROOT / ".github" / "workflows" / "semgrep-audit-weekly.yml"
_NOW = dt.datetime(2026, 12, 28, tzinfo=dt.timezone.utc)


def _done(stdout="", code=0):
    return subprocess.CompletedProcess([], code, stdout, "")


# ── 보류 / holds ──────────────────────────────────────────────────────────


def _answers(**changed):
    """보류마다 «적어 둔 값 그대로» 를 답하는 가짜 원천 / a fake source answering every recorded value."""
    def fetch(url):
        hold = next(h for h in watch.HOLDS if h.url == url)
        same = [h for h in watch.HOLDS if h.url == url]
        if hold.field == "requires_dist":
            return {"info": {"requires_dist": [changed.get(h.key, h.recorded) for h in same]}}
        return {hold.field: {h.package: changed.get(h.key, h.recorded) for h in same}}
    return fetch


def test_an_unchanged_hold_is_silent():
    assert watch.HOLDS, "보류 목록이 비었다 — 이 시험이 재는 것이 없다"
    assert watch.hold_items(_answers()) == []


@pytest.mark.parametrize("hold", watch.HOLDS, ids=lambda h: h.key)
def test_a_changed_hold_is_reported(hold):
    """🔴 풀린 보류를 아무도 알려 주지 않아 두 달 묻힌 적이 있다 — 적어 둔 값에서 달라지면 알린다."""
    new = f"{hold.package}>=99" if hold.field == "requires_dist" else ">=99"
    (item,) = watch.hold_items(_answers(**{hold.key: new}))
    assert item.key == f"hold:{hold.key}" and new in item.text and hold.recorded in item.text


def test_a_hold_that_cannot_be_measured_is_reported():
    def broken(url):
        raise OSError("dns")
    items = watch.hold_items(broken)
    assert len(items) == len(watch.HOLDS) and all("못 쟀다" in i.text for i in items)


# witness-corpus: 선택 설치에만 드는 요구의 다른 적는 꼴 — PEP 508 은 빈칸 없이도, 좌우를 바꿔도 받는다
_OPTIONAL_REQUIREMENTS = ["{name}>=9; extra=='all'", "{name}>=9; 'all' == extra", "{name}>=9 ; python_version<'4' and extra  ==  \"cli\""]


@pytest.mark.parametrize("spelling", _OPTIONAL_REQUIREMENTS)
def test_an_optional_requirement_is_not_the_hold(spelling):
    """선택 설치의 요구는 우리가 깔 때의 제약이 아니다 / a requirement of an extra does not constrain our install."""
    def fetch(url):
        doc = _answers()(url)
        if "info" in doc:
            doc["info"]["requires_dist"] += [spelling.format(name=h.package) for h in watch.HOLDS if h.url == url]
        return doc
    assert any(h.field == "requires_dist" for h in watch.HOLDS)
    assert watch.hold_items(fetch) == []


def test_a_dropped_requirement_is_a_change():
    """요구 자체가 사라져도 달라진 것이다 / a requirement that disappears is a change too."""
    items = watch.hold_items(lambda url: {"info": {"requires_dist": []}})
    assert len(items) == len(watch.HOLDS)


@pytest.mark.parametrize("answer", [{"mcp==1.29.0": None}, "mcp==1.29.0", [{"mcp": 1}], 3, "", {}, False],
                         ids=["dict", "str", "list-of-dicts", "number", "empty-str", "empty-dict", "false"])
def test_a_requirement_list_of_another_shape_is_not_measured(answer):
    """🔴 꼴이 다른 답에서 우연히 같은 글자를 읽고 «그대로다» 라고 하지 않는다."""
    items = {i.key: i.text for i in watch.hold_items(lambda url: {"info": {"requires_dist": answer}})}
    assert "못 쟀다" in items["hold:semgrep-mcp"], items


# ── 엔진 / engines ────────────────────────────────────────────────────────


def test_every_release_download_in_the_dockerfile_is_watched():
    """🔴 Dockerfile 에 엔진을 더하면 저절로 점검 대상이 된다 — 목록을 따로 적지 않는다."""
    text = (_ROOT / "Dockerfile").read_text(encoding="utf-8")
    pins = watch.engine_pins(text)
    assert text.count("/releases/download/") == sum(p.source.startswith("github:") and p.name != "solc" for p in pins) > 0
    assert {"rubocop", "solc", "node", "go"} <= {p.name for p in pins}


def test_an_engine_behind_the_latest_is_reported_and_an_equal_one_is_not():
    pins = [watch.Pin("a", "1.2.3", "github:o/a"), watch.Pin("b", "2.0.0", "github:o/b")]
    (item,) = watch.engine_items(pins, lambda pin: "1.10.0" if pin.name == "a" else "2.0.0", _NOW)
    assert item.key == "engine:a" and "1.2.3" in item.text and "1.10.0" in item.text


def test_an_engine_that_cannot_be_measured_is_reported():
    def broken(pin):
        raise ValueError("no tag")
    (item,) = watch.engine_items([watch.Pin("a", "1", "github:o/a")], broken, _NOW)
    assert "못 쟀다" in item.text


@pytest.mark.parametrize("tag", ["null", "stable", ""])
def test_a_release_tag_without_a_number_is_not_read_as_up_to_date(tag):
    """🔴 숫자가 없는 태그는 «뒤처지지 않았다» 가 아니라 «못 쟀다» 다."""
    (item,) = watch.engine_items([watch.Pin("a", "1.0", "github:o/a")], lambda pin: tag, _NOW)
    assert "못 쟀다" in item.text


@pytest.mark.parametrize(("end", "count"), [("2027-01-30", 1), ("2026-04-30", 1), ("2028-04-30", 0)])
def test_node_is_judged_by_its_end_of_life(end, count):
    """Node 는 최신판이 아니라 지원이 끝나는 날로 잰다 — 반년 안이면 알린다."""
    assert len(watch.engine_items([watch.Pin("node", "24", "node")], lambda pin: end, _NOW)) == count


# ── PR · 경고 / PRs and alerts ─────────────────────────────────────────────


def test_only_dependabot_prs_older_than_the_grace_are_reported():
    prs = [
        {"number": 1, "title": "old bump", "createdAt": "2026-12-20T00:00:00Z", "author": {"login": "app/dependabot"}},
        {"number": 2, "title": "new bump", "createdAt": "2026-12-27T00:00:00Z", "author": {"login": "app/dependabot"}},
        {"number": 3, "title": "mine", "createdAt": "2026-12-01T00:00:00Z", "author": {"login": "someone"}},
    ]
    (item,) = watch.pr_items(lambda args: _done(json.dumps(prs)), _NOW)
    assert item.key == "pr:1" and "#1" in item.text and "8일" in item.text


def test_open_alerts_are_reported():
    alerts = [[{"number": 9, "rule": {"id": "py/x"}, "most_recent_instance": {"location": {"path": "src/a.py"}}}]]
    (item,) = watch.alert_items(lambda args: _done(json.dumps(alerts)))
    assert item.key == "alert:9" and "py/x" in item.text and "src/a.py" in item.text


@pytest.mark.parametrize("collect", [lambda gh: watch.pr_items(gh, _NOW), watch.alert_items], ids=["pr", "alert"])
@pytest.mark.parametrize("answer", [_done("", 1), _done("not json")], ids=["실패", "깨진 답"])
def test_a_failed_listing_is_not_read_as_nothing(collect, answer):
    (item,) = collect(lambda args: answer)
    assert "못 쟀다" in item.text


# ── 앱 감사 / app audit ────────────────────────────────────────────────────


def test_the_app_audit_result_is_reported_only_on_failure(tmp_path):
    report = tmp_path / "app.txt"
    report.write_text("Found 1 known vulnerability\nname x", encoding="utf-8")
    assert watch.audit_items("0", report) == []
    (item,) = watch.audit_items("1", report)
    assert item.key == "app-audit"
    assert len(watch.audit_items("", tmp_path / "missing.txt")) == 1, "감사가 안 돌았는데 조용하다"


# ── npm 감사 / npm audit ──────────────────────────────────────────────────


def _npm(*advisories, **extra):
    """npm audit 의 답 — 취약하면 종료 코드가 1 이다. / An npm audit answer; it exits 1 when something is found."""
    found = {"pkg": {"via": ["other", *advisories]}, "parent": {"via": ["pkg"]}} if advisories else {}
    return lambda: _done(json.dumps({"vulnerabilities": found, **extra}), 1 if advisories else 0)


def _advisory(ghsa, name="minimatch"):
    return {"url": f"https://github.com/advisories/{ghsa}", "name": name, "severity": "high", "title": "ReDoS"}


def test_an_npm_advisory_is_reported_once_by_its_id(monkeypatch):
    """🔴 고치는 PR 이 열리지 않는 npm 권고는 어느 점검에도 나오지 않았다."""
    monkeypatch.setattr(watch, "NPM_ACCEPTED", frozenset())
    (item,) = watch.npm_items(_npm(_advisory("GHSA-aaaa-bbbb-cccc"), _advisory("GHSA-aaaa-bbbb-cccc")))
    assert item.key == "npm:GHSA-aaaa-bbbb-cccc"
    assert "minimatch" in item.text and "high" in item.text and "ReDoS" in item.text


def test_an_accepted_npm_advisory_is_silent_and_a_new_one_beside_it_is_not():
    assert watch.NPM_ACCEPTED, "받아들인 권고 목록이 비었다 — 이 시험이 재는 것이 없다"
    accepted = [_advisory(ghsa, "domutils") for ghsa in sorted(watch.NPM_ACCEPTED)]
    assert watch.npm_items(_npm(*accepted)) == []
    assert [i.key for i in watch.npm_items(_npm(*accepted, _advisory("GHSA-new0-new0-new0")))] == ["npm:GHSA-new0-new0-new0"]


def test_an_accepted_npm_advisory_that_is_gone_is_reported_for_removal():
    """받아들인 까닭이 사라지면 목록에서도 지운다 — 남겨 두면 다시 생겨도 조용하다. 못 쟀으면 사라졌다고 하지 않는다."""
    first, *others = sorted(watch.NPM_ACCEPTED)
    (item,) = watch.npm_items(_npm(*[_advisory(ghsa) for ghsa in others]))
    assert item.key == f"npm-accepted:{first}" and "NPM_ACCEPTED" in item.text
    assert [i.key for i in watch.npm_items(_no_npm)] == ["npm:audit"]


def _no_npm():
    raise OSError("npm 이 없다")


def _slow_npm():
    raise subprocess.TimeoutExpired("npm", 120)


# witness-corpus: npm audit 이 재지 못했을 때의 답 — 등록소 오류(JSON) · 빈 출력 · 다른 글 · 모양이 다른 JSON · npm 없음 · 시간 초과
@pytest.mark.parametrize("run", [
    lambda: _done('{"error": {"code": "ENOAUDIT"}}', 1), lambda: _done("", 1), lambda: _done("npm ERR!", 1),
    lambda: _done("[]"), lambda: _done('{"vulnerabilities": {"a": {}}}', 1), lambda: _done('{"vulnerabilities": {}}', 1),
    _npm({"title": "주소 없음"}), _no_npm, _slow_npm,
], ids=["오류 답", "빈 출력", "글", "다른 모양", "via 없음", "찾았다는데 목록이 비었다", "주소 없는 권고", "npm 없음", "시간 초과"])
def test_an_npm_audit_that_did_not_finish_is_reported(run):
    (item,) = watch.npm_items(run)
    assert item.key == "npm:audit" and re.search(r"못 쟀다\(\w+\)", item.text), item.text  # 까닭의 종류까지 / with its kind


def test_the_npm_audit_reads_the_lock_file_without_installing(monkeypatch):
    """패키지의 코드를 돌리지 않는다 — 잠금 파일만 읽는다."""
    asked = []
    monkeypatch.setattr(watch, "NPM_ACCEPTED", frozenset())
    monkeypatch.setattr(watch.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(watch.subprocess, "run", lambda args, **kw: asked.append((args, kw)) or _done('{"vulnerabilities": {}}'))
    assert watch.npm_items() == []
    (args, kw), = asked
    assert args == ["/bin/npm", "audit", "--package-lock-only", "--json"] and kw["cwd"] == str(_ROOT) and kw["timeout"]
    monkeypatch.setattr(watch.shutil, "which", lambda name: None)
    assert watch.npm_items()[0].key == "npm:audit"


def test_collecting_includes_the_npm_audit(monkeypatch, tmp_path):
    for name in ("hold_items", "engine_items", "pr_items", "alert_items"):
        monkeypatch.setattr(watch, name, lambda *args: [])
    monkeypatch.setattr(watch, "npm_items", lambda: [watch.Item("npm:x", "x")])
    out = tmp_path / "watch.json"
    assert watch.main(["--collect", str(out)]) == 0
    assert [i.key for i in watch.load(out)] == ["npm:x"]


# ── 이슈 / issue ──────────────────────────────────────────────────────────


class _Gh:
    """gh 를 흉내 내고 부른 것을 적는다. / Records gh calls."""

    def __init__(self, issues, fail=None):
        self.issues, self.fail, self.calls, self.bodies = issues, fail, [], []

    def __call__(self, args):
        self.calls.append(args[:2])
        if "--body-file" in args:
            with open(args[args.index("--body-file") + 1], encoding="utf-8") as fh:
                self.bodies.append(fh.read())
        if self.fail == args[:2]:
            return _done("", 1)
        return _done(json.dumps(self.issues) if args[:2] == ["issue", "list"] else "")


_A, _B = watch.Item("engine:a", "a 가 뒤처졌다"), watch.Item("pr:1", "#1 이 기다린다")


def test_nothing_to_say_and_no_issue_writes_nothing():
    gh = _Gh([])
    assert watch.publish([], gh) == 0
    assert gh.calls == [["issue", "list"]]


def test_the_first_finding_opens_an_issue():
    gh = _Gh([])
    assert watch.publish([_A], gh) == 0
    assert gh.calls[-1] == ["issue", "create"] and _A.text in gh.bodies[-1]


def test_a_known_finding_updates_the_body_without_a_comment():
    """🔴 매주 같은 말을 댓글로 달지 않는다 — 새로 생긴 것이 있을 때만 단다."""
    known = {"number": 5, "title": watch.TITLE, "body": watch.render([_A])}
    gh = _Gh([known])
    assert watch.publish([watch.Item(_A.key, "a 가 더 뒤처졌다")], gh) == 0
    assert gh.calls == [["issue", "list"], ["issue", "edit"]] and "더 뒤처졌다" in gh.bodies[-1]


def test_a_new_finding_is_also_commented():
    known = {"number": 5, "title": watch.TITLE, "body": watch.render([_A])}
    gh = _Gh([known])
    assert watch.publish([_A, _B], gh) == 0
    assert gh.calls == [["issue", "list"], ["issue", "edit"], ["issue", "comment"]]
    assert _B.text in gh.bodies[-1] and _A.text not in gh.bodies[-1]


def test_when_everything_clears_the_open_issue_says_so():
    known = {"number": 5, "title": watch.TITLE, "body": watch.render([_A])}
    gh = _Gh([known])
    assert watch.publish([], gh) == 0
    assert gh.calls[-1] == ["issue", "edit"] and "할 일이 없다" in gh.bodies[-1]


@pytest.mark.parametrize("step", [["issue", "list"], ["issue", "edit"], ["issue", "comment"]])
def test_a_failed_write_is_a_failure(step):
    known = {"number": 5, "title": watch.TITLE, "body": ""}
    assert watch.publish([_A], _Gh([known], fail=step)) == 1


def test_a_secret_shape_is_never_posted():
    """🔴 이슈는 공개다 — 비밀값 꼴이 든 본문은 올리지 않는다."""
    gh = _Gh([])
    secret = "ghp_" + "a1B2" * 9
    assert watch.publish([watch.Item("app-audit", "key " + secret), _A], gh) == 0
    assert secret not in gh.bodies[-1] and "key:app-audit" in gh.bodies[-1], "지우되 항목은 남긴다 — 조용히 빠지지 않게"
    assert _A.text in gh.bodies[-1]


def test_a_shape_that_appears_only_after_folding_lines_withholds_only_that_item():
    """🔴 줄을 눌러 담은 뒤에야 걸리는 글도 그 항목만 뺀다 — 나머지 알림은 나간다."""
    gh = _Gh([])
    assert watch.publish([watch.Item("pr:7", "-----BEGIN\n" + "PRIVATE KEY-----"), _A], gh) == 0
    assert "key:pr:7" in gh.bodies[-1] and "BEGIN" not in gh.bodies[-1] and _A.text in gh.bodies[-1]


def test_items_survive_the_round_trip_through_a_file(tmp_path):
    path = tmp_path / "items.json"
    watch.save([_A, _B], path)
    assert watch.load(path) == [_A, _B]
    missing = watch.load(tmp_path / "none.json")
    assert len(missing) == 1 and "못 쟀다" in missing[0].text


# ── 배선 / wiring ─────────────────────────────────────────────────────────


def test_only_the_job_that_runs_no_third_party_code_can_write_issues():
    """🔴 이슈 쓰기 토큰은 결정 원장을 고칠 수 있다 — pip 로 깐 코드가 도는 잡에는 주지 않는다."""
    doc = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    assert doc["permissions"] == {"contents": "read"}
    writers = [job for job in doc["jobs"].values() if "write" in (job.get("permissions") or {}).values()]
    assert len(writers) == 1, "이슈에 쓰는 잡은 하나다"
    assert writers[0]["permissions"] == {"contents": "read", "issues": "write"}
    runs = "\n".join(step.get("run", "") for step in writers[0]["steps"])
    assert "weekly_watch.py --publish" in runs and "pip" not in runs.replace("$RUNNER_TEMP", "")
    others = [step.get("uses", "") for job in doc["jobs"].values() for step in job["steps"] if step.get("uses")]
    assert others and all(u.startswith("actions/") for u in others)
