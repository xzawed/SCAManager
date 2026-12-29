"""slither static analysis tool — Solidity 전용 정적분석 (Phase D.2).

_SlitherAnalyzer 는 Analyzer Protocol 을 구현하며 registry.register() 로
등록된다. slither 바이너리나 맞는 solc 가 없으면 is_enabled() 가 False 를 반환해
실행하지 않는다 — 그 파일에 분석기가 하나도 없으면 static.py 가 «미완료» 로 잡는다.
slither 는 `--json -` 옵션 시 stdout 에 JSON 을 출력한다.

detector impact High/Medium → error, Low/Informational/Optimization → warning.
detector name 이 _SECURITY_DETECTORS 화이트리스트에 포함되면 category=security,
외는 code_quality 로 분류 (mixed-category analyzer).
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess  # nosec B404

from src.analyzer.pure.registry import AnalyzeContext, AnalysisIssue, Category, Severity, register
from src.analyzer.io.tools._common import analysis_failed, tool_env
from src.constants import STATIC_ANALYSIS_TIMEOUT

logger = logging.getLogger(__name__)

# detector name → security 분류 기준 (smart-contract 취약점 화이트리스트)
_SECURITY_DETECTORS: frozenset[str] = frozenset({
    "reentrancy-eth", "reentrancy-no-eth", "reentrancy-benign",
    "reentrancy-events", "reentrancy-unlimited-gas",
    "suicidal", "arbitrary-send-eth", "arbitrary-send-erc20",
    "uninitialized-state", "uninitialized-storage", "tx-origin",
    "controlled-delegatecall", "controlled-array-length",
    "unchecked-transfer", "unchecked-send", "unchecked-lowlevel",
    "weak-prng", "timestamp",
})



# 🔴 주석을 먼저 지우고 찾는다 — `_pragma_ranges` 는 주석 문법을 모르기 때문이다.
#    `*` 접두가 없는 `/* … */` 안의 한 줄이 `pragma solidity …;` 로 시작하면 그것이
#    **실물 pragma 로 세어져 교집합에 들어간다**(#1576 이후 `findall` 이라 더 그렇다 —
#    하나만 새어 들어가도 교집합이 비어 과차단이 된다).
#    실측(py 3.12 · semantic_version 2.10.0 · 설치 0.8.20):
#      `/*\npragma solidity ^0.4.24;\n*/\npragma solidity ^0.8.0;` → 지우기 전 None · 후 0.8.20
#      반대 배치(주석이 맞춤·실물이 못 맞춤)      → 지우기 전 0.8.20 · 후 None
#    한쪽은 Solidity 분석을 잃고 다른 쪽은 못 맞추는 컴파일러로 돌아 빈 stdout(벽)이 된다.
#
# 🔴 줄 주석도 **같은 교차에서** 지운다. `_PRAGMA_HEAD_RE` 는 `//` 뒤를 매치하지 않으므로 줄 주석
#    자체는 후보가 아니지만, 줄 주석 **안에 `/*` 가 있으면** 그것이 블록 시작으로 읽혀
#    닫는 `*/` 나 파일 끝까지를 삼킨다 — 그 사이의 **실물 pragma 가 사라진다.**
#    실측: `// 참고 /* 예전에는 0.4.x 였다\npragma solidity ^0.4.24;` 에서
#      줄 주석 미포함 → 0.8.20 (못 맞추는 컴파일러로 실행 → 빈 stdout → 벽)
#      줄 주석 포함   → None   (옳다 — 못 맞추므로 건너뛴다)
#    교차 하나로 왼쪽부터 훑으므로 `//` 가 먼저 오면 그 줄이, `/*` 가 먼저 오면 그 블록이 먹는다.
#
# 🔴 「첫 매치」·「마지막 매치」 **둘 다 오답이다** — 실물 pragma 가 여럿이면 solc 는 그
#    전부를 만족해야 한다. `_matching_solc` 는 전부 모아 교집합으로 판정한다(#1576).
# 🔴 미종결 `/*` 는 파일 끝까지 지운다 — 컴파일러가 그렇게 읽는다. 그 결과 실물 pragma 가
#    사라지면 판단 근거가 없어져 0.8 의 최신 설치본으로 돈다(막지 않는다). 안전한 방향이다.
#    🔴 그 갈래를 `(?:\*/|\Z)` 로 합치지 않는다 — `.*?` 뒤에 폭 0인 `\Z` 가 오면 정적 분석이
#    「0회만 매치한다」로 읽는다(SonarCloud S6019, 실측: new_maintainability_rating 3). 동작은
#    같지만 읽는 쪽이 갈리므로 갈래를 풀어 쓴다 — 닫힌 블록을 먼저 시도하고, 실패하면
#    미종결 갈래가 끝까지 먹는다.
# 🔴 문자열 리터럴 안의 `/*`·`//` 는 구별하지 못한다 — 그러려면 렉서가 필요하다. pragma 는
#    SPDX 다음 최상단이라 그 앞에 문자열이 오는 일이 사실상 없어 남겨 둔다(알려진 잔여).
# Strip comments before matching: the regex is comment-blind, and every surviving pragma joins
# the intersection. Line comments are stripped too, because a `/*` inside one would otherwise
# open a block that eats a real pragma. String literals are not distinguished (needs a lexer).
_COMMENT_RE = re.compile(
    r"//[^\n]*"        # 줄 주석 — 줄 끝까지 / line comment, to end of line
    r"|/\*.*?\*/"      # 닫힌 블록 — 가장 가까운 `*/` 까지 / closed block, nearest `*/`
    r"|/\*.*",         # 미종결 블록 — 파일 끝까지 / unterminated block, to EOF
    re.DOTALL,
)


# `pragma solidity <범위>;` 의 머리 — 줄 앞에 오는 **선언문 형태**만 후보다(부분문자열이 상태를 대신하지
# 않게). 앞 공백은 줄바꿈을 뺀 공백이다. `solidity^0.9.0` 처럼 연산자가 바로 붙는 꼴도 solc 가 받는다.
# 🔴 이 정규식만으로는 주석 안의 선언문을 가려내지 못한다. 그것은 위 `_COMMENT_RE` 가 담당한다.
# The head of a statement-shaped `pragma solidity …;` at a line start; the leading class is whitespace minus
# the newline, and an operator may follow `solidity` directly. Comments are removed beforehand; this regex cannot
# tell one from a real statement.
_PRAGMA_HEAD_RE = re.compile(r"^[^\S\n]*pragma\s+solidity(?:\s+|(?=[<>=^~*]))", re.MULTILINE)


def _pragma_ranges(source: str) -> list[str]:
    """주석을 지운 소스에서 **모든** `pragma solidity` 의 범위 — `;` 까지의 구간마다 한 번만 찾는다.

    걸리는 시간은 파일 길이에 비례한다 — 정규식 하나로 합치지 않는다(시험이 시간을 잰다). 잘라 낸 조각이
    아니라 원문에서 구간으로 찾는다: 조각의 앞은 줄 앞이 아닌데도 `^` 가 맞는다.
    Every range in comment-free source, one search per span up to the next `;`, so the time is linear in the
    file length (a test measures it; do not fold this into one regex). Search the source by span, not a cut
    piece: `^` would match at the start of a piece that is not a line start.
    """
    ranges, start = [], 0
    while (end := source.find(";", start)) != -1:
        head = _PRAGMA_HEAD_RE.search(source, start, end)
        if head and head.end() < end:
            ranges.append(source[head.end():end])
        start = end + 1
    return ranges


# 🔴 `NpmSpec` 은 **npm 문법**이라 Solidity 가 적법하게 쓰는 철자 둘을 거부한다
#    (실측, `semantic_version` 2.10.0 — 전부 `ValueError`):
#        `>= 0.8.0`         연산자 뒤 공백
#        `>=0.4.24<0.6.0`   절 사이 공백 없음
#    정규화 없이 「파싱 실패 = skip」으로 보내면 **핀된 0.8.20 이 만족하는** 파일까지
#    전담 관측면을 잃는다 — 실측 4건이 그랬다. 의미를 바꾸지 않고 공백만 고른다.
# NpmSpec is npm grammar; Solidity legally writes spaces after operators and omits them
# between clauses. Normalize whitespace only — never the operators or versions.
_OP_TRAILING_SPACE = re.compile(r"(>=|<=|[<>^~=])[ \t]+")
_CLAUSE_JOIN = re.compile(r"(?<=[0-9])(?=[<>^~=])")


def _normalize_pragma_range(raw: str) -> str:
    """Solidity pragma 범위를 `NpmSpec` 이 받는 공백 모양으로 — **의미는 그대로다.**

    연산자·버전 문자열은 손대지 않는다. 손대면 그것은 정규화가 아니라 두 번째 판정식이다.
    """
    collapsed = _OP_TRAILING_SPACE.sub(r"\1", raw.strip())
    spaced = _CLAUSE_JOIN.sub(" ", collapsed)
    return " ".join(spaced.split())



def _installed_solc_versions() -> tuple[str, ...]:
    """설치된 solc 버전 — 없거나 solc-select 가 없으면 빈 튜플.

    🔴 `list` 가 아니라 `tuple` 을 돌려준다. 재고 탐지기
    (`tests/unit/analyzer/test_adapter_fail_open_inventory.py`)는 어댑터 모듈의
    `return []` 를 「분석 못 했는데 깨끗하다고 보고」로 판정한다 — 옳은 판정이다.
    여기서 도는 것은 **이슈 목록이 아니라 버전 목록**이고 빈 값은 「설치본이 없다」는
    정상 관측이므로, 그 축과 형태가 겹치지 않게 컨테이너를 바꿔 뜻을 분리한다.

    `is_enabled` 와 같은 지연 임포트를 쓴다(로컬 3.14 에는 solc-select 가 없다).
    A version list, not an issue list: the empty case is a real observation, not silence.
    """
    try:
        from solc_select.solc_select import (  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
            installed_versions,
        )
        return tuple(installed_versions())
    except (ImportError, OSError):
        return ()


# 이 계열부터는 더 낮은 판이 하나도 안 맞을 때만 고른다. 0.9 는 0.8 의 문법 일부(`ABIEncoderV2` · 가상 modifier 등)를
# 없앴는데, `>=0.8.0` 처럼 상한이 없는 계약은 0.9 도 받는다고 적혀 있다 — 높은 판을 먼저 고르면 되던 계약이 깨진다.
# From this line on a compiler is chosen only when nothing older fits: 0.9 removed parts of the 0.8 language, yet an
# open-ended `>=0.8.0` claims to accept it.
_BREAKING_LINE = (0, 9)


def _matching_solc(content: str, installed) -> str | None:
    """이 계약의 **모든** pragma 를 만족하는 설치본 중 가장 높은 것 — 0.9 부터는 마지막에 본다. 없으면 None.

    flatten 된 계약은 실물 pragma 를 여럿 갖는다. solc 는 그 전부를 만족해야 하므로
    옳은 판정은 교집합이다 — 첫 매치만 보면 판정이 **연결 순서**에 달린다(#1576).

    🔴 bool 이 아니라 **버전을 돌려준다.** `run()` 이 그 값을 `--solc-solcs-select` 로
    넘기기 때문이다. 넘기지 않으면 slither 는 전역 핀(`global-version`)만 보고, `install` 은
    됐는데 `use` 가 실패한 상태에서 **빈 stdout** 을 내 모든 Solidity 가 `incomplete` 가 된다.
    실측(상태 U): 기본 호출 stdout **0자** · `--solc-solcs-select 0.8.36` stdout 16069자.
    조달을 넓혀도 이 값을 넘기지 않으면 추가 컴파일러가 놀게 된다.

    🔴 `is_enabled` 를 `current_version()` 으로 게이트하지 **않는다** — 아티팩트가 있으면
    컴파일러는 돌 수 있고, 그 함수는 `argparse.ArgumentTypeError` 를 내는데 그것은
    `ImportError`·`OSError` 가 아니라 `is_enabled` 밖으로 샌다. 그러면 `pipeline.py` 가
    파일 단위로 삼켜 미분석 Solidity 가 **깨끗함**으로 채점된다 — 벽보다 나쁘다.

    🔴 왜 **실행 전**에 고르는가 — slither 는 pragma 를 못 맞추면 **빈 stdout** 을 내는데,
    그것은 구문 오류·크래시와 구별되지 않는다(실측: 셋 다 exit 1 · stdout 0자).
    사후 판정이 원리적으로 불가능하므로 사전 점검만이 「환경 핀 때문에 못 돌렸다」와
    「이 코드가 분석에 실패했다」를 가른다. 설치본은 `Dockerfile` 의 `solc-select install` 이 정한다.
    못 고르면 `is_enabled` 가 False 이고, semgrep 은 Solidity 를 보지 않으므로 그 파일에는 분석기가
    하나도 돌지 않는다 — `static.py::analyze_file` 이 그 파일을 «미완료» 로 잡는다. 실행하지 않고
    건너뛰는 값은 빈 stdout 을 크래시로 오독하지 않고 «조달 분석기가 이 파일을 못 돎» 으로 남기는 데 있다
    (`static.py` 의 경고 한 줄 — 맞는 판 없음 · pragma 를 못 읽음 같은 원인은 가르지 않는다).

    🔴 pragma 가 없으면 판단 근거가 없으니 **막지 않는다** — 0.8 의 최신 설치본으로 돌려 실행 결과로 판정한다.
    None 은 «설치본이 없다» · «맞는 판이 없다» · «pragma 가 있는데 못 읽었거나 판정 라이브러리가 없다» 일 때다.

    🔴 `packaging` 은 쓸 수 없다 — `SpecifierSet("^0.8.0")` 이 `InvalidSpecifier` 다(실측).
    `semantic_version` 은 `requirements.txt` 의 직접 의존이다 — semgrep 전이로만 있던 것이 #1857 에서
    앱 venv 에서 빠졌다. 그래도 **지연 임포트**하고, 없으면 아래 except 갈래가 받는다.

    Pick the newest installed compiler satisfying EVERY pragma, 0.9 and later last; None when none can.
    """
    if not installed:
        return None
    # 🔴 전부 모은다 — 첫 매치가 아니다. flatten 된 계약은 실물 pragma 를
    #    여럿 갖고(각 원본 파일의 것을 이어붙인다), solc 는 그 **전부**를 만족해야 한다.
    #    첫 매치만 보면 판정이 소스가 아니라 **flatten 도구가 이어붙인 순서**에 달린다 —
    #    실측(#1576): 같은 계약 집합이 순서에 따라 벽이 되기도 하고 skip 이 되기도 했다.
    # All real pragmas, not the first: solc must satisfy every one of them.
    ranges = _pragma_ranges(_COMMENT_RE.sub("", content or ""))
    try:
        from semantic_version import (  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
            NpmSpec, Version,
        )
        parsed = sorted((Version(v) for v in installed),
                        key=lambda v: ((v.major, v.minor) < _BREAKING_LINE, v), reverse=True)
    except (ImportError, ValueError, TypeError):
        # 🔴 이 갈래에 **실제로 닿는 것은 `ImportError` 뿐이다**(Grok claim-review `01a0563d`).
        #    pragma 파싱은 더 이상 여기 없다 — 아래 두 번째 try 로 옮겼다. 남은 것은
        #    「semantic_version 이 없다」와, solc-select 가 `Version()` 이 거부할 문자열을
        #    낼 경우뿐이다. 후자는 실측상 일어나지 않는다(`installed_versions()` 는
        #    `solc-N.N.N` 디렉터리명에서 접두사를 뗀 `N.N.N` 만 낸다, solc-select 1.2.0).
        #
        # 🔴 그래도 `ValueError`·`TypeError` 를 떼지 않는다 — `is_enabled` 는
        #    `static.py::_run_analyzers` 의 try **밖**에서 불린다(그 try 는 `run()` 만 감싼다).
        #    여기서 새는 예외는 파이프라인까지 올라간다. 방어 폭이 죽은 코드처럼 보여도
        #    떼는 쪽이 더 비싸다.
        # Only ImportError reaches this in practice; the other two are defensive because
        # `is_enabled` is called OUTSIDE the caller's try — an escape would hit the pipeline.
        #
        # 🔴 실물 pragma 가 있으면 「제약이 있다는 것을 아는데 평가만 못 한」 상태다 — 라이브러리가 없든
        #    설치본 판 문자열을 못 읽었든(Grok claim-review `d6001634` 반례) 같다. 아래 「pragma 를 못 읽었다」
        #    갈래와 같은 상태이고, 여기서 설치본으로 돌리면 못 맞추는 컴파일러가 빈 stdout 을
        #    내 크래시가 된다(#1857 뒤 운영 이미지가 이 갈래였다 — `requirements.txt` 만 까는 앱 venv 에 없었다).
        #    실행하지 않고 None 을 낸다 — 그 파일은 분석기가 하나도 돌지 않아 `static.py::analyze_file` 이
        #    «미완료» 로 잡는다.
        # A real pragma we cannot evaluate is the unreadable-pragma state below: do not run; the file
        # then has no analyzer and `analyze_file` marks it incomplete.
        if ranges:
            return None
        # pragma 가 없으면 판단 근거가 없다 — 막지 않고 설치본 하나로 돈다. 결과는 실행 후 판정한다.
        # 🔴 이것은 「최신」이 **아니다.** solc-select 1.2.0 정본 실측:
        #      `[f.replace("solc-","") for f in sorted(os.listdir(ARTIFACTS_DIR)) …]`
        #    디렉터리명 **사전순**이라 설치본이 {0.4.24, 0.8.20} 이면 `installed[0]` 은
        #    **0.4.24**(가장 낮은 것)다. 여기서는 버전을 파싱할 수단(`semantic_version`)이
        #    없어서 이 갈래에 들어온 것이므로 정렬할 수 없다 — 손으로 파싱하면 그것이
        #    두 번째 판정식이 된다. 이미지 설치본에서는 가장 낮은 0.4 판이 걸려 요즘 계약은 크래시 →
        #    «미완료»(막힘) 쪽으로 간다 — `semantic_version` 은 직접 의존이라 이 갈래는 퇴행 경로다.
        # Not "the newest": solc-select sorts directory names lexically, and this branch exists
        # precisely because version parsing is unavailable — sorting here would be a second,
        # hand-rolled version predicate.
        return installed[0]

    if not ranges:
        # pragma 가 없으면 판단 근거가 없다 — 막지 않고 0.8 의 최신 설치본으로 돈다.
        # No pragma: nothing to judge against; run with the newest installed 0.8 compiler.
        return str(parsed[0])

    try:
        # 🔴 `NpmSpec` 에는 교집합 연산자가 없다 — `&` 는 `TypeError` 다(실측).
        #    교집합 **객체를 만들지 말고** 설치본마다 「모든 spec 을 만족하는가」를 묻는다.
        #    같은 의미이고 구현 가능하다.
        # NpmSpec has no intersection operator; ask each installed version to satisfy them all.
        specs = [NpmSpec(_normalize_pragma_range(r)) for r in ranges]
    except (ValueError, TypeError):
        # 🔴 「pragma 가 없다」와 「pragma 가 있는데 못 읽었다」는 다르다.
        #    전자는 제약이 없으니 최신으로 도는 것이 맞고(위 갈래), 후자는 **제약이 있다는
        #    것을 아는데 평가만 못 한** 상태다. 여기서 돌리면 못 맞추는 컴파일러가 빈 stdout 을
        #    내 크래시로 읽힌다. 실행하지 않고 None 을 내면 그 파일은 분석기가 하나도 돌지 않아
        #    `static.py::analyze_file` 이 «미완료» 로 잡는다 — 같은 막힘이지만 크래시가 아니라 «이 파일을 못 돎» 으로 남는다.
        # A pragma we cannot read is not "no constraint": running anyway reads as a crash. Do not run;
        # the file then has no analyzer and `analyze_file` marks it incomplete as "cannot run this file", not a crash.
        return None
    return next((str(v) for v in parsed if all(v in s for s in specs)), None)


class _SlitherAnalyzer:
    name = "slither"
    category = Category.SECURITY  # 기본 security, detector 별로 override

    SUPPORTED_LANGUAGES: frozenset[str] = frozenset({"solidity"})

    def supports(self, ctx: AnalyzeContext) -> bool:
        """Solidity 파일 여부 확인."""
        return ctx.language in self.SUPPORTED_LANGUAGES

    def is_enabled(self, ctx: AnalyzeContext) -> bool:  # pylint: disable=unused-argument
        """slither 와 **solc 컴파일러 아티팩트**가 모두 있는지 확인.

        🔴 컴파일러가 없으면 실행하지 않는다 — 조달 실패는 벽이 아니라 게이트여야 한다.
        slither 는 pip 패키지라 `which("slither")` 는 solc 유무와 무관하게 참이다.
        옛 빌드 명령은 `solc-select install` 이 실패하면 「slither analyzer will be
        disabled」라고 적었지만 그 비활성화가 구현된 적이 없었다. 그래서 solc 가 없으면
        slither 가 실행되어 **빈 stdout** 을 내고, 그것을 미분석으로 올리는 순간
        모든 Solidity 파일이 `incomplete` 가 된다.

        실측(slither 0.11.5, `--solc` 로 컴파일러만 격리): 정상 solc → JSON `success=true`,
        solc 사용 불가 → stdout **0자**. 즉 `success=false` 가 아니라 빈 출력이다.

        🔴 `shutil.which("solc")` 는 프로브가 될 수 없다 — `solc` 는 solc-select 가 까는
        콘솔 스크립트이고 `slither-analyzer → crytic-compile → solc-select` 의존이라
        pip 설치만으로 항상 PATH 에 생긴다(실측: `solc_select.__main__:solc`). 그것을
        프로브로 쓰면 프로덕션에서 무동작인 채 테스트만 초록이 된다.
        🔴 `solc --version` 도 부르지 않는다 — shim 은 아티팩트가 없으면 최신판을
        **자동 내려받는다**(`always_install=True`). 파일마다 네트워크를 타게 된다.

        Gate on installed compiler artifacts, not on the pip-installed `solc` shim.
        """
        if shutil.which("slither") is None:
            return False
        try:
            # 지연 임포트 — solc-select 는 slither 의 전이 의존이라 여기서만 필요하고,
            # 없는 환경(네이티브 solc)에서도 이 모듈이 임포트되어야 한다.
            # Lazy: solc-select is a transitive dep; this module must import without it.
            from solc_select.solc_select import (  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
                installed_versions,
            )
            installed = installed_versions()
            if not installed:
                return False
            return _matching_solc(ctx.content, installed) is not None
        except (ImportError, OSError):
            # solc-select 가 없는 환경(네이티브 solc) — 그때는 바이너리 존재가 최선의 신호다.
            # Without solc-select (a native solc install), presence is the best available signal.
            return shutil.which("solc") is not None

    def run(self, ctx: AnalyzeContext) -> list[AnalysisIssue]:
        """slither JSON 출력을 파싱해 이슈 목록 반환."""
        try:
            # 🔴 고른 컴파일러를 **명시**한다 — 안 넘기면 slither 는 전역 핀만 보고,
            # `install` 성공 + `use` 실패 상태에서 빈 stdout 을 내 벽이 된다(실측).
            # Pass the matched compiler explicitly; the global pin alone walls in state U.
            argv = ["slither", ctx.tmp_path, "--json", "-"]
            chosen = _matching_solc(ctx.content, _installed_solc_versions())
            if chosen:
                argv += ["--solc-solcs-select", chosen]
            r = subprocess.run(  # nosec B603 B607
                argv,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=STATIC_ANALYSIS_TIMEOUT, check=False, env=tool_env(),
            )
            # 🔴 exit code 는 판별식이 **아니다** — 성공해도 0 이 아니다(실측: 같은 성공을
            #    두 호스트에서 재니 127 과 4294967295 로 **달랐다**. 값은 우연이고 불변식은
            #    「성공도 비-0 일 수 있다」 하나뿐이라 exit 으로 판정하면 정상 실행이 차단된다).
            #      유효한 .sol   비-0 · stdout 에 `{"success": true, ...}`
            #      구문 오류·없는 파일   stdout **0자**
            #    성공하면 항상 JSON 을 내므로 판별식은 **빈 stdout** 이다.
            # Measured: a successful slither run exits nonzero (the value varies by host) but
            # always writes JSON; a crash writes nothing.
            if not r.stdout.strip():
                raise analysis_failed("slither", ctx, r, "produced no output")
            return _parse_slither_json(r.stdout, ctx.language)
        except subprocess.TimeoutExpired:
            ctx.timed_out = True
            logger.warning("slither timed out for %s", ctx.tmp_path)
            return []
        except FileNotFoundError as exc:
            # which() 통과 뒤 사라진 바이너리 — 조달 축(`unavailable_tools`)이 담당한다.
            # A binary that vanished after the which() gate; procurement owns it.
            logger.warning("slither unavailable for %s: %s", ctx.tmp_path, exc)
            return []
        except (json.JSONDecodeError, ValueError,
                AttributeError, TypeError) as exc:
            # slither 가 JSON 을 냈는데 이 어댑터가 읽을 수 있는 모양이 아니다 = 미분석이다.
            # Output that this adapter cannot read is unanalyzed, not clean.
            raise analysis_failed(
                "slither", ctx, r, "produced JSON this adapter cannot read") from exc


def _map_severity(impact: str) -> Severity:
    """slither impact 문자열을 Severity enum 으로 매핑."""
    return Severity.ERROR if impact in ("High", "Medium") else Severity.WARNING


def _map_category(check: str) -> Category:
    """slither detector 이름 기준 category 매핑 (security vs code_quality)."""
    return Category.SECURITY if check in _SECURITY_DETECTORS else Category.CODE_QUALITY


def _extract_line_number(elements: list) -> int:
    """slither detector elements 에서 첫 line 번호 추출. 실패 시 0."""
    if not elements:
        return 0
    source = elements[0].get("source_mapping", {}) or {}
    lines = source.get("lines", []) or []
    if not lines:
        return 0
    try:
        return int(lines[0])
    except (TypeError, ValueError):
        return 0


def _parse_slither_json(json_text: str, language: str) -> list[AnalysisIssue]:
    """slither JSON 결과를 AnalysisIssue 목록으로 변환한다.

    subprocess mock 없이 JSON 픽스처만으로 검증 가능하도록 분리된 모듈 레벨 함수.

    🔴 `success=false` 는 slither 가 **분석하지 못했다**는 자기 보고다 — 그것을 `[]` 로
    돌려주면 미분석이 «이슈 0건 · 완전» 이 된다. `ValueError` 로 올리면 `run()` 의
    핸들러가 `analysis_failed` 로 바꿔 `static.py` 가 incomplete 로 승격한다.
    `success=false` is slither reporting that it did not analyze; returning [] would record
    that silence as a clean file.
    """
    data = json.loads(json_text)
    if not data.get("success", False):
        raise ValueError(
            f"slither reported success=false: {str(data.get('error'))[:200]}")
    detectors = data.get("results", {}).get("detectors", []) or []
    issues: list[AnalysisIssue] = []
    for det in detectors:
        check = det.get("check", "")
        message = det.get("description", "").strip().split("\n")[0] or check
        issues.append(AnalysisIssue(
            tool="slither",
            severity=_map_severity(det.get("impact", "Informational")),
            message=message,
            line=_extract_line_number(det.get("elements", []) or []),
            category=_map_category(check),
            language=language,
        ))
    return issues


def _register_slither_analyzers() -> None:
    register(_SlitherAnalyzer())


_register_slither_analyzers()
