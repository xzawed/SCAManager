"""tsc — TypeScript 문법 분석기. 타입 오류는 세지 않는다.
tsc TypeScript syntax analyzer; type errors are not counted.

파일을 하나씩 떼어 보므로 import 한 모듈의 타입도, 저장소의 tsconfig 도 모른다 — 타입 오류를 세면 정상 코드가 감점된다.
Files are analyzed one at a time, without imported modules or the repository's tsconfig, so counting type errors
would penalize correct code.

_TscAnalyzer는 Analyzer Protocol을 구현하며 registry.register()로 등록된다.
tsc 바이너리가 없으면 is_enabled()가 False를 반환해 조용히 skip된다.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess  # nosec B404

from src.analyzer.io.tools._common import tool_env
from src.analyzer.pure.registry import (
    AnalyzeContext, AnalysisIssue, Category, Severity, register,
)
from src.constants import STATIC_ANALYSIS_TIMEOUT

logger = logging.getLogger(__name__)

# tsc 출력 형식: /path/file.ts(LINE,COL): error|warning TSxxxx: message
# tsc output format: /path/file.ts(LINE,COL): error|warning TSxxxx: message
# 실패 사유 발췌 길이 — eslint.py 와 동일 값(로그·예외 메시지 폭주 방지).
# Failure-reason excerpt length; mirrors eslint.py.
_ERR_EXCERPT = 200

# 새 문법과 CommonJS 꼴(`export =`)을 받기 위한 값이다. / Values that accept recent syntax and CommonJS-style files.
_FLAGS = ("--noEmit", "--noResolve", "--allowJs", "--target", "esnext", "--module", "preserve")
# 모듈로 읽어야 최상위 이름이 브라우저 전역과 겹치지 않는다. / As a module, top-level names never clash with DOM globals.
_CHECK_FLAGS = ("--skipLibCheck", "--strict", "false", "--moduleDetection", "force")

# 저장소의 설정이나 다른 파일과 상관없이 오류인 것(6.0.3). 없는 번호는 세지 않는다 — 데코레이터 ·
# 엄격 모드 · 최상위 await 처럼 설정에 달린 것은 넣지 않는다.
# Findings that are errors in every repository (6.0.3). Anything not listed is ignored; do not add codes that
# depend on options, such as decorators, strict mode or top-level await.
_SETTLED_CODES = frozenset({
    "1103", "1104", "1105", "1107", "1108", "1113", "1114", "1115", "1116", "1163", "1308",  # 흐름 / control flow
    "1155", "1156", "1182", "1013", "1014", "1015", "1016", "1048", "1049", "1054",  # 선언 · 매개변수 / declarations
    "1117", "1118", "1119", "1028", "1029", "1030", "1031", "1042", "1184", "1244", "1245", "1253",  # 멤버 / members
    "1231", "1232", "1233", "1235", "1258", "2337",  # 놓인 자리 / placement
    "2427", "2457", "2657", "2754", "2809", "2819", "6188", "6189",  # 1xxx 가 아닌 파서 번호 / parser codes outside 1xxx
    "2300", "2451", "2392", "2393", "2528", "2567", "2588",  # 중복 선언 · const 재대입 / duplicates, const writes
})
# 마찬가지로 어느 저장소에서나 오류지만 다른 번호와 겹쳐 나온다 — 그 줄에 이미 센 것이 있으면 세지 않는다.
# Also errors in every repository, but they overlap other codes: skipped when their line already has a counted finding.
_ONCE_PER_LINE = frozenset({
    "2323", "2484", "2492",  # 두 번 내보냄 · catch 변수 재선언 / double exports, catch variables
    "2377", "17009", "17011", "17013", "2389", "2390", "2391", "2523", "2524",  # super · 빠진 구현 · 기본값 / bodies
    # 정규식 — 옛 TypeScript 는 검사하지 않으므로 JS 엔진도 거절하는 번호만 / regex: only what JS engines reject too
    "1499", "1500", "1502", "1504", "1505", "1506", "1507", "1509", "1510", "1511", "1512", "1515", "1516", "1518",
    "1519", "1520", "1521", "1522", "1531", "1535",
})
# 1508 의 다른 글은 맞는 정규식(`/[a&]/v`)에서도 나온다. / Its other messages also hit correct regexes.
_UNMATCHED_PAREN = ("1508", "Unexpected ')'")
# `super()` 하나를 잘못 두면 여러 줄에서 나온다 — 가장 앞선 까닭 하나만 센다.
# One misplaced `super()` shows up on several lines; only its first cause counts.
_SUPER_CAUSES = {"2377": {"2337"}, "17009": {"2337", "2377"}, "17011": {"2337", "2377"}}
_EARLY_SUPER_USE = frozenset({"17009", "17011"})

_TSC_DIAG_RE = re.compile(
    r'^[^\n(]+\((\d+),\d+\):\s+(error|warning)\s+TS(\d+):[ \t]+(\S[^\n]*)$',
    re.MULTILINE,
)


def _settled(found: list[tuple[int, str, str, str]]) -> list[tuple[int, str, str, str]]:
    """어느 저장소에서나 오류인 진단만, 한 실수는 한 번만. / Diagnostics wrong in every repository, once per mistake."""
    codes = {code for _line, _level, code, _message in found}
    counted_lines = {line for line, _level, code, _message in found if code in _SETTLED_CODES}
    kept = []
    for diagnostic in found:
        line, _level, code, message = diagnostic
        if code not in _SETTLED_CODES:
            listed = code in _ONCE_PER_LINE or (code == _UNMATCHED_PAREN[0] and message.startswith(_UNMATCHED_PAREN[1]))
            if not listed or line in counted_lines or _SUPER_CAUSES.get(code, set()) & codes:
                continue
            counted_lines.add(line)
            if code in _EARLY_SUPER_USE:
                codes.add("2377")  # 뒤따르는 줄은 같은 실수다 / later lines repeat this mistake
        kept.append(diagnostic)
    return kept


class _TscAnalyzer:
    """TypeScript 문법 분석기 — tsc 를 실행해 문법 오류와 중복 선언을 파싱.
    TypeScript syntax analyzer — runs tsc and parses syntax errors and duplicate declarations.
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
    def _diagnose(ctx: AnalyzeContext, *options: str) -> list[tuple[int, str, str, str]]:
        """tsc 를 한 번 돌려 `(줄, 수준, 번호, 글)` 을 낸다. / One tsc run as `(line, level, code, message)`."""
        # .tsx 파일은 JSX 플래그 추가
        # Add the JSX flag for .tsx files
        jsx_flag = ["--jsx", "preserve"] if ctx.filename.endswith(".tsx") else []
        r = subprocess.run(  # nosec B603 B607
            ["tsc", *_FLAGS, *options, *jsx_flag, ctx.tmp_path],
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
                f"(exit={r.returncode}): {output.strip()[:_ERR_EXCERPT]}"
            )
        return found

    def run(self, ctx: AnalyzeContext) -> list[AnalysisIssue]:
        """tsc 진단 출력을 파싱해 AnalysisIssue 목록 반환.
        Parse tsc diagnostic output and return AnalysisIssue list.

        `_settled` 가 고른 것만 센다. 파서가 낸 것은 모두 세야 하는데 번호만으로는 검사 단계의 것과 헷갈리는 1xxx · 17xxx 가
        있으면, 그때만 파서까지만 다시 돌려 가른다(정상 파일은 한 번 — 분석 기한은 파일들이 나눠 쓴다).
        Only what `_settled` keeps counts, plus everything the parser reports. An unlisted 1xxx or 17xxx could come from
        either stage, so only then a parser-only run decides; clean files run once because all files share one deadline.
        """
        try:
            found = self._diagnose(ctx, *_CHECK_FLAGS)
            settled = _settled(found)
            known = _SETTLED_CODES | _ONCE_PER_LINE
            if any(code.startswith("1") and code not in known for _line, _level, code, _message in found):
                settled = self._diagnose(ctx, "--noCheck") or settled
            return [
                AnalysisIssue(
                    tool="tsc",
                    severity=Severity.ERROR if level == "error" else Severity.WARNING,
                    message=message,
                    line=line,
                    category=Category.CODE_QUALITY,
                    language=ctx.language,
                )
                for line, level, _code, message in settled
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
