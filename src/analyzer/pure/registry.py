"""Analyzer Registry — Protocol + REGISTRY + register().

Usage:
    from src.analyzer.pure.registry import register, REGISTRY, AnalyzeContext, Category

    class MyAnalyzer:
        name = "my-tool"
        category = Category.CODE_QUALITY
        def supports(self, ctx): return ctx.language == "go"
        def is_enabled(self, ctx): return True
        def run(self, ctx): return []

    register(MyAnalyzer())
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class Category(StrEnum):
    """AnalysisIssue.category 의 허용 값 (str 서브클래스 — 기존 문자열 비교 호환)."""

    CODE_QUALITY = "code_quality"
    SECURITY = "security"


class Severity(StrEnum):
    """AnalysisIssue.severity 의 허용 값 (str 서브클래스 — 기존 문자열 비교 호환)."""

    ERROR = "error"
    WARNING = "warning"


@dataclass
class AnalysisIssue:
    """A single issue reported by a static analysis tool."""

    tool: str
    severity: Severity
    message: str
    line: int = 0
    category: Category = field(default=Category.CODE_QUALITY)
    language: str = ""              # detect_language() 반환값


@dataclass
class AnalyzeContext:  # pylint: disable=too-many-instance-attributes
    """단일 파일 분석에 필요한 모든 컨텍스트."""
    filename: str
    content: str
    language: str       # detect_language() 반환값
    is_test: bool
    tmp_path: str       # 임시 파일 경로 (분석 도구에 전달)
    repo_config: object | None = None
    # 도구 subprocess 타임아웃 발생 신호 — 타임아웃 도구가 True 로 설정하면 analyze_file 이
    # StaticAnalysisResult.incomplete 로 승격해 미분석 코드의 만점 인플레 auto-merge 를 차단(#7).
    # Tool subprocess-timeout signal — a timed-out tool sets this True; analyze_file promotes it to
    # StaticAnalysisResult.incomplete so unanalyzed code is not auto-merged with an inflated score.
    timed_out: bool = False
    # 도구 이름 → 한 분석의 파일들을 한 번에 돌리고 결과를 나눠 주는 묶음(`src/analyzer/io/static.py::def tool_batches`)
    # Tool name -> the batch that runs once over the files of one analysis; a tool not listed runs on this file alone.
    batches: Mapping[str, Any] = field(default_factory=dict)


class FileNotReadable(Exception):
    """도구는 멀쩡한데 이 파일 하나만으로는 읽을 수 없다 — `run()` 이 올린다.

    실패(그 밖의 예외)는 «미완료» 로 막지만, 이것은 막지 않고 «전담 검사가 안 돌았다» 로 드러낸다.
    The tool is healthy but cannot read this file on its own. Any other exception blocks as incomplete; this one
    only surfaces that no dedicated analyzer saw the file.
    """


@runtime_checkable
class Analyzer(Protocol):
    """정적 분석 도구가 구현해야 하는 프로토콜.

    🔴 선택 속성 `is_generic: bool` — 한 언어의 전담 분석기가 아니라 다언어 fallback 이면
    클래스에 `is_generic = True` 를 둔다(현재 semgrep 하나). 「전담 관측면이 하나라도
    돌았는가」 판정에서 제외된다(`src/analyzer/io/static.py::no_dedicated_observer`).
    🔴 **이것을 프로토콜 속성으로 선언하지 않는다** — `runtime_checkable` Protocol 에
    비-메서드 속성을 넣으면 `isinstance` 가 그 속성을 인스턴스에 **요구**해, 선언하지 않은
    어댑터 전부가 프로토콜 검사에서 떨어진다(실측: 그렇게 해서 3건이 red 가 됐다).
    읽는 쪽이 `getattr(analyzer, "is_generic", False)` 로 본다.
    Optional `is_generic` marks the generic fallback; declaring it here would break isinstance.
    """
    name: str
    category: Category

    def supports(self, ctx: AnalyzeContext) -> bool:
        """이 파일/언어를 분석할 수 있는지 여부."""
        return False  # pragma: no cover

    def is_enabled(self, ctx: AnalyzeContext) -> bool:
        """실행 조건 충족 여부 (도구 설치 여부, is_test 등)."""
        return False  # pragma: no cover

    def run(self, ctx: AnalyzeContext) -> list[AnalysisIssue]:
        """분석 실행 후 이슈 목록 반환."""
        return []  # pragma: no cover


REGISTRY: list[Analyzer] = []


def register(analyzer: Analyzer) -> None:
    """Analyzer를 전역 REGISTRY에 등록한다. 동일 name이 이미 있으면 무시한다."""
    if any(a.name == analyzer.name for a in REGISTRY):
        return
    REGISTRY.append(analyzer)
