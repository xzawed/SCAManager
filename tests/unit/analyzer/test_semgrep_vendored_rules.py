"""semgrep 은 리포에 고정한 허용 라이선스 룰만 쓴다 (회고 2026-11-06 원장 L03 P1-40).

레지스트리 룰(`p/default`)은 «내부 업무 목적만 · 남에게 서비스로 제공 금지» 라이선스라 서비스로 쓸 수 없고,
실행마다 레지스트리에 기대면 그 장애가 분석 실패가 된다. 그래서 GitLab sast-rules v2.10.3 에서 파일 머리의
라이선스가 MIT(GitLab) · Apache-2.0(gosec) · LGPL-3.0 인 룰만 `src/analyzer/configs/semgrep/rules/<라이선스>/`
에 고정했다. 이 파일은 그 고정이 깨지지 않는지 잰다 — 허용 밖 라이선스의 룰이 섞이지 않는가, 목록 ·
라이선스 원문이 같이 다니는가, semgrep 이 지원한다고 말하는 언어가 실제 룰이 있는 언어와 같은가.

semgrep only runs the vendored allowed-license subset of GitLab sast-rules; this file checks that the
subset stays license-clean, ships with its manifest and license texts, and that the languages semgrep
claims are exactly the languages the vendored rules cover.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GITHUB_WEBHOOK_SECRET", "test_secret")
os.environ.setdefault("GITHUB_TOKEN", "ghp_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123:ABC")
os.environ.setdefault("TELEGRAM_CHAT_ID", "-100123")
os.environ.setdefault("ANTHROPIC_API_KEY", "")

import pytest  # noqa: E402
import yaml  # noqa: E402

from src.analyzer.io.tools import semgrep as sg
from src.analyzer.pure.language import is_test_file  # noqa: E402

_REPO = Path(__file__).resolve().parents[3]
_SemgrepAnalyzer = sg._SemgrepAnalyzer  # pylint: disable=protected-access


def _rules_dir() -> Path:
    """어댑터가 쓰는 고정 룰 폴더 — 없으면 수집 오류가 아니라 단언으로 실패한다(역-뮤테이션 신호를 단언으로)."""
    rules = getattr(sg, "RULES_DIR", None)
    assert rules is not None and Path(rules).is_dir(), "semgrep 어댑터에 고정 룰 폴더(RULES_DIR)가 없다"
    return Path(rules)


def _adapter_config() -> Path:
    """어댑터가 semgrep `--config` 에 주는 경로 — 함수가 없으면 수집 오류가 아니라 단언으로 실패한다."""
    build = getattr(sg, "rules_config", None)
    assert callable(build), "semgrep 어댑터에 rules_config() 가 없다"
    return Path(build())


@pytest.fixture
def fresh_bundles(monkeypatch):
    """프로세스 캐시를 비운 채로 — 앞선 시험이 만든 묶음을 물려받지 않는다."""
    monkeypatch.setattr(sg, "_BUNDLES", {}, raising=False)

# 폴더 이름 → 그 폴더의 룰이 머리에 적어야 하는 라이선스 줄
# License folder -> the header line every rule in that folder must carry.
_ALLOWED = {
    "mit": re.compile(r"^License:\s*(?:License:\s*)?MIT \(c\) GitLab Inc\.\s*$"),
    "apache-2.0": re.compile(r"^License:\s*Apache 2\.0 \(c\) gosec\s*$"),
    "lgpl-3.0": re.compile(r"^License:\s*GNU Lesser General Public License v3\.0\s*$"),
}
# 룰의 `languages` 값 → 이 앱의 언어 이름. 언어가 아닌 값(generic · regex)은 지원 언어로 세지 않는다.
# Rule `languages` values -> this app's language names; generic/regex are not languages.
_LANG_ALIASES = {"kt": "kotlin", "c#": "csharp", "js": "javascript", "ts": "typescript"}
_NOT_LANGUAGES = {"generic", "regex", "none"}


def _license_of(text: str) -> str | None:
    """파일 머리 40줄 안의 첫 `License:` 줄로 허용 폴더 이름을 고른다 — 허용 밖이면 None."""
    for line in text.splitlines()[:40]:
        stripped = line.strip().lstrip("#").strip()
        if re.match(r"^License:", stripped, re.I):
            return next((name for name, rx in _ALLOWED.items() if rx.match(stripped)), None)
    return None


def _rule_files() -> list[Path]:
    return sorted(p for p in _rules_dir().rglob("*") if p.suffix in (".yml", ".yaml"))


def _vendored_rules() -> list[dict]:
    """고정한 룰 전부 — 어댑터와 다른 파서(PyYAML)로 읽는다."""
    rules = []
    for path in _rule_files():
        rules.extend((yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("rules", []) or [])
    return rules


def _covered_languages(rules) -> set[str]:
    """룰들이 선언한 `languages` 를 이 앱의 언어 이름으로 — 언어가 아닌 값(generic · regex · none)은 뺀다."""
    covered = set()
    for rule in rules:
        for lang in rule.get("languages", []) or []:
            name = _LANG_ALIASES.get(str(lang).lower(), str(lang).lower())
            if name not in _NOT_LANGUAGES:
                covered.add(name)
    return covered


# ─── 계기 자기검증 ───────────────────────────────────────────────────────────


def test_the_rule_folder_is_not_empty():
    """🔴 전제 — 빈 폴더 위에서는 아래 판정이 모두 공허하게 초록이다."""
    assert len(_rule_files()) >= 400, f"고정한 룰이 {len(_rule_files())}개뿐이다"


@pytest.mark.parametrize("header", [
    "# License: Commons Clause License Condition v1.0[LGPL-2.1-only]",
    "# License: Semgrep Rules License v1.0",
    "# License: GPL 2.0 (c) 1989, 1991 Free Software Foundation, Inc.",
    '# License: The GitLab Enterprise Edition (EE) license (the "EE License")',
    "# License: MIT (c) Someone Else",
    "# no license line at all",
])
def test_the_license_classifier_rejects_disallowed_headers(header):
    """🔴 계기 뒤집기 — 허용 밖 라이선스 머리를 심으면 판정이 받아들이지 않는다.

    «`License:` 줄이 있다» · «MIT 라는 글자가 있다» 같은 싼 판정은 위 값 일부를 받아들인다.
    """
    assert _license_of(f"{header}\nrules:\n- id: x\n") is None


# ─── 고정한 룰 ───────────────────────────────────────────────────────────────


def test_every_vendored_rule_carries_the_license_of_its_folder():
    """🔴 허용 밖 라이선스의 룰이 섞이지 않는다 — 폴더(라이선스)와 파일 머리가 일치한다."""
    wrong = []
    for path in _rule_files():
        folder = path.relative_to(_rules_dir()).parts[0]
        if _license_of(path.read_text(encoding="utf-8")) != folder:
            wrong.append(path.relative_to(_rules_dir()).as_posix())
    assert not wrong, f"폴더와 라이선스가 다른 룰 {len(wrong)}개: {wrong[:5]}"


def test_manifest_lists_exactly_the_vendored_files():
    """목록(MANIFEST.json)과 실제 파일이 어긋나지 않는다 — 출처 · 판 · 파일별 라이선스의 정본이다."""
    manifest = json.loads((_rules_dir().parent / "MANIFEST.json").read_text(encoding="utf-8"))
    listed = {(f["path"], f["license"]) for f in manifest["files"]}
    root = _rules_dir()
    actual = {(p.relative_to(root).as_posix(), p.relative_to(root).parts[0]) for p in _rule_files()}
    assert listed == actual, f"목록에만: {sorted(listed - actual)[:3]} · 파일에만: {sorted(actual - listed)[:3]}"
    assert manifest["version"] == "v2.10.3" and manifest["source"].endswith("/sast-rules")


@pytest.mark.parametrize("relpath,needles", [
    ("mit/LICENSE", ("MIT Expat", "GitLab Inc.")),
    ("apache-2.0/LICENSE", ("Apache License", "Version 2.0")),
    ("lgpl-3.0/COPYING.LESSER", ("GNU LESSER GENERAL PUBLIC LICENSE", "GNU GENERAL PUBLIC LICENSE")),
])
def test_license_texts_ship_with_the_rules(relpath, needles):
    """라이선스 원문이 룰과 함께 다닌다 — 복사본에 고지를 남기는 것이 세 라이선스의 공통 조건이다.

    LGPL-3.0 은 GPL-3.0 에 더한 허가라 두 원문이 함께 있어야 한다.
    """
    text = (_rules_dir() / relpath).read_text(encoding="utf-8")
    for needle in needles:
        assert needle in text, f"{relpath} 에 «{needle}» 가 없다"


def test_supported_languages_are_exactly_the_languages_the_rules_cover():
    """🔴 semgrep 이 지원한다고 말하는 언어 = 고정한 룰이 있는 언어.

    룰이 0개인 언어를 지원한다고 하면 그 언어 파일은 «이슈 0건 · 완전» 으로 기록된다. 거꾸로 룰이 있는데
    지원 목록에 없으면 그 룰은 한 번도 돌지 않는다.
    """
    covered = _covered_languages(_vendored_rules())
    assert covered == set(_SemgrepAnalyzer.SUPPORTED_LANGUAGES), (
        f"룰만 있음: {sorted(covered - _SemgrepAnalyzer.SUPPORTED_LANGUAGES)} · "
        f"지원만 있음: {sorted(_SemgrepAnalyzer.SUPPORTED_LANGUAGES - covered)}"
    )


# witness-corpus: semgrep 문서의 다른 비-언어 모드 이름 — 위 제외 목록에서 뽑지 않았다(generic 의 옛 이름 · 실험 모드)
_OTHER_PSEUDO_LANGUAGES = ["spacegrep", "aliengrep"]


@pytest.mark.parametrize("token", _OTHER_PSEUDO_LANGUAGES)
def test_an_unlisted_pseudo_language_fails_closed(token):
    """🔴 제외 목록에 없는 비-언어 값은 «언어» 로 셈된다 — 그런 룰이 들어오면 위 언어 일치 시험이 빨갛게 된다.

    목록이 모자라면 조용히 초록이 되는 쪽이 아니라 막는 쪽으로 틀린다는 것을 고정한다.
    """
    assert _covered_languages([{"languages": [token, "python"]}]) == {token, "python"}


# ─── 실행 설정 — 고정 룰의 JSON 묶음 ────────────────────────────────────────


def test_the_adapter_hands_semgrep_a_json_bundle_of_exactly_the_vendored_rules(fresh_bundles):
    """🔴 semgrep 에 주는 설정 = 고정 룰을 JSON 한 파일로 묶은 것 — 룰을 하나도 더하거나 빼지 않는다.

    semgrep 은 YAML 설정을 위치 정보와 함께 읽느라 느리다. 고정 룰 폴더를 그대로 주면 실행마다 약 10 초,
    같은 룰을 JSON 으로 주면 약 2 초다(실측 · 결과 같음). 파일마다 semgrep 을 부르므로 이 차이가 파일 수만큼
    곱해지고, 실행 시간 제한(30 초)에도 걸린다. 기댓값은 어댑터와 다른 파서(PyYAML)로 읽는다 — 두 파서가
    어떤 룰을 다르게 읽으면 여기서 빨갛게 된다(룰을 새로 고정할 때 볼 것).
    """
    config = _adapter_config()
    assert config.suffix == ".json" and config.is_file(), f"설정이 JSON 묶음이 아니다: {config}"
    bundled = json.loads(config.read_text(encoding="utf-8"))["rules"]
    expected = _vendored_rules()
    assert len(bundled) == len(expected) >= 400, f"묶음 {len(bundled)}개 · 고정 룰 {len(expected)}개"

    def canon(rules):
        return json.dumps(sorted(rules, key=lambda r: r["id"]), sort_keys=True, default=str)

    assert canon(bundled) == canon(expected), "묶음의 룰이 고정한 YAML 과 다르다"


def test_rule_ids_stay_unique_across_the_vendored_rules():
    """한 묶음에 합치므로 룰 id 가 겹치면 안 된다 — 폴더로 줄 때는 파일 경로가 id 앞에 붙어 겹쳐도 갈렸다."""
    seen, dups = set(), set()
    for rule in _vendored_rules():
        (dups if rule["id"] in seen else seen).add(rule["id"])
    assert seen and not dups, f"겹치는 룰 id: {sorted(dups)[:5]}"


def test_the_bundle_is_built_once_per_process_and_again_if_removed(fresh_bundles, monkeypatch, tmp_path):
    """묶음은 프로세스마다 한 번 만든다 — 파일마다 다시 묶지 않는다. 임시 파일이 지워졌으면 다시 만든다."""
    built = []

    def fake_write(rules_dir):
        built.append(rules_dir)
        out = tmp_path / f"bundle{len(built)}.json"
        out.write_text('{"rules": []}', encoding="utf-8")
        return out

    monkeypatch.setattr(sg, "_write_bundle", fake_write, raising=False)
    first = _adapter_config()
    assert _adapter_config() == first and len(built) == 1, f"두 번째 호출에서 다시 묶었다: {built}"
    first.unlink()
    second = _adapter_config()
    assert len(built) == 2 and second.is_file(), "지워진 묶음을 다시 만들지 않았다"


@pytest.mark.parametrize("error", [
    OSError("no space left on device"),
    ImportError("No module named 'ruamel'"),
    RecursionError("maximum recursion depth exceeded"),
    MemoryError("cannot allocate"),
], ids=lambda e: type(e).__name__)
def test_a_failed_bundle_falls_back_to_the_rule_folder_with_a_warning(fresh_bundles, monkeypatch, error):
    """묶기에 실패하면 같은 룰을 폴더로 준다 — 느릴 뿐 결과는 같다. 실패는 경고로 남기고 삼키지 않는다.

    어떤 실패든 `rules_config()` 밖으로 새지 않는다 — 새면 그 파일의 semgrep 이 아예 돌지 않는다(Grok d38a80b8).
    """
    def broken_write(_rules_dir):
        raise error

    warned = []
    monkeypatch.setattr(sg, "_write_bundle", broken_write, raising=False)
    monkeypatch.setattr(sg.logger, "warning", lambda msg, *args: warned.append(msg % args))
    assert _adapter_config() == _rules_dir()
    assert any(str(error) in w for w in warned), f"실패가 경고로 남지 않았다: {warned}"


class _UnprobeableBundle:
    """캐시한 묶음 경로 — 확인(`is_file()`)이 권한 오류를 낸다. 3.12 의 `Path.is_file()` 은 EACCES · EIO 를 올린다."""

    def is_file(self):
        raise PermissionError(13, "Permission denied")


def test_a_cached_bundle_that_cannot_be_probed_is_rebuilt_instead_of_raising(fresh_bundles, monkeypatch, tmp_path):
    """🔴 캐시한 묶음을 확인하다 난 오류도 밖으로 새지 않는다 — 없는 것으로 보고 다시 묶는다(Grok 10688fdf 반례)."""
    rebuilt = tmp_path / "rebuilt.json"

    def fake_write(_rules_dir):
        rebuilt.write_text('{"rules": []}', encoding="utf-8")
        return rebuilt

    monkeypatch.setattr(sg, "_write_bundle", fake_write, raising=False)
    sg._BUNDLES[sg.RULES_DIR] = _UnprobeableBundle()  # pylint: disable=protected-access
    assert _adapter_config() == rebuilt


def test_a_rule_json_cannot_hold_falls_back_instead_of_raising(fresh_bundles, monkeypatch, tmp_path):
    """🔴 실물 경로 — YAML 은 날짜를 매핑 키로 쓸 수 있지만 JSON 은 못 쓴다(`json.dumps` 의 `default` 는 키에 안 걸린다).

    그런 룰이 고정되면 묶기가 TypeError 로 실패한다 — 그래도 폴더로 돌아가야 한다(Grok d38a80b8 반례).
    """
    (tmp_path / "odd.yml").write_text("rules:\n- id: odd\n  ? !!timestamp 2020-01-01\n  : x\n", encoding="utf-8")
    warned = []
    monkeypatch.setattr(sg, "RULES_DIR", tmp_path)
    monkeypatch.setattr(sg.logger, "warning", lambda msg, *args: warned.append(msg % args))
    assert _adapter_config() == tmp_path
    assert warned, "실패가 경고로 남지 않았다"


def test_the_rules_reach_the_runtime_image():
    """`.dockerignore` 가 룰 폴더를 이미지에서 빼지 않는다 — 빠지면 운영 semgrep 이 설정 없음으로 실패한다."""
    sample = _rules_dir().relative_to(_REPO).as_posix() + "/mit/python/x.yml"
    patterns = [line.strip() for line in (_REPO / ".dockerignore").read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#") and not line.startswith("!")]
    hits = [p for p in patterns
            if fnmatch.fnmatch(sample, p) or fnmatch.fnmatch(sample, p.rstrip("/") + "/*")
            or sample.startswith(p.rstrip("/") + "/")]
    assert not hits, f".dockerignore 가 룰 폴더를 뺀다: {hits}"


@pytest.mark.skipif(shutil.which("semgrep") is None, reason="semgrep 바이너리 없음 — CI · 이미지에서 잰다")
def test_real_semgrep_loads_the_rules_offline_and_finds_an_issue(tmp_path):
    """실물 semgrep 이 어댑터의 설정(고정 룰 묶음)을 읽고(설정 오류 0) 취약 코드에서 이슈를 낸다 — 네트워크 없이."""
    # 일부러 취약하게 쓴 코드 문자열 — 파일로만 쓰고 실행하지 않는다(semgrep 이 잡아야 하는 표본).
    # A deliberately vulnerable sample written to disk for the scanner; it is never executed.
    sample = tmp_path / "vuln.py"
    sample.write_text("import subprocess\n\ndef run(cmd):\n    subprocess.call(cmd, shell=True)\n"
                      "    return eval(cmd)\n", encoding="utf-8")
    r = subprocess.run(
        ["semgrep", "scan", f"--config={_adapter_config()}", "--json", "--metrics=off",
         "--disable-version-check", str(sample)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False,
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    assert r.returncode == 0, f"semgrep 종료 {r.returncode}: {r.stdout[:300]} {r.stderr[-300:]}"
    data = json.loads(r.stdout)
    assert not data.get("errors"), f"룰 · 대상 오류: {data['errors'][:2]}"
    assert data.get("results"), "취약 코드에서 이슈가 하나도 안 나왔다"


@pytest.mark.skipif(shutil.which("semgrep") is None, reason="semgrep 바이너리 없음 — CI · 이미지에서 잰다")
def test_real_semgrep_catches_a_csharp_callback_that_accepts_every_certificate(tmp_path):
    """`=> true` 로 모든 인증서를 받는 콜백을 잡고, 검사를 하는 콜백은 놔둔다 — v2.10.1 의 룰은 앞의 것도 못 잡았고,
    semgrep 1.189 부터는 그 룰을 읽지 못해 다른 언어의 분석까지 끝내지 못했다.
    The always-true callback is caught and a real check is not; the older rule missed it and broke newer semgrep."""
    sample = tmp_path / "Program.cs"
    hook = "    ServicePointManager.ServerCertificateValidationCallback += (sender, cert, chain, errors) => "
    sample.write_text("using System.Net;\nclass A {\n  static void M() {\n"
                      f"{hook}true;\n{hook}Check(cert);\n  }}\n}}\n", encoding="utf-8")
    r = subprocess.run(
        ["semgrep", "scan", f"--config={_adapter_config()}", "--json", "--metrics=off",
         "--disable-version-check", str(sample)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False,
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    assert r.returncode == 0, f"semgrep 종료 {r.returncode}: {r.stdout[:300]} {r.stderr[-300:]}"
    lines = [x["start"]["line"] for x in json.loads(r.stdout)["results"]
             if x["check_id"].endswith("csharp_crypto_rule-CertificateValidationDisabled")]
    assert lines == [4]


@pytest.mark.skipif(shutil.which("semgrep") is None, reason="semgrep 바이너리 없음 — CI · 이미지에서 잰다")
@pytest.mark.parametrize("name,want", [("tests/helper_case.py", [3]), ("src/app.py", [2, 3])])
def test_real_semgrep_ignores_assert_only_in_test_files(tmp_path, monkeypatch, name, want):
    """진짜 룰로 잰다 — 룰 이름이 바뀌면 여기서 드러난다. eval 은 시험 파일에서도 남는다.
    Measured with the real rules: a renamed rule shows up here, and eval still counts in a test file."""
    monkeypatch.setattr(sg, "STATIC_ANALYSIS_TIMEOUT", 300)  # 느린 PC 의 시간 초과를 «0건» 으로 읽지 않는다
    target = tmp_path / "x.py"
    target.write_text("def check(value):\n    assert value\n    eval(value)\n", encoding="utf-8")
    ctx = sg.AnalyzeContext(filename=name, content="", language="python",
                            is_test=is_test_file(name, "python"), tmp_path=str(target))
    assert sorted({issue.line for issue in sg._SemgrepAnalyzer().run(ctx)}) == want


# 지원 언어 → 그 언어로 읽히는 확장자. 지원 언어가 늘면 여기서 KeyError — 대응을 강제한다.
# Supported language -> an extension semgrep reads as that language; a new language must be added here.
_EXT = {"python": "py", "javascript": "js", "typescript": "ts", "java": "java", "go": "go",
        "csharp": "cs", "scala": "scala", "kotlin": "kt", "swift": "swift"}


@pytest.mark.skipif(shutil.which("semgrep") is None, reason="semgrep 바이너리 없음 — CI · 이미지에서 잰다")
def test_real_semgrep_applies_at_least_one_rule_to_every_supported_language(tmp_path):
    """🔴 실행 경로에서도 지원 언어마다 룰이 적어도 하나 걸린다 (Grok 1c1278f1 이 짚은 빈칸).

    위 언어 일치 시험은 룰 파일의 선언만 본다. 여기서는 어댑터와 같은 설정으로 실물 semgrep 을 돌려,
    언어마다 만든 파일이 `paths.scanned` 에 오르는지 본다 — semgrep 은 걸리는 룰이 없는 파일을 훑지 않는다
    (실측: 같은 실행의 .rb 파일은 scanned 에 없다). 대조군 .rb 가 오르지 않는 것도 함께 본다.
    """
    for lang in _SemgrepAnalyzer.SUPPORTED_LANGUAGES:
        (tmp_path / f"sample_{lang}.{_EXT[lang]}").write_text("x\n", encoding="utf-8")
    (tmp_path / "control.rb").write_text("puts 1\n", encoding="utf-8")
    r = subprocess.run(
        ["semgrep", "scan", f"--config={_adapter_config()}", "--json", "--metrics=off",
         "--disable-version-check", str(tmp_path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False,
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    assert r.returncode == 0, f"semgrep 종료 {r.returncode}: {r.stderr[-300:]}"
    scanned = {Path(p).name for p in (json.loads(r.stdout).get("paths") or {}).get("scanned", [])}
    missing = sorted(lang for lang in _SemgrepAnalyzer.SUPPORTED_LANGUAGES
                     if f"sample_{lang}.{_EXT[lang]}" not in scanned)
    assert not missing, f"룰이 하나도 걸리지 않은 지원 언어: {missing}"
    assert "control.rb" not in scanned, "전제 붕괴 — 룰이 없는 언어도 scanned 에 오른다면 이 판정은 무효다"


def _routed_names() -> dict[str, str]:
    """semgrep 이 받을 임시 파일 이름 → 언어 — 정본 맵(확장자 · shebang 은 확장자 없는 이름)에서 원래 이름을 파생하고,
    임시 파일 이름은 제품 함수 `static.py::temp_suffix` 로 짓는다(python 은 늘 `.py`, 확장자 없는 그 밖은 `.tmp`).

    Temp-file names semgrep would receive -> language: original names from the canonical maps, temp names from
    the product's own temp_suffix.
    """
    # pylint: disable=import-outside-toplevel
    from src.analyzer.io.static import temp_suffix  # noqa: PLC0415
    from src.analyzer.pure import language as _language  # noqa: PLC0415

    supported = _SemgrepAnalyzer.SUPPORTED_LANGUAGES
    originals = [(f"probe{ext}", lang) for ext, lang in _language._EXTENSION_MAP.items()  # noqa: SLF001
                 if lang in supported]
    # 확장자 없는 이름과 끝이 점인 이름 — shebang 으로만 언어가 정해진다(`.` 은 임시 파일 확장자가 빈 글자가 된다)
    # Extensionless and trailing-dot names; only the shebang decides their language.
    originals += [(name, lang) for lang in sorted(set(_language._SHEBANG_MAP.values()))  # noqa: SLF001
                  if lang in supported for name in ("probe", "probe.")]
    return {f"t{i}{temp_suffix(name, lang)}": lang for i, (name, lang) in enumerate(originals)}


@pytest.mark.skipif(shutil.which("semgrep") is None, reason="semgrep 바이너리 없음 — CI · 이미지에서 잰다")
def test_supports_agrees_with_what_real_semgrep_scans(tmp_path):
    """🔴 제품이 semgrep 으로 보내는 임시 파일은 실물 semgrep 이 훑는 파일과 정확히 같다 (회고 원장 R-8).

    `supports()` 가 참인데 semgrep 이 훑지 않으면 그 파일은 늘 «미분석» 이 되고, 거짓인데 훑는다면 보안 대체 관측면을
    잃는다(확장자 없는 python 스크립트 — 자동 보안 리뷰 지적). 이름은 정본 맵과 제품의 임시 파일 이름 짓기에서 파생하므로
    확장자가 늘면 여기서 함께 잰다. 한 번의 실행으로 `paths.scanned` 를 본다.
    """
    names = _routed_names()
    assert names, "전제 붕괴 — 정본 맵에서 semgrep 지원 언어 이름을 하나도 못 얻었다"
    for name in names:
        (tmp_path / name).write_text("x\n", encoding="utf-8")
    r = subprocess.run(
        ["semgrep", "scan", f"--config={_adapter_config()}", "--json", "--metrics=off",
         "--disable-version-check", str(tmp_path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False,
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    assert r.returncode == 0, f"semgrep 종료 {r.returncode}: {r.stderr[-300:]}"
    scanned = {Path(p).name for p in (json.loads(r.stdout).get("paths") or {}).get("scanned", [])}
    routed = {name for name, lang in names.items()
              if _SemgrepAnalyzer().supports(sg.AnalyzeContext(filename=name, content="", language=lang,
                                                               is_test=False, tmp_path=name))}
    assert routed == scanned & set(names), (
        f"보내는데 안 훑음: {sorted(routed - scanned)} · 훑는데 안 보냄: {sorted((scanned & set(names)) - routed)}"
    )


@pytest.mark.skipif(shutil.which("semgrep") is None, reason="semgrep 바이너리 없음 — CI · 이미지에서 잰다")
def test_a_run_that_scanned_nothing_is_not_a_clean_run(tmp_path):
    """🔴 실물 semgrep 이 대상을 훑지 않고 종료 0 으로 끝난 실행은 «이슈 0건» 이 아니라 실패로 올라간다 (R-8).

    semgrep 이 대상으로 삼지 않는 `.sc` 를 `supports()` 를 건너뛰고 직접 넘겨, «안 훑음» 이 실제 출력으로 오게 한다.
    """
    target = tmp_path / "analyze.sc"
    target.write_text("val x = 1\n", encoding="utf-8")
    ctx = sg.AnalyzeContext(filename="analyze.sc", content="", language="scala", is_test=False, tmp_path=str(target))
    with pytest.raises(RuntimeError, match="target not scanned"):
        _SemgrepAnalyzer().run(ctx)
