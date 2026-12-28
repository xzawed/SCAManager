"""golangci-lint static analysis tool — Go 전용 메타 정적분석 (Phase D.4).

_GolangciLintAnalyzer 는 Analyzer Protocol 을 구현하며 registry.register() 로 등록된다.
golangci-lint 바이너리가 없으면 is_enabled() 가 False 를 반환해 조용히 skip 된다.

Go 특유의 요구사항: golangci-lint 는 Go 모듈(`go.mod`) 안에서만 동작한다. 단일
`.go` 파일을 tmp_path 로 받으면 주변에 `go.mod` 가 없어 "no Go files" 오류가 난다.
→ run() 내부에서 tmp_path 디렉토리에 최소 go.mod (`module tempmod\ngo 1.27\n`) 를
자동 생성한다 (존재하지 않을 때만).

FromLinter 기준 severity / category 매핑:
  - gosec / gas → Severity.ERROR + Category.SECURITY
  - 그 외 (errcheck / govet / staticcheck ...) → Severity.WARNING + Category.CODE_QUALITY
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess  # nosec B404

from src.analyzer.pure.registry import (
    AnalyzeContext, AnalysisIssue, Category, FileNotReadable, Severity, register,
)
from src.analyzer.io.tools._common import ERR_EXCERPT, analysis_failed, empty_output_is_a_crash, tool_env
from src.constants import STATIC_ANALYSIS_TIMEOUT

logger = logging.getLogger(__name__)

_SECURITY_LINTERS: frozenset[str] = frozenset({"gosec", "gas"})

# golangci-lint 가 Go 모듈 없이는 동작 안 하므로 최소 go.mod 를 자동 생성한다. 판은 이미지의 Go 와 같아야 한다 —
# 높으면 아무 파일도 못 읽고, 낮으면 그 판보다 새로운 문법을 못 읽는다.
# The version must equal the image's Go: higher reads nothing, lower rejects newer syntax.
_MIN_GO_MOD = "module tempmod\n\ngo 1.27\n"

_CONFIG = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "configs", "golangci.yml"))


# Go 런타임이 죽으며 남기는 줄 — 줄 맨 앞에 온다. 오류 글 가운데 든 낱말은 세지 않는다.
# What the Go runtime prints when it dies, at the start of a line; the word inside a message does not count.
_GO_RUNTIME_DEATH = re.compile(r"^(?:panic: |fatal error: )", re.MULTILINE)
_SHELL_SIGNAL_BASE = 128


def _died(r) -> bool:
    """도구가 죽었는가 — 신호로 끝났거나(음수 · 셸을 거치면 128 초과) Go 런타임이 panic 을 남겼다.

    Whether the tool itself died: killed by a signal (negative, or above 128 through a shell) or a Go runtime panic.
    """
    return r.returncode < 0 or r.returncode > _SHELL_SIGNAL_BASE or bool(_GO_RUNTIME_DEATH.search(r.stderr or ""))


# 파일의 결함이 아닐 수 있는 typecheck 의 글(1.55.2 · 2.16.0 실측) — 이름이 같은 패키지의 다른 파일(`go:embed` 대상 포함)이나
# 다른 패키지에 있거나(파일 하나만 떼어 분석한다), 도구의 Go 가 모르는 range 문법이다. 문법 오류 ·
# 안 쓴 변수는 들지 않는다. 표준 라이브러리 이름의 오타는 든다 — 이 Go 보다 새로운 표준 이름과 글이 같다.
# typecheck messages that may not be the file's fault (measured on 1.55.2 and 2.16.0): the name lives in another file
# or package, or the range syntax is newer than the tool's Go. Syntax errors and unused variables do not match; a
# misspelled standard name does, because a standard name newer than this Go reads the same.
_NOT_ITS_FAULT = re.compile(
    r"^undefined: |^cannot range over |^undefined array length |^could not import |^pattern .+: no matching files found"
    r"| undefined \(type .+ has no field or method |\(missing method ")


def _is_not_its_fault(item: dict) -> bool:
    """이 파일의 결함이 아닌 오류인가 / whether the report is not the file's own fault."""
    return item.get("FromLinter") == "typecheck" and bool(_NOT_ITS_FAULT.search(item.get("Text") or ""))


class _GolangciLintAnalyzer:
    name = "golangci-lint"
    category = Category.CODE_QUALITY  # 기본, gosec 만 override

    SUPPORTED_LANGUAGES: frozenset[str] = frozenset({"go"})

    def supports(self, ctx: AnalyzeContext) -> bool:
        """Go 파일 여부 확인."""
        return ctx.language in self.SUPPORTED_LANGUAGES

    def is_enabled(self, ctx: AnalyzeContext) -> bool:  # pylint: disable=unused-argument
        """golangci-lint 바이너리 설치 여부 확인."""
        return shutil.which("golangci-lint") is not None

    def run(self, ctx: AnalyzeContext) -> list[AnalysisIssue]:
        """golangci-lint JSON 출력을 파싱해 이슈 목록 반환.

        tmp_path 디렉토리에 go.mod 가 없으면 최소 모듈 정의를 자동 생성한다.
        다른 패키지를 import 하거나 다른 파일의 이름 · 도구보다 새로운 range 문법을 쓰는 파일은 읽지 못한다 —
        파일 안의 다른 오류가 없으면 `FileNotReadable` 로 알린다(타입 오류가 있으면 도구가 나머지 린터를 모두 건너뛴다). 도구가 죽었으면 실패다.
        """
        work_dir = os.path.dirname(ctx.tmp_path) or "."
        _ensure_go_mod(work_dir)
        try:
            r = subprocess.run(  # nosec B603 B607
                # `unused` 는 묻지 않는다 — 다른 파일에서만 쓰는 이름이 떼어 본 파일에서는 늘 «쓰지 않음» 이다.
                # Never ask `unused`: names used only in other files always look unused in a lone file.
                # 겹쳐 도는 분석을 거절하지 않게 한다 — 거절당한 파일은 조용히 «못 읽음» 이 된다.
                # Without --allow-parallel-runners an overlapping run is refused and its file looks unreadable.
                ["golangci-lint", "run", "--config", _CONFIG, "--disable", "unused", "--allow-parallel-runners",
                 "--output.json.path", "stdout", "--show-stats=false", ctx.tmp_path],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=STATIC_ANALYSIS_TIMEOUT, check=False, env=tool_env(GOTOOLCHAIN="local"),
                cwd=work_dir,
            )
            if _died(r):
                raise analysis_failed("golangci-lint", ctx, r, "died")
            # 깨끗해도 JSON 봉투는 낸다 — 출력이 없으면 못 읽은 것이다.
            # A clean run still emits the JSON envelope, so no output means the file was not read.
            has_output = bool(r.stdout.strip())
            issues = _parse_golangci_json(r.stdout, ctx.language) if has_output else []
            if not has_output or empty_output_is_a_crash(issues, r):
                # 파일 하나만 떼어 놓아 다른 패키지나 다른 파일의 이름을 찾지 못했다 — Go 에서는 평범한 파일이다.
                # The lone file's imports or names could not be resolved; an ordinary Go file here, not a crash.
                raise FileNotReadable(str(r.stderr or "").strip()[-ERR_EXCERPT:] or "other files or newer syntax")
            return issues
        except subprocess.TimeoutExpired:
            ctx.timed_out = True
            logger.warning("golangci-lint timed out for %s", ctx.tmp_path)
            return []
        except json.JSONDecodeError as exc:
            raise analysis_failed("golangci-lint", ctx, r, "produced malformed JSON") from exc
        except FileNotFoundError as exc:
            # which() 통과 뒤 사라진 바이너리 — 조달 축(`unavailable_tools`)이 담당한다.
            # A binary that vanished after the which() gate; procurement owns it.
            logger.warning("golangci-lint unavailable for %s: %s", ctx.tmp_path, exc)
            return []


def _ensure_go_mod(dir_path: str) -> None:
    """dir_path 에 go.mod 가 없으면 최소 모듈 정의를 생성한다."""
    go_mod = os.path.join(dir_path, "go.mod")
    if os.path.exists(go_mod):
        return
    try:
        with open(go_mod, "w", encoding="utf-8") as f:
            f.write(_MIN_GO_MOD)
    except OSError as exc:
        logger.warning("go.mod 자동생성 실패 (%s): %s", dir_path, exc)


def _map_severity(from_linter: str) -> Severity:
    """FromLinter 기준 severity 매핑 — gosec 계열은 ERROR, 나머지는 WARNING."""
    return Severity.ERROR if from_linter in _SECURITY_LINTERS else Severity.WARNING


def _map_category(from_linter: str) -> Category:
    """FromLinter 기준 category 매핑 — gosec 계열은 SECURITY, 나머지는 CODE_QUALITY."""
    return Category.SECURITY if from_linter in _SECURITY_LINTERS else Category.CODE_QUALITY


def _parse_golangci_json(json_text: str, language: str) -> list[AnalysisIssue]:
    """golangci-lint JSON 결과를 AnalysisIssue 목록으로 변환한다.

    subprocess mock 없이 JSON 픽스처만으로 검증 가능하도록 분리된 모듈 레벨 함수. 이 파일의 결함이 아닌 오류는 뺀다.
    """
    data = json.loads(json_text)
    raw_issues = data.get("Issues", []) or []
    issues: list[AnalysisIssue] = []
    for item in raw_issues:
        if _is_not_its_fault(item):
            continue
        from_linter = item.get("FromLinter", "")
        pos = item.get("Pos", {}) or {}
        issues.append(AnalysisIssue(
            tool="golangci-lint",
            severity=_map_severity(from_linter),
            message=item.get("Text", "").strip() or from_linter,
            line=int(pos.get("Line", 0) or 0),
            category=_map_category(from_linter),
            language=language,
        ))
    return issues


def _register_golangci_lint_analyzers() -> None:
    register(_GolangciLintAnalyzer())


_register_golangci_lint_analyzers()
