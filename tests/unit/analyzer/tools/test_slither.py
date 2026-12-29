"""_SlitherAnalyzer 단위 테스트 — JSON 파싱 + subprocess mock (Phase D.2)."""
from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GITHUB_WEBHOOK_SECRET", "test_secret")
os.environ.setdefault("GITHUB_TOKEN", "ghp_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123:ABC")
os.environ.setdefault("TELEGRAM_CHAT_ID", "-100123")

import subprocess  # noqa: E402
import importlib.util  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
import pytest  # noqa: E402
from unittest.mock import MagicMock, patch  # noqa: E402

from src.analyzer.pure.registry import AnalyzeContext  # noqa: E402
from src.analyzer.io.tools.slither import (  # noqa: E402
    _SlitherAnalyzer,
    _matching_solc,
    _parse_slither_json,
    _pragma_ranges,
)


_JSON_REENTRANCY = """
{
  "success": true,
  "results": {
    "detectors": [
      {
        "check": "reentrancy-eth",
        "impact": "High",
        "description": "Reentrancy in Vault.withdraw: external call before state update",
        "elements": [{"source_mapping": {"lines": [42]}}]
      },
      {
        "check": "pragma",
        "impact": "Informational",
        "description": "Multiple Solidity versions used",
        "elements": [{"source_mapping": {"lines": [1]}}]
      }
    ]
  }
}
"""

_JSON_MEDIUM_IMPACT = """
{
  "success": true,
  "results": {
    "detectors": [
      {
        "check": "unchecked-transfer",
        "impact": "Medium",
        "description": "Transfer return value not checked",
        "elements": [{"source_mapping": {"lines": [15]}}]
      }
    ]
  }
}
"""

_JSON_LOW_IMPACT = """
{
  "success": true,
  "results": {
    "detectors": [
      {
        "check": "naming-convention",
        "impact": "Low",
        "description": "Contract naming does not follow convention",
        "elements": [{"source_mapping": {"lines": [3]}}]
      }
    ]
  }
}
"""

_JSON_COMPILATION_FAILED = '{"success": false, "error": "solc error"}'

_JSON_NO_ELEMENTS = """
{
  "success": true,
  "results": {
    "detectors": [
      {
        "check": "pragma",
        "impact": "Informational",
        "description": "no location",
        "elements": []
      }
    ]
  }
}
"""


def _ctx(language: str = "solidity") -> AnalyzeContext:
    return AnalyzeContext(
        filename="Vault.sol",
        content="// SPDX-License-Identifier: MIT\npragma solidity ^0.8.0;\ncontract Vault {}",
        language=language,
        is_test=False,
        tmp_path="/tmp/Vault.sol",  # nosec B108
    )


# ── supports / is_enabled ───────────────────────────────────────────────


def test_supports_solidity():
    assert _SlitherAnalyzer().supports(_ctx("solidity")) is True


def test_supports_rejects_other_languages():
    a = _SlitherAnalyzer()
    assert a.supports(_ctx("python")) is False
    assert a.supports(_ctx("c")) is False
    assert a.supports(_ctx("cpp")) is False
    assert a.supports(_ctx("unknown")) is False


def test_is_enabled_when_binary_missing():
    with patch("src.analyzer.io.tools.slither.shutil.which", return_value=None):
        assert _SlitherAnalyzer().is_enabled(_ctx()) is False


# 🔴 긍정 축(「slither 가 있으면 켜진다」)은 여기 두지 않는다 — #1566 이후 **거짓**이다.
#    바이너리만으로는 켜지지 않고 solc 아티팩트도 있어야 한다(`is_enabled` 의 두 번째 관문).
#    종전 테스트는 `shutil.which` 만 패치해 `installed_versions()` 가 **호스트 실물**을 탔고,
#    solc-select 는 깔렸으나 아티팩트가 0개인 머신에서 red 였다. CI 는
#    ci.yml 의 `solc-select install` 덕에 초록이라 그 이원이 가려져 있었다.
#    정본은 아래 「조달 축」의 `test_enabled_when_a_solc_version_is_installed` —
#    그쪽은 `installed_versions` 를 스텁해 호스트에 결과가 달리지 않는다.
#    The positive axis lives in the procurement section below; it stubs solc-select so the
#    verdict never depends on host compiler artifacts.


# ── _parse_slither_json ────────────────────────────────────────────────


def test_parse_json_extracts_detectors():
    issues = _parse_slither_json(_JSON_REENTRANCY, language="solidity")
    assert len(issues) == 2
    assert all(i.tool == "slither" for i in issues)
    assert all(i.language == "solidity" for i in issues)


def test_parse_json_maps_high_impact_to_error():
    issues = _parse_slither_json(_JSON_REENTRANCY, language="solidity")
    reentrancy = next(i for i in issues if "Reentrancy" in i.message)
    assert reentrancy.severity == "error"
    assert reentrancy.line == 42


def test_parse_json_maps_medium_impact_to_error():
    issues = _parse_slither_json(_JSON_MEDIUM_IMPACT, language="solidity")
    assert issues[0].severity == "error"


def test_parse_json_maps_low_impact_to_warning():
    issues = _parse_slither_json(_JSON_LOW_IMPACT, language="solidity")
    assert issues[0].severity == "warning"


def test_parse_json_assigns_security_category_for_reentrancy():
    issues = _parse_slither_json(_JSON_REENTRANCY, language="solidity")
    reentrancy = next(i for i in issues if "Reentrancy" in i.message)
    assert reentrancy.category == "security"


def test_parse_json_assigns_code_quality_for_other_checks():
    issues = _parse_slither_json(_JSON_REENTRANCY, language="solidity")
    pragma = next(i for i in issues if "Multiple" in i.message)
    assert pragma.category == "code_quality"


def test_parse_json_extracts_line_from_source_mapping():
    issues = _parse_slither_json(_JSON_REENTRANCY, language="solidity")
    pragma = next(i for i in issues if "Multiple" in i.message)
    assert pragma.line == 1


def test_parse_json_missing_elements_defaults_line_to_zero():
    issues = _parse_slither_json(_JSON_NO_ELEMENTS, language="solidity")
    assert len(issues) == 1
    assert issues[0].line == 0


def test_parse_json_raises_when_compilation_failed():
    """🔴 계약 변경(#1557 W2) — `success=false` 는 slither 자신이 「분석 못 했다」고
    보고한 것이다. `[]` 로 돌려주면 그 침묵이 «이슈 0건 · 완전» 이 된다."""
    with pytest.raises(ValueError, match="success=false"):
        _parse_slither_json(_JSON_COMPILATION_FAILED, language="solidity")


# ── _SlitherAnalyzer.run (subprocess mock) ─────────────────────────────


def test_run_returns_empty_on_timeout():
    with patch(
        "src.analyzer.io.tools.slither.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd="slither", timeout=30),
    ):
        assert _SlitherAnalyzer().run(_ctx()) == []


def test_run_propagates_non_filenotfound_oserror():
    """🔴 계약 변경(#1557 W2) — which() 통과 후의 실행 실패는 미분석이라 올라간다.
    바이너리 부재(FileNotFoundError)만 조달 축으로 `[]` 다."""
    with patch(
        "src.analyzer.io.tools.slither.subprocess.run",
        side_effect=PermissionError("permission denied"),
    ):
        with pytest.raises(OSError):
            _SlitherAnalyzer().run(_ctx())


def test_run_returns_empty_on_binary_missing():
    """부정 통제 — 바이너리 부재는 조달 축이므로 그대로 `[]`."""
    with patch(
        "src.analyzer.io.tools.slither.subprocess.run",
        side_effect=FileNotFoundError("slither not found"),
    ):
        assert _SlitherAnalyzer().run(_ctx()) == []


def test_run_raises_on_json_decode_error():
    mock_result = MagicMock()
    mock_result.stdout = "not valid json {{{"
    mock_result.stderr = ""
    with patch(
        "src.analyzer.io.tools.slither.subprocess.run",
        return_value=mock_result,
    ):
        with pytest.raises(RuntimeError, match="slither"):
            _SlitherAnalyzer().run(_ctx())


def test_run_raises_on_schema_variant_results_list():
    """🔴 스키마 변형은 **미분석**이다 — 읽을 수 없는 출력을 «이슈 0건» 으로 기록하지 않는다."""
    mock_result = MagicMock()
    mock_result.stdout = '{"success": true, "results": ["unexpected list shape"]}'
    mock_result.stderr = ""
    with patch(
        "src.analyzer.io.tools.slither.subprocess.run",
        return_value=mock_result,
    ):
        with pytest.raises(RuntimeError, match="slither"):
            _SlitherAnalyzer().run(_ctx())


def test_run_raises_on_empty_stdout():
    """🔴 성공하면 항상 JSON 을 낸다(실측) — 빈 stdout 은 미분석이다."""
    mock_result = MagicMock()
    mock_result.stdout = ""
    mock_result.stderr = ""
    with patch(
        "src.analyzer.io.tools.slither.subprocess.run",
        return_value=mock_result,
    ):
        with pytest.raises(RuntimeError, match="slither"):
            _SlitherAnalyzer().run(_ctx())


# ──────────────────────────────────────────────────────────────────────────────
# 크래시가 «이슈 0건» 이 되던 자리 (#1557 W2 — 실측 기반)
#
# 🔴 판별식은 도구마다 다르다. 이 리포의 관용구(「비-JSON stdout 이면 raise」)를
#    그대로 복사하면 이 도구의 크래시를 **못 잡는다** — 아래 실측이 그것을 보여준다.
# ──────────────────────────────────────────────────────────────────────────────


class TestSlitherCrashIsNotACleanRun:
    """🔴 실측(slither, 이 호스트):

        유효한 .sol      exit **비-0** · stdout 에 JSON success=true
        구문 오류·없는 파일  stdout=**0자**

    성공해도 exit 이 0 이 아니다 — **exit code 는 판별식이 될 수 없다**.
    (같은 성공을 두 호스트에서 재니 127 과 4294967295 였다. 값은 우연이다.)
    성공하면 항상 JSON 을 내므로 판별식은 **빈 stdout** 이다.
    Measured: a successful slither run exits 127 with JSON; a crash writes nothing.
    """

    def test_empty_stdout_is_a_crash(self):
        from src.analyzer.io.tools.slither import _SlitherAnalyzer
        proc = MagicMock(stdout="", stderr="Traceback ...", returncode=1)
        with patch("subprocess.run", return_value=proc):
            with pytest.raises(RuntimeError, match="slither"):
                _SlitherAnalyzer().run(_ctx())

    def test_nonzero_exit_with_json_is_not_a_crash(self):
        """🔴 부정 통제 — 성공이 exit 127 이다. exit 으로 판정하면 정상 실행이 차단된다."""
        from src.analyzer.io.tools.slither import _SlitherAnalyzer
        ok = '{"success": true, "results": {"detectors": []}}'
        proc = MagicMock(stdout=ok, stderr="", returncode=127)
        with patch("subprocess.run", return_value=proc):
            assert _SlitherAnalyzer().run(_ctx()) == []


# ── 조달 축: solc 컴파일러 (#1566 회고 P1) ──────────────────────────────────
#
# 🔴 slither 는 pip 패키지라 `which("slither")` 는 solc 유무와 무관하게 참이다.
#    옛 빌드 명령은 `solc-select install` 이 실패하면 「slither analyzer will be
#    disabled」라고 적었지만 그 비활성화가 구현된 적이 없다. 그래서 solc 가 없으면
#    slither 가 **실행되어** 빈 stdout 을 내고, 그것을 미분석으로 올리는 순간
#    모든 Solidity 파일이 `incomplete` 가 된다 — 조달 실패가 게이트가 아니라 벽이 된다.
#
# 실측 (slither 0.11.5, `--solc` 로 컴파일러만 격리):
#     정상 solc      exit=127 · stdout 1773자 · success=true
#     solc 사용 불가  exit=1   · stdout **0자**      ← `success:false` 가 아니다
#
# 🔴 그리고 `shutil.which("solc")` 는 프로브가 **될 수 없다** — `solc` 는
#    solc-select 1.2.0 이 까는 콘솔 스크립트(`solc_select.__main__:solc`)이고
#    `slither-analyzer → crytic-compile → solc-select` 의존이라 pip 설치만으로
#    항상 PATH 에 생긴다. 컴파일러 아티팩트 유무를 봐야 한다.


def _enabled_with(monkeypatch, *, slither_path, installed):
    """`is_enabled` 를 조달 상태만 바꿔 태운다 — 네트워크를 타지 않는다."""
    import sys as _sys
    import types
    monkeypatch.setattr("src.analyzer.io.tools.slither.shutil.which",
                        lambda name: slither_path if name == "slither" else "/usr/bin/solc")
    mod = types.ModuleType("solc_select.solc_select")
    mod.installed_versions = lambda: installed
    pkg = types.ModuleType("solc_select")
    monkeypatch.setitem(_sys.modules, "solc_select", pkg)
    monkeypatch.setitem(_sys.modules, "solc_select.solc_select", mod)
    return _SlitherAnalyzer().is_enabled(_ctx())


def test_disabled_when_no_solc_version_is_installed(monkeypatch):
    """🔴 조달 실패 — 컴파일러 아티팩트가 없으면 실행하지 않는다(벽이 아니라 게이트)."""
    assert _enabled_with(monkeypatch, slither_path="/usr/bin/slither", installed=[]) is False


def test_enabled_when_a_solc_version_is_installed(monkeypatch):
    """🔴 부정 통제 — 아티팩트가 있으면 그대로 돈다. 과차단하면 Solidity 분석이 사라진다."""
    assert _enabled_with(monkeypatch, slither_path="/usr/bin/slither",
                         installed=["0.8.20"]) is True


def test_which_solc_alone_is_not_the_gate(monkeypatch):
    """🔴 이 단언이 원래 내가 쓰려던 오답을 잡는다.

    `shutil.which("solc")` 는 프로덕션에서 **항상 참**이다(solc-select shim).
    위 헬퍼는 solc 경로를 늘 돌려주므로, 이 테스트가 통과한다는 것은 판정이
    shim 이 아니라 **설치된 버전**을 보고 있다는 뜻이다.
    """
    assert _enabled_with(monkeypatch, slither_path="/usr/bin/slither", installed=[]) is False


def test_still_disabled_when_slither_binary_is_absent(monkeypatch):
    """기존 계약 유지 — slither 자체가 없으면 당연히 꺼진다."""
    assert _enabled_with(monkeypatch, slither_path=None, installed=["0.8.20"]) is False


def test_falls_back_to_which_when_solc_select_is_absent(monkeypatch):
    """solc-select 가 없는 환경(네이티브 solc)에서는 `which` 로 떨어진다."""
    import builtins
    monkeypatch.setattr("src.analyzer.io.tools.slither.shutil.which",
                        lambda name: f"/usr/bin/{name}")
    real_import = builtins.__import__

    def _no_solc_select(name, *a, **k):
        if name.startswith("solc_select"):
            raise ImportError("no solc_select")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", _no_solc_select)
    assert _SlitherAnalyzer().is_enabled(_ctx()) is True


def test_disabled_when_neither_solc_select_nor_solc_is_present(monkeypatch):
    """🔴 폴백의 **반대쪽** — solc-select 도 없고 `which("solc")` 도 None 이면 꺼진다.

    위 시험 하나만 두면 폴백은 한쪽만 재어진다. 뮤테이션 실측(#1568 잔여3):
    `return shutil.which("solc") is not None` 을 `return True` 로 바꿔도 **55개 전건 통과** —
    아무도 안 잡았다. `return False` 로 바꿔야 겨우 위 시험 하나가 걸렸다.

    🔴 그 수치를 「N passed」로 적지 않는다. pytest 요약을 **전체 텍스트에서** 찾는 계기는
    SUT 가 인쇄한 이 docstring 에 맞는다 — 이 시험을 쓰다가 실제로 그렇게 틀렸다.
    계기는 요약 **줄을 고른 뒤** 그 줄에서 세야 한다(`check_test_count_sync.py` 관용구).

    🔴 기존 헬퍼(`_enabled_with`·`_enabled_with_pragma`)로는 잴 수 없다 — 둘 다 `solc` 에
    대해 **항상 경로를 돌려준다**. 이름별로 가르는 패치를 따로 쓴다.
    The other half of the fallback: with neither solc-select nor a native solc, it must be off.
    """
    import builtins
    monkeypatch.setattr("src.analyzer.io.tools.slither.shutil.which",
                        lambda name: None if name == "solc" else f"/usr/bin/{name}")
    real_import = builtins.__import__

    def _no_solc_select(name, *a, **k):
        if name.startswith("solc_select"):
            raise ImportError("no solc_select")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", _no_solc_select)
    assert _SlitherAnalyzer().is_enabled(_ctx()) is False


# ── pragma 사전 점검: 설치된 컴파일러가 못 맞추는 계약은 **실행하지 않는다** (#1568 B) ──
#
# 설치본은 `Dockerfile` 의 `solc-select install` 이 정한다. 어느 설치본도 만족하지 못하는 pragma 를
# 가진 `.sol` 을 돌리면 slither 가 **빈 stdout** 을 내고, 그것은 크래시로 읽힌다.
# 실행하지 않으면 그 파일은 분석기가 하나도 돌지 않아 `static.py::analyze_file` 이 «미완료» 로
# 잡는다(`tests/unit/analyzer/test_static_incomplete.py`) — 같은 막힘이지만 크래시가 아니라 «이 파일을 못 돎» 으로 남는다.
#
# 🔴 빈 stdout 은 구문 오류·크래시와 구별되지 않으므로 사후 판정이 불가능하다.
#    실행 **전에** pragma 와 설치된 컴파일러를 대조해야 한다.
#
# 실측(semantic_version NpmSpec, 설치 0.8.20):
#     ^0.8.0 True · >=0.7.0 <0.9.0 True · 0.8.20 True · >=0.4.22 True
#     ^0.4.24 False · ^0.6.0 False · 0.8.19 False · >=0.5.0 <0.6.0 False
#
# 🔴 `packaging` 은 쓸 수 없다 — `SpecifierSet("^0.8.0")` 이 `InvalidSpecifier` 다(실측).
# 🔴 crytic-compile 의 pragma 정규식도 재사용하지 않는다 — 그것은 범위 판정이 아니라
#    **정확 버전 추측**이라 `>=0.7.0 <0.9.0` 의 상한을 버린다(실측).

_INSTALLED_0820 = ["0.8.20"]

# 🔴 이 절은 `semantic_version` 을 **실제로** 쓴다 — 가짜 모듈을 끼우면 NpmSpec 의미론이 아니라 내 가짜를 잰다.
#    `requirements.txt` 직접 의존이라 건너뛰지 않는다: 없으면 `test_semantic_version_is_a_declared_runtime_dependency`
#    와 맞출 수 있는 pragma 시험이 red 다. 예전의 «부재 시 skip» 이 #1857 뒤 CI 에서 이 절 34건을 조용히 껐다.
# This block exercises real NpmSpec semantics and is never skipped: the dependency is declared, so absence is red.


def _enabled_with_pragma(monkeypatch, content: str, installed=None):
    """`is_enabled` 를 pragma·설치버전만 바꿔 태운다 — 네트워크를 타지 않는다."""
    import sys as _sys
    import types
    monkeypatch.setattr("src.analyzer.io.tools.slither.shutil.which",
                        lambda name: f"/usr/bin/{name}")
    mod = types.ModuleType("solc_select.solc_select")
    mod.installed_versions = lambda: (_INSTALLED_0820 if installed is None else installed)
    monkeypatch.setitem(_sys.modules, "solc_select", types.ModuleType("solc_select"))
    monkeypatch.setitem(_sys.modules, "solc_select.solc_select", mod)
    ctx = AnalyzeContext(filename="V.sol", content=content, language="solidity",
                         is_test=False, tmp_path="/tmp/V.sol")  # nosec B108
    return _SlitherAnalyzer().is_enabled(ctx)


# ── `semantic_version` 이 빠졌을 때 — 실물 pragma 가 있으면 실행하지 않는다 (#1857 뒤 운영 경로) ──
#
# #1857 이 semgrep 을 다른 venv 로 옮기자, semgrep 전이로만 있던 `semantic_version` 이 앱 환경에서 빠졌다.
# 폴백은 설치본으로 돌렸고 못 맞추는 pragma 가 빈 stdout(크래시)이 됐다. 「pragma 가 있는데 평가를 못 한다」는
# 읽을 수 없는 pragma 와 같은 상태다 — 실행하지 않고, 그 파일은 `static.py::analyze_file` 이 «미완료» 로 잡는다.
# 이 절은 그 갈래를 `sys.modules` 로 재므로 환경과 무관하게 돈다.
# With semantic_version missing a real pragma cannot be evaluated: do not run, like an unreadable pragma.


def test_semantic_version_is_a_declared_runtime_dependency():
    """🔴 pragma 판정의 실제 의미론은 `semantic_version` 에 있다 — `requirements.txt` 직접 의존이라 없으면 red 다(skip 이 아니다)."""
    assert importlib.util.find_spec("semantic_version") is not None


@pytest.mark.parametrize("pragma", ["^0.4.24", ">=0.5.0 <0.6.0", "^0.8.0", "0.8.20"])
def test_a_real_pragma_skips_when_semantic_version_is_missing(monkeypatch, pragma):
    """🔴 평가 수단이 없으면 맞출 수 있는 pragma 도 실행하지 않는다 — 고르지 못한 채 돌리면 못 맞추는 쪽이 크래시가 된다."""
    monkeypatch.setitem(sys.modules, "semantic_version", None)
    src = f"// SPDX-License-Identifier: MIT\npragma solidity {pragma};\ncontract V {{}}\n"
    assert _enabled_with_pragma(monkeypatch, src) is False


def test_no_pragma_still_runs_when_semantic_version_is_missing(monkeypatch):
    """🔴 부정 통제 — pragma 가 없으면 제약이 없으니 설치본으로 돈다(skip 하면 Solidity 분석이 사라진다)."""
    monkeypatch.setitem(sys.modules, "semantic_version", None)
    assert _enabled_with_pragma(monkeypatch, "contract V {}\n") is True


def test_an_unparseable_installed_version_skips_a_real_pragma(monkeypatch):
    """🔴 설치본 판 문자열을 못 읽어도 평가할 수 없기는 같다 — pragma 가 있으면 skip(Grok `d6001634` 반례를 계약으로)."""
    src = "// SPDX-License-Identifier: MIT\npragma solidity ^0.8.0;\ncontract V {}\n"
    assert _enabled_with_pragma(monkeypatch, src, installed=["not.a.version"]) is False


def test_an_unparseable_installed_version_still_runs_without_a_pragma(monkeypatch):
    """🔴 부정 통제 — 같은 상태라도 pragma 가 없으면 제약이 없으니 그 설치본으로 돈다."""
    assert _enabled_with_pragma(monkeypatch, "contract V {}\n", installed=["not.a.version"]) is True


@pytest.mark.parametrize("pragma", ["^0.4.24", "^0.6.0", "0.8.19", ">=0.5.0 <0.6.0"])
def test_unsatisfiable_pragma_skips_instead_of_running(monkeypatch, pragma):
    """🔴 설치된 컴파일러가 못 맞추면 실행하지 않는다 — 실행하면 빈 stdout 이 크래시로 읽힌다."""
    src = f"// SPDX-License-Identifier: MIT\npragma solidity {pragma};\ncontract V {{}}\n"
    assert _enabled_with_pragma(monkeypatch, src) is False


@pytest.mark.parametrize("pragma", ["^0.8.0", ">=0.7.0 <0.9.0", "0.8.20", ">=0.4.22"])
def test_satisfiable_pragma_still_runs(monkeypatch, pragma):
    """🔴 부정 통제 — 맞출 수 있으면 그대로 돈다. 과차단하면 Solidity 분석이 사라진다."""
    src = f"// SPDX-License-Identifier: MIT\npragma solidity {pragma};\ncontract V {{}}\n"
    assert _enabled_with_pragma(monkeypatch, src) is True


def test_missing_pragma_still_runs(monkeypatch):
    """🔴 pragma 가 없으면 판단할 근거가 없다 — 막지 않는다(기존 동작 유지)."""
    assert _enabled_with_pragma(monkeypatch, "contract V {}\n") is True


def test_unreadable_pragma_skips_instead_of_running(monkeypatch):
    """🔴 「pragma 가 없다」와 「pragma 가 있는데 못 읽었다」는 다르다.

    전자는 제약이 없으니 최신으로 도는 것이 맞다. 후자는 **제약이 있다는 것을 아는데
    평가만 못 한** 상태다 — 그때 돌리면 못 맞추는 컴파일러가 빈 stdout 을 내 크래시로 읽힌다.
    실행하지 않으면 그 파일은 `static.py::analyze_file` 이 «미완료» 로 잡는다 — 크래시가 아니라 «이 파일을 못 돎» 으로.
    """
    src = "pragma solidity 이건범위가아니다;\ncontract V {}\n"
    assert _enabled_with_pragma(monkeypatch, src) is False


# ── 적법한 Solidity 철자인데 NpmSpec 이 거부하는 것들 (#1568 잔여1) ──────────
#
# 🔴 `NpmSpec` 은 npm 문법이라 연산자 뒤 공백·절 사이 공백 없음을 거부한다(실측,
#    semantic_version 2.10.0). Solidity 는 둘 다 적법하다. 정규화 없이 「파싱 실패 = skip」
#    으로 가면 **핀된 컴파일러가 만족하는** 파일까지 전담 관측면을 잃는다 — 아래 4행이 그것이다.

@pytest.mark.parametrize("pragma", [
    ">= 0.8.0",        # 연산자 뒤 공백
    "^ 0.8.0",         # 캐럿 뒤 공백
    ">= 0.8.20",       # 연산자 뒤 공백 + 정확 버전
    ">=0.7.0  <0.9.0",  # 절 사이 공백 2개
])
def test_spellings_npmspec_rejects_but_the_pin_satisfies_still_run(monkeypatch, pragma):
    """🔴 과차단 방지 — 0.8.20 이 만족하는 철자는 정규화해서라도 돌아야 한다."""
    src = f"// SPDX-License-Identifier: MIT\npragma solidity {pragma};\ncontract V {{}}\n"
    assert _enabled_with_pragma(monkeypatch, src) is True


@pytest.mark.parametrize("pragma", [
    ">= 0.4.22 < 0.6.0",  # 연산자 뒤 공백
    ">=0.4.24<0.6.0",     # 절 사이 공백 없음
])
def test_spellings_npmspec_rejects_that_the_pin_cannot_satisfy_skip(monkeypatch, pragma):
    """🔴 부정 통제 — 정규화해도 **못 맞추면** skip 이다.

    정규화가 「전부 통과」로 흐르지 않는지 잰다. 이 두 행이 없으면 위 시험은
    「정규화가 무엇이든 True 로 만든다」와 구별되지 않는다.
    """
    src = f"// SPDX-License-Identifier: MIT\npragma solidity {pragma};\ncontract V {{}}\n"
    assert _enabled_with_pragma(monkeypatch, src) is False


def test_a_bare_version_number_in_a_comment_is_not_a_pragma(monkeypatch):
    """🔴 주석 안의 **맨 버전 숫자**가 판정을 바꾸면 안 된다.

    🔴 이 시험은 이름이 주장하던 것보다 좁다 — `_pragma_ranges` 는 `pragma solidity` 라는
    **선언문 형태**를 찾으므로 맨 숫자는 애초에 후보가 아니다. 어떤 구현으로도 통과한다.
    주석 인지 자체는 아래 `test_a_block_comment_pragma_does_not_mask_the_real_one` 이 잰다.
    A bare version number was never a candidate for this regex; this case is a weak control.
    """
    src = ("// 이 계약은 예전에 0.8.20 으로 빌드했다\n"
           "pragma solidity ^0.4.24;\ncontract V {}\n")
    assert _enabled_with_pragma(monkeypatch, src) is False


# ── 주석 안의 pragma 는 pragma 가 아니다 ─────────────────────────────────────
#
# 🔴 `_pragma_ranges` 는 주석 문법을 모른다. 주석을 안 지우면 그 안의 pragma 가 실물로 세어져
#    교집합에 들어간다(#1576 이후 `findall`). `*` 접두가 없는
#    `/* … */` 블록이 실물 pragma 보다 앞에 있고 그 안의 한 줄이 `pragma solidity …;` 로
#    시작하면 그 줄이 판정을 가로챈다. 정규식 위 주석은 정반대를 선언하고 있었다.
#
# 🔴 양방향으로 잰다 — 한쪽만 재면 둘 중 하나만 고쳐도 초록이 된다.
#      가림    : 주석이 못 맞춤 · 실물이 맞춤 → 돌아야 하는데 안 돈다
#      역방향  : 주석이 맞춤 · 실물이 못 맞춤 → 못 맞추는 컴파일러로 돌아 빈 stdout → 벽
#
# Both directions: a comment must not mask a satisfiable pragma, nor enable an unsatisfiable one.


def test_a_block_comment_pragma_does_not_mask_the_real_one(monkeypatch):
    """🔴 가림 방향 — 실물 pragma 가 맞출 수 있으면 돈다."""
    src = ("/*\n"
           "pragma solidity ^0.4.24;\n"
           "*/\n"
           "// SPDX-License-Identifier: MIT\n"
           "pragma solidity ^0.8.0;\n"
           "contract V {}\n")
    assert _enabled_with_pragma(monkeypatch, src) is True


def test_a_block_comment_pragma_does_not_enable_an_unsatisfiable_contract(monkeypatch):
    """🔴 역방향 — 주석이 맞춰도 실물이 못 맞추면 돌지 않는다.

    돌면 slither 가 맞지 않는 컴파일러로 실행돼 빈 stdout 을 내고, `run()` 이 그것을
    미분석으로 올려 그 파일이 통째로 `incomplete` 가 된다 — #1571 이 없앤 벽이다.
    """
    src = ("/*\n"
           "pragma solidity ^0.8.0;\n"
           "*/\n"
           "pragma solidity ^0.4.24;\n"
           "contract V {}\n")
    assert _enabled_with_pragma(monkeypatch, src) is False


def test_a_trailing_block_comment_does_not_win(monkeypatch):
    """🔴 실물 pragma 뒤에 오는 블록주석이 판정을 뒤집지 않는다.

    🔴 이 시험은 「마지막 매치를 쓴다」는 오답을 **잡지 못한다**(실측: 그 뮤턴트에서 GREEN).
    주석을 먼저 지우므로 남는 pragma 가 하나뿐이라 첫 매치와 마지막 매치가 같아진다.
    실물 pragma 가 여럿인 파일(flatten 된 계약)에서만 둘이 갈리는데, 그때 무엇이 옳은지는
    이 PR 이 정하지 않았다.
    Does not discriminate the take-LAST variant: after stripping there is only one pragma left.
    """
    src = ("pragma solidity ^0.8.0;\n"
           "contract V {}\n"
           "/*\n"
           "pragma solidity ^0.4.24;\n"
           "*/\n")
    assert _enabled_with_pragma(monkeypatch, src) is True


@pytest.mark.parametrize("comment", [
    "/* pragma solidity ^0.4.24; */",
    " * pragma solidity ^0.4.24;",
    "// pragma solidity ^0.4.24;",
])
def test_comment_shapes_that_already_missed_keep_missing(monkeypatch, comment):
    """🔴 부정 통제 — 원래도 안 걸리던 형태가 수정 뒤에도 안 걸린다."""
    src = comment + "\npragma solidity ^0.8.0;\ncontract V {}\n"
    assert _enabled_with_pragma(monkeypatch, src) is True


def test_a_second_block_comment_does_not_swallow_the_real_pragma(monkeypatch):
    """🔴 탐욕 매칭 오답을 잡는다 — `.*?` 를 `.*` 로 바꾸면 두 주석 사이가 통째로 사라진다.

    그러면 실물 pragma 가 지워져 「pragma 없음」이 되고, 못 맞추는 계약이 조용히 돈다.
    Guards the greedy-regex wrong fix: it would delete everything between two block comments,
    erasing the real pragma and silently enabling an unsatisfiable contract.
    """
    src = ("/* 머리말 */\n"
           "pragma solidity ^0.4.24;\n"
           "/* 꼬리말 */\n"
           "contract V {}\n")
    assert _enabled_with_pragma(monkeypatch, src) is False


def test_an_unterminated_block_comment_does_not_decide(monkeypatch):
    """🔴 미종결 `/*` 뒤는 전부 주석이다 — 컴파일러가 그렇게 읽는다.

    그 안의 pragma 로 판정하면 「못 맞춘다」가 되어 분석을 잃는다. 판단 근거가 없는 것이
    맞으므로 막지 않고 설치본으로 돈다.
    Everything after an unterminated `/*` is comment; a pragma inside it must not decide.
    """
    src = ("/*\n"
           "pragma solidity ^0.4.24;\n"
           "contract V {}\n")
    assert _enabled_with_pragma(monkeypatch, src) is True


def test_a_block_opener_inside_a_line_comment_does_not_eat_the_pragma(monkeypatch):
    """🔴 줄 주석 안의 `/*` 가 블록 시작으로 읽히면 실물 pragma 가 통째로 사라진다.

    사라지면 「pragma 없음」이 되어 최신 설치본으로 **실행**되고, 못 맞추는 컴파일러가
    빈 stdout 을 내 그 파일이 `incomplete` 가 된다 — #1571 이 없앤 벽이 되돌아온다.
    실측: 줄 주석을 안 지우면 0.8.20, 지우면 None(옳다).
    A `/*` inside a line comment must not open a block that swallows the real pragma.
    """
    src = ("// 참고 /* 예전에는 0.4.x 였다\n"
           "pragma solidity ^0.4.24;\n"
           "contract V {}\n")
    assert _enabled_with_pragma(monkeypatch, src) is False


def test_a_line_comment_inside_a_block_comment_is_still_comment(monkeypatch):
    """🔴 부정 통제 — 블록 안의 `//` 가 블록을 조각내면 안 된다."""
    src = ("/* 머리말 // 안쪽 줄주석\n"
           "pragma solidity ^0.4.24;\n"
           "*/\n"
           "pragma solidity ^0.8.0;\n"
           "contract V {}\n")
    assert _enabled_with_pragma(monkeypatch, src) is True


# 🔴 이 정규식이 **못 알아보는** 값들 — 문자열 리터럴 안의 주석 토큰이다. 렉서가 아니므로
#    `/*` 가 주석 시작인지 문자열 내용인지 구별하지 못한다. 값은 실물 Solidity 관용구에서
#    가져왔다(파일 수준 `string constant`, `revert` 문구). 두 경우 모두 pragma 가 그 뒤에
#    오는 배치인데, 관용적이지 않을 뿐 문법상 적법하다.
#    실측(설치 0.8.20): 옳은 답은 둘 다 None(못 맞춤 → 건너뜀)인데 0.8.20 이 나온다.
# witness-corpus: 문자열 리터럴 안의 주석 토큰 — 렉서 없이는 주석과 구별할 수 없는 부류다
_COMMENT_TOKENS_INSIDE_STRINGS = (
    'string constant GLOB = "/*";\npragma solidity ^0.4.24;\ncontract V {}\n',
    'contract V { function f() public pure { revert("bad /* token"); } }\n'
    'pragma solidity ^0.4.24;\n',
)


@pytest.mark.parametrize("src", _COMMENT_TOKENS_INSIDE_STRINGS)
def test_a_comment_token_inside_a_string_is_a_known_residual(monkeypatch, src):
    """🔴 이 시험은 **옳은 동작이 아니라 알려진 한계**를 고정한다.

    문자열 안의 `/*` 가 블록 시작으로 읽혀 뒤따르는 실물 pragma 를 삼킨다. 그러면
    「pragma 없음」이 되어 못 맞추는 계약이 그대로 실행된다(빈 stdout → 벽).
    고치려면 문자열 리터럴을 아는 렉서가 필요하고, 그것은 이 수정의 범위가 아니다.
    누군가 렉서를 넣으면 이 시험이 red 가 된다 — 그때 기대값을 None 으로 바꾸면 된다.
    Characterizes a known limitation, not desired behaviour: a lexer would be required.
    """
    assert _enabled_with_pragma(monkeypatch, src) is True


@pytest.mark.parametrize("src,expected", [
    # 실물 배치 — pragma 가 먼저 오므로 뒤쪽 문자열이 판정에 닿지 않는다.
    ('pragma solidity ^0.4.24;\ncontract V { string constant G = "/*"; }\n', False),
    # NFT baseURI 의 `//` — 줄 끝까지만 먹으므로 다음 줄의 pragma 는 무사하다.
    ('pragma solidity ^0.4.24;\ncontract V { string constant U = "https://x.io/t/"; }\n', False),
    # flatten 관용구 — 첫 pragma 가 결정하고, 뒤쪽 문자열은 그 뒤를 먹을 뿐이다.
    ('pragma solidity ^0.8.0;\ncontract A { string constant G = "/*"; }\n'
     'pragma solidity ^0.4.24;\ncontract B {}\n', True),
])
def test_realistic_string_placements_are_unaffected(monkeypatch, src, expected):
    """🔴 위 한계가 실물 배치에는 닿지 않는다 — 그것이 이 잔여를 남겨 두는 근거다."""
    assert _enabled_with_pragma(monkeypatch, src) is expected


def test_no_installed_compiler_is_still_the_procurement_gate(monkeypatch):
    """기존 계약 유지 — 아티팩트가 0건이면 pragma 와 무관하게 꺼진다(#1567)."""
    src = "pragma solidity ^0.8.0;\ncontract V {}\n"
    assert _enabled_with_pragma(monkeypatch, src, installed=[]) is False


# ── 고른 컴파일러를 slither 에 실제로 넘긴다 (#1568 A — 형태 변경) ──────────────
#
# 🔴 원안(`is_enabled` 를 `current_version()` 으로 게이트)은 **틀렸다.** 두 가지 이유로:
#    (1) 아티팩트가 디스크에 있으면 컴파일러는 **돌 수 있다** — 전역 핀이 없다고 건너뛰는 것은
#        있는 관측면을 버리는 것이다.
#    (2) `current_version()` 은 `argparse.ArgumentTypeError` 를 낸다. 그것은 `ImportError`·
#        `OSError` 가 아니고 `is_enabled` 는 `_run_analyzers` 의 `try` **바깥**이라 예외가
#        `analyze_file` 밖으로 샌다 → `pipeline.py` 가 파일 단위로 삼켜 빈 결과를 만든다.
#        혼합 PR 이면 미분석 Solidity 가 **깨끗함**으로 채점된다 — 지금의 벽보다 나쁘다.
#
# 실측(상태 U = 아티팩트 있음 · global-version 없음, slither 0.11.5):
#     기본 호출                       exit=1   · stdout **0자**   ← 벽
#     --solc-solcs-select 0.8.36     exit=127 · stdout 16069자 · success:true
#
# #1571 이 이미 「어느 설치본이 pragma 를 만족하는가」를 고른다. 그 값을 **넘기기만** 하면
# 전역 핀에 의존하지 않게 되고, 조달을 넓혔을 때 추가 컴파일러가 놀지 않는다.


def test_matched_version_is_passed_to_slither(monkeypatch):
    """🔴 고른 컴파일러를 argv 로 넘긴다 — 전역 핀이 없어도 돈다."""
    import types
    captured = {}

    def _fake_run(cmd, *a, **k):
        captured["cmd"] = cmd
        return MagicMock(stdout='{"success": true, "results": {"detectors": []}}',
                         stderr="", returncode=0)

    mod = types.ModuleType("solc_select.solc_select")
    mod.installed_versions = lambda: ["0.7.6", "0.8.20"]
    monkeypatch.setitem(sys.modules, "solc_select", types.ModuleType("solc_select"))
    monkeypatch.setitem(sys.modules, "solc_select.solc_select", mod)
    monkeypatch.setattr("src.analyzer.io.tools.slither.subprocess.run", _fake_run)

    ctx = AnalyzeContext(filename="V.sol", content="pragma solidity ^0.8.0;\ncontract V {}",
                         language="solidity", is_test=False, tmp_path="/tmp/V.sol")  # nosec B108
    _SlitherAnalyzer().run(ctx)
    cmd = captured["cmd"]
    assert "--solc-solcs-select" in cmd, f"고른 버전을 안 넘긴다: {cmd}"
    assert cmd[cmd.index("--solc-solcs-select") + 1] == "0.8.20", (
        f"pragma ^0.8.0 인데 0.8.20 이 아닌 것을 넘겼다: {cmd}"
    )


def test_no_flag_when_no_version_matches(monkeypatch):
    """🔴 부정 통제 — 고를 수 없으면 플래그를 붙이지 않는다(기존 호출 형태 유지).

    이 경로는 `is_enabled` 가 이미 막지만, `run()` 이 단독으로도 안전해야 한다.
    """
    import types
    captured = {}
    monkeypatch.setattr("src.analyzer.io.tools.slither.subprocess.run",
                        lambda cmd, *a, **k: (captured.update(cmd=cmd),
                                              MagicMock(stdout='{"success": true, "results": {}}',
                                                        stderr="", returncode=0))[1])
    mod = types.ModuleType("solc_select.solc_select")
    mod.installed_versions = lambda: []
    monkeypatch.setitem(sys.modules, "solc_select", types.ModuleType("solc_select"))
    monkeypatch.setitem(sys.modules, "solc_select.solc_select", mod)

    ctx = AnalyzeContext(filename="V.sol", content="contract V {}", language="solidity",
                         is_test=False, tmp_path="/tmp/V.sol")  # nosec B108
    _SlitherAnalyzer().run(ctx)
    assert "--solc-solcs-select" not in captured["cmd"]


# ── flatten 된 계약의 다중 pragma — 판정이 **연결 순서**에 달려 있었다 (#1576) ──
#
# 🔴 `search()` 는 첫 매치만 본다. flatten 산출물(`hardhat flatten` · `truffle-flattener` ·
#    Etherscan 검증 업로드)은 각 원본 파일의 pragma 를 그대로 이어붙이므로 실물 pragma 가
#    여럿이다. solc 는 그 **전부**를 만족해야 하므로 옳은 판정은 교집합이다.
#
#    실측(수정 전, installed=["0.8.20"]):
#      A `^0.8.0` 먼저, `^0.4.24` 나중  -> '0.8.20'  실행 → `^0.4.24` 부분이 컴파일 실패
#                                                     → 빈 stdout → incomplete = **벽**
#      B `^0.4.24` 먼저, `^0.8.0` 나중  -> None      통째로 건너뜀
#    🔴 A 와 B 는 **같은 계약 집합**이고 연결 순서만 다르다. 하나는 벽이 되고 하나는 skip 이다.
#
# 🔴 `NpmSpec` 에는 교집합 연산자가 없다(`&` → TypeError). 교집합 **객체를 만들지 말고**
#    `all(v in spec for spec in specs)` 로 설치본을 거른다 — 같은 의미이고 구현 가능하다.
#
# A flattened contract carries several real pragmas; solc must satisfy them all, so the
# verdict must not depend on the order the flattener concatenated them.

_P_08 = "pragma solidity ^0.8.0;"
_P_04 = "pragma solidity ^0.4.24;"
_P_08_RANGE = "pragma solidity >=0.8.0 <0.9.0;"


def _flattened(*pragmas: str) -> str:
    return ("// SPDX-License-Identifier: MIT" + chr(10)
            + chr(10).join(pragmas) + chr(10) + "contract V {}" + chr(10))


@pytest.mark.parametrize("first,second", [(_P_08, _P_04), (_P_04, _P_08)])
def test_flattened_pragmas_are_order_independent(monkeypatch, first, second):
    """🔴 **양방향** — 같은 pragma 집합은 순서를 뒤집어도 같은 판정이어야 한다.

    핀된 0.8.20 은 `^0.4.24` 를 만족하지 못하므로 둘 다 skip 이다. 한쪽만 단언하면
    「A 는 벽 · B 는 skip」이라는 옛 비대칭을 그대로 통과시킨다.
    """
    assert _enabled_with_pragma(monkeypatch, _flattened(first, second)) is False


@pytest.mark.parametrize("first,second", [(_P_08, _P_08_RANGE), (_P_08_RANGE, _P_08)])
def test_compatible_multiple_pragmas_still_run(monkeypatch, first, second):
    """🔴 부정 통제 — 교집합이 비지 않으면 **그대로 돈다.**

    이것이 없으면 위 시험은 「다중 pragma 면 무조건 skip」과 구별되지 않는다.
    그 과차단은 flatten 된 계약의 Solidity 전담 관측면을 통째로 없앤다.
    """
    assert _enabled_with_pragma(monkeypatch, _flattened(first, second)) is True


def test_a_single_pragma_is_unchanged(monkeypatch):
    """회귀 — pragma 가 하나면 옛 동작 그대로다(`#1571` 이 세운 계약)."""
    assert _enabled_with_pragma(monkeypatch, _flattened(_P_08)) is True
    assert _enabled_with_pragma(monkeypatch, _flattened(_P_04)) is False


def test_a_commented_out_pragma_does_not_join_the_intersection(monkeypatch):
    """🔴 주석 안의 pragma 는 교집합에 **들어가지 않는다** (`#1575` 계약 유지).

    `finditer` 로 전부 모으면 주석 인지가 더 중요해진다 — 하나만 새어 들어가도
    교집합이 비어 skip 이 된다(과차단). 주석 제거가 먼저 도는지 확인한다.
    """
    src = ("// SPDX-License-Identifier: MIT" + chr(10)
           + "/*" + chr(10) + _P_04 + chr(10) + "*/" + chr(10)
           + _P_08 + chr(10) + "contract V {}" + chr(10))
    assert _enabled_with_pragma(monkeypatch, src) is True


# ── pragma 를 찾는 시간은 파일 길이에 비례한다 / pragma lookup time is linear in file length ──


@pytest.mark.parametrize("src", [
    "\n" * 60_000 + "contract V {}\n",
    "pragma solidity\n" * 12_000,
    "pragma solidity" + " " * 60_000,
    "pragma" + "\n" * 60_000,
    "\n;" * 60_000,
    # `;` 가 있어야 머리 정규식이 돈다 — 위 꼴은 대부분 그 앞에서 끝난다 / only a `;` makes the head regex run
    "\n" * 60_000 + "contract V {};\n",
    " " * 60_000 + ";",
    "pragma solidity" + " " * 60_000 + ";",
    "pragma" + "\n" * 60_000 + ";",
    "pragma\n" * 12_000 + ";",
], ids=["blank-lines", "unterminated-pragmas", "trailing-spaces", "split-keyword", "many-statements",
        "blank-lines-closed", "leading-spaces-closed", "trailing-spaces-closed", "split-keyword-closed",
        "keywords-closed"])
def test_pragma_lookup_time_is_linear_in_file_length(src):
    """구간마다 한 번만 훑으므로 어느 꼴이든 수십 ms 안에 끝난다 / one pass per span, tens of ms for any shape."""
    started = time.perf_counter()
    assert _pragma_ranges(src) == []
    assert time.perf_counter() - started < 0.5


@pytest.mark.parametrize("src,expected", [
    ("\r\npragma solidity ^0.8.0;\r\n", ["^0.8.0"]),
    ("\fpragma solidity ^0.8.0;", ["^0.8.0"]),
    ("\rpragma solidity ^0.8.0;\npragma solidity ^0.7.0;", ["^0.8.0", "^0.7.0"]),
    ("pragma\nsolidity\n^0.8.0\n;", ["^0.8.0"]),
    ("pragma abicoder v2;\n\tpragma solidity 0.8.20;", ["0.8.20"]),
    # 문자열 안의 `;` 뒤는 줄 앞이 아니다 / what follows a `;` inside a string is not a line start
    ('contract C{string a=";pragma solidity ^0.4.24;";}', []),
    ('pragma solidity ^0.8.0;\ncontract C{string a=";pragma solidity ^0.4.24;";}', ["^0.8.0"]),
    ("a pragma solidity ^0.8.0;", []),
    # `solidity` 바로 뒤에 연산자가 붙어도 solc 는 받는다 / solc accepts an operator right after `solidity`
    ("pragma solidity^0.9.0;", ["^0.9.0"]),
    ("pragma solidity>=0.4.22 <0.9.0;", [">=0.4.22 <0.9.0"]),
    ("pragma solidity=0.8.20;", ["=0.8.20"]),
    ("pragma solidityx ^0.8.0;", []),
    ("uint pragmatic;\n", []),
    ("pragma solidity ^0.8.0", []),
    ("", []),
])
def test_pragma_ranges_reads_every_statement_shape(src, expected):
    """줄 앞(공백은 건너뛴다)에 있고 `;` 로 닫힌 선언문만 센다 / only `;`-terminated statements at a line start."""
    assert [" ".join(r.split()) for r in _pragma_ranges(src)] == expected


# ── 0.9 는 그것만 맞는 계약에 쓴다 — 0.8 에서 되던 계약을 깨뜨리는 판이다 / 0.9 only where nothing older fits ──

_WITHOUT_09 = ("0.4.26", "0.5.17", "0.6.12", "0.7.6", "0.8.20", "0.8.39")
_WITH_09 = (*_WITHOUT_09, "0.9.0")


def _contract(*pragmas: str) -> str:
    return "".join(f"pragma solidity {p};\n" for p in pragmas) + "contract C {}\n"


@pytest.mark.parametrize("pragmas", [
    (), (">=0.8.0",), (">=0.4.22",), (">0.6.0",), ("*",), (">=0.8.0 <0.10.0",), (">=0.6.0", ">=0.8.0"),
    ("^0.8.0",), ("0.8.20",), (">=0.4.22 <0.9.0",), ("^0.4.24",), ("^0.5.0 || ^0.6.0",)])
def test_adding_solc_09_changes_nothing_for_a_contract_an_older_one_builds(pragmas):
    """🔴 상한이 없는 계약은 0.9 도 받지만 0.8 문법으로 쓴 것이 많다 — 0.9 로 돌리면 컴파일이 깨져 «미완료» 가 된다."""
    before = _matching_solc(_contract(*pragmas), _WITHOUT_09)
    assert before is not None
    assert _matching_solc(_contract(*pragmas), _WITH_09) == before


@pytest.mark.parametrize("pragmas", [("^0.9.0",), ("0.9.0",), (">=0.9.0",), (">0.8.39",), (">=0.8.0", "^0.9.0")])
def test_a_contract_only_solc_09_builds_gets_it(pragmas):
    assert _matching_solc(_contract(*pragmas), _WITH_09) == "0.9.0"
    assert _matching_solc(_contract(*pragmas), _WITHOUT_09) is None
