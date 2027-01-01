"""Semgrep static analysis tool — 리포에 고정한 룰로 돌리는 범용 정적분석.

_SemgrepAnalyzer는 Analyzer Protocol을 구현하며 registry.register()로 등록된다.
semgrep 바이너리가 없으면 is_enabled()가 False를 반환해 조용히 skip된다.

룰은 레지스트리에서 받지 않는다 — `src/analyzer/configs/semgrep/rules/` 에 고정한 GitLab sast-rules 의
허용 라이선스 부분(MIT · Apache-2.0 · LGPL-3.0)만 쓴다. 출처 · 판 · 파일별 라이선스는 같은 폴더의
`MANIFEST.json` 이 갖는다. 레지스트리 룰(`p/default`)은 «내부 업무 목적 · 서비스 제공 금지» 라이선스라
서비스로 쓸 수 없고, 실행마다 레지스트리에 기대면 그 장애가 분석 실패가 된다(회고 원장 L03 P1-40).
Rules are not fetched from the registry: the analyzer runs the vendored, allowed-license subset of GitLab
sast-rules (MIT · Apache-2.0 · LGPL-3.0); provenance and per-file licenses live in MANIFEST.json.
"""
from __future__ import annotations

import atexit
import functools
import json
import logging
import shutil
import subprocess  # nosec B404
import tempfile
import threading
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from src.analyzer.io.tools._common import tool_env
from src.analyzer.pure.registry import AnalyzeContext, AnalysisIssue, Category, Severity, register
from src.constants import STATIC_ANALYSIS_TIMEOUT

logger = logging.getLogger(__name__)

_ERR_EXCERPT = 200
# 고정한 룰 폴더 — 리포 · 이미지에는 이 원본 YAML 만 둔다(라이선스 머리 포함)
# The vendored rule folder; only these original YAML files ship in the repo and the image.
RULES_DIR = Path(__file__).resolve().parents[2] / "configs" / "semgrep" / "rules"
# 그 룰의 출처 · 판 · 파일별 라이선스 / provenance, version and per-file licenses of those rules
MANIFEST = RULES_DIR.parent / "MANIFEST.json"

# 룰 폴더 → 이 프로세스가 만든 JSON 묶음. 묶기는 프로세스마다 한 번이다.
# Rule folder -> the JSON bundle this process built; bundling happens once per process.
_BUNDLES: dict[Path, Path] = {}
_BUNDLE_LOCK = threading.Lock()


def _write_bundle(rules_dir: Path) -> Path:
    """고정 룰 YAML 을 JSON 한 파일로 묶어 이 프로세스만 쓰는 임시 폴더에 쓴다.

    semgrep 과 같은 갈래의 파서(ruamel · YAML 1.2)로 읽는다 — 앱의 직접 의존이다(`requirements.txt`).
    semgrep 은 자기 venv 에 있어 그 전이 의존으로는 앱에 들어오지 않는다.
    The rules are read with the parser family semgrep itself uses (ruamel, YAML 1.2), a direct app
    dependency — semgrep lives in its own venv, so it no longer brings ruamel along.
    """
    # pylint: disable=import-outside-toplevel
    from ruamel.yaml import YAML
    from ruamel.yaml.error import YAMLError

    loader = YAML(typ="safe", pure=True)
    rules: list = []
    for path in sorted(p for p in rules_dir.rglob("*") if p.suffix in (".yml", ".yaml")):
        try:
            doc = loader.load(path.read_text(encoding="utf-8"))
        except YAMLError as exc:
            raise ValueError(f"{path.name}: {exc}") from exc
        found = doc.get("rules") if isinstance(doc, dict) else None
        if not isinstance(found, list):
            raise ValueError(f"{path.name}: no rules list")
        rules.extend(found)
    if not rules:
        raise ValueError(f"no rules under {rules_dir}")
    # 권한 0700 폴더 — 다른 사용자가 묶음을 바꿔치기할 수 없다 / private 0700 dir: nobody else can swap the bundle
    out_dir = Path(tempfile.mkdtemp(prefix="scamanager-semgrep-"))
    atexit.register(shutil.rmtree, out_dir, True)
    out = out_dir / "rules.json"
    out.write_text(json.dumps({"rules": rules}, default=str), encoding="utf-8")
    return out


def rules_config() -> Path:
    """semgrep `--config` 에 줄 경로 — 고정 룰을 JSON 한 파일로 묶은 것.

    semgrep 은 YAML 설정을 위치 정보와 함께 읽느라 느리다: 고정 룰 폴더를 그대로 주면 실행마다 약 10 초,
    같은 룰을 JSON 으로 주면 약 2 초다(실측 · 결과 같음). 묶기에 실패하면 경고를 남기고 폴더를 준다 — 같은 룰이고 느릴 뿐이다.

    semgrep parses YAML configs with position tracking and is slow: the vendored folder costs ~10 s per
    run, the same rules as JSON ~2 s (measured, same results). On failure it warns and falls back to the
    folder: the same rules, only slower.
    """
    with _BUNDLE_LOCK:
        try:
            bundle = _BUNDLES.get(RULES_DIR)
            if bundle is None or not _bundle_present(bundle):
                bundle = _write_bundle(RULES_DIR)
                _BUNDLES[RULES_DIR] = bundle
            return bundle
        # 묶기의 어떤 실패도 밖으로 내보내지 않는다 — 새면 그 파일의 semgrep 이 아예 돌지 않는다. 폴더는 같은 룰이다.
        # (Grok d38a80b8 반례: JSON 이 못 받는 날짜 매핑 키의 TypeError · RecursionError · MemoryError)
        # 경고 기록 자체가 실패하면 여기서 잡지 않는다 — `static.py` 가 그 파일을 미분석(incomplete)으로 올린다.
        # No bundling failure escapes: the folder holds the same rules. A failure inside the warning itself
        # is left to static.py, which records the file as incomplete.
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            logger.warning("semgrep rule bundle unavailable, using the rule folder (slower): %s", exc)
            return RULES_DIR


@functools.lru_cache(maxsize=4)
def vendored_ruleset(manifest: Path = MANIFEST) -> str | None:
    """고정한 룰의 출처 — MANIFEST.json 의 `<저장소 이름> <판>`(예: `sast-rules v2.10.3`). 못 읽으면 None.

    The vendored rules' "<repository name> <version>" from MANIFEST.json, or None when unreadable.
    """
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        source = str(data["source"]).rstrip("/").rsplit("/", 1)[-1]
        version = str(data["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return f"{source} {version}" if source and version else None


def _bundle_present(path: Path) -> bool:
    """캐시한 묶음이 아직 있는가 — 확인이 오류를 내면 없는 것으로 보고 다시 묶는다.

    3.12 의 `Path.is_file()` 은 «없음» 만 False 로 바꾸고 권한 · 입출력 오류는 올린다(Grok 10688fdf 반례).
    Path.is_file() raises on permission or I/O errors in 3.12; treat that as missing and rebuild.
    """
    try:
        return path.is_file()
    except OSError:
        return False


def _errors(data) -> list:
    """`errors` 가 목록일 때만 돌려준다 — 숫자 · 참거짓은 돌 수 없다(Grok 반례 96c93f6d). / The errors list, or []."""
    errors = data.get("errors") if isinstance(data, dict) else None
    return errors if isinstance(errors, list) else []


def _error_type(error) -> str:
    """`errors` 항목의 종류 — `type` 은 글자이거나 `["PartialParsing", [...]]` 꼴 목록이다(실측 1.184.0).

    The kind of an errors entry: `type` is a string or a list headed by the kind (measured).
    """
    kind = error.get("type") if isinstance(error, dict) else None
    if isinstance(kind, list) and kind:
        kind = kind[0]
    return kind if isinstance(kind, str) else ""


# 🔴 semgrep 의 규칙 엔진이 이 파일에서 끝까지 돌지 못한 꼴 — `errors[].type` 의 JSON 이름(출력 스키마 `semgrep_output_v1` 의
#    `to_json`)이다(회고 원장 R-8). 종료 0 이라도 그 규칙의 결과가 빠졌으므로 미분석이다. 실측은 `Timeout`(--timeout 1)이고
#    나머지는 같은 스키마의 형제 — 시험이 설치된 semgrep 의 스키마와 대조한다. 파싱 꼴(`Syntax error` · `PartialParsing`)은
#    훑은 것이라 넣지 않는다.
# Kinds meaning a rule did not finish on this file (JSON names from semgrep's output schema). Parse kinds are excluded.
_RULE_DID_NOT_FINISH: frozenset[str] = frozenset({
    "Timeout", "Out of memory", "Stack overflow", "Fixpoint timeout", "Internal matching error",
})


# 시험 코드에서는 결함이 아닌 룰 — 룰 자신이 «시험이 아닌 코드의 assert» 를 말하지만 `import pytest` · `import unittest` 가
# 있는 파일만 뺀다. import 가 없는 시험 파일도 `ctx.is_test`(bandit 이 보는 그 판정)로 뺀다.
# The rule targets asserts in non-test code but only exempts files importing pytest/unittest; use ctx.is_test too.
_ASSERT_RULE = "python_assert_rule-assert-used"


def _expected_in_tests(ctx: AnalyzeContext, check_id) -> bool:
    """시험 파일이라 세지 않는 결과인가 — 룰 이름은 설정 경로가 앞에 붙은 마지막 마디다.
    A finding not counted because the file is a test; the rule id is the last dotted part of check_id."""
    return ctx.is_test and str(check_id).rsplit(".", 1)[-1] == _ASSERT_RULE


def _fail(ctx, r, data=None, reason: str = "") -> RuntimeError:
    """실패를 예외로 만든다 — `static.py` 는 `run()` 이 **올릴 때만** `incomplete` 로 승격한다.

    🔴 `[]` 를 돌려주면 그 실패가 «이슈 0건 · 완전» 이 되어 미분석 코드가 auto-merge 된다.
    semgrep 은 java · scala · csharp · swift 의 **유일한** 분석기라 그 언어에서는 대체 관측면도
    없다(실측). 형제 `python.py::_fail` 과 같은 관용구다.
    JSON 을 찍고 실패한 실행은 stderr 가 비어 있어(실측) 원인을 JSON 의 `errors` 문장에서 가져온다.

    Returning [] would record the failure as a clean, complete run; semgrep is the only
    analyzer for four languages, so nothing else would notice. A failed run that printed JSON has
    an empty stderr, so the cause comes from the JSON `errors` messages.
    """
    # 목록이 아니면 원인 문장이 없는 것으로 본다 — 숫자 · 참거짓은 돌 수 없어 여기서 다시 터진다(Grok 반례 96c93f6d)
    # Anything but a list carries no messages; a number or boolean is not iterable.
    messages = [str(e.get("message", "")) for e in _errors(data) if isinstance(e, dict)]
    detail = ("; ".join(m for m in messages if m) or reason
              or str(getattr(r, "stderr", "") or r.stdout or "")).strip()[:_ERR_EXCERPT]
    return RuntimeError(
        f"semgrep did not analyze {ctx.tmp_path} (exit={r.returncode}): {detail}"
    )


# 묶음에서 규칙 하나가 파일 하나에 쓰는 시간(초) — 넘기면 묶음은 그 파일을 놓고, 그 파일만 따로 돈다. 실측: 772KB JS 하나가 든
# 다섯 파일이 제한 30초로는 70초를 넘겨도 안 끝나고, 2초로는 5.6초에 끝난다.
# Seconds one rule may spend on one file inside the batch; the batch then drops that file and it runs alone (measured).
_BATCH_RULE_TIMEOUT = 2


def _scan(targets: list[str], *options: str, per_rule: int = STATIC_ANALYSIS_TIMEOUT) -> subprocess.CompletedProcess:
    """고정한 룰로 대상들을 한 번에 훑는다 — 네트워크에 닿지 않는다(지표 · 판 확인 끔).
    Scan the targets in one process with the vendored rules; no network (metrics and version check off).
    """
    return subprocess.run(  # nosec B603 B607
        ["semgrep", "scan", f"--config={rules_config()}", "--json",
         "--metrics=off", "--disable-version-check",
         "--timeout", str(per_rule), *options, *targets],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=STATIC_ANALYSIS_TIMEOUT, check=False,
        # 폴더로 되돌아가면 비-ASCII 가 든 YAML 을 읽는다 — 로캘 인코딩(예: cp949)이면 semgrep 이 죽는다(실측 Windows)
        # The folder fallback reads YAML with non-ASCII text; a non-UTF-8 locale encoding breaks semgrep.
        env=tool_env(PYTHONUTF8="1"),
    )


class SemgrepBatch:  # pylint: disable=too-few-public-methods
    """한 분석의 파일들을 semgrep 한 번으로 훑고, 파일마다 제 몫의 출력을 내준다.

    시간의 대부분은 시작 비용이라(실측: 1개 3.1초 · 40개 8.2초) 파일마다 띄우면 파일이 열 몇 개만 돼도 정적 기한이 넘친다.
    semgrep 이 처음 불릴 때 한 번 돈다 — semgrep 을 끈 저장소에서는 뜨지 않는다. 출력을 믿을 수 없거나 그 파일을 끝까지 훑지
    못했으면 `None` 을 내고, 부른 쪽이 그 파일만 따로 돌린다. 판정은 `_SemgrepAnalyzer.run` 한 곳에만 있다.

    One semgrep process for all files of an analysis; each file gets its share of the output. Start-up dominates the
    cost (measured). Lazy, so a repo that disabled semgrep never starts it. Returns None when the output cannot be
    trusted or the file was not fully scanned, and the caller then runs that file alone; all verdicts stay in `run`.
    """

    def __init__(self, contexts: Callable[[], list[AnalyzeContext]]) -> None:
        self._contexts = contexts
        self._outputs: dict[tuple[str, str], subprocess.CompletedProcess] | None = None

    def output_for(self, ctx: AnalyzeContext) -> subprocess.CompletedProcess | None:
        """이 파일 몫의 semgrep 출력 — 없으면 None. / This file's share of the output, or None."""
        if self._outputs is None:
            self._outputs = {}  # 실패해도 다시 시도하지 않는다 / a failed batch is not retried
            try:
                self._outputs = self._run()
            except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
                logger.warning("semgrep batch unusable, running it file by file: %s", exc)
        return self._outputs.get((ctx.filename, ctx.content))

    def _run(self) -> dict[tuple[str, str], subprocess.CompletedProcess]:
        contexts = [c for c in self._contexts() if _ANALYZER.supports(c)]
        if len(contexts) < 2:
            return {}
        with tempfile.TemporaryDirectory() as root:
            targets: dict[str, AnalyzeContext] = {}
            for index, ctx in enumerate(contexts):
                path = Path(root) / str(index) / ctx.tmp_path
                path.parent.mkdir()
                path.write_text(ctx.content, encoding="utf-8")
                targets[str(path)] = ctx
            # 코어가 많은 서버에서도 메모리가 늘지 않게 동시 작업 수를 묶는다 / bound the memory on many-core hosts
            r = _scan(list(targets), "--jobs", "2", "--timeout-threshold", "1", per_rule=_BATCH_RULE_TIMEOUT)
        data = json.loads(r.stdout) if r.returncode == 0 else None
        if not isinstance(data, dict):
            raise ValueError(f"exit={r.returncode}, no usable JSON")
        paths = data.get("paths")
        scanned = Counter(paths["scanned"] if isinstance(paths, dict) else [])
        results = data["results"]
        if any(item["path"] not in targets for item in results):
            raise ValueError("a finding names no file of this analysis")
        shares = {}
        for path, ctx in targets.items():
            # 어느 파일인지 적히지 않은 오류는 모든 파일의 것으로 본다 / an error naming no known file counts for all
            errors = [e for e in _errors(data) if not isinstance(e, dict) or e.get("path") == path
                      or e.get("path") not in targets]
            if not scanned[path] or any(_error_type(e) in _RULE_DID_NOT_FINISH for e in errors):
                continue
            share = {
                "results": [item for item in results if item["path"] == path],
                "errors": errors,
                "paths": {"scanned": [path]},
            }
            shares[(ctx.filename, ctx.content)] = subprocess.CompletedProcess(r.args, 0, json.dumps(share), "")
        return shares


class _SemgrepAnalyzer:
    name = "semgrep"
    category = Category.CODE_QUALITY
    # 🔴 **범용 대체 관측면** — 한 언어의 전담 분석기가 아니라 여러 언어의 폭넓은 fallback 이다.
    #    그래서 「전담 관측면이 돌았는가」를 셀 때 이것은 세지 않는다
    #    (`static.py::no_dedicated_observer`). 규칙 밀도가 언어마다 크게 다르므로
    #    (고정한 룰: swift 는 한 자릿수 · scala 는 수십 개) semgrep 이 돌았다는 사실만으로
    #    그 언어를 봤다고 말할 수 없다 — 그 판단이 이 표식의 이유다.
    # The generic multi-language fallback: running it does not mean the language was observed.
    is_generic = True

    # 🔴 고정한 룰이 있는 언어만 — 룰이 0개인 언어에서 semgrep 을 돌리면 «이슈 0건 · 완전» 이 된다.
    #    목록은 룰 파일의 `languages` 에서 나온다(`tests/unit/analyzer/test_semgrep_vendored_rules.py` 가 대조).
    # Only languages the vendored rules cover; running semgrep with zero applicable rules reports a clean run.
    SUPPORTED_LANGUAGES: frozenset[str] = frozenset({
        "python", "javascript", "typescript", "java", "go",
        "csharp", "scala", "kotlin", "swift",
    })

    def ruleset(self) -> str | None:
        """이 분석기가 쓰는 고정 룰의 출처 — 분석 행의 출처 기록이 이 선언을 읽는다(회고 원장 L03 P2-104).

        Vendored ruleset id; the analysis-row provenance record reads this declaration.
        """
        return vendored_ruleset()

    # 🔴 semgrep 이 처음부터 대상으로 삼지 않는 임시 파일 확장자 — 실측 1.184.0: scala 스크립트 `.sc` 와, 확장자 없는 비-python
    #    파일(node · deno · bun shebang 스크립트)에 `static.py::temp_suffix` 가 붙이는 `.tmp`, 끝이 점인 이름이 남기는 빈 확장자는
    #    `paths.scanned` 가 비고 errors 도 없이 종료 0 이다(회고 원장 R-8). 돌리면 «이슈 0건 · 완전» 이 되므로 돌리지 않는다 — 그 파일에 다른 분석기가 없으면
    #    `uncovered_language` 로 드러난다. 🔴 원래 이름이 아니라 **semgrep 이 받는 임시 파일**로 판정한다 — python 은 shebang
    #    스크립트도 `.py` 로 받아 semgrep 이 훑는다(자동 보안 리뷰 지적). 실물 대조 = `test_semgrep_vendored_rules.py`.
    # 🔴 끝이 점인 이름의 확장자는 판에 따라 두 꼴이다 — `Path("x.").suffix` 가 3.12 는 `""`, 3.14 는 `"."` 다. 둘 다 덮는다.
    # Temp-file extensions semgrep never targets (measured). Judge the path semgrep receives, not the original name:
    # python files always get `.py`, so an extensionless python script is still scanned. A trailing-dot name renders
    # as "" on 3.12 and "." on 3.14 — both are listed.
    _UNTARGETED_SUFFIXES: frozenset[str] = frozenset({"", ".", ".sc", ".tmp"})

    def supports(self, ctx: AnalyzeContext) -> bool:
        """Semgrep 지원 언어이고 semgrep 이 그 임시 파일을 대상으로 삼는지 확인."""
        return (ctx.language in self.SUPPORTED_LANGUAGES
                and Path(ctx.tmp_path).suffix.lower() not in self._UNTARGETED_SUFFIXES)

    def is_enabled(self, ctx: AnalyzeContext) -> bool:  # pylint: disable=unused-argument
        """semgrep 바이너리 설치 여부 확인."""
        return shutil.which("semgrep") is not None

    def run(self, ctx: AnalyzeContext) -> list[AnalysisIssue]:
        """고정한 룰로 분석 후 이슈 목록 반환 — 네트워크에 닿지 않는다(지표 · 판 확인 끔).
        Analyze with the vendored rules and return issues; no network (metrics and version check off).
        """
        try:
            r = ctx.batches[self.name].output_for(ctx) if self.name in ctx.batches else None
            if r is None:
                r = _scan([ctx.tmp_path])
            # 🔴 stdout 이 JSON 이 아니면 semgrep 이 **분석하지 않은** 것이다.
            # `--json` 의 정상 «이슈 없음» 도 `{"results": []}` 라 `{` 로 시작한다 —
            # 비-`{` 가 정당한 «이슈 0건» 인 경우는 없다.
            # Non-JSON stdout means semgrep did not analyze; a clean --json run still
            # starts with '{'.
            if not r.stdout.strip().startswith("{"):
                raise _fail(ctx, r)
            try:
                data = json.loads(r.stdout)
            except json.JSONDecodeError as exc:
                raise _fail(ctx, r) from exc
            # 🔴 JSON 이어도 종료 코드가 0 이 아니면 분석하지 않은 것이다. 레지스트리가 룰셋을 거절하거나
            # 설정이 없으면 `{"results": [], "errors": [...]}` 를 찍고 7 로 끝난다(실측 1.183.0).
            # `--json` 은 찾은 것이 있어도 0 으로 끝나므로(`--error` 를 주지 않는다) 0 이 아닌 값은 실패뿐이다.
            # 문법 오류로 일부만 파싱한 파일은 `warn` 오류와 함께 0 으로 끝난다 — 그 파일은 훑은 것이다.
            # A JSON body with a non-zero exit is still a failure: a rejected registry ruleset or a missing
            # config prints {"results": [], "errors": [...]} and exits 7, while --json exits 0 even with
            # findings. Partial parsing exits 0 with a warn-level error: that file was still scanned.
            if r.returncode != 0:
                raise _fail(ctx, r, data)
            # 🔴 종료 0 이어도 semgrep 이 대상을 훑지 않았으면 분석하지 않은 것이다(회고 원장 R-8). 파일 하나만 넘기므로
            #   `paths.scanned` 가 비거나 없으면 «안 훑음» 이다 — 그대로 두면 «이슈 0건 · 완전» 과 구별할 수 없다(실측 1.184.0).
            #   처음부터 대상이 아닌 파일은 `supports()` 가 미리 뺀다 — 여기 닿는 «안 훑음» 은 실패다.
            # Exit 0 is not enough: an empty or missing paths.scanned means our single target was not scanned.
            paths = data.get("paths")
            scanned = paths.get("scanned") if isinstance(paths, dict) else None
            if not isinstance(scanned, list) or not scanned:
                raise _fail(ctx, r, data, "target not scanned")
            # 🔴 규칙이 이 파일에서 끝까지 못 돌았다(시간 초과 · 메모리 · 스택 · 매칭 오류) — 끝난 규칙의 결과가 있어도 미분석(R-8).
            #   부분 파싱(`PartialParsing`)은 훑은 것이라 그대로 둔다 — 유효한 새 문법도 이 경고를 낸다(실측).
            # A rule that did not finish on this file makes the run incomplete; partial parsing still scanned it.
            if any(_error_type(e) in _RULE_DID_NOT_FINISH for e in _errors(data)):
                raise _fail(ctx, r, data)
            issues = []
            for item in data.get("results", []):
                if _expected_in_tests(ctx, item.get("check_id")):
                    continue
                extra = item.get("extra", {})
                metadata = extra.get("metadata", {})
                raw_severity = extra.get("severity", "WARNING").upper()
                severity = Severity.ERROR if raw_severity == "ERROR" else Severity.WARNING
                category = (
                    Category.SECURITY
                    if metadata.get("category") == "security"
                    else Category.CODE_QUALITY
                )
                issues.append(AnalysisIssue(
                    tool="semgrep",
                    severity=severity,
                    message=extra.get("message", item.get("check_id", "")),
                    line=item.get("start", {}).get("line", 0),
                    category=category,
                    language=ctx.language,
                ))
            return issues
        except subprocess.TimeoutExpired:
            ctx.timed_out = True
            logger.warning("semgrep timed out for %s", ctx.tmp_path)
            return []
        except FileNotFoundError as exc:
            # 바이너리 부재 — 크래시와 **다른 축**이다. `static.py` 가
            # `unavailable_tools` 로 따로 보고하므로 여기서 예외로 올리지 않는다.
            # Missing binary is reported separately via unavailable_tools.
            logger.warning("semgrep binary missing for %s: %s", ctx.tmp_path, exc)
            return []


_ANALYZER = _SemgrepAnalyzer()


def _register_semgrep_analyzers() -> None:
    register(_ANALYZER)


_register_semgrep_analyzers()
