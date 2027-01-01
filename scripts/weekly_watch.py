#!/usr/bin/env python3
"""주간 점검 — 사람이 기억해야 했던 것을 재서 이슈 하나에 알린다. 막지 않는다.

- **보류**: `#1733` 의 해제 조건. 적어 둔 상류 요구가 달라지면 알린다.
- **엔진**: `Dockerfile` 이 직접 받는 분석기 판(Dependabot 이 보지 않는다)과 Node 의 지원 종료일.
- **PR**: 사흘 넘게 기다리는 Dependabot PR. **경고**: main 에 열린 CodeQL 경고. **앱 감사**: 전이 의존까지 푼 pip-audit.
- **npm**: 잠금 파일의 npm 권고. 고치는 PR 이 열리지 않는 것도 알린다.

`--collect <파일>` 이 재고(쓰기 권한 없음), `--publish <파일>` 이 이슈를 쓴다 — 잡을 나눠 쓰기 토큰을 제3자 코드와 떼어 놓는다
(`.github/workflows/semgrep-audit-weekly.yml`). 못 잰 것은 «이상 없음» 이 아니라 «못 쟀다» 로 알린다.

The weekly watch: dependency holds, engine versions Dependabot cannot see, waiting Dependabot PRs, open CodeQL
alerts, the app audit and npm advisories, reported in one issue. It never blocks; what could not be measured is reported as such.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess  # nosec B404 — 고정 인자로 npm 만 부른다 / npm with fixed arguments only
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Callable, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scan_publish import count_kinds  # noqa: E402  # pylint: disable=wrong-import-position
from semgrep_audit import _make_stdout_safe, _gh  # noqa: E402  # pylint: disable=wrong-import-position

ROOT = Path(__file__).resolve().parents[1]
TITLE = "주간 점검 — 의존성 보류 · 엔진 판 · 열린 PR · 경고"
_PR_GRACE_DAYS = 3
_EOL_NOTICE_DAYS = 180
_KEY = re.compile(r"<!-- key:(\S+) -->")


class Item(NamedTuple):
    """알릴 한 줄 — key 가 같으면 같은 일이다(판이 바뀌어도 새 알림이 아니다). / One finding; the key is its identity."""
    key: str
    text: str


class Hold(NamedTuple):
    """보류 하나 — `recorded` 는 막고 있는 상류 요구를 그대로 옮긴 값. / A hold and the upstream requirement behind it."""
    key: str
    url: str
    field: str
    package: str
    recorded: str


class Pin(NamedTuple):
    """`Dockerfile` 이 받는 엔진 하나. / One engine pinned in the Dockerfile."""
    name: str
    version: str
    source: str


_SEMGREP = "https://pypi.org/pypi/semgrep/json"
# 보류를 더하거나 풀면 #1733 의 표와 함께 고친다 / keep in step with the table in #1733
HOLDS: tuple[Hold, ...] = (
    Hold("typescript", "https://registry.npmjs.org/@typescript-eslint/parser/latest", "peerDependencies", "typescript",
         ">=4.8.4 <6.1.0"),
    Hold("semgrep-mcp", _SEMGREP, "requires_dist", "mcp", "mcp==1.29.0"),
    Hold("semgrep-wcmatch", _SEMGREP, "requires_dist", "wcmatch", "wcmatch~=8.3"),
    Hold("eslint-plugin-html", "https://registry.npmjs.org/eslint-plugin-html/latest", "dependencies", "htmlparser2",
         "^10.0.0"),
)


# 받아들인 npm 권고 — 템플릿을 검사하는 개발 도구 안이고 바깥 입력이 닿지 않는다. GitHub 에서 기각한 경보와 같은 목록이고, 위
# `eslint-plugin-html` 보류가 풀리면 함께 지운다. / Accepted npm advisories: a dev-only linter that outside input never
# reaches; the same list as the alerts dismissed on GitHub, dropped together with the hold above.
NPM_ACCEPTED = frozenset({
    "GHSA-42h4-gpjh-8xhf", "GHSA-5pwf-qwq7-cwxj", "GHSA-67qx-9g9r-35qr", "GHSA-f3vc-4w2g-4762", "GHSA-pvqx-4ghw-x6gp",
    "GHSA-qx47-vpjg-465w",
})


def fetch_json(url: str):
    """공개 https 주소 하나를 읽는다. / Read one public https JSON document."""
    if not url.startswith("https://"):
        raise ValueError("https 만 읽는다")
    request = urllib.request.Request(url, headers={"User-Agent": "weekly-watch", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as reply:  # nosec B310 — 위에서 https 만 통과시킨다
        return json.load(reply)


def _requirement(hold: Hold, doc) -> str:
    """상류 문서에서 그 요구를 꺼낸다 — 사라졌으면 «없음». / The requirement as published, or «없음»."""
    if hold.field == "requires_dist":
        listed = [] if doc["info"]["requires_dist"] is None else doc["info"]["requires_dist"]
        if not isinstance(listed, list) or not all(isinstance(r, str) for r in listed):
            raise TypeError("요구 목록의 꼴이 다르다")
        name = re.compile(rf"{re.escape(hold.package)}(?![A-Za-z0-9._-])", re.IGNORECASE)
        found = [r.split(";")[0].strip() for r in listed if name.match(r) and not re.search(r"\bextra\b", r.partition(";")[2])]
        return " · ".join(sorted(set(found))) or "없음"
    return (doc.get(hold.field) or {}).get(hold.package, "없음")


def hold_items(fetch: Callable = fetch_json) -> list[Item]:
    """적어 둔 값에서 달라진 보류. / Holds whose upstream requirement changed."""
    items = []
    for hold in HOLDS:
        try:
            now = _requirement(hold, fetch(hold.url))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            items.append(Item(f"hold:{hold.key}", f"보류 `{hold.key}` 를 못 쟀다({type(exc).__name__})"))
            continue
        if now != hold.recorded:
            items.append(Item(f"hold:{hold.key}", f"보류 `{hold.key}` 의 상류 요구가 달라졌다: `{hold.recorded}` → `{now}` — "
                                                  "#1733 의 해제 조건을 본다"))
    return items


def engine_pins(dockerfile: str) -> list[Pin]:
    """`Dockerfile` 에서 엔진 판을 읽는다 — 목록을 따로 두지 않는다. / Pins read from the Dockerfile itself."""
    pins = [Pin(m["repo"].rsplit("/", 1)[-1], m["version"], f"github:{m['repo']}") for m in re.finditer(
        r"https://github\.com/(?P<repo>[\w.-]+/[\w.-]+)/releases/download/v?(?P<version>[^/\s]+)/", dockerfile)]
    gem = re.search(r"gem install rubocop -v (\S+)", dockerfile)
    solc = re.search(r"solc-select install ((?:\d+\.\d+\.\d+ ?)+)", dockerfile)
    node = re.search(r"/node_(\d+)\.x", dockerfile)
    go = re.search(r"https://go\.dev/dl/go([\d.]+)\.linux-amd64", dockerfile)
    if not (pins and gem and solc and node and go):
        raise ValueError("Dockerfile 에서 엔진 판을 읽지 못했다")
    newest = max(solc[1].split(), key=_numbers)
    return [*pins, Pin("rubocop", gem[1], "gem"), Pin("solc", newest, "github:argotorg/solidity"),
            Pin("node", node[1], "node"), Pin("go", go[1], "go")]


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def latest_version(pin: Pin) -> str:
    """최신판(Node 는 지원이 끝나는 날). / The latest release, or Node's end-of-life date."""
    if pin.source == "node":
        schedule = fetch_json("https://raw.githubusercontent.com/nodejs/Release/main/schedule.json")
        return schedule[f"v{pin.version}"]["end"]
    if pin.source == "go":
        return fetch_json("https://go.dev/dl/?mode=json")[0]["version"].removeprefix("go")
    if pin.source == "gem":
        return fetch_json(f"https://rubygems.org/api/v1/versions/{pin.name}/latest.json")["version"]
    done = _gh(["api", f"repos/{pin.source.removeprefix('github:')}/releases/latest", "--jq", ".tag_name"])
    if done.returncode != 0 or not done.stdout.strip():
        raise ValueError("릴리스를 읽지 못했다")
    return done.stdout.strip().removeprefix("v")


def engine_items(pins: list[Pin], latest: Callable[[Pin], str], now: dt.datetime) -> list[Item]:
    """뒤처진 엔진과, 지원이 끝났거나 반년 안에 끝나는 Node. / Engines behind, and a Node close to end of life."""
    items = []
    for pin in pins:
        key = f"engine:{pin.name}"
        try:
            newest = latest(pin)
            if not _numbers(newest):
                raise ValueError("판 번호가 없는 답")
            if pin.source == "node":
                left = (dt.date.fromisoformat(newest) - now.date()).days
                if left <= _EOL_NOTICE_DAYS:
                    items.append(Item(key, f"Node.js {pin.version} 의 지원이 {newest} 에 끝난다 — `Dockerfile` 과 CI 를 함께 올린다"))
            elif _numbers(newest) > _numbers(pin.version):
                items.append(Item(key, f"`{pin.name}` {pin.version} → 최신 {newest} (`Dockerfile` · `ci.yml` · 체크섬)"))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            items.append(Item(key, f"`{pin.name}` 의 최신판을 못 쟀다({type(exc).__name__})"))
    return items


def _listing(gh: Callable, args: list[str]):
    done = gh(args)
    if done.returncode != 0:
        raise ValueError("목록을 읽지 못했다")
    return json.loads(done.stdout)


def pr_items(gh: Callable, now: dt.datetime) -> list[Item]:
    """사흘 넘게 열린 Dependabot PR. / Dependabot PRs waiting longer than the grace period."""
    try:
        prs = _listing(gh, ["pr", "list", "--state", "open", "--limit", "200", "--json", "number,title,createdAt,author"])
        items = []
        for pr in prs:
            days = (now - dt.datetime.fromisoformat(pr["createdAt"].replace("Z", "+00:00"))).days
            if pr["author"]["login"] in ("app/dependabot", "dependabot[bot]") and days >= _PR_GRACE_DAYS:
                items.append(Item(f"pr:{pr['number']}", f"#{pr['number']} 이 {days}일째 열려 있다 — {pr['title']}"))
        return items
    except (ValueError, KeyError, TypeError):
        return [Item("pr:list", "열린 Dependabot PR 을 못 쟀다")]


def alert_items(gh: Callable) -> list[Item]:
    """main 에 열린 CodeQL 경고. / CodeQL alerts open on main."""
    try:
        pages = _listing(gh, ["api", "--paginate", "--slurp",
                              "repos/{owner}/{repo}/code-scanning/alerts?state=open&ref=refs/heads/main&per_page=100"])
        return [Item(f"alert:{a['number']}", f"CodeQL #{a['number']} `{a['rule']['id']}` — "
                                             f"`{a['most_recent_instance']['location']['path']}`")
                for page in pages for a in page]
    except (ValueError, KeyError, TypeError):
        return [Item("alert:list", "main 의 CodeQL 경고를 못 쟀다")]


def audit_items(rc: str, report: Path) -> list[Item]:
    """앱 전이 의존 감사가 0 이 아니면 요약 한 줄. / One line when the app audit did not pass."""
    if rc == "0":
        return []
    text = report.read_text(encoding="utf-8", errors="replace") if report.is_file() else ""
    summary = re.search(r"^Found \d+ known vulnerabilit.*$", text, re.MULTILINE)
    detail = summary[0] if summary else "감사를 끝내지 못했다"
    return [Item("app-audit", f"앱 의존성 감사: {detail} — `py -3 -m pip_audit -r requirements.txt -r requirements-dev.txt`")]


def _npm_audit() -> subprocess.CompletedProcess:
    """잠금 파일만 읽는 npm audit — 패키지를 설치하거나 돌리지 않는다. / Reads the lock file; installs and runs nothing."""
    npm = shutil.which("npm")
    if npm is None:
        raise OSError("npm 이 없다")
    return subprocess.run(  # nosec B603
        [npm, "audit", "--package-lock-only", "--json"], cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120, check=False)


def npm_items(run: Callable = _npm_audit) -> list[Item]:
    """받아들이지 않은 npm 권고마다 한 줄, 받아들였는데 사라진 것도 한 줄. 찾았다는 종료 코드인데 권고가 없으면 못 잰 것이다.
    One line per npm advisory not accepted and per accepted one that is gone; an exit code that says «found» with no advisory
    was not measured."""
    try:
        done = run()
        found = {}
        for package in json.loads(done.stdout)["vulnerabilities"].values():
            for via in package["via"]:
                if not isinstance(via, str):  # 글자는 다른 꾸러미를 가리킬 뿐이다 / a string only points at another package
                    found[via["url"].rsplit("/", 1)[-1]] = via
        if done.returncode != 0 and not found:
            raise ValueError("권고 없이 실패했다")
        return [Item(f"npm:{ghsa}", f"npm `{via['name']}` ({via['severity']}) {ghsa} — {via['title']}")
                for ghsa, via in sorted(found.items()) if ghsa not in NPM_ACCEPTED] + [
            Item(f"npm-accepted:{ghsa}", f"받아들인 npm 권고 {ghsa} 가 사라졌다 — `scripts/weekly_watch.py` 의 `NPM_ACCEPTED` 에서 지운다")
            for ghsa in sorted(NPM_ACCEPTED - found.keys())]
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        return [Item("npm:audit", f"npm 권고를 못 쟀다({type(exc).__name__}) — `npm audit --package-lock-only`")]


def save(items: list[Item], path: Path) -> None:
    path.write_text(json.dumps([list(i) for i in items], ensure_ascii=False), encoding="utf-8")


def load(path: Path) -> list[Item]:
    """잰 결과 — 파일이 없거나 깨졌으면 «못 쟀다» 한 줄. / A missing or broken file is itself a finding."""
    try:
        return [Item(str(key), str(text)) for key, text in json.loads(path.read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError):
        return [Item("collect", "주간 점검의 재는 단계가 끝나지 못해 못 쟀다 — 실행 로그를 본다")]


def _line(item: Item) -> str:
    """바깥에서 온 글(PR 제목 등)은 한 줄로 눌러 담고 주석 · 멘션 꼴을 푼다. / Outside text: one line, no comments or mentions."""
    text = " ".join(item.text.split()).replace("<!--", "&lt;!--").replace("@", "@​")
    return f"- [ ] {text} <!-- key:{item.key} -->"


def render(items: list[Item]) -> str:
    """이슈 본문 — 줄마다 숨은 key 가 붙어 다음 주에 «새로 생긴 것» 을 가른다. / Hidden keys tell what is new."""
    head = "매주 월요일 `scripts/weekly_watch.py` 가 이 본문을 고친다. 막는 검사가 아니다. 새 항목이 생기면 댓글로 알린다.\n\n"
    if not items:
        return head + "지금은 할 일이 없다.\n"
    return head + "\n".join(_line(i) for i in items) + "\n"


def _write(gh: Callable, args: list[str], body: str) -> bool:
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md", delete=False) as fh:
        fh.write(body)
    try:
        return gh([*args, "--body-file", fh.name]).returncode == 0
    finally:
        Path(fh.name).unlink(missing_ok=True)


def publish(items: list[Item], gh: Callable = _gh) -> int:
    """고정 제목의 열린 이슈 본문을 고치고, 새 항목이 있으면 댓글을 단다. 이슈가 없고 할 일도 없으면 쓰지 않는다.

    Rewrite the open issue's body and comment only on new keys; stay silent when there is nothing and no issue.
    """
    try:
        issues = _listing(gh, ["issue", "list", "--state", "open", "--limit", "1000", "--json", "number,title,body"])
    except ValueError:
        print("🔴 열린 이슈를 읽지 못했다 — 알리지 못했다", file=sys.stderr)
        return 1
    same = next((i for i in issues if i.get("title") == TITLE), None)
    # 걸리는 글만 뺀다 — 한 줄 때문에 나머지 알림이 사라지지 않게. 적힐 꼴로도 잰다(줄을 눌러 담으면 걸리는 글이 있다)
    # Withhold only the offending text, measured both raw and as it will be written.
    items = [Item(i.key, "글에 비밀값 · 개인정보 꼴이 있어 적지 않았다 — 실행 로그를 본다")
             if count_kinds(i.text) or count_kinds(_line(i)) else i
             for i in items]
    if same is None and not items:
        print("✅ 할 일이 없다")
        return 0
    body = render(items)
    if count_kinds(body):
        print("🔴 이슈 본문에 비밀값 · 개인정보 꼴이 있다(값은 찍지 않는다) — 올리지 않았다", file=sys.stderr)
        return 1
    if same is None:
        ok = _write(gh, ["issue", "create", "--title", TITLE], body)
    else:
        known = set(_KEY.findall(same.get("body") or ""))
        fresh = [i for i in items if i.key not in known]
        number = str(same["number"])
        ok = _write(gh, ["issue", "edit", number], body)
        if ok and fresh:
            ok = _write(gh, ["issue", "comment", number], render(fresh).split("\n\n", 1)[1])
    print("✅ 알렸다" if ok else "🔴 이슈에 쓰지 못했다", file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    _make_stdout_safe()
    parser = argparse.ArgumentParser(description="주간 점검")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", metavar="OUT", help="재서 이 파일에 쓴다")
    mode.add_argument("--publish", metavar="ITEMS", help="잰 결과로 이슈를 고친다")
    parser.add_argument("--app-audit", nargs=2, metavar=("RC", "REPORT"), help="앱 감사의 종료 코드와 출력 파일")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    extra = audit_items(args.app_audit[0], Path(args.app_audit[1])) if args.app_audit else []
    if args.publish:
        return publish(load(Path(args.publish)) + extra)
    now = dt.datetime.now(dt.timezone.utc)
    try:
        engines = engine_items(engine_pins((ROOT / "Dockerfile").read_text(encoding="utf-8")), latest_version, now)
    except ValueError as exc:
        engines = [Item("engine:pins", f"엔진 판을 못 쟀다 — {exc}")]
    items = hold_items() + engines + pr_items(_gh, now) + alert_items(_gh) + npm_items() + extra
    save(items, Path(args.collect))
    for item in items:
        print(f"- {item.key}: {item.text}")
    print(f"모두 {len(items)}건")
    return 0


if __name__ == "__main__":
    sys.exit(main())
