"""새로 넣은 **유한 증거집합 술어**에 외부 반례 코퍼스를 강제한다.

## 왜 (실측 2026-08-27, 머지 PR 9건 · 개별 결함 24건 · 5회 독립 측정)

    조용한 결함(내 테스트가 전부 초록)   15건 중 내가 발견 **13%**
    시끄러운 결함(크래시·틀린 수·즉시 red)  9건 중 내가 발견 **89%**   -> 6.7배
    기전을 이미 커밋에 적은 **뒤** 재발    15/24 = **62%**

대응 교훈 파일은 2026-08-06·08-08·08-25 자로 이미 있었고 세션마다 로드됐다.
**적어 두는 것으로는 막히지 않는다.** Grok(01a043d3): 교훈은 세션 시작과 커밋 시점에
쓰이는데 결정은 그 사이, 술어를 타이핑하는 순간에 있다.

Grok(01a043d1)이 그 결함들을 한 문장으로 묶었다:

    의미 부류의 소속 판정을 **유한한 표면 증거 목록**으로 썼다 —
    그 부류의 다른 증거는 보이지 않고 통과한다.

## 무엇을 요구하나

새 술어를 넣으면, 그 PR 의 테스트가 **검사에서 뽑지 않은** 값을 최소 2개 소비해야 한다.
코퍼스가 「범위를 정하지 않은 사람」의 자리를 대신한다 — 1인 작업에는 그 사람이 없고,
「쓰는 순간에 기억하라」는 실측 62% 실패 채널이다.

코퍼스 표기:

    # witness-corpus: <왜 이것들이 같은 부류인가 — 16자 이상>
    _SOME_NAME = ["+0", "00", ".0"]

## 표면

- 전 표면 `src` · `scripts` · `.claude` — 술어를 전부 본다.
- 시험 표면 `tests` · `e2e` — 파일을 읽는 시험만, 판정에 쓰는 술어만 본다(assert 단언 · 판정에 안 쓰이는
  목록 제외). 측정 대상 목록의 빠짐은 이 검사가 아니라 «닫기»(소스에서 파생한 집합과 대조)가 맡는다.
- `.mjs` 등 파이썬이 아닌 파일은 범위 밖이다.

## 🔴 이 가드도 같은 기전에 걸린다

무엇이 「증거집합 술어」인지 판정하는 것 자체가 증거집합 술어다. 그래서 넓게 잡고
면제로 좁히며(과탐은 한 줄, 미탐은 결함), 비공허성을 **실제 사건**으로 증명한다
(`tests/unit/scripts/fixtures/witness_corpus/`).

설계 중에 실제로 그 일이 있었다 — 첫 탐지기는 `in` 의 오른쪽만 봐서 `"e" in raw`
(리터럴이 왼쪽)를 놓쳤다. 내 테스트는 초록이었고 역사 코퍼스가 잡았다.

Require an externally-sourced counterexample corpus for any newly added predicate that
decides class membership from a finite list of surface witnesses.
"""
from __future__ import annotations

import ast
import io
import pathlib
import re
import subprocess
import sys

# 🔴 PR 본문은 **단일 리더**를 통해서만 읽는다 — 원문을 정규식에 넘기면 HTML 주석 안
# 마커가 "리뷰어 비가시 + 게이트 통과" 를 성립시킨다(회고 N-P0-1 · backlog R20 결함 1).
# 스크립트 간 공유 관용구는 `retro_scope.py:34` 선례를 따른다(standalone 실행이라
# sys.path 조작이 필요하다). 단일성 강제: `tests/unit/scripts/test_pr_body_single_reader.py`.
# Read the PR body only through the single hardened reader; see the guard test.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from check_claim_review_trace import (  # noqa: E402  # pylint: disable=wrong-import-position
    read_pr_body,
    strip_html_comments,
)
# «파일을 읽는가» 는 B8 과 같은 판정을 쓴다 — 사본을 두면 두 가드의 시험 표면이 갈라진다.
# The same "reads a file" predicate as B8; a copy would let the two guards' test surfaces drift.
from check_guard_fail_open import _reads_a_file  # noqa: E402  # pylint: disable=wrong-import-position


def _make_stdout_safe() -> None:
    """Windows(cp949) 콘솔에서 한국어 출력이 UnicodeEncodeError 로 죽는 것을 막는다.

    이미 UTF-8 이면 손대지 않는다 — 무조건 감싸면 pytest 캡처 스트림을 닫는다.
    """
    encoding = str(getattr(sys.stdout, "encoding", "") or "")
    if encoding.lower() not in ("utf-8", "utf8"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")


_make_stdout_safe()

# 🔴 임계값은 **직관이 아니라 코퍼스**가 정했다. 첫 판은 「크기 3 이상」 일괄이었고,
#    역사 코퍼스가 그것을 반증했다 — 실제 보안 오라클은 크기 **2**(`{"hmac","secrets"}`)
#    였다. 세 규칙을 코퍼스로 비교한 실측:
#
#        규칙                       역사 3건   트리 발화   이지선다 오탐
#        크기>=3 일괄                 2/3        56          아니오
#        카탈로그>=2 · 인라인>=3      3/3 ✅     65          아니오
#        크기>=2 일괄                 3/3        96          예(나쁨)
#
#    가르는 것은 크기가 아니라 **모양**이다: 모듈 최상위에 이름을 붙여 둔 집합은
#    「부류의 카탈로그」고, 인라인 2원소는 대개 이지선다(`("utf-8","utf8")`, 실측 49건)다.
#    문자열 containment 는 크기와 무관하다 — `"e" in raw` 가 크기 1 이었다.
# Thresholds chosen by the corpus, not by intuition: a named module-level set is a
# catalogue of a class; an inline pair is usually a spelling choice.
MIN_CATALOGUE_SIZE = 2   # 모듈 최상위 명명 상수
MIN_INLINE_SIZE = 3      # 그 자리에 쓴 리터럴
MIN_REASON = 16
MIN_OUTSIDE = 2

CORPUS_MARKER = re.compile(r"#\s*witness-corpus:\s*(\S.*)")
EXEMPT = re.compile(
    r"^[ \t]*(?![`'\"])witness-corpus-not-applicable\s*:\s*\S.{%d,}" % (MIN_REASON - 1),
    re.MULTILINE)

# 전 표면 — 이 최상위 디렉터리의 파이썬은 술어를 전부 본다(카탈로그 정의 줄 · assert 안 포함).
# Full surfaces: every predicate in Python under these top-level directories.
_SCANNED = ("src", "scripts", ".claude")
# 시험 표면 — 파일을 읽는 시험만, 그 안에서도 «판정에 쓰는» 술어만 본다. assert 단언과 판정에 안 쓰이는
# 목록(측정 대상 · 시험 데이터)은 빼고, 판정에 쓰이는 카탈로그는 정의 줄도 센다(#1746 K19).
# `.mjs` 는 파이썬이 아니라 어느 표면에도 들지 않는다.
# Test surfaces: only tests that read a file, and only the predicates that decide.
_TEST_SCANNED = ("tests", "e2e")

# (줄, 형태, 증거 수, 증거값) — 증거값이 있어야 「바깥」을 잴 수 있다.
Hit = tuple[int, str, int, frozenset]


def _literal_size(node: ast.AST | None) -> int | None:
    """리터럴만으로 이루어진 컨테이너의 원소 수 — 아니면 None.

    🔴 dict 는 여기에 둔다 — 이 함수는 `in` 비교의 피연산자에서만 불리므로
    `k in {"a": 1, "b": 2}` 만 잡고, 그냥 놓인 dict 리터럴은 안 잡는다.
    독립 절로 뒀을 때는 **아무 3키 dict** 나 잡았다(Grok 01a043f2 MISSED).
    """
    if isinstance(node, ast.Set | ast.List | ast.Tuple):
        if node.elts and all(isinstance(e, ast.Constant) for e in node.elts):
            return len(node.elts)
    if isinstance(node, ast.Dict) and node.keys \
            and all(isinstance(k, ast.Constant) for k in node.keys if k):
        return len(node.keys)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id in ("frozenset", "set", "tuple", "list") and node.args:
        return _literal_size(node.args[0])
    return None


def _module_constants(tree: ast.Module) -> dict[str, int]:
    """모듈 최상위의 리터럴 컨테이너 상수 이름 -> 원소 수."""
    out: dict[str, int] = {}
    for node in tree.body:
        value = node.value if isinstance(node, ast.Assign | ast.AnnAssign) else None
        targets = ([node.target] if isinstance(node, ast.AnnAssign)
                   else getattr(node, "targets", []))
        size = _literal_size(value) if value is not None else None
        if size:
            for target in targets:
                if isinstance(target, ast.Name):
                    out[target.id] = size
    return out


def _module_values(tree: ast.Module) -> dict[str, frozenset[str]]:
    """모듈 최상위 리터럴 컨테이너 상수 이름 -> 그 안의 문자열 값들."""
    out: dict[str, frozenset[str]] = {}
    for node in tree.body:
        value = node.value if isinstance(node, ast.Assign | ast.AnnAssign) else None
        targets = ([node.target] if isinstance(node, ast.AnnAssign)
                   else getattr(node, "targets", []))
        vals = _literal_values(value) if value is not None else frozenset()
        if vals:
            for target in targets:
                if isinstance(target, ast.Name):
                    out[target.id] = vals
    return out


def _literal_values(node: ast.AST | None) -> frozenset[str]:
    """리터럴 컨테이너 안의 문자열 값 — 증거집합의 **실제 증거**들."""
    if isinstance(node, ast.Set | ast.List | ast.Tuple):
        return frozenset(e.value for e in node.elts
                         if isinstance(e, ast.Constant) and isinstance(e.value, str))
    if isinstance(node, ast.Dict):
        return frozenset(k.value for k in node.keys
                         if isinstance(k, ast.Constant) and isinstance(k.value, str))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id in ("frozenset", "set", "tuple", "list") and node.args:
        return _literal_values(node.args[0])
    return frozenset()


def _compare_hits(node: ast.Compare, consts: dict[str, int],
                  values: dict[str, frozenset[str]]) -> list[Hit]:
    """`in` / `not in` 의 **양쪽**을 본다.

    🔴 `"e" in raw` 는 리터럴이 왼쪽이다 — 오른쪽만 보면 이 탐지기가 바로 그 결함을
    재현한다(설계 중에 실제로 재현했고, 역사 코퍼스가 잡았다).
    """
    out: list[Hit] = []
    for side in [node.left, *node.comparators]:
        if isinstance(side, ast.Constant) and isinstance(side.value, str):
            out.append((node.lineno, "문자열 containment", 1, frozenset({side.value})))
        elif (size := _literal_size(side)) and size >= MIN_INLINE_SIZE:
            out.append((node.lineno, "인라인 리터럴 집합", size, _literal_values(side)))
        elif isinstance(side, ast.Name) and consts.get(side.id, 0) >= MIN_CATALOGUE_SIZE:
            out.append((node.lineno, f"카탈로그 {side.id}", consts[side.id],
                        values.get(side.id, frozenset())))
    return out


def _alternation_branches(pattern: str) -> list[str]:
    """정규식의 `|` 교대 가지 — 이스케이프된 `\\|` 와 문자 집합 `[...]` 안의 `|` 는 교대가 아니고, 빈 가지는 버린다.

    🔴 예전엔 `|` 를 글자로 세고 쪼갰다 — `\\|\\|` 같은 패턴이 빈 조각을 needle 로 남겨, 빈 문자열은 모든 값에 들어
       있으니 어떤 코퍼스도 «바깥» 이 될 수 없는 거짓 빨강이었다(원장 R-2 — 그 PR 은 `[|]{2}` 로 비켜 갔다). 그룹 안의
       교대는 예전처럼 쪼갠다(잡는 범위를 줄이지 않는다).
    Alternation branches: escaped pipes and pipes inside a character class are not alternatives; empty branches drop.
    """
    branches: list[str] = []
    buf: list[str] = []
    i, in_class, class_start, caret_ok = 0, False, False, False
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\" and i + 1 < len(pattern):
            buf.append(pattern[i:i + 2])
            i += 2
            class_start = False
            continue
        if in_class:
            # 집합 첫 자리의 `]` 는 닫는 괄호가 아니라 글자다. 부정 `^` 는 `[` 바로 뒤 한 번만 — 그 뒤도 첫 자리다
            # (`[^]|]`). 두 번째 `^` 는 글자라 첫 자리를 끝낸다(`[^^]|a` 의 `]` 는 닫는다 — Grok 반례).
            # A `]` in the first slot is a literal; only one negating `^` right after `[` keeps the first slot open.
            if ch == "^" and class_start and caret_ok:
                caret_ok = False
            elif ch == "]" and not class_start:
                in_class = False
            else:
                class_start = False
        elif ch == "[":
            in_class, class_start, caret_ok = True, True, True
        elif ch == "|":
            branches.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    branches.append("".join(buf))
    return [b for b in branches if b]


def _regex_evidence(pattern: str, branches: list[str]) -> frozenset:
    """정규식의 증거 — 이스케이프를 푼 가지 글자(`a\\|b` → `a|b`)와 패턴 자신.

    🔴 가지를 원문 그대로 부분 문자열로 견주면 정규식이 실제로 잡는 값이 «바깥» 으로 세진다. 패턴은 값 전체가
       맞을 때만 쓴다 — 그때는 `search` · `match` · `fullmatch` 어느 것으로 불러도 알아보는 값이다.
    Unescaped branches, plus the pattern itself, which counts only on a full match (true for every call style).
    """
    # `\s\+` · `x+\)` 처럼 정규식 기호가 남는 가지는 글자가 아니라서 풀지 않는다
    # A branch that still holds regex operators is not a literal, so it stays as written.
    plain = re.compile(r"(?:[^\\.^$*+?{}\[\]()|]|\\\W)*")
    literal = {re.sub(r"\\(\W)", r"\1", b) if plain.fullmatch(b) else b for b in branches}
    try:
        return frozenset(literal | {re.compile(pattern)})
    except re.error:
        return frozenset(literal)


def _call_hits(node: ast.Call) -> list[Hit]:
    """호출 형태의 증거집합 — `isinstance` 타입 열거 · 접두/접미 튜플 · 정규식 교대."""
    out: list[Hit] = []
    if isinstance(node.func, ast.Name) and node.func.id == "isinstance" \
            and len(node.args) > 1:
        arg = node.args[1]
        size = (len(arg.elts) if isinstance(arg, ast.Tuple)
                else ast.dump(arg).count("BitOr") + 1 if isinstance(arg, ast.BinOp)
                else 0)
        if size >= MIN_INLINE_SIZE:
            out.append((node.lineno, "isinstance 타입 열거", size, frozenset()))
    elif isinstance(node.func, ast.Attribute):
        if node.func.attr in ("startswith", "endswith") and node.args:
            size = _literal_size(node.args[0])
            if size and size >= MIN_CATALOGUE_SIZE:
                out.append((node.lineno, f"{node.func.attr} 튜플", size,
                            _literal_values(node.args[0])))
        elif node.func.attr == "compile":
            for a in node.args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    branches = _alternation_branches(a.value)
                    if len(branches) >= MIN_INLINE_SIZE:
                        out.append((node.lineno, "정규식 교대", len(branches), _regex_evidence(a.value, branches)))
    return out


def _definition_hits(tree: ast.Module, consts: dict[str, int],
                     values: dict[str, frozenset[str]]) -> list[tuple[str, Hit]]:
    """카탈로그 **정의 줄** -> [(이름, Hit)].

    🔴 카탈로그 정의 줄도 술어로 센다. 이름에 값을 하나 더 넣기만 하면
    `in` 줄은 안 바뀌어 diff 밖으로 빠진다 — 그것이 오늘의 실제 결함이었다
    (`_STRONG_MODULES` 에 이름을 더하는 것으로 오라클이 넓어진다). Grok 01a043f2 Q2.
    A catalogue that merely GROWS leaves the `in` line untouched; count the definition.
    """
    out: list[tuple[str, Hit]] = []
    for node in tree.body:
        targets = ([node.target] if isinstance(node, ast.AnnAssign)
                   else getattr(node, "targets", []))
        for target in targets:
            if isinstance(target, ast.Name) \
                    and consts.get(target.id, 0) >= MIN_CATALOGUE_SIZE:
                out.append((target.id, (node.lineno, f"카탈로그 정의 {target.id}",
                                        consts[target.id], values.get(target.id, frozenset()))))
    return out


def _membership_tests(tree: ast.AST, skip: frozenset[int]) -> list[ast.Compare]:
    """`in` / `not in` 비교 노드 — `skip` 에 든 노드(assert 아래)는 뺀다."""
    return [node for node in ast.walk(tree)
            if id(node) not in skip and isinstance(node, ast.Compare)
            and any(isinstance(o, ast.In | ast.NotIn) for o in node.ops)]


def _under_assert(tree: ast.AST) -> frozenset[int]:
    """assert 문 아래의 모든 노드 id.

    🔴 줄이 아니라 **노드**로 가른다 — `assert ok; picked = [k for k in xs if k in (...)]` 처럼 같은 줄의
    다른 문장은 assert 밖의 판정이다. assert 가 걸친 줄을 통째로 빼면 그것을 놓친다.
    Split by node, not by line: another statement on the assert's line is a judgment.
    """
    return frozenset(id(sub) for node in ast.walk(tree) if isinstance(node, ast.Assert)
                     for sub in ast.walk(node))


def find_predicates(path: pathlib.Path, *, judgment_only: bool = False) -> list[Hit]:
    """파일에서 유한 증거집합 술어를 찾는다 -> [(줄, 형태, 증거 수, 증거값)].

    `judgment_only` = 시험 표면의 규칙 — assert 아래의 술어를 빼고, 카탈로그 정의 줄은 그 이름이
    assert 밖의 `in` 판정에 쓰일 때만 센다(측정 대상 · 시험 데이터 목록은 판정이 아니다).
    `judgment_only` applies the test-surface rule: no predicates under an assert, and a catalogue
    definition counts only when an `in` judgment outside any assert uses that name.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
    except SyntaxError:
        return []
    consts = _module_constants(tree)
    values = _module_values(tree)
    skip = _under_assert(tree) if judgment_only else frozenset()

    hits: list[Hit] = []
    for node in _membership_tests(tree, skip):
        hits += _compare_hits(node, consts, values)
    for node in ast.walk(tree):
        if id(node) not in skip and isinstance(node, ast.Call):
            hits += _call_hits(node)

    judged = {side.id for node in _membership_tests(tree, skip)
              for side in [node.left, *node.comparators] if isinstance(side, ast.Name)}
    hits += [hit for name, hit in _definition_hits(tree, consts, values)
             if not judgment_only or name in judged]
    return sorted(set(hits))


def surface_of(rel: str) -> str | None:
    """리포 기준 POSIX 경로 -> 검사 표면 — `"full"` · `"judgment"`(시험) · None(범위 밖)."""
    if not rel.endswith(".py"):
        return None
    top = rel.split("/", 1)[0]
    if top in _SCANNED:
        return "full"
    if top in _TEST_SCANNED:
        return "judgment"
    return None


def predicates_on_surface(rel: str, path: pathlib.Path) -> list[Hit]:
    """그 경로의 표면 규칙으로 찾은 술어 — 시험 표면은 파일을 읽는 시험만 본다."""
    surface = surface_of(rel)
    if surface is None:
        return []
    if surface == "judgment":
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            return []
        if not _reads_a_file(tree):
            return []
    return find_predicates(path, judgment_only=surface == "judgment")


def _knows(needle: str | re.Pattern, value: str) -> bool:
    """그 증거가 값을 알아보는가 — 빈 증거는 모든 값에 들어 있어 «바깥» 을 지우므로 빈 값만 알아본다(원장 R-2).
    An empty needle is contained in every value, so it only knows the empty value."""
    if isinstance(needle, re.Pattern):
        return needle.fullmatch(value) is not None
    return needle in value if needle else not value


def outside_witness(values: list[str], *, needles: set) -> list[str]:
    """증거집합이 **알아보지 못하는** 값만 남긴다.

    🔴 이것이 요구의 본체다. `"e" in raw` 때 내 테스트는 `1e-400`·`0e0` 를 썼는데
    둘 다 검사가 잡는 값이라, 초록이 「부류를 덮었다」를 전혀 뜻하지 않았다.
    """
    return [v for v in values if not any(_knows(n, v) for n in needles)]


def _git(*args: str) -> str:
    """git 서브프로세스 → stdout. 실패 시 **loud 종료**(fail-CLOSED).

    🔴 git 출력을 **UTF-8 로** 읽는다. `text=True` 만 주면 로케일(Windows cp949)로
    디코드해 한국어가 든 diff 에서 `UnicodeDecodeError` 로 죽고, 그때 `stdout` 은
    None 이라 뒤에서 또 터진다. 실제로 이 가드의 첫 판이 그렇게 죽었다.

    🔴 fail-OPEN 금지 (회고 2026-07-19 P1) — 이 함수의 첫 판은 `returncode` 를 버리고
    `""` 를 돌려줬다. `main()` 은 새 술어가 없으면 `✅ 새 증거집합 술어 없음` 으로 exit 0
    하므로, git 실패가 곧 **성공 배너**였다. 형제 3종은 같은 결함을 2026-07-19 에 봉인했는데
    이 네 번째 사본은 그 뒤에 들어와 봉인 밖에 있었다.
    Fail-closed git helper; a silent "" made any git failure print the success banner.

    🔴 **PARITY GUARD** — 동일 계약이 `check_dead_code.py`·`check_dual_import.py`·
    `check_noqa_sideeffect.py` 에도 있다(`tests/unit/scripts/test_guard_git_failclosed.py`
    가 동작 동등성 강제 — 분류 대상은 AST 로 파생한다).
    """
    proc = subprocess.run(["git", *args], capture_output=True, check=False,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        print(f"🔴 git 실패 — 가드 실행 불가 (fail-closed): git {' '.join(args)}")
        print(f"   {(proc.stderr or '').strip()[:300]}")
        sys.exit(2)
    return proc.stdout or ""


def _added_files(base: str) -> list[pathlib.Path]:
    """PR 이 바꾼 파일 중 어느 검사 표면에 드는 것."""
    out = _git("diff", "--name-only", f"{base}...HEAD")
    return [pathlib.Path(p.strip()) for p in out.split("\n") if p.strip() and surface_of(p.strip())]


def _added_lines(base: str, path: pathlib.Path) -> set[int]:
    """PR 에서 **새로 추가된** 줄 번호 — 기존 술어까지 요구하면 착수가 막힌다."""
    diff = _git("diff", "-U0", f"{base}...HEAD", "--", str(path))
    added: set[int] = set()
    for line in diff.split("\n"):
        m = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", line)
        if m:
            start, count = int(m.group(1)), int(m.group(2) or 1)
            added.update(range(start, start + count))
    return added


def _corpus_values_in(text: str) -> tuple[list[str], list[str]]:
    """한 파일 본문에서 `# witness-corpus:` 표기가 붙은 컬렉션의 **문자열 값**과 사유를 뽑는다.

    🔴 표기만 세면 주석 한 줄로 통과한다 — 첫 판이 그랬고 실측으로 exit 0 이었다.
    값을 세야 「검사가 못 알아보는 것을 실제로 넣었는가」를 물을 수 있다.

    Collect the literal values under a marker, not just the marker.
    """
    values: list[str] = []
    marked = {i for i, line in enumerate(text.split("\n"))
              if (m := CORPUS_MARKER.search(line))
              and len(m.group(1).strip()) >= MIN_REASON}
    if not marked:
        return values, []
    reasons = [CORPUS_MARKER.search(line).group(1).strip()
               for i, line in enumerate(text.split("\n")) if i in marked]
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return values, reasons
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign | ast.AnnAssign):
            continue
        # 표기는 대입 **바로 위** 줄들에 있다 — 몇 줄 위까지 본다(데코레이터·주석 여유).
        if not any(node.lineno - k - 2 in marked for k in range(4)):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                values.append(sub.value)
    return values, reasons


def _paths_with_a_past(base: str) -> list[str]:
    """병합 기점에 있던 시험 파일 중 이 PR 이 바꾸거나 지우거나 옮긴 것 — 옮긴 것은 **옛 경로**.

    그 파일들의 기점 본문에 든 코퍼스 값이 «이미 있던» 값이다. 옮긴 파일을 새 경로로만 보면 기점에 없어
    그 코퍼스가 통째로 새 값으로 센다 — 시험 파일을 옮기는 리팩터링 PR 에서 흔하다.
    `-z` — 이름에 공백 · 따옴표가 있어도 git 이 인용하지 않은 채 NUL 로 나눈다.
    Test files present at the merge base that this PR modified, deleted or renamed (old path for renames).
    """
    fields = _git("diff", "--name-status", "-z", "-M", f"{base}...HEAD", "--", "tests", "e2e").split("\0")
    out: list[str] = []
    i = 0
    while i < len(fields) and fields[i]:
        status = fields[i][:1]
        width = 3 if status == "R" or status == "C" else 2
        if status != "A":
            out.append(fields[i + 1])
        i += width
    return [rel for rel in out if rel.endswith(".py")]


def _pr_added_corpus(base: str, paths: list[pathlib.Path]) -> tuple[list[str], list[str]]:
    """**이 PR 이 단** 코퍼스 값과 사유 — 병합 기점의 같은 파일들에 이미 있던 값은 뺀다 (회고 원장 L12 P2-51).

    🔴 이전 판은 바뀐 시험 파일의 코퍼스를 파일째 모았다. 이미 있던 코퍼스가 든 파일을 한 줄만 건드려도
    그 값들이 새 술어의 반례로 셌다 — 새 술어와 무관한 코퍼스가 통과시켰다(#1812 가 스스로 적었다).
    줄이 아니라 **값**으로 뺀다 — 값을 다른 줄로 옮기거나 순서를 바꾼 것은 «단» 것이 아니다.
    Count only corpus values this PR added; values present at the merge base do not count.
    """
    merge_base = _git("merge-base", base, "HEAD").strip()
    before: set[str] = set()
    added: list[str] = []
    reasons: list[str] = []
    for rel in _paths_with_a_past(base):
        before.update(_corpus_values_in(_git("show", f"{merge_base}:{rel}"))[0])
    for path in paths:
        if not path.exists():
            continue
        values, found = _corpus_values_in(path.read_text(encoding="utf-8", errors="ignore"))
        fresh = [v for v in values if v not in before]
        added += fresh
        if fresh:
            reasons += found
    return added, reasons


def _new_predicates(base: str) -> list[tuple[str, int, str, frozenset]]:
    """PR 에서 **새로 추가된 줄**에 있는 증거집합 술어."""
    out = []
    for path in _added_files(base):
        if not path.exists():
            continue
        added = _added_lines(base, path)
        for line, kind, _size, evidence in predicates_on_surface(path.as_posix(), path):
            if line in added:
                out.append((path.as_posix(), line, kind, evidence))
    return out


def _shown(evidence) -> list[str]:
    """사람에게 보일 증거 — 글자만. 정규식 객체는 글자와 함께 정렬할 수 없다 / strings only; patterns don't sort."""
    return sorted(n for n in evidence if isinstance(n, str))


def _report_missing(new, values, needles, outside) -> int:
    """왜 막혔는지 말한다 — 「무엇을 하라」까지 적지 않으면 사람이 가드를 끈다."""
    if values:
        print(f"🔴 이 PR 이 단 반례 코퍼스가 있지만 **검사가 알아보는 값뿐**이다 "
              f"(바깥 {len(outside)} < {MIN_OUTSIDE}):")
        print("   The corpus this PR added holds only values the check already recognises.")
        print(f"   증거집합: {_shown(needles)[:8]}")
        print(f"   코퍼스 값: {values[:8]}")
        print()
        print('   `"e" in raw` 때 내 테스트는 `1e-400`·`0e0` 를 썼다 — 둘 다 검사가')
        print("   **잡는** 값이라, 초록이 부류를 덮었다는 뜻이 전혀 아니었다.")
        return 1

    print("🔴 새 **유한 증거집합 술어**에 **이 PR 이 단** 외부 반례 코퍼스가 없다 — 이미 있던 코퍼스는 세지 않는다:")
    print("   New finite-witness-set predicate without a counterexample corpus added by this PR:")
    for path, line, kind, evidence in new:
        shown = f" {_shown(evidence)[:5]}" if evidence else ""
        print(f"   - {path}:{line}  {kind}{shown}")
    print()
    print("해결 / Fix: 이 PR 의 테스트에 그 부류이면서 **검사가 못 알아보는** 값을")
    print(f"   새로 {MIN_OUTSIDE}개 이상 더하고, 그 컬렉션 위에 표기하세요:")
    print("     # witness-corpus: <왜 이것들이 같은 부류인가 — 16자 이상>")
    print("   그 값은 검사에서 뽑지 마세요 — 이슈·코퍼스·실사건에서 가져옵니다.")
    # 「열 0」이라 적었으나 판정은 `^[ \t]*` 다 — 들여쓰기를 허용한다. 안내가 판정보다
    # 좁으면 사람이 되는 형태를 안 된다고 읽는다(Grok claim-review 지적).
    # The help text said column 0; the predicate allows leading whitespace.
    print("   해당 없으면 PR 본문에서 **줄 맨 앞**(들여쓰기 허용, 인용부호 없이) "
          "`witness-corpus-not-applicable: <사유 16자 이상>`.")
    print("   HTML 주석 안은 인정되지 않는다 — 리뷰어에게 보이는 곳에 적어야 한다.")
    print()
    print("   실측 근거: 조용한 결함 발견율 13% vs 시끄러운 결함 89% · "
          "기전 인지 후 재발 62%.")
    return 1


def _pr_body() -> str:
    """PR 본문 — **워크플로가 넘긴 `PR_BODY`**(단일 리더 경유)가 우선, `gh pr view` 는 로컬 대체.

    🔴 CI 에서 `gh pr view` 는 쓸 수 없다. 이 스텝에는 `GH_TOKEN` 이 없고, Actions 의
    체크아웃은 detached HEAD 라 `gh` 가 PR 을 고를 셀렉터도 없다. 그래서 조회는 실패하고
    본문이 빈 문자열이 되어 **면제가 영영 매치되지 않았다** — 실패 메시지가 안내하는
    `witness-corpus-not-applicable:` 을 그대로 적어도 red 인 거짓 빨강이었다.
    로컬 `pre_push_gate` 는 `gh` 가 인증돼 있어 초록이라 이 갈림이 보이지 않았다.

    🔴 환경은 `read_pr_body()` 로만 읽는다 — 원문을 정규식에 넘기면 HTML 주석 안의 마커가
    「리뷰어 비가시 + 게이트 통과」를 성립시킨다. 면제가 도달 가능해지는 순간 이 축이
    처음으로 실재하므로, 도달성과 하드닝은 같은 변경에 들어가야 한다.
    Read the env only through the single hardened reader; `gh` is the local fallback.
    """
    from_env = read_pr_body()
    if from_env:
        return from_env
    # 🔴 로컬 대체 경로도 같은 하드닝을 받는다 — 여기만 원문이면 「로컬에서는 은닉 마커로
    # 통과, CI 에서는 red」 라는 두 번째 로컬/CI 갈림이 생긴다(Grok claim-review 지적).
    # The local fallback gets the same stripping; otherwise local and CI diverge again.
    return strip_html_comments(subprocess.run(
        ["gh", "pr", "view", "--json", "body", "--jq", ".body"],
        capture_output=True, check=False, encoding="utf-8", errors="replace",
    ).stdout or "")


def main() -> int:
    """새 술어가 있는데 **검사 바깥의** 반례가 부족하면 1."""
    base = sys.argv[1] if len(sys.argv) > 1 else "origin/main"
    body = _pr_body()
    if EXEMPT.search(body):
        print("✅ 면제 선언 — witness-corpus-not-applicable (사유 있음)")
        return 0

    new = _new_predicates(base)
    if not new:
        print("✅ 새 증거집합 술어 없음")
        return 0

    changed = _git("diff", "--name-only", f"{base}...HEAD")
    tests = [pathlib.Path(p) for p in changed.split("\n")
             if p.strip().startswith(("tests/", "e2e/")) and p.endswith(".py")]
    values, reasons = _pr_added_corpus(base, tests)

    # 🔴 여기가 이 가드의 본체다. 표기가 있는지가 아니라, **검사가 못 알아보는 값을
    #    실제로 넣었는지**를 묻는다. 첫 판은 표기만 세서 주석 한 줄로 통과했다
    #    (Grok 01a043f2 Q1, 실측 exit 0) — 그것은 서류 절차이지 가드가 아니었다.
    needles: set = set()
    for _p, _l, _k, evidence in new:
        needles |= set(evidence)
    outside = outside_witness(values, needles=needles) if needles else values

    if len(outside) >= MIN_OUTSIDE:
        print(f"✅ 새 술어 {len(new)}건 · 검사 **바깥** 반례 {len(outside)}건")
        for reason in reasons[:3]:
            print(f"   - {reason[:70]}")
        return 0

    return _report_missing(new, values, needles, outside)


if __name__ == "__main__":
    sys.exit(main())
