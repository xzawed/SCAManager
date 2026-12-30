"""Python static analysis tools — pylint, flake8, bandit.

각 클래스는 Analyzer 프로토콜을 구현하며 registry.register()로 등록된다.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess  # nosec B404
import tempfile
from collections import defaultdict
from collections.abc import Callable, Collection
from pathlib import Path

from src.analyzer.io.tools._common import tool_env
from src.analyzer.pure.registry import AnalyzeContext, AnalysisIssue, Category, Severity, register
from src.constants import STATIC_ANALYSIS_TIMEOUT

logger = logging.getLogger(__name__)

# 🔴 세 도구의 «실패» 신호는 서로 다르다 (핀 버전 실측):
#   pylint  clean/dirty → JSON 배열 · exit 16/20(메시지 범주 비트, **실패 아님**)
#           crash       → stdout 빈값 · exit 32        ⇒ 판별은 stdout 이 `[` 로 시작하는가
#   bandit  clean/dirty → JSON 객체 · exit 0/1
#           못 읽은 파일 → 같은 JSON 객체 · exit 0 · 사유는 `errors` 에만  ⇒ `errors` 를 본다
#           crash       → stdout 빈값 · exit 2         ⇒ 판별은 stdout 이 `{` 로 시작하는가
#   flake8  clean       → **stdout 빈값 · exit 0**  ← 빈 출력이 정당한 clean 이다
#           crash       → stdout 빈값 · exit 2         ⇒ JSON 판별식을 쓰면 모든 clean 파일이
#                                                        차단된다. tsc 규칙을 쓴다.
# The three tools signal failure differently; pylint's exit code is a message-category
# bitmask, and flake8's clean output is empty — so one shared discriminator cannot work.
_ERR_EXCERPT = 200


def _fail(tool: str, ctx, r) -> RuntimeError:
    """실패를 예외로 만든다 — `static.py` 는 `run()` 이 **올릴 때만** `incomplete` 로 승격한다.

    `[]` 를 돌려주면 그 실패가 «이슈 0건 · 완전» 이 되어 미분석 코드가 auto-merge 된다.
    Returning `[]` would record the failure as a clean, complete run.
    """
    detail = str(getattr(r, "stderr", "") or r.stdout or "").strip()[:_ERR_EXCERPT]
    return RuntimeError(
        f"{tool} did not analyze {ctx.tmp_path} (exit={r.returncode}): {detail}"
    )


def _pylint_disable(ctx: AnalyzeContext) -> str:
    """이 파일에서 끄는 pylint 규칙 — 시험 파일은 몇 개를 더 끈다. / Rules off for this file; tests turn off a few more."""
    disable = (
        "C0114,C0115,C0116,C0301,C0411,"
        "E0401,"
        "R0801,R0902,R0903,R0912,R0913,R0914,R0915,R0917,"
        "W0511,W0613,W0621,W0718"
    )
    return disable + ",W0611,W0212,C0302,R0401" if ctx.is_test else disable


def _run_pylint(targets: list[str], disable: str, *options: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # nosec B603 B607
        ["pylint", *targets, *(options or ("--output-format=json",)), f"--disable={disable}"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=STATIC_ANALYSIS_TIMEOUT, check=False,
        # 시간이 넘어 끊겨도 그때까지 낸 줄이 남게 한다 — 운영 이미지가 정한 값과 같다
        # Unbuffered, as the production image sets it: lines printed before a timeout kill survive.
        env=tool_env(PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1"),
    )


# pylint 한 번에 넘기는 파일 수의 상한. 실측(운영 이미지 · CPU 2 · 시험이 함께 돌던 때): 20개를 한 번에 22.6초, 10개씩 36.6초,
# 5개씩 58.7초이고 결과는 같다. / Files per pylint process (measured).
_PYLINT_BATCH_FILES = 20
# 묶음의 출력 꼴 — JSON 은 끝에 한꺼번에 나와 시간이 넘으면 다 잃는다. 한 줄씩 내면 그때까지 끝난 파일의 결과가 남는다.
# One line per message: JSON is printed only at the end, so a timeout would lose every finished file.
_PYLINT_MARK = "@@pylint@@"
_PYLINT_STREAM = ("--verbose", "--score=n", "--output-format=no-header",
                  f"--msg-template={_PYLINT_MARK}{{abspath}}\t{{category}}\t{{line}}\t{{msg}}")
# `--verbose` 가 파일마다 보기 시작할 때 찍는 줄 — «경로 (3 of 20)» / printed as pylint starts on each file
_PYLINT_PROGRESS = re.compile(r"(.+) \(\d+ of \d+\)")

# 임시 파일의 이름(`static.py` 가 붙인다)을 모듈로 가져오는 줄 — 묶음에서는 그 이름이 다른 파일로 풀린다. 넓게 잡는다: 걸리면
# 따로 돌 뿐이다. / Imports of our own temp-file name, which a batch would resolve to another file; over-matching only
# means running alone.
_IMPORTS_TEMP_NAME = re.compile(r"(?:\b(?:import|from)|,|\\)\s*analyze\b")


def _finished_files(output: str, targets: Collection[str], ended: bool) -> dict[str, list[dict]]:
    """묶음 출력에서 끝까지 본 파일과 그 결과 — 깨끗한 파일도 빈 목록으로 든다. 여기 없는 파일은 안 본 것이다.
    모르는 경로의 결과가 있으면 KeyError — 묶음을 버린다.
    Files pylint finished and their messages; a clean file maps to []. A message for an unknown path raises KeyError.
    """
    found: dict[str, list[dict]] = {path: [] for path in targets}
    order: list[str] = []
    last: list[dict] = []  # 방금 읽은 결과 하나 — 이어지는 줄이 붙을 자리 / the message a continuation line belongs to
    for line in output.replace("\r\n", "\n").split("\n"):
        progress = _PYLINT_PROGRESS.fullmatch(line)
        if line.startswith(_PYLINT_MARK):
            path, category, number, message = line.removeprefix(_PYLINT_MARK).split("\t", 3)
            last = [{"type": category, "line": int(number), "message": message}]
            found[path] += last
        elif progress and progress[1] in found:
            order.append(progress[1])
            last = []
        elif line.startswith(("AST for ", "Linting ")):
            last = []
        elif last and line:
            last[0]["message"] += f"\n{line}"  # 여러 줄짜리 문구 / a message that spans lines
    # 마지막 줄의 파일은 보기 «시작한» 것이다 — 프로그램이 제대로 끝났을 때만 끝까지 본 것이다
    # The last progress line only says pylint started on that file; it is finished only if the process ended normally.
    done = order if ended else order[:-1]
    return {path: found[path] for path in done}


class PylintBatch:  # pylint: disable=too-few-public-methods
    """한 분석의 Python 파일들을 pylint 한 번으로 보고, 파일마다 제 몫의 출력을 내준다.

    같은 규칙을 끄는 파일끼리 `_PYLINT_BATCH_FILES` 개씩 묶고, 묶음은 그 안의 파일이 처음 불릴 때 한 번 돈다. 시간이 넘거나
    중간에 죽으면 그때까지 끝난 파일의 몫만 쓴다. 끝까지 못 봤거나 치명 오류를 낸 파일은 `None` 을 내고, 부른 쪽이 그 파일만
    따로 돌린다. 판정은 `_PylintAnalyzer.run` 한 곳에만 있다.

    One pylint process per group of files sharing the same disabled rules, started when one of them is first asked for.
    After a timeout or a crash only the files finished by then are used; any other file, or one with a fatal error,
    yields None and the caller runs it alone.
    """

    def __init__(self, contexts: Callable[[], list[AnalyzeContext]]) -> None:
        self._contexts = contexts
        self._groups: dict[tuple[str, str], list[AnalyzeContext]] | None = None
        self._outputs: dict[tuple[str, str], subprocess.CompletedProcess] = {}

    def output_for(self, ctx: AnalyzeContext) -> subprocess.CompletedProcess | None:
        """이 파일 몫의 pylint 출력 — 없으면 None. / This file's share of the output, or None."""
        if self._groups is None:
            self._groups = self._grouped()
        key = (ctx.filename, ctx.content)
        group = self._groups.get(key, [])
        for member in group:  # 실패해도 다시 시도하지 않는다 / a failed group is not retried
            self._groups.pop((member.filename, member.content), None)
        if len(group) > 1:
            try:
                self._outputs.update(self._run(group))
            except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
                logger.warning("pylint batch unusable, running it file by file: %s", str(exc)[:_ERR_EXCERPT])
        return self._outputs.get(key)

    def _grouped(self) -> dict[tuple[str, str], list[AnalyzeContext]]:
        by_rules: dict[str, list[AnalyzeContext]] = defaultdict(list)
        for ctx in self._contexts():
            if _PylintAnalyzer().supports(ctx) and not _IMPORTS_TEMP_NAME.search(ctx.content):
                by_rules[_pylint_disable(ctx)].append(ctx)
        return {
            (ctx.filename, ctx.content): members[i:i + _PYLINT_BATCH_FILES]
            for members in by_rules.values() for i in range(0, len(members), _PYLINT_BATCH_FILES)
            for ctx in members[i:i + _PYLINT_BATCH_FILES]
        }

    @staticmethod
    def _run(group: list[AnalyzeContext]) -> dict[tuple[str, str], subprocess.CompletedProcess]:
        with tempfile.TemporaryDirectory() as root:
            targets = {str(Path(root) / str(i) / ctx.tmp_path): ctx for i, ctx in enumerate(group)}
            for path, ctx in targets.items():
                Path(path).parent.mkdir()
                Path(path).write_text(ctx.content, encoding="utf-8")
            try:
                r = _run_pylint(list(targets), _pylint_disable(group[0]), *_PYLINT_STREAM)
                # 0 ~ 31 = 나온 결과의 종류를 더한 값. 1 은 추적 기록을 남기고 죽을 때도 나온다 · 32 = 사용법 오류 · 음수 = 강제 종료
                # 0-31 is a bitmask of message kinds; 1 is also a crash, 32 a usage error, negative a signal (OOM kill)
                output, ended = r.stdout, 0 <= r.returncode < 32 and r.returncode != 1
            except subprocess.TimeoutExpired as exc:
                # 리눅스에서는 text=True 여도 바이트로 온다 / bytes on Linux even with text=True
                output, ended = exc.stdout or "", False
                if isinstance(output, bytes):
                    output = output.decode("utf-8", errors="replace")
        finished = _finished_files(output, targets, ended)
        if len(finished) < len(targets):
            logger.warning("pylint batch finished %d of %d files; the rest run alone", len(finished), len(targets))
        return {
            (targets[path].filename, targets[path].content):
                subprocess.CompletedProcess(["pylint"], 0, json.dumps(items), "")
            for path, items in finished.items() if not any(item["type"] == "fatal" for item in items)
        }


class _PylintAnalyzer:
    name = "pylint"
    category = Category.CODE_QUALITY

    def supports(self, ctx: AnalyzeContext) -> bool:
        """Python 파일 여부 확인."""
        return ctx.language == "python"

    def is_enabled(self, ctx: AnalyzeContext) -> bool:  # pylint: disable=unused-argument
        """pylint 바이너리 설치 여부 확인.

        🔴 `shutil.which` 로 **바이너리를 관측**한다. `return True` 였을 때
        `pylint` 은 부재해도 `unavailable_tools` 에 들어가지 않아 `static.py` 의
        조달 회귀 승격이 도달하지 못했다 — 파이썬 파일이 분석기 없이 만점을 받고
        auto-merge 됐다. `PROVISIONED_ANALYZERS` 안 도구이므로 부재는 배포 회귀다.
        Observe the binary: returning True kept this tool out of `unavailable_tools`,
        so the provisioned-regression promotion could never reach it.
        """
        return shutil.which("pylint") is not None

    def run(self, ctx: AnalyzeContext) -> list[AnalysisIssue]:
        """pylint JSON 출력을 파싱해 AnalysisIssue 목록 반환."""
        try:
            r = ctx.batches[self.name].output_for(ctx) if self.name in ctx.batches else None
            if r is None:
                r = _run_pylint([ctx.tmp_path], _pylint_disable(ctx))
            if not r.stdout.strip().startswith("["):
                raise _fail("pylint", ctx, r)
            try:
                items = json.loads(r.stdout)
            except json.JSONDecodeError as exc:
                raise _fail("pylint", ctx, r) from exc
            # C10: item.get() 방어 접근 — 도구가 키 누락 JSON 을 내도 KeyError 로 analyzer 전체가
            # 중단(이슈 전량 무음 폐기 + incomplete 미설정 = fail-open)되지 않게 한다(golangci_lint 패턴).
            # C10: defensive .get() — a missing key must not raise KeyError and silently drop the whole
            # analyzer's issues without an incomplete marker (golangci_lint pattern).
            return [
                AnalysisIssue(
                    tool="pylint",
                    severity=Severity.ERROR if item.get("type") in ("error", "fatal") else Severity.WARNING,
                    message=str(item.get("message") or ""),  # None/비-str 도 안전
                    line=item.get("line") or 0,              # None → 0
                    category=self.category,
                    language=ctx.language,
                )
                for item in items
            ]
        except subprocess.TimeoutExpired:
            ctx.timed_out = True
            logger.warning("pylint timed out for %s", ctx.tmp_path)
            return []
        except FileNotFoundError as exc:
            # 바이너리 부재 — 조달 축(`unavailable_tools`)이 담당한다.
            # Binary missing: the procurement axis owns this, not incomplete.
            logger.warning("pylint unavailable for %s: %s", ctx.tmp_path, exc)
            return []


class _Flake8Analyzer:
    name = "flake8"
    category = Category.CODE_QUALITY

    def supports(self, ctx: AnalyzeContext) -> bool:
        """Python 파일 여부 확인."""
        return ctx.language == "python"

    def is_enabled(self, ctx: AnalyzeContext) -> bool:  # pylint: disable=unused-argument
        """flake8 바이너리 설치 여부 확인.

        🔴 `shutil.which` 로 **바이너리를 관측**한다. `return True` 였을 때
        `flake8` 은 부재해도 `unavailable_tools` 에 들어가지 않아 `static.py` 의
        조달 회귀 승격이 도달하지 못했다 — 파이썬 파일이 분석기 없이 만점을 받고
        auto-merge 됐다. `PROVISIONED_ANALYZERS` 안 도구이므로 부재는 배포 회귀다.
        Observe the binary: returning True kept this tool out of `unavailable_tools`,
        so the provisioned-regression promotion could never reach it.
        """
        return shutil.which("flake8") is not None

    def run(self, ctx: AnalyzeContext) -> list[AnalysisIssue]:
        """flake8 출력을 파싱해 AnalysisIssue 목록 반환."""
        # `--isolated`: 실행 폴더의 설정(이 리포의 setup.cfg 등)이 모든 저장소의 점수를 바꾸지 않게 한다.
        # --isolated: a config in the working folder must not change every repository's score.
        cmd = ["flake8", "--isolated", ctx.tmp_path, "--max-line-length=120",
               "--format=%(row)d:%(col)d: %(text)s"]
        if ctx.is_test:
            # `--ignore` 는 기본 제외 목록(W503 · W504 · E126 등)을 덮어써 되살린다 — 더하기만 한다.
            # --ignore replaces flake8's default ignore list and brings those codes back; only extend it.
            cmd.append("--extend-ignore=E302,E402,E128,E127,F401,F841,E305")
        try:
            r = subprocess.run(  # nosec B603 B607
                cmd,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=STATIC_ANALYSIS_TIMEOUT, check=False, env=tool_env(),
            )
            issues = []
            for line in r.stdout.strip().splitlines():
                parts = line.split(":", 2)
                if len(parts) == 3:
                    try:
                        issues.append(AnalysisIssue(
                            tool="flake8",
                            severity=Severity.WARNING,
                            message=parts[2].strip(),
                            line=int(parts[0]),
                            category=self.category,
                            language=ctx.language,
                        ))
                    except ValueError:
                        continue

            if not issues and r.returncode != 0:
                # 🔴 flake8 은 clean 일 때 **빈 출력 + exit 0** 이다. 그래서 «빈 출력 = 실패»
                #    로 판정하면 정상 파일이 전부 차단된다. 아무것도 못 읽었는데 비정상
                #    종료일 때만 실패로 본다(tsc 어댑터와 같은 규칙).
                # Empty stdout is a legitimate clean for flake8; only nonzero exit with
                # nothing parsed is a failure.
                raise _fail("flake8", ctx, r)
            return issues
        except subprocess.TimeoutExpired:
            ctx.timed_out = True
            logger.warning("flake8 timed out for %s", ctx.tmp_path)
            return []
        except FileNotFoundError as exc:
            logger.warning("flake8 failed for %s: %s", ctx.tmp_path, exc)
            return []


class _BanditAnalyzer:
    name = "bandit"
    category = Category.SECURITY

    def supports(self, ctx: AnalyzeContext) -> bool:
        """Python **생산** 파일 여부 — 테스트 파일은 애초에 대상이 아니다.

        🔴 「이 파일엔 정책상 해당 없음」은 `supports` 이지 `is_enabled` 가 아니다.
        `is_enabled` 가 False 면 `static.py` 가 그 도구를 `unavailable_tools` 에 넣고,
        bandit 은 `PROVISIONED_ANALYZERS` 안이라 **모든 테스트 파일이 조달 회귀로 승격**된다
        (테스트를 건드리는 PR 전부 auto-merge 차단 — 그 회귀가 실제로 났다).
        `supports` 로 옮기면 그 파일에서 bandit 은 «지원 대상 아님» 이 되어 두 집합 어디에도
        들어가지 않는다. `static.py::def _binary_is_absent` 가 이 구별을 계약으로 적어 두었다.
        Policy non-applicability belongs in `supports`: `is_enabled=False` means "binary absent",
        which promotes provisioned tools to a deployment regression.
        """
        return ctx.language == "python" and not ctx.is_test

    def is_enabled(self, ctx: AnalyzeContext) -> bool:  # pylint: disable=unused-argument
        """bandit 바이너리 설치 여부 확인.

        🔴 `shutil.which` 로 **바이너리를 관측**한다. `not ctx.is_test` 만 보던 동안
        `bandit` 은 부재해도 `unavailable_tools` 에 들어가지 않아 `static.py` 의
        조달 회귀 승격이 도달하지 못했다 — 파이썬 파일이 분석기 없이 만점을 받고
        auto-merge 됐다. `PROVISIONED_ANALYZERS` 안 도구이므로 부재는 배포 회귀다.
        Observe the binary: the old predicate kept this tool out of `unavailable_tools`,
        so the provisioned-regression promotion could never reach it.
        """
        return shutil.which("bandit") is not None

    def run(self, ctx: AnalyzeContext) -> list[AnalysisIssue]:
        """bandit JSON 출력을 파싱해 보안 이슈 목록 반환."""
        try:
            r = subprocess.run(  # nosec B603 B607
                ["bandit", "-f", "json", "-q", ctx.tmp_path],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=STATIC_ANALYSIS_TIMEOUT, check=False, env=tool_env(),
            )
            if not r.stdout.strip().startswith("{"):
                raise _fail("bandit", ctx, r)
            try:
                data = json.loads(r.stdout)
            except json.JSONDecodeError as exc:
                raise _fail("bandit", ctx, r) from exc
            if data.get("errors"):
                raise _fail("bandit", ctx, r)
            # C10: item.get() 방어 접근 (pylint 대칭) — 키 누락 JSON 의 KeyError fail-open 차단.
            # C10: defensive .get() (mirrors pylint) — block the KeyError fail-open on missing keys.
            return [
                AnalysisIssue(
                    tool="bandit",
                    severity=(Severity.ERROR if str(item.get("issue_severity") or "").upper() == "HIGH"
                              else Severity.WARNING),
                    message=str(item.get("issue_text") or ""),  # None/비-str 도 안전
                    line=item.get("line_number") or 0,          # None → 0
                    category=self.category,
                    language=ctx.language,
                )
                for item in data.get("results", [])
            ]
        except subprocess.TimeoutExpired:
            ctx.timed_out = True
            logger.warning("bandit timed out for %s", ctx.tmp_path)
            return []
        except FileNotFoundError as exc:
            # 바이너리 부재 — 조달 축이 담당한다 / procurement axis owns this.
            logger.warning("bandit unavailable for %s: %s", ctx.tmp_path, exc)
            return []


# 모듈 로드 시 자동 등록
# Auto-registered when this module is imported.
def _register_python_analyzers() -> None:
    register(_PylintAnalyzer())
    register(_Flake8Analyzer())
    register(_BanditAnalyzer())


_register_python_analyzers()
