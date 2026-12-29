"""tsc — TypeScript 타입체크 분석기.
tsc TypeScript type-checker analyzer.

_TscAnalyzer는 Analyzer Protocol을 구현하며 registry.register()로 등록된다.
tsc 바이너리가 없으면 is_enabled()가 False를 반환해 조용히 skip된다.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess  # nosec B404

from src.analyzer.io.tools._common import ERR_EXCERPT, tool_env
from src.analyzer.pure.registry import (
    AnalyzeContext, AnalysisIssue, Category, FileNotReadable, Severity, register,
)
from src.constants import STATIC_ANALYSIS_TIMEOUT

logger = logging.getLogger(__name__)

# tsc 출력 형식: /path/file.ts(LINE,COL): error|warning TSxxxx: message
# tsc output format: /path/file.ts(LINE,COL): error|warning TSxxxx: message
_TSC_DIAG_RE = re.compile(
    r'^[^\n(]+\((\d+),\d+\):\s+(error|warning)\s+TS(\d+):[ \t]+(\S[^\n]*)$',
    re.MULTILINE,
)

# 이 파일 밖에 있을 수 있는 이름의 진단(6.0.3 실측) — 파일 하나만 떼어 보므로 다른 파일 · 패키지 · 타입 선언을 못 찾는다.
# 하나라도 있으면 뒤따르는 진단(암묵적 any 등)도 믿을 수 없다. 문법 오류가 있으면 tsc 는 그것만 내므로 여기 섞이지 않는다.
# 이름의 오타도 같은 글이라 함께 든다.
# Diagnostics for names that may live outside this file (measured on 6.0.3). One of them makes the rest, such as
# implicit any, untrustworthy too. With a syntax error tsc prints only those, so they never mix. Typos read the same.
_ELSEWHERE_CODES = frozenset({
    "2307", "2792", "2875", "2882", "2664", "7016", "2688", "6053",  # 모듈 · 참조 / modules and references
    "2304", "2552", "2503", "2686", "2867", "2868",  # 이름 · 이름공간 / names and namespaces
    "2580", "2581", "2582", "2583", "2584", "2591", "2592", "2593", "2550",  # 타입 선언 · 라이브러리 / type packages, lib
    "7026", "2874", "2879",  # JSX 의 타입과 React / JSX types and React
    "7017",  # globalThis 의 확장 / augmented globalThis
    "2769",  # 맞는 오버로드 없음 — 다른 파일이 더한 이벤트 · 오버로드 / overloads other files may add
})
# 이름이 겹친다는 진단 — 파일 안에서 겹치면 자리마다 나온다. 하나뿐이면 상대는 브라우저 전역이다(DOM 을 안 쓰는 저장소에선 정상).
# Name clashes are reported at every site inside the file; a single one means the other side is a DOM global.
_CLASH_CODES = frozenset({"2451", "2300", "2403"})
# 없는 속성의 주인 / the owner of a missing property
_NO_PROPERTY = re.compile(r" does not exist on type '(?:typeof )?(\{|[\w$]*)")
_TYPE_PARAMETER = re.compile(r"[A-Z]|T[A-Z]\w*")
_IS_MODULE = re.compile(r"^\s*(?:import|export)\b", re.MULTILINE)

# 저장소의 tsconfig 를 모른 채 돌리므로, 설정에 따라 정상이 되는 코드를 오류로 만들지 않는 값을 고른다. strict 는 어느 쪽도
# 그렇지 않아 둘 다 돌린다(`run`).
# The repository's tsconfig is unknown, so pick values that never turn valid code into errors. Neither strict setting
# is safe on its own, so `run` tries both.
_FLAGS = (
    "--noEmit", "--skipLibCheck", "--allowJs",
    "--lib", "dom,esnext", "--target", "es2020",
    "--module", "preserve",  # `export =` · `import x = require()` 도 받는다 / accepts CommonJS-style TypeScript too
)


def _declares(name: str, content: str) -> bool:
    """이 파일이 그 타입의 속성을 모두 정하는가 — 전역 `interface` 에는 다른 파일도 속성을 더한다.

    Whether this file settles every property of the type; other files may add to a global `interface`.
    """
    if name == "{" or _TYPE_PARAMETER.fullmatch(name):
        return True
    kinds = "class|type|enum|namespace|function|const|let|var"
    if _IS_MODULE.search(content) and "declare global" not in content:
        kinds += "|interface"
    return bool(name) and re.search(rf"\b(?:{kinds})\s+{re.escape(name)}\b", content) is not None


def _is_elsewhere(code: str, message: str, messages: list[str], content: str) -> bool:
    """이 파일만 보아서는 맞는지 알 수 없는 진단인가 / whether the file alone cannot settle this diagnostic."""
    if code in _CLASH_CODES:
        return messages.count(message) == 1
    owner = _NO_PROPERTY.search(message)
    return code in _ELSEWHERE_CODES or (owner is not None and not _declares(owner.group(1), content))


class _TscAnalyzer:
    """TypeScript 타입체크 분석기 — tsc --noEmit 실행 후 진단 파싱.
    TypeScript type-checker — runs tsc --noEmit and parses diagnostics.
    """

    name = "tsc"
    category = Category.CODE_QUALITY

    SUPPORTED_LANGUAGES: frozenset[str] = frozenset({"typescript"})

    def supports(self, ctx: AnalyzeContext) -> bool:
        """TypeScript 파일 여부 확인.
        Check whether the file is a TypeScript file.
        """
        return ctx.language in self.SUPPORTED_LANGUAGES

    def is_enabled(self, ctx: AnalyzeContext) -> bool:  # pylint: disable=unused-argument
        """tsc 바이너리 설치 여부 확인.
        Check whether the tsc binary is installed.
        """
        return shutil.which("tsc") is not None

    @staticmethod
    def _diagnose(ctx: AnalyzeContext, strict: str) -> list[tuple[int, str, str, str]]:
        """tsc 를 한 번 돌려 `(줄, 수준, 코드, 글)` 을 낸다. / One tsc run as `(line, level, code, message)`."""
        # .tsx 파일은 React JSX 컴파일 플래그 추가
        # Add React JSX compile flag for .tsx files
        jsx_flag = ["--jsx", "react"] if ctx.filename.endswith(".tsx") else []
        r = subprocess.run(  # nosec B603 B607
            ["tsc", *_FLAGS, "--strict", strict, *jsx_flag, ctx.tmp_path],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=STATIC_ANALYSIS_TIMEOUT, check=False, env=tool_env(),
        )
        output = r.stderr or r.stdout
        found = [(int(m.group(1)), m.group(2), m.group(3), m.group(4).strip()) for m in _TSC_DIAG_RE.finditer(output)]
        # 🔴 fail-closed (#1238, #1226 동일 클래스) — tsc 가 **비정상 종료했는데 진단을 하나도
        # 파싱하지 못했으면** 무슨 일이 났는지 모르는 상태다. 이때 `[]` 를 반환하면 "분석했더니
        # 깨끗함" 과 구별되지 않아 정적 만점 → 점수 인플레 → auto-merge 로 전파된다.
        # 실측(2026-07-31): 정상=exit 0 · 타입오류=exit 2(+진단 매치) · **무효 플래그=exit 1 이고
        # 출력이 `error TS5023: Unknown compiler option '--x'.` 라 `file(line,col):` 접두가 없어
        # 정규식에 안 걸린다** → 조용히 `[]`. major 버전 drift 로 플래그가 바뀌면 그대로 재현된다
        # (당시 빌드는 typescript 를 **버전 핀 없이** 설치했다 — 지금은 `Dockerfile` 이 핀한다).
        # exit 0 + 진단 0 = 진짜 깨끗함이므로 raise 하지 않는다(정상 경로 보존).
        # 🔴 Fail-closed: a non-zero exit with ZERO parsed diagnostics means we do not know what
        # happened; returning [] would be indistinguishable from "analyzed, clean" and inflate the
        # score. exit 0 + no diagnostics is genuinely clean and is left alone.
        if r.returncode != 0 and not found:
            raise RuntimeError(
                f"tsc produced no parsable diagnostics for {ctx.tmp_path} "
                f"(exit={r.returncode}): {output.strip()[:ERR_EXCERPT]}"
            )
        return found

    def run(self, ctx: AnalyzeContext) -> list[AnalysisIssue]:
        """tsc 진단 출력을 파싱해 AnalysisIssue 목록 반환.
        Parse tsc diagnostic output and return AnalysisIssue list.

        다른 파일 · 패키지의 이름을 찾지 못한 파일은 `FileNotReadable` 로 알린다 — 감점하지 않는다. 저장소가 strict 를
        켰는지 모르므로 켜든 끄든 나오는 오류만 센다(두 번째 실행은 첫 실행에 오류가 있을 때만).
        A file that needs names from other files or packages raises `FileNotReadable` instead of losing points. Whether
        the repository is strict is unknown, so only errors reported either way count; the second run is conditional.
        """
        try:
            found = self._diagnose(ctx, "false")
            messages = [message for *_rest, message in found]
            for _line, _level, code, message in found:
                if _is_elsewhere(code, message, messages, ctx.content):
                    raise FileNotReadable(f"TS{code}: {message[:ERR_EXCERPT]}")
            if found:
                strict = {(line, code) for line, _level, code, _message in self._diagnose(ctx, "true")}
                found = [d for d in found if (d[0], d[2]) in strict]
            return [
                AnalysisIssue(
                    tool="tsc",
                    severity=Severity.ERROR if level == "error" else Severity.WARNING,
                    message=message,
                    line=line,
                    category=Category.CODE_QUALITY,
                    language=ctx.language,
                )
                for line, level, _code, message in found
            ]
        except subprocess.TimeoutExpired:
            ctx.timed_out = True
            logger.warning("tsc timed out for %s", ctx.tmp_path)
            return []
        except FileNotFoundError as exc:
            # which() 통과 뒤 사라진 바이너리 — 조달 축(`unavailable_tools`)이 담당한다.
            # 그 밖의 OSError(깨진 shebang · 권한)는 미분석이므로 올라간다.
            # A binary that vanished after the which() gate; procurement owns it.
            logger.warning("tsc unavailable for %s: %s", ctx.tmp_path, exc)
            return []


def _register_tsc_analyzers() -> None:
    register(_TscAnalyzer())


_register_tsc_analyzers()
