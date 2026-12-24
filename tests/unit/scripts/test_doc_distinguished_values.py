"""문서가 드는 **구별값**을 코드에서 파생해 대조한다.

## 왜 — 형식 검사 셋을 다 통과하고도 거짓이었다 (실측)

문서 감사에서 세 계기가 전부 초록이었다:

    경로 실재      89/89        앵커 유일 실재   114/114
    명령 도구 실재   91/91        기존 doc 가드    7종 EXIT 0

그런데 코드에서 파생해 대조하니 **구별값 8개 중 3개가 거짓**이었다:

    docs/workflow/db.md    현재 head `0045`   ->  실제 0047
    docs/STATE.md          등록 분석기 25종     ->  실제 24
    README.ko.md           모두 25종           ->  실제 24

🔴 `0045` 는 파일이 실재하고(경로 검사 통과) 문자열도 실재하며(앵커 검사 통과) 어떤 가드도
그 그래프를 걷지 않는다(가드 EXIT 0). **경로 실재는 문장을 참으로 만들지 않는다.**

그 문장을 믿고 `down_revision = "0045"` 를 쓰면 DAG 가 분기한다. 실측: 분기를 심어도
`tests/unit/migrations` + `test_migration_completeness.py` 는 **229 passed** 다.
잡는 곳은 `e2e/conftest.py::def _get_alembic_head` 하나뿐이고 `pre_push_gate.py` 는 e2e 를 돌리지 않는다 —
로컬 push 는 통과하고 CI e2e 나 Railway pre-deploy 에서야 터진다.

## 이 파일이 강제하는 것

문서에 적힌 구별값이 **코드에서 파생한 값과 같다.** 손으로 적은 기대값을 두지 않는다 —
그러면 이 파일이 세 번째 SSOT 가 되고 그것이 늙는 순간 같은 결함이 돌아온다.

A path existing does not make a sentence true: these are the values no existing guard derives.
"""
from __future__ import annotations

import ast
import contextlib
import inspect
import os
import re
import sys
import textwrap
import types

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GITHUB_WEBHOOK_SECRET", "test_secret")
os.environ.setdefault("GITHUB_TOKEN", "ghp_test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123:ABC")
os.environ.setdefault("TELEGRAM_CHAT_ID", "-100123")
os.environ.setdefault("SESSION_SECRET", "0123456789abcdef0123456789abcdef")

from pathlib import Path  # noqa: E402
from unittest import mock  # noqa: E402

import pytest  # noqa: E402

_ROOT = Path(__file__).resolve().parents[3]


def _alembic_heads(*, root: Path = _ROOT) -> list[str]:
    """head 를 **alembic 자신에게** 묻는다 — 정규식으로 파일을 훑지 않는다.

    🔴 첫 판은 `revision =`·`down_revision =` 을 정규식으로 긁어 `set(revs) - set(downs)` 를
    head 라 불렀다. 그것은 alembic 이 계산하는 것과 **다르다**(Grok claim-review `01a057fd`):
    머지 리비전의 튜플 `down_revision`, 리터럴이 아닌 `revision`, 다른 형태의 타입 주석이
    전부 **조용히 통과**한다. alembic 은 모듈을 exec 하고 나는 텍스트만 봤다.
    Ask alembic, not a regex fork: tuple down_revisions and non-literal revisions slip past text.

    🔴 그리고 이 계기는 **아무것도 못 봐도 raise 하지 않는다** — `versions/` 를 못 찾으면
    `get_heads()` 가 조용히 `[]` 를 준다(`alembic.script.base._load_revisions` 가 없는 경로를
    버린다). 그러면 「문서가 head 를 못박지 않았다」가 자동으로 참이 된다.
    빈 계기를 초록으로 보고하는 것이 거짓 집행자다 — 여기서 한 번 막는다
    (Grok claim-review `01a05816`).
    """
    from alembic.config import Config  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
    from alembic.script import ScriptDirectory  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    heads = list(script.get_heads())

    on_disk = {p.name for p in (root / "alembic" / "versions").glob("*.py")} - {"__init__.py"}
    walked = len(list(script.walk_revisions())) if heads else 0
    assert walked == len(on_disk), (
        f"alembic 이 읽은 리비전 {walked}개 != 디스크의 {len(on_disk)}개.\n"
        "  계기가 다른 트리를 보고 있다(`version_locations` 나 script_location) — "
        "이 상태의 초록은 '없음'이지 '괜찮음'이 아니다."
    )
    assert heads, "head 를 하나도 못 읽었다 — 계기가 빈 트리를 봤다(이 시험 전부가 공허해진다)"
    return heads


def test_the_migration_dag_has_exactly_one_head():
    """🔴 head 가 둘이면 `alembic upgrade head` 가 운영 pre-deploy 에서 실패한다.

    실측: 분기를 심어도 기존 마이그레이션 단위 시험 229개가 **전부 통과**한다.
    잡는 곳은 `e2e/conftest.py::def _get_alembic_head` 뿐이고 `pre_push_gate.py` 는 e2e 를 돌리지
    않는다 — 그래서 로컬에서 잡을 관측면이 여기 필요하다.
    """
    heads = sorted(_alembic_heads())  # 비면 헬퍼가 먼저 죽는다
    assert len(heads) == 1, (
        f"alembic head 가 {len(heads)}개다: {heads}\n"
        "  분기다. 새 리비전의 `down_revision` 은 **직전 head** 여야 한다 —\n"
        "  `py -3 -m alembic heads` 로 확인하고 적어라(문서에 적힌 숫자를 믿지 마라)."
    )


def test_db_workflow_does_not_pin_a_head_number():
    """🔴 문서에 head 번호를 **적지 않는다** — 적는 순간 다음 리비전에서 낡는다.

    `0045`→`0047` 로 고치는 것은 처방이 아니다. `0048` 에서 같은 거짓이 된다.
    절차는 「직전 head 를 조회해서 쓴다」여야 한다.
    """
    db_md = (_ROOT / "docs" / "workflow" / "db.md").read_text(encoding="utf-8")
    # 🔴 문구를 잠그지 않는다 — 「현재 head `0047`」만 막으면 「직전 head 는 `0048`」이 통과한다.
    #    지난 사고의 지문을 외우는 것은 가드가 아니다. **파생값 자체**가 문서에 박혀 있는지 본다.
    #    (첫 판은 `현재 head \w+` 정규식이었다 — Grok claim-review `01a057fd` 가 theatre 라 짚었다.)
    # Derive, don't phrase-lock: the last incident's wording is not the invariant.
    pinned = [h for h in _alembic_heads() if h in db_md]
    assert not pinned, (
        f"db.md 에 현재 head 값이 박혀 있다: {pinned}. 다음 리비전에서 거짓이 된다 — "
        "번호 대신 `py -3 -m alembic heads` 를 적어라."
    )


def test_the_head_probe_refuses_an_empty_version_tree(tmp_path: Path):
    """🔴 부정 통제 — 계기가 **아무것도 못 봤을 때** 초록이 아니라 red 여야 한다.

    빈 `versions/` 에서 `get_heads()` 는 raise 하지 않고 `[]` 를 준다. 그 `[]` 를 그냥 쓰면
    `test_db_workflow_does_not_pin_a_head_number` 는 비교할 값이 없어 **항상 통과**한다 —
    문서가 head 를 못박아도 초록이다. 이 시험이 그 경로를 막고 있음을 실측한다.
    """
    (tmp_path / "alembic" / "versions").mkdir(parents=True)
    (tmp_path / "alembic.ini").write_text(
        "[alembic]\nscript_location = alembic\n", encoding="utf-8"
    )
    with pytest.raises(AssertionError):
        _alembic_heads(root=tmp_path)


def test_the_head_probe_refuses_a_tree_it_did_not_actually_read(tmp_path: Path):
    """🔴 부정 통제 2 — `version_locations` 가 다른 곳을 가리키면 head 는 **딴 그래프**의 값이다.

    `script_location` 만 덮어써도 `version_locations` 는 여전히 `alembic.ini` 에서 온다.
    그 상태에서 나온 head 로 문서를 대조하면 계기가 안 본 트리를 보증하는 셈이다.
    딴 트리가 **비어 있으면** `heads` 가 비어 앞 가드가 먼저 잡는다 — 그건 이 축의 시험이 아니다.
    그래서 딴 트리에도 리비전을 둔다: head 는 `bbb1` 로 **비어 있지 않게** 나오고,
    오직 「읽은 수 != 디스크의 수」만이 그것을 거짓으로 판정한다.
    """

    def _write(path: Path, rev: str, down: str) -> None:
        path.write_text(
            f'revision = "{rev}"\ndown_revision = {down}\n'
            "branch_labels = None\ndepends_on = None\n"
            "def upgrade(): pass\ndef downgrade(): pass\n",
            encoding="utf-8",
        )

    (tmp_path / "alembic" / "versions").mkdir(parents=True)
    (tmp_path / "elsewhere").mkdir()
    _write(tmp_path / "elsewhere" / "bbb1.py", "bbb1", "None")
    for rev, down in (("aaa1", "None"), ("aaa2", '"aaa1"')):
        _write(tmp_path / "alembic" / "versions" / f"{rev}.py", rev, down)
    ini = "[alembic]\nscript_location = alembic\n"
    (tmp_path / "alembic.ini").write_text(
        ini + f"version_locations = {(tmp_path / 'elsewhere').as_posix()}\n", encoding="utf-8"
    )
    with pytest.raises(AssertionError):
        _alembic_heads(root=tmp_path)

    # 대조군 — 같은 트리를 올바로 가리키면 head 가 나온다(위 red 가 '항상 red' 가 아님을 보인다)
    (tmp_path / "alembic.ini").write_text(ini, encoding="utf-8")
    assert _alembic_heads(root=tmp_path) == ["aaa2"]


def _registry_size() -> int:
    """등록 어댑터 수 — import 부작용으로 채워진 정본 레지스트리에서 읽는다."""
    import importlib  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    importlib.import_module("src.analyzer.io.static")  # 등록 부작용
    return len(importlib.import_module("src.analyzer.pure.registry").REGISTRY)


def test_state_analyzer_count_is_derived():
    """🔴 `docs/STATE.md` 의 등록 분석기 수가 실제 레지스트리와 같다.

    `check_docs_sync.py` 는 **stdlib 백스톱**이라 `src` 를 임포트할 수 없다 — 그래서 이 값을
    파생하지 못하고, 어댑터를 지워도 초록이었다(실측: 25종 표기 · 실제 24).
    """
    state = (_ROOT / "docs" / "STATE.md").read_text(encoding="utf-8")
    m = re.search(r"등록 분석기 (\d+)종", state)
    assert m, "STATE.md 에서 등록 분석기 수를 못 찾았다 — 표기가 바뀌었으면 이 시험도 고쳐라"
    assert int(m.group(1)) == _registry_size(), (
        f"STATE.md 는 {m.group(1)}종이라 적는데 레지스트리는 {_registry_size()}개다"
    )


def test_state_language_counts_are_derived():
    """STATE.md 의 지원 언어 수가 README 와 같은 파생값이다 / same derived language counts as the READMEs."""
    facts = _readme_facts()
    state = (_ROOT / "docs" / "STATE.md").read_text(encoding="utf-8")
    m = re.search(r"\| 지원 언어 \| AI (\d+) / 전담 정적 (\d+) \|", state)
    assert m, "STATE.md 에서 지원 언어 수를 못 찾았다 — 표기가 바뀌었으면 이 시험도 고쳐라"
    assert (int(m.group(1)), int(m.group(2))) == (facts["ai_languages"], facts["static_languages"])


def test_both_readmes_carry_the_derived_analyzer_count():
    """🔴 같은 값이 **두 README** 에 있다 — 한쪽만 고치면 다른 쪽이 늙는다.

    첫 판은 `README.ko.md` 만 봤고, 그 사이 영문 `README.md` 는 계속 25 라고 적고 있었다
    (Grok claim-review `01a057fd`) — 이 파일이 죽이겠다는 바로 그 부류를 스스로 남겼다.
    """
    size = _registry_size()
    checked = 0
    for name, pattern in (
        ("README.ko.md", r"모두 \*\*(\d+)종\*\*"),
        ("README.md", r"There are \*\*(\d+) registered analyzers\*\*"),
    ):
        text = (_ROOT / name).read_text(encoding="utf-8")
        m = re.search(pattern, text)
        assert m, f"{name} 에서 분석기 수 문장을 못 찾았다 — 표기가 바뀌었으면 이 시험도 고쳐라"
        assert int(m.group(1)) == size, (
            f"{name} 는 {m.group(1)}종이라 적는데 레지스트리는 {size}개다"
        )
        checked += 1
    assert checked == 2, "두 README 를 다 재지 못했다 — 공허화"


def test_both_readmes_carry_the_derived_provisioned_count():
    """부정 통제 — 같은 문장의 **조달 수**는 다른 축이다. 둘을 섞으면 한쪽이 조용히 맞는다.

    🔴 바로 위 시험이 «두 README» 로 고친 비대칭을 이 시험은 그대로 남겼다 — 영문 README 의 조달 수(«N of them are
       the contract»)는 아무도 대조하지 않았다(원장 K21 P2-22). 두 README 를 같은 축으로 잰다.
    """
    import importlib  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    provisioned = importlib.import_module("src.analyzer.io.static").PROVISIONED_ANALYZERS
    checked = 0
    for name, pattern in (
        ("README.ko.md", r"모두 \*\*(\d+)종\*\*이고, 그중 \*\*(\d+)종\*\*"),
        ("README.md", r"There are \*\*(\d+) registered analyzers\*\*; \*\*(\d+)\*\* of them are the contract"),
    ):
        m = re.search(pattern, (_ROOT / name).read_text(encoding="utf-8"))
        assert m, f"{name} 에서 조달 수 문장을 못 찾았다 — 표기가 바뀌었으면 이 시험도 고쳐라"
        assert int(m.group(2)) == len(provisioned), (
            f"{name} 의 필수 설치 수 {m.group(2)} 가 조달 계약({len(provisioned)}종)과 다르다"
        )
        checked += 1
    assert checked == 2, "두 README 를 다 재지 못했다 — 공허화"


# ── 두 README 의 점수 · 게이트 · 언어 수 ──────────────────────────────────────────
# 상수를 옮겨 적지 않고 **동작에서** 낸다 — 점수는 `calculate_score` 를 돌려서, 게이트는 저장 모델의 기본값에서,
# 언어는 리뷰 가이드 · 분석기 `supports()` 에서. 상수 값을 옮기면 계산이 상수를 안 쓰게 바뀌어도 초록이다.
# Derived from behaviour, not copied constants: run the scorer, read the model defaults, probe the analyzers.

# 정적 분석 언어 두 무리 — `_readme_facts()` 가 채운다. image = 출하 이미지 분석기가 덮는 언어, optional = 등록은
# 됐지만 선택 분석기를 따로 깔아야 덮이는 언어.
# Two groups of statically analyzed languages, filled by `_readme_facts()`.
_STATIC_LANGUAGE_SETS: dict[str, set[str]] = {}
# 언어 무리를 낸 재료 — 뒤집기 시험이 흉내 환경만 바꿔 다시 낸다 / inputs the flip test re-runs with another environment
_LANGUAGE_INPUTS: dict = {}


def _languages_covered_by(analyzers, languages, names, context) -> set[str]:
    """`analyzers` 중 하나라도 그 언어의 파일 이름 하나를 받으면 덮인 언어다(Semgrep 은 임시 파일 확장자도 본다).
    A language is covered when any analyzer accepts any file name the detector reads as that language."""
    return {
        lang for lang in languages
        if any(a.supports(context(filename=n, content="", language=lang, is_test=False, tmp_path=f"/t/{n}"))
               for n in names.get(lang, []) for a in analyzers)
    }


def _solc_versions(dockerfile: str) -> list[str]:
    """Dockerfile 이 `solc-select install` 로 까는 판 전부 — 한 명령에 여럿을 적어도 모두 읽는다.
    Every version the Dockerfile installs with `solc-select install`, several per command included."""
    return [version for group in re.findall(r"solc-select install((?:[ \t]+[\d.]+)+)", dockerfile)
            for version in group.split()]


def _image_environment() -> tuple[set[str], list[str]]:
    """Docker 이미지의 실행 환경 — PATH 에는 조달 계약의 실행 파일(CI 가 이미지에서 잰다)과 solc-select 의 solc 만
    있고, 설치된 solc 는 `Dockerfile` 이 `solc-select install` 로 까는 판이다. 그 밖의 런타임은 없다고 본다 —
    JVM 을 이미지에 넣으면 아래 단언이 red 가 되어 이 흉내를 고치게 한다.
    The image: the contract's binaries and solc on PATH, the compilers the Dockerfile installs, no other runtime."""
    from src.analyzer.io.static import PROVISIONED_ANALYZERS, analyzer_binary  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    dockerfile = (_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert not re.search(r"\b(?:java|jre|jdk|openjdk|temurin)\b", dockerfile, re.IGNORECASE), (
        "이미지에 JVM 이 생겼다 — 흉내의 런타임 가정을 고쳐라"
    )
    solc = _solc_versions(dockerfile)
    assert solc, "Dockerfile 에서 solc 판을 못 찾았다 — 계기가 비었다"
    return {analyzer_binary(tool) for tool in PROVISIONED_ANALYZERS} | {"solc"}, solc


def _content_probes(solc_versions) -> dict[str, str]:
    """파일마다 툴체인을 고르는 언어의 탐침 — 이미지에 없는 툴체인을 요구하는 파일 내용. 지금은 Solidity 하나다:
    설치된 solc 중 가장 새 판보다 높은 판을 요구하는 pragma 라, 이미지의 어떤 컴파일러도 그 계약을 빌드하지 못한다.
    Probe contents that ask for a toolchain the image lacks; today only a Solidity pragma above the newest solc."""
    newest = max(solc_versions, key=lambda version: tuple(int(part) for part in version.split(".")))
    return {"solidity": f"pragma solidity >{newest};\n"}


def _reads_content(analyzer) -> bool:
    """분석기의 `is_enabled` 가 파일 내용(`ctx.content`)을 읽는가 — 읽으면 같은 언어라도 파일마다 켜짐이 다르다.
    Whether the analyzer's enable rule reads the file content, read from its AST."""
    source = textwrap.dedent(inspect.getsource(type(analyzer).is_enabled))
    return any(isinstance(node, ast.Attribute) and node.attr == "content" for node in ast.walk(ast.parse(source)))


def _languages_enabled_in(analyzers, languages, names, context, binaries, solc_versions, contents=None) -> set[str]:
    """흉내 낸 환경에서 그 언어의 파일을 받고 **켜지는**(`is_enabled`) 분석기가 하나라도 있는 언어.
    조달 목록에 들었어도 실행에 필요한 런타임이 없으면 켜지지 않는다(ktlint 는 JVM 이 있어야 돈다).
    A language counts when an analyzer both accepts its file and is enabled in the simulated environment."""
    def which(name, *args, **kwargs):  # pylint: disable=unused-argument
        return f"/usr/bin/{name}" if name in binaries else None

    selector = types.ModuleType("solc_select.solc_select")
    selector.installed_versions = lambda: list(solc_versions)
    with mock.patch("shutil.which", which), mock.patch.dict(
        sys.modules, {"solc_select": types.ModuleType("solc_select"), "solc_select.solc_select": selector},
    ):
        return {
            lang for lang in languages
            if any(a.supports(ctx) and a.is_enabled(ctx)
                   for n in names.get(lang, []) for a in analyzers
                   for ctx in (context(filename=n, content=(contents or {}).get(lang, ""), language=lang,
                                       is_test=False, tmp_path=f"/t/{n}"),))
        }


def _readme_facts() -> dict[str, int]:
    """README 가 드는 수치 — 전부 코드의 동작에서 파생한다 / every number the READMEs quote, derived."""
    import importlib  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    from src.analyzer.io.ai_review import AiReviewResult  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
    from src.analyzer.io.static import StaticAnalysisResult  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
    from src.analyzer.pure.registry import (  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
        AnalysisIssue, AnalyzeContext, Category, Severity,
    )
    from src.analyzer.pure.review_guides import supported_languages  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
    from src.models.repo_config import RepoConfig  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
    from src.scorer.calculator import calculate_grade, calculate_score  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    def one(category, severity):
        issue = AnalysisIssue(tool="t", severity=severity, message="m", category=category)
        return calculate_score([StaticAnalysisResult(filename="a.py", issues=[issue])])

    no_ai = calculate_score([])
    full_ai = calculate_score([], AiReviewResult(commit_score=20, ai_score=20, test_score=10, summary="s"))
    ai_parts = ("commit_message", "ai_review", "test_coverage")
    columns = RepoConfig.__table__.c
    importlib.import_module("src.analyzer.io.static")  # 등록 부작용 / registration side effect
    registry = importlib.import_module("src.analyzer.pure.registry").REGISTRY
    ai_languages = supported_languages()
    # 언어마다 감지 표가 그 언어로 읽는 파일 이름 전부 — 분석기(Semgrep)는 임시 파일 확장자까지 본다
    # every file name the detector reads as that language; Semgrep also looks at the temp file suffix
    language = importlib.import_module("src.analyzer.pure.language")
    names: dict[str, list[str]] = {}
    for ext, lang in language._EXTENSION_MAP.items():  # pylint: disable=protected-access
        names.setdefault(lang, []).append(f"sample{ext}")
    for filename, lang in language._FILENAME_MAP.items():  # pylint: disable=protected-access
        names.setdefault(lang, []).append(filename)
    # 전담 분석기만 «분석» 으로 센다 — 범용(`is_generic`) 분석기만 본 언어는 파이프라인이 «겨우 훑음» 으로 표시하고
    # 점수를 신뢰 불가로 돌린다(`src/analyzer/io/static.py` 의 dedicated_ran 과 같은 규칙).
    # Only dedicated analyzers count; a language only the generic scanner saw is flagged unreliable by the pipeline.
    dedicated = [a for a in registry if not getattr(a, "is_generic", False)]
    generic = [a for a in registry if getattr(a, "is_generic", False)]
    static_languages = _languages_covered_by(dedicated, ai_languages, names, AnalyzeContext)
    # 이미지 언어 — 이미지 환경에서 실제로 켜지는 전담 분석기가 있는 언어(조달 목록 소속만으로는 모자라다)
    # image languages: a dedicated analyzer is actually enabled in the simulated image, not merely provisioned
    binaries, solc_versions = _image_environment()
    probes = _content_probes(solc_versions)
    _LANGUAGE_INPUTS.update(dedicated=dedicated, generic=generic, languages=ai_languages, names=names,
                            context=AnalyzeContext, binaries=binaries, solc=solc_versions, probes=probes)
    # 켜짐이 파일 내용에 달린 분석기의 언어에는 탐침이 있어야 한다 — 없으면 빈 파일로만 재서 «늘 분석» 으로 셈한다
    # every language whose analyzer's enable rule reads the content needs a probe, or an empty file counts as «always»
    readers = [a for a in registry if _reads_content(a)]
    assert readers, "내용을 읽는 분석기를 못 찾았다 — 계기가 비었다"
    unprobed = _languages_covered_by(readers, ai_languages, names, AnalyzeContext) - set(probes)
    assert unprobed == set(), f"켜짐이 내용에 달렸는데 탐침이 없는 언어: {sorted(unprobed)}"
    # 이미지가 늘 분석하는 언어 = 빈 파일에도, 이미지에 없는 툴체인을 요구하는 파일에도 켜지는 분석기가 있는 언어
    # always analyzed = enabled for an empty file and for a file pinned to a toolchain the image lacks
    image_any = _languages_enabled_in(dedicated, ai_languages, names, AnalyzeContext, binaries, solc_versions)
    image_languages = image_any & _languages_enabled_in(
        dedicated, ai_languages, names, AnalyzeContext, binaries, solc_versions, probes,
    )
    # 이미지에서 범용만 보는 언어 — 이미지에서 켜지는 범용 분석기가 덮지만 켜지는 전담 분석기는 없는 언어
    # (swift 는 선택 분석기가 없어서, kotlin 은 JVM 이 없어서 이미지에서는 범용뿐이다)
    # Languages only the image's generic analyzer sees: swift lacks its linter, kotlin lacks a JVM.
    generic_only = _languages_enabled_in(
        generic, ai_languages, names, AnalyzeContext, binaries, solc_versions,
    ) - image_any
    _STATIC_LANGUAGE_SETS.update(image=image_languages, conditional=image_any - image_languages,
                                 optional=static_languages - image_any, generic=generic_only)
    # 등급 구간 — 0~100 을 등급 함수에 넣어 각 등급의 최솟값 · 최댓값을 낸다
    # grade bands: run every total through the grade function
    bands: dict[str, list[int]] = {}
    for total in range(101):
        bands.setdefault(calculate_grade(total), []).append(total)
    # 저장소 인사이트 기간 — 화면이 받는 날 수를 기간 맞춤 함수에 넣어 실제로 닿는 값들
    # repository insight periods: every day count the route can land on
    constants = importlib.import_module("src.constants")
    snap_days = importlib.import_module("src.services.insight_cost_guard").snap_days
    periods = sorted({snap_days(days, constants.INSIGHT_DAYS_REPO) for days in range(1, 400)})
    assert len(periods) == 3, f"README 는 기간 셋을 든다 — 코드는 {periods}"
    return {
        "quality": no_ai.breakdown["code_quality"],
        "security": no_ai.breakdown["security"],
        "commit": full_ai.breakdown["commit_message"],
        "direction": full_ai.breakdown["ai_review"],
        "tests": full_ai.breakdown["test_coverage"],
        "cq_error": no_ai.code_quality_score - one(Category.CODE_QUALITY, Severity.ERROR).code_quality_score,
        "cq_warning": no_ai.code_quality_score - one(Category.CODE_QUALITY, Severity.WARNING).code_quality_score,
        "sec_high": no_ai.security_score - one(Category.SECURITY, Severity.ERROR).security_score,
        "sec_low": no_ai.security_score - one(Category.SECURITY, Severity.WARNING).security_score,
        "ai_max": sum(full_ai.breakdown[p] for p in ai_parts),
        "ai_default": sum(no_ai.breakdown[p] for p in ai_parts),
        "no_ai_cap": no_ai.total,
        "approve": columns.approve_threshold.default.arg,
        "reject": columns.reject_threshold.default.arg,
        "merge": columns.merge_threshold.default.arg,
        "ai_languages": len(ai_languages),
        "static_languages": len(static_languages),
        "image_languages": len(image_languages),
        "grade_a_min": min(bands["A"]),
        "grade_b_min": min(bands["B"]), "grade_b_max": max(bands["B"]),
        "grade_c_min": min(bands["C"]), "grade_c_max": max(bands["C"]),
        "grade_d_min": min(bands["D"]), "grade_d_max": max(bands["D"]),
        "grade_f_below": max(bands["F"]) + 1,
        "period_short": periods[0], "period_mid": periods[1], "period_long": periods[2],
        # 등급 글자 — 키 없을 때 상한의 등급과 맨 위 등급 / the grade letters of the no-AI cap and of a perfect score
        "cap_grade": calculate_grade(no_ai.total), "top_grade": calculate_grade(100),
        # 이미지가 까는 solc 판 — 그 판을 받지 않는 계약은 분석기가 돌지 않는다 / the solc the image installs
        "image_solc": " · ".join(solc_versions),
    }


# README 별 (문장 꼴, 그 꼴의 무리가 드는 수치). 문장이 있으면 값을 재고, 없으면 건너뛴다 — 문장의 존재는 강제하지 않는다.
# Per README: (sentence pattern, the facts its groups carry). A sentence that is there is measured; none is required.
_README_NUMBER_SENTENCES = {
    "README.md": (
        (r"\| Code quality \| (\d+) \|", ("quality",)),
        (r"\| Security \| (\d+) \|", ("security",)),
        (r"\| Commit message \| (\d+) \|", ("commit",)),
        (r"\| Direction \| (\d+) \|", ("direction",)),
        (r"\| Tests \| (\d+) \|", ("tests",)),
        (r"each error costs (\d+), each warning (\d+)", ("cq_error", "cq_warning")),
        (r"each security finding rated as an error costs (\d+), as a warning (\d+)", ("sec_high", "sec_low")),
        (r"Claude is responsible for (\d+) of those 100 points", ("ai_max",)),
        (r"worth (\d+) of the (\d+)", ("ai_default", "ai_max")),
        (r"tops out at\s+\*\*(\d+)\*\*", ("no_ai_cap",)),
        (r"Approves at (\d+) or above, requests changes below (\d+)", ("approve", "reject")),
        (r"merge at (\d+) or above", ("merge",)),
        (r"Claude reviews \*\*(\d+) languages\*\*", ("ai_languages",)),
        (r"\*\*(\d+)\*\* of those also have a dedicated static", ("static_languages",)),
        (r"the Docker image runs one for \*\*(\d+)\*\* of them", ("image_languages",)),
        (r"The image installs solc \*\*([\d. ·]+)\*\*\.", ("image_solc",)),
        # 프리셋 표 줄 — 값은 `test_the_preset_table_matches_the_settings_page` 가 설정 화면에서 잰다
        (r"(?m)^\| \*\*(?:Minimal|Standard|Strict)\*\* \|.*$", ()),
        (r"no score can exceed (\d+)", ("no_ai_cap",)),
        (r"a clean static run can reach (\d+)", ("no_ai_cap",)),
        (r"\*\*(\d+)\*\*: an? ([A-F]), never an? ([A-F])\.", ("no_ai_cap", "cap_grade", "top_grade")),
        (r"Top score is an? ([A-F]),", ("cap_grade",)),
        (r"Every score stops at an? ([A-F]) ", ("cap_grade",)),
        (r"\| \*\*([A-F])\*\* \| (\d+) and above \|", ("top_grade", "grade_a_min")),
        (r"\| \*\*B\*\* \| (\d+) – (\d+) \|", ("grade_b_min", "grade_b_max")),
        (r"\| \*\*C\*\* \| (\d+) – (\d+) \|", ("grade_c_min", "grade_c_max")),
        (r"\| \*\*D\*\* \| (\d+) – (\d+) \|", ("grade_d_min", "grade_d_max")),
        (r"\| \*\*F\*\* \| below (\d+) \|", ("grade_f_below",)),
        (r"an AI diagnosis over (\d+), (\d+) or (\d+) days", ("period_short", "period_mid", "period_long")),
        (r"insights page covers (\d+), (\d+) or (\d+) days", ("period_short", "period_mid", "period_long")),
        (r'"Code quality — static" : (\d+)', ("quality",)),
        (r'"Security — static" : (\d+)', ("security",)),
        (r'"Commit message — Claude" : (\d+)', ("commit",)),
        (r'"Direction — Claude" : (\d+)', ("direction",)),
        (r'"Tests — Claude" : (\d+)', ("tests",)),
    ),
    "README.ko.md": (
        (r"\| 코드 품질 \| (\d+) \|", ("quality",)),
        (r"\| 보안 \| (\d+) \|", ("security",)),
        (r"\| 커밋 메시지 \| (\d+) \|", ("commit",)),
        (r"\| 구현 방향성 \| (\d+) \|", ("direction",)),
        (r"\| 테스트 코드 \| (\d+) \|", ("tests",)),
        (r"error 하나당 (\d+)점, warning 하나당 (\d+)점", ("cq_error", "cq_warning")),
        (r"error 로 매긴 보안 지적 하나당 (\d+)점, warning 으로 매긴 것 하나당 (\d+)점", ("sec_high", "sec_low")),
        (r"100점 중 (\d+)점을 Claude 가 맡습니다", ("ai_max",)),
        (r"(\d+)점 중 (\d+)점에 해당하는", ("ai_max", "ai_default")),
        (r"\*\*(\d+)점\*\*에서 멈춥니다", ("no_ai_cap",)),
        (r"(\d+)점 이상이면 승인, (\d+)점 미만이면 변경 요청", ("approve", "reject")),
        (r"켜면 (\d+)점 이상에서 머지", ("merge",)),
        (r"\*\*(\d+)개 언어\*\*", ("ai_languages",)),
        (r"그중 \*\*(\d+)개\*\*는 전담 정적 분석기", ("static_languages",)),
        (r"Docker 이미지에서는 그중 \*\*(\d+)개\*\* 언어의 분석기가 실제로", ("image_languages",)),
        (r"이미지는 solc \*\*([\d. ·]+)\*\* 를 깝니다", ("image_solc",)),
        (r"(?m)^\| \*\*(?:최소|표준|엄격)\*\* \|.*$", ()),
        (r"(\d+)점을 넘지 못합니다", ("no_ai_cap",)),
        (r"정적 분석이 깨끗하면 (\d+)점까지 올라", ("no_ai_cap",)),
        (r"([A-F]) 가 아니라\s+([A-F]) 입니다", ("top_grade", "cap_grade")),
        (r"최고 점수는 ([A-F]),", ("cap_grade",)),
        (r"모든 점수가 ([A-F]) 에서 멈추고", ("cap_grade",)),
        (r"\| \*\*([A-F])\*\* \| (\d+) 이상 \|", ("top_grade", "grade_a_min")),
        (r"\| \*\*B\*\* \| (\d+) – (\d+) \|", ("grade_b_min", "grade_b_max")),
        (r"\| \*\*C\*\* \| (\d+) – (\d+) \|", ("grade_c_min", "grade_c_max")),
        (r"\| \*\*D\*\* \| (\d+) – (\d+) \|", ("grade_d_min", "grade_d_max")),
        (r"\| \*\*F\*\* \| (\d+) 미만 \|", ("grade_f_below",)),
        (r"(\d+) · (\d+) · (\d+)일 동안의 반복 이슈", ("period_short", "period_mid", "period_long")),
        (r"인사이트 페이지는 (\d+) · (\d+) · (\d+)일을", ("period_short", "period_mid", "period_long")),
        (r'"코드 품질 — 정적" : (\d+)', ("quality",)),
        (r'"보안 — 정적" : (\d+)', ("security",)),
        (r'"커밋 메시지 — Claude" : (\d+)', ("commit",)),
        (r'"구현 방향성 — Claude" : (\d+)', ("direction",)),
        (r'"테스트 — Claude" : (\d+)', ("tests",)),
    ),
}

# 두 언어 목록의 머리 — 머리 뒤 첫 코드 조각(`a · b · …`)이 그 무리다.
# Labels of the two language lists; the first code span after each is that group.
_README_LANGUAGE_LISTS = {
    "README.md": {"image": "Analyzed by the Docker image:",
                  "conditional": "Analyzed by the Docker image only for files one of its compilers can build:",
                  "optional": "Only with an analyzer or runtime you install yourself:",
                  "generic": "In the Docker image, seen only by Semgrep's generic rules, so the score is marked "
                             "unreliable:"},
    "README.ko.md": {"image": "Docker 이미지가 분석하는 언어:",
                     "conditional": "Docker 이미지가 컴파일러가 맞는 파일만 분석하는 언어:", "optional": "분석기나 런타임을 직접 깔아야 분석하는 언어:",
                     "generic": "Docker 이미지에서는 Semgrep 범용 규칙만 봐서 점수가 «신뢰 낮음» 으로 표시되는 언어:"},
}


def _visible(text: str) -> str:
    """렌더되는 글 — HTML 주석을 지운다(줄 수는 그대로). 주석 속 옛 목록 · 수치를 재면 보이는 글이 틀려도 초록이다.
    The rendered text: HTML comments removed, line count kept."""
    return re.sub(r"<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.DOTALL)


def readme_language_list(text: str, label: str) -> set[str] | None:
    """`label` 뒤 코드 조각을 `·` 로 나눈 언어 집합 — 머리가 없으면 None(못 재면 red). 같은 머리의 목록이 여럿이면
    모두 같아야 한다 — 다르면 어느 쪽과도 맞지 않는 표식을 돌려 시험이 red 가 된다(첫 사본만 재면 둘째가 늙는다).
    The language set after `label`; None when absent; every copy under the same label must agree."""
    copies = [{part.strip() for part in m.group(1).split("·") if part.strip()}
              for m in re.finditer(re.escape(label) + r"\s*`([^`]+)`", _visible(text))]
    if not copies:
        return None
    if any(copy != copies[0] for copy in copies[1:]):
        return {"(같은 머리의 목록 사본이 서로 다르다)"}
    return copies[0]


def _readme_number_mismatches(text: str, sentences, facts: dict[str, int]) -> list[str]:
    """문장 꼴마다 README 의 수치를 파생값과 견준다. 없는 문장은 건너뛰되, 잰 수치가 하나도 없으면 어긋남이다(못 재면 red).
    Compare each sentence's numbers with the derived facts; absent sentences are skipped, but measuring nothing fails."""
    wrong = []
    measured = 0
    text = _visible(text)
    for pattern, names in sentences:
        # 같은 꼴이 여러 번 나오면 전부 잰다 — 첫 번째만 재면 둘째 사본이 시험 밖에서 늙는다
        # every occurrence is checked; checking only the first lets a second copy rot
        for m in re.finditer(pattern, text):
            for index, name in enumerate(names, start=1):
                measured += isinstance(facts[name], int)
                if m.group(index) != str(facts[name]):
                    wrong.append(f"{name}: README {m.group(index)} ≠ 코드 {facts[name]} ({pattern})")
    return wrong if measured else ["잰 수치 0개 — 계기가 비었다"]


@pytest.mark.parametrize("readme", sorted(_README_NUMBER_SENTENCES))
def test_readme_score_gate_and_language_numbers_are_derived(readme):
    """README 의 점수 배점 · 감점 · AI 대체값 · 상한 · 게이트 기본값 · 언어 수가 코드의 동작과 같다."""
    text = (_ROOT / readme).read_text(encoding="utf-8")
    assert _readme_number_mismatches(text, _README_NUMBER_SENTENCES[readme], _readme_facts()) == []


def _sample(facts: dict) -> str:
    """등록 꼴 몇 개를 지금 값으로 채운 글 — 뒤집기 시험이 README 의 문장에 기대면, 문장을 지울 때 시험이 깨진다.
    A few registered sentences filled with today's values, so the flip tests do not depend on README wording."""
    cap = facts["no_ai_cap"]
    return (f"| **{facts['top_grade']}** | {facts['grade_a_min']} and above |\n"
            f"| **B** | {facts['grade_b_min']} – {facts['grade_b_max']} |\n"
            f"Approves at {facts['approve']} or above, requests changes below {facts['reject']}.\n"
            f"The total tops out at **{cap}**.\nSo no score can exceed {cap}.\nAgain, no score can exceed {cap}.\n"
            f"Without a key a clean static run can reach {cap}.\nTop score is a {facts['cap_grade']}, not more.\n")


def test_the_readme_number_check_catches_a_wrong_value():
    """계기 뒤집기 — 수치 하나를 틀리게 바꾸면 잡는다. 문장을 지우는 것은 어긋남이 아니고, 하나도 못 재면 잡는다.
    Flip: a wrong number is caught; dropping a sentence is not a mismatch; measuring nothing at all is."""
    facts = _readme_facts()
    text = _sample(facts)
    sentences = _README_NUMBER_SENTENCES["README.md"]
    assert _readme_number_mismatches(text, sentences, facts) == []
    wrong_gate = text.replace(f"Approves at {facts['approve']} or above", f"Approves at {facts['approve'] + 1} or above")
    assert any(w.startswith("approve:") for w in _readme_number_mismatches(wrong_gate, sentences, facts))
    no_cap = re.sub(r"tops out at\s+\*\*\d+\*\*", "tops out early", text)
    assert no_cap != text
    assert _readme_number_mismatches(no_cap, sentences, facts) == []
    assert _readme_number_mismatches("nothing to measure here", sentences, facts)
    # 값 없이 자리만 맞는 꼴(프리셋 표 줄)은 잰 것이 아니다 / a pattern that carries no number does not count as measured
    assert _readme_number_mismatches("| **Standard** | Automatic |\n", sentences, facts)
    # 등급 글자만 있는 문장도 수치를 잰 것이 아니다 / a sentence with only a grade letter measures no number
    assert _readme_number_mismatches(f"Top score is a {facts['cap_grade']}, not more.\n", sentences, facts)
    # 둘째 사본만 틀려도 잡는다 / a wrong second copy is caught too
    cap = facts["no_ai_cap"]
    first = text.index(f"no score can exceed {cap}")
    second_wrong = text[:first + 1] + text[first + 1:].replace(f"no score can exceed {cap}", f"no score can exceed {cap - 1}", 1)
    assert any(w.startswith("no_ai_cap:") for w in _readme_number_mismatches(second_wrong, sentences, facts))


@pytest.mark.parametrize("readme", sorted(_README_LANGUAGE_LISTS))
def test_readme_static_language_lists_match_the_analyzers(readme):
    """README 의 두 언어 목록 — 이미지가 분석하는 언어와 선택 분석기를 깔아야 하는 언어 — 가 분석기 집합에서 낸 것과 같다."""
    _readme_facts()
    text = (_ROOT / readme).read_text(encoding="utf-8")
    for group, label in _README_LANGUAGE_LISTS[readme].items():
        # 무리가 비면 README 에도 그 목록이 없어야 한다 / an empty group means the README drops that list
        expected = _STATIC_LANGUAGE_SETS[group] or None
        assert readme_language_list(text, label) == expected, f"{readme} · {label}"


def test_the_language_list_check_catches_a_language_in_the_wrong_group():
    """계기 뒤집기 — 선택 무리의 언어 하나를 이미지 무리로 옮기면 두 무리 모두 어긋나고, 머리가 없으면 None."""
    _readme_facts()
    image, optional = _STATIC_LANGUAGE_SETS["image"], _STATIC_LANGUAGE_SETS["optional"]
    assert image and optional, "두 무리 중 하나가 비었다 — 계기가 비었다"
    moved = sorted(optional)[0]
    labels = _README_LANGUAGE_LISTS["README.md"]
    planted = (f"{labels['image']} `{' · '.join(sorted(image | {moved}))}`\n"
               f"{labels['optional']} `{' · '.join(sorted(optional - {moved}))}`")
    assert readme_language_list(planted, labels["image"]) != image
    assert readme_language_list(planted, labels["optional"]) != optional
    assert readme_language_list("no lists here", labels["image"]) is None
    # 주석 속 옛 목록은 재지 않는다 — 보이는 목록이 틀리면 틀린 값을 읽는다 / a list inside a comment is not read
    hidden = (f"<!-- {labels['image']} `{' · '.join(sorted(image))}` -->\n"
              f"{labels['image']} `{' · '.join(sorted(image | {moved}))}`")
    assert readme_language_list(hidden, labels["image"]) == image | {moved}
    # 같은 머리의 둘째 목록이 낡았으면 첫 목록이 옳아도 어긋난다 / a stale second copy is caught
    stale = (f"{labels['image']} `{' · '.join(sorted(image))}`\n\n"
             f"{labels['image']} `{' · '.join(sorted(image | {moved}))}`")
    assert readme_language_list(stale, labels["image"]) != image
    assert readme_language_list(stale + "\n" + stale, labels["image"]) != image


# 점수가 아닌 것이 분명한 수 — 시간 · 용량의 단위가 붙었거나 제품의 판 번호다. 닫기에서 뺀다. 모르는 꼴은 빼지 않는다(red).
# Numbers that are plainly not scores: a time or size unit, or a product version. Anything unknown stays closed.
_UNRELATED_NUMBER = re.compile(r"(?:Node\.js|PostgreSQL|Python) \d+|\d+[ -](?:seconds?|minutes?|hours?|days?|[KMG]B)\b"
                               r"|\d+(?:초|분|시간)(?:간|동안|마다|쯤|에|을|입니다|이다|이며|이고)?(?=[\s.,)·]|$)|\d+ ?[KMG]B"
                               # «85일 경우» 의 «일» 은 날이 아니다 — 날짜로만 쓰는 말이 붙은 것만 뺀다
                               # a bare "일" is also the copula; only day-specific endings are exempt
                               r"|\d+일(?:간|마다|쯤|에|을|입니다|이다|이며|이고| (?:동안|이내|뒤|안)에?)(?=[\s.,)·]|$)"
                               # 바로 문장이 끝나거나 닫히면 날이다 / a bare "일" before punctuation is a day count
                               r"|\d+일(?=[.,)·]|$)")
# 이보다 작은 수(감점 3 · 1 · 7 · 2)는 «2단계» 같은 글에도 흔해 닫기에서 뺀다 — 그 수는 등록 문장으로만 잰다.
# Smaller numbers are common in unrelated prose; they are measured only through the registered sentences.
_CLOSURE_FLOOR = 10


def unregistered_numbers(text: str, sentences, facts: dict[str, int]) -> list[str]:
    """README 에 파생 수치(10 이상)가 등록 문장 밖에 나온 곳 — 그 문장은 상수가 바뀌어도 아무도 고치지 않는다.
    Places a derived number (10 or more) appears outside every registered sentence."""
    text = _visible(text)
    spans = [m.span() for pattern, _ in sentences for m in re.finditer(pattern, text)]
    spans += [m.span() for m in _UNRELATED_NUMBER.finditer(text)]
    found = []
    for value in sorted({v for v in facts.values() if isinstance(v, int) and v >= _CLOSURE_FLOOR}):
        # 소수(3.12 · .5)와 백분율만 뺀다 — 문장 끝 마침표(«89.») 는 수의 일부가 아니다
        # skip decimals and percentages only; a sentence-final period is not part of the number
        for m in re.finditer(rf"(?<!\d)(?<!\d\.){value}(?!\d|\.\d|%)", text):
            if not any(start <= m.start() < end for start, end in spans):
                found.append(f"{value} — {text.count(chr(10), 0, m.start()) + 1}행")
    return found


@pytest.mark.parametrize("readme", sorted(_README_NUMBER_SENTENCES))
def test_every_derived_number_in_a_readme_sits_in_a_registered_sentence(readme):
    """닫기 — 파생 수치가 나오는 문장은 모두 등록돼 있어, 상수가 바뀌면 그 문장도 시험이 짚는다.
    red 면 점수 문장은 `_README_NUMBER_SENTENCES` 에, 점수가 아닌 수는 `_UNRELATED_NUMBER` 에 더한다.
    Closure: if this is red, register the sentence, or add the unit to `_UNRELATED_NUMBER` if it is not a score."""
    text = (_ROOT / readme).read_text(encoding="utf-8")
    facts = _readme_facts()
    assert any(isinstance(v, int) and v >= _CLOSURE_FLOOR for v in facts.values())
    assert unregistered_numbers(text, _README_NUMBER_SENTENCES[readme], facts) == []


# witness-corpus: 점수가 아닌데 제외 목록이 모르는 수 — 빠뜨리면 조용히 지나가지 않고 막는 쪽으로 틀려야 한다
# Non-score numbers the exemption does not know: a gap in it must fail closed, not pass silently.
_UNKNOWN_UNITS = ("Up to 20 requests run at once.", "Port 90 must be open.", "Redis 15 also works.", "동시에 20개까지 돕니다.")
# 점수 낱말 없이 상한을 말하는 문장 / sentences that state the cap without any scoring word
_WORDLESS_SCORES = ("The best you can get is {cap}.", "Nothing goes past {cap}!", "아무리 잘해도 {cap}까지입니다.",
                    "최고 {cap} 분석 결과", "상한은 {cap}초과가 안 됩니다.", "점수가 {cap}일 때 멈춥니다.",
                    "점수가 {cap}일 경우 멈춥니다.", "{cap}일 수 있습니다.", "가장 높은 값은 {cap}일 것입니다.")


@pytest.mark.parametrize("sentence", _UNKNOWN_UNITS + _WORDLESS_SCORES)
def test_the_closure_fails_closed_on_numbers_it_does_not_know(sentence):
    """모르는 수는 막는다 — 점수 낱말이 있는지로 고르면 낱말 없는 점수 문장을 조용히 놓친다."""
    facts = _readme_facts()
    planted = sentence.format(cap=facts["no_ai_cap"])
    assert unregistered_numbers(planted, _README_NUMBER_SENTENCES["README.md"], facts), planted


def test_the_closure_catches_an_unregistered_sentence():
    """계기 뒤집기 — 등록하지 않은 꼴로 상한을 다시 말하면 잡고, 무관한 같은 숫자는 놔둔다.
    Flip: an unregistered sentence repeating the cap is caught; unrelated digits are not."""
    facts = _readme_facts()
    sentences = _README_NUMBER_SENTENCES["README.md"]
    text = _sample(facts)
    cap = facts["no_ai_cap"]
    assert unregistered_numbers(text, sentences, facts) == []
    assert unregistered_numbers(text + f"\nScores top out near {cap} here.\n", sentences, facts)
    assert unregistered_numbers(text + f"\nWithout a key, the best possible score is {cap}.\n", sentences, facts)
    assert unregistered_numbers(text + f"\nThe default approve threshold is {facts['approve']}.\n", sentences, facts)
    assert unregistered_numbers(text + f"\nPython 3.{cap} and {cap}% are not scores.\n", sentences, facts) == []
    assert unregistered_numbers(text + "\nNeeds Node.js 75 or later.\n", sentences, facts) == []
    # 시간 · 용량 · 판 번호는 막지 않는다 / times, sizes and versions pass
    for unrelated in ("The CI wait is about 20 minutes.", "Sessions expire after 30 days.",
                      "Allow 15 seconds for startup.", "Requires PostgreSQL 15 or later."):
        assert unregistered_numbers(f"{text}\n{unrelated}\n", sentences, facts) == [], unrelated
    ko_sentences = _README_NUMBER_SENTENCES["README.ko.md"]
    assert unregistered_numbers(f"최고 {cap}점입니다.\n", ko_sentences, facts)
    for phrase in ("보관 기간은 30일.", "기간(30일)", "30일 뒤에 만료된다", "30일 이내에 답한다", "기간은 30일입니다",
                   "최대 75분입니다", "약 75분이다", "75분이며", "45초이고"):
        assert unregistered_numbers(phrase, (), {"a": 30, "b": 75, "c": 45}) == [], phrase
    assert unregistered_numbers("세션은 30일 뒤 만료되고, CI 는 20분쯤 걸리며, 기동은 15초에 끝난다. 최근 90일간 · 30일마다 · 12시간.\n",
                                ko_sentences, facts) == []
    # 상한이 바뀌면 «깨끗하면 N점까지» 문장도 어긋남으로 짚힌다 / a changed cap flags that sentence too
    moved = dict(facts, no_ai_cap=cap - 1)
    assert any("can reach" in w for w in _readme_number_mismatches(text, sentences, moved))
    # 등급 표의 위 경계 하나만 틀려도 잡는다 / a wrong upper bound in the grade table is caught
    b_row = f"| **B** | {facts['grade_b_min']} – {facts['grade_b_max']} |"
    wrong = text.replace(b_row, f"| **B** | {facts['grade_b_min']} – {facts['grade_b_max'] - 1} |")
    assert wrong != text
    assert any(w.startswith("grade_b_max:") for w in _readme_number_mismatches(wrong, sentences, facts))


def test_warning_deductions_can_drain_the_whole_code_quality_part():
    """README 는 warning 감점에 상한을 적지 않는다 — warning 만으로 코드 품질 점수가 0 까지 내려가야 그 문장이 참이다.
    The README states no cap on warning deductions; warnings alone must be able to drain the code-quality part."""
    from src.analyzer.io.static import StaticAnalysisResult  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
    from src.analyzer.pure.registry import AnalysisIssue, Category, Severity  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
    from src.scorer.calculator import calculate_score  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    warning = AnalysisIssue(tool="t", severity=Severity.WARNING, message="m", category=Category.CODE_QUALITY)
    drained = calculate_score([StaticAnalysisResult(filename="a.py", issues=[warning] * 500)])
    assert calculate_score([]).code_quality_score > 0
    assert drained.code_quality_score == 0


def test_gate_defaults_agree_between_the_table_and_a_repository_without_settings():
    """README 의 게이트 기본값은 하나다 — 저장 모델 기본값과 설정 행이 없는 저장소가 쓰는 기본값이 같아야 참이다.
    The README gives one set of gate defaults; the column defaults and the no-row defaults must agree."""
    from src.config_manager.manager import RepoConfigData  # noqa: PLC0415  # pylint: disable=import-outside-toplevel
    from src.models.repo_config import RepoConfig  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    no_row = RepoConfigData(repo_full_name="demo/app")
    columns = RepoConfig.__table__.c
    names = ("approve_threshold", "reject_threshold", "merge_threshold")
    assert {n: getattr(no_row, n) for n in names} == {n: columns[n].default.arg for n in names}


# 게이트 «민감 경로» 줄 — README 별 (그 줄을 찾는 글, 보류하지 않는 이름 목록의 머리)
# The gate's sensitive-path row per README: (text that finds the row, label of the not-held list)
_SENSITIVE_ROW = {
    "README.md": ("**sensitive paths**", "Not held:"),
    "README.ko.md": ("**민감한 경로**", "보류하지 않는 것:"),
}


# `*` 가 대신하는 글자 — 파일 이름에 흔한 글자(영숫자 · `.` · `-` · `_`), 빈 것 포함. 다른 글자(`+` · 공백)는 범위 밖.
# What a star stands for in the row: a run of letters, digits, `.`, `-` or `_`, possibly empty.
_STAR_FILLS = ("", "-dev", "a.b", "_x")


def _sample_paths(span: str) -> tuple[list[str], list[str]]:
    """README 표기 하나를 (그 표기에 드는 이름들, 표기 밖 이름들) 로 — 견본을 여럿 넣어야 표기가 가드보다 넓은지 ·
    좁은지가 드러난다. 표기: 앞 `/` = 저장소 루트에서만(없으면 어느 깊이에서나), 끝 `/` = 그 아래 전부, `X*.ext` = X 로
    시작하고 글자로만 된 확장자 하나로 끝남(사이에 점이 와도 됨), `X.ext` = 정확히 X 에 그 확장자 하나, 그 밖의 `*` =
    `_STAR_FILLS` 의 글자. 표기 밖 이름은 앞에 글자를 붙인 이름 · 뒤에 글자를 붙인 이름 · 확장자 꼴이 다른 이름이다.
    Members of a README notation and the near-misses the notation excludes."""
    if span.startswith("/") and span.endswith("/"):
        base = span[1:]
        return [base + "ci.yml", base + "a/b.txt"], ["pkg/" + base + "ci.yml", "x" + base + "ci.yml"]
    if span.endswith("/"):
        return ([span + "sample.py", "pkg/" + span + "a/b.txt"],
                ["x" + span + "notes", span[:-1] + "x/notes"])
    if span.endswith("*.ext"):
        stem = span[:-len("*.ext")]
        return ([stem + ".py", stem + "s.py", stem + "-dev.ts", stem + ".service.ts", "pkg/" + stem + "_x.md"],
                [stem, stem + ".py3", "x" + stem + ".py"])
    if span.endswith(".ext"):
        stem = span[:-len(".ext")]
        return ([stem + ".py", stem + ".ts", "pkg/" + stem + ".js"],
                [stem, stem + ".service.ts", stem + ".py3", "x" + stem + ".py"])
    if "*" in span:
        # 별표가 이름 줄기를 통째로 비우는 꼴(`providers/.py`)은 파일 이름이 아니다 / an empty stem is not a name
        members = [span.replace("*", fill) for fill in _STAR_FILLS
                   if not (fill == "" and span.split("/")[-1].startswith("*."))]
        return members + ["pkg/" + members[0]], ["x" + members[0], members[0] + "x"]
    return [span, "pkg/" + span], ["x" + span, span + "x"]


def sensitive_row_mismatches(text: str, row_key: str, unheld_label: str) -> list[str]:
    """줄의 코드 조각 이름 — 머리 앞은 가드가 보류해야 하고, 머리 뒤는 보류하지 않아야 한다(못 찾으면 red).
    Names before the label must be held by the gate; names after it must not be."""
    from src.gate.sensitive_paths import sensitive_paths_in  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    rows = [line for line in _visible(text).splitlines() if row_key in line and line.startswith("|")]
    if len(rows) != 1 or unheld_label not in rows[0]:
        return [f"줄을 못 찾음: {row_key} · {unheld_label}"]
    held_part, _, unheld_part = rows[0].partition(unheld_label)
    held = re.findall(r"`([^`]+)`", held_part)
    unheld = re.findall(r"`([^`]+)`", unheld_part)
    if not held or not unheld:
        return ["이름 조각이 비었다 — 계기가 비었다"]
    wrong = []
    for span in held:
        members, near_misses = _sample_paths(span)
        wrong += [f"보류 안 됨: {span} → {m}" for m in members if not sensitive_paths_in([m])]
        # 줄은 대소문자를 가리지 않는다고 적는다 / the row says names match in any letter case
        wrong += [f"대문자면 보류 안 됨: {span} → {m.upper()}" for m in members if not sensitive_paths_in([m.upper()])]
        wrong += [f"표기 밖인데 보류됨: {span} → {m}" for m in near_misses if sensitive_paths_in([m])]
    for span in unheld:
        wrong += [f"실제로는 보류됨: {span} → {m}" for m in _sample_paths(span)[0] if sensitive_paths_in([m])]
    return wrong


@pytest.mark.parametrize("readme", sorted(_SENSITIVE_ROW))
def test_the_sensitive_path_row_names_only_what_the_gate_holds(readme):
    """README 의 민감 경로 줄이 적은 이름은 가드가 실제로 보류하고, «보류하지 않는 것» 은 실제로 보류하지 않는다.
    The names the README lists as held are held, and the ones it lists as not held are not."""
    text = (_ROOT / readme).read_text(encoding="utf-8")
    assert sensitive_row_mismatches(text, *_SENSITIVE_ROW[readme]) == []


def test_the_sensitive_row_check_flips():
    """뒤집기 — 보류되지 않는 이름을 보류 쪽에 적거나, 보류되는 이름을 «보류하지 않는 것» 에 적으면 잡는다.
    Flip: an unheld name listed as held, or a held name listed as not held, is caught."""
    row = "| x **sensitive paths** | `requirements*.txt`, `auth/` Not held: `go.mod` |"
    assert sensitive_row_mismatches(row, "**sensitive paths**", "Not held:") == []
    assert sensitive_row_mismatches(row.replace("`auth/`", "`go.sum`"), "**sensitive paths**", "Not held:")
    assert sensitive_row_mismatches(row.replace("`go.mod`", "`Dockerfile`"), "**sensitive paths**", "Not held:")
    assert sensitive_row_mismatches("no row", "**sensitive paths**", "Not held:")


def test_the_grade_letters_flip():
    """뒤집기 — 상한의 등급 글자를 틀리게 적으면 잡는다 / a wrong grade letter for the cap is caught."""
    facts = _readme_facts()
    text = _sample(facts)
    wrong = text.replace(f"Top score is a {facts['cap_grade']},", "Top score is a C,")
    assert wrong != text
    assert any(w.startswith("cap_grade:") for w in _readme_number_mismatches(wrong, _README_NUMBER_SENTENCES["README.md"], facts))
    # 등급 글자 문장 안의 숫자도 잰다 — 같은 꼴의 문장을 새로 쓰고 틀린 상한을 적으면, 숫자를 면제한 꼴은 그 구간을
    # 닫기에서도 빼 버려 아무도 잡지 않는다(기존 문장의 숫자는 다른 등록 꼴이 겹쳐 잰다)
    # A new sentence of the same shape with a wrong cap: exempting its number would hide it from every check.
    planted = (text + f"\nA run with no AI key gets **{facts['no_ai_cap'] - 5}**: a {facts['cap_grade']}, "
               f"never an {facts['top_grade']}.\n")
    assert any(w.startswith("no_ai_cap:") for w in _readme_number_mismatches(planted, _README_NUMBER_SENTENCES["README.md"], facts))
    # 맨 위에 등급이 하나 더 생기면 «A 90 and above» 의 «and above» 가 거짓이 된다 / a new top grade breaks «and above»
    topped = dict(facts, top_grade="S")
    for readme, row in (("README.md", "| **A** | 90 and above |"), ("README.ko.md", "| **A** | 90 이상 |")):
        assert any(w.startswith("top_grade:")
                   for w in _readme_number_mismatches(row, _README_NUMBER_SENTENCES[readme], topped)), readme


def test_the_image_simulation_needs_the_runtime_an_analyzer_runs_on():
    """뒤집기 — 계기가 «조달 목록 소속» 이 아니라 «켜짐» 을 본다. 지금 이미지에서 kotlin 은 범용뿐이고, 흉내에 java 를
    더하면 이미지 언어로 돌아온다. solc 판을 비우면 solidity 가 빠진다.
    Flip: kotlin is generic-only in the image but returns once java is added; solidity leaves without a compiler."""
    _readme_facts()
    inputs = dict(_LANGUAGE_INPUTS)
    assert "kotlin" not in _STATIC_LANGUAGE_SETS["image"]
    assert "kotlin" in _STATIC_LANGUAGE_SETS["generic"]

    def image_with(binaries, solc, contents=None):
        return _languages_enabled_in(inputs["dedicated"], inputs["languages"], inputs["names"], inputs["context"],
                                     binaries, solc, contents)

    assert "kotlin" in image_with(inputs["binaries"] | {"java"}, inputs["solc"])
    assert "solidity" not in image_with(inputs["binaries"], [])
    # Solidity 는 파일 내용(pragma)이 켜짐을 가른다 — 이미지에 없는 판을 요구하는 계약에는 분석기가 없다
    # Solidity: the pragma decides; a contract asking for a compiler the image lacks gets no analyzer
    assert "solidity" in _STATIC_LANGUAGE_SETS["conditional"]
    assert "solidity" not in _STATIC_LANGUAGE_SETS["image"]
    assert "solidity" in image_with(inputs["binaries"], inputs["solc"])
    assert "solidity" not in image_with(inputs["binaries"], inputs["solc"], inputs["probes"])
    caret = {"solidity": "pragma solidity ^0.8.0;\n"}
    assert "solidity" in image_with(inputs["binaries"], ["0.8.20"], caret)
    assert "solidity" not in image_with(inputs["binaries"], ["0.4.26"], caret)


def uncovered_sensitive_patterns(text: str, row_key: str, unheld_label: str) -> list[str]:
    """가드의 패턴 중 README 줄의 «보류함» 이름 어느 것으로도 걸리지 않는 것 — 줄이 가드가 보류하는 부류를 빼먹은 곳.
    The guard's patterns that no name the README lists as held would trigger."""
    from src.gate.sensitive_paths import _SENSITIVE_PATTERNS  # noqa: PLC0415  # pylint: disable=import-outside-toplevel,protected-access

    rows = [line for line in _visible(text).splitlines() if row_key in line and line.startswith("|")]
    if len(rows) != 1 or unheld_label not in rows[0]:
        return [f"줄을 못 찾음: {row_key} · {unheld_label}"]
    samples = [member for span in re.findall(r"`([^`]+)`", rows[0].partition(unheld_label)[0])
               for member in _sample_paths(span)[0]]
    assert _SENSITIVE_PATTERNS and samples, "패턴이나 이름이 비었다 — 계기가 비었다"
    return [variant for p in _SENSITIVE_PATTERNS for variant in _pattern_variants(p.pattern)
            if not any(re.search(variant, sample, re.IGNORECASE) for sample in samples)]


def _pattern_variants(pattern: str) -> list[str]:
    """정규식을 갈래 하나씩 남긴 정규식들로 펼친다 — 대안 묶음 `(a|b)`, 선택 묶음 `(-lock)?`, 선택 글자 `s?` 를 모두.
    줄에서 갈래 하나(`jwt` · `migration/` · `package-lock.json`)가 빠져도 형제 갈래의 이름이 정규식을 걸어 주는 바람에
    가려지지 않게 한다. `(^|/)` 같은 앵커 묶음은 펼치지 않는다.
    Expand alternations, optional groups and optional letters, one branch per pattern."""
    expansions = (
        (r"\(([\w-]+)\)\?", lambda m: (m.group(1), "")),
        (r"\(([\w?-]+(?:\|[\w?-]+)+)\)", lambda m: tuple(m.group(1).split("|"))),
        (r"([A-Za-z])\?", lambda m: (m.group(1), "")),
    )
    for finder, branches in expansions:
        match = re.search(finder, pattern)
        if match:
            return [variant for branch in branches(match)
                    for variant in _pattern_variants(pattern[:match.start()] + branch + pattern[match.end():])]
    return [pattern]


@pytest.mark.parametrize("readme", sorted(_SENSITIVE_ROW))
def test_the_sensitive_path_row_covers_every_pattern_the_gate_holds(readme):
    """닫기 — 가드가 보류하는 패턴마다 README 줄에 그 패턴에 걸리는 이름이 있다. «SCAManager 자체 파일» 처럼 뭉뚱그리면
    고객 리포의 `models/user.py` 가 보류되는 것을 읽는 사람이 예측할 수 없다.
    Closure: every pattern the gate holds has a name in the README row that triggers it."""
    text = (_ROOT / readme).read_text(encoding="utf-8")
    assert uncovered_sensitive_patterns(text, *_SENSITIVE_ROW[readme]) == []


def test_the_sensitive_pattern_closure_flips():
    """뒤집기 — 줄에서 이름 하나를 빼면 그 이름만 걸던 패턴이 드러난다 / dropping a name exposes its pattern."""
    text = (_ROOT / "README.md").read_text(encoding="utf-8")
    dropped = text.replace("`alembic.ini`, ", "")
    assert dropped != text
    assert any("alembic" in pattern and "ini" in pattern
               for pattern in uncovered_sensitive_patterns(dropped, *_SENSITIVE_ROW["README.md"]))


def _settings_presets() -> dict[str, dict]:
    """설정 화면의 프리셋 — `src/templates/settings.html` 의 `var PRESETS` 객체를 읽는다(값: 참 · 거짓 · 정수 · 글자).
    The presets the settings page applies, read from its `var PRESETS` object."""
    html = (_ROOT / "src" / "templates" / "settings.html").read_text(encoding="utf-8")
    block = re.search(r"var PRESETS = \{(.*?)\n\s*\};", html, re.DOTALL)
    assert block, "설정 화면에서 PRESETS 를 못 찾았다 — 계기가 비었다"
    presets: dict[str, dict] = {}
    for name, body in re.findall(r"(\w+): \{([^}]*)\}", block.group(1)):
        values: dict = {}
        for key, raw in re.findall(r"(\w+): ([^,\n]+),", body):
            raw = raw.strip()
            values[key] = (raw == "true") if raw in ("true", "false") else int(raw) if raw.isdigit() else raw.strip("'\"")
        presets[name] = values
    return presets


# 프리셋 표의 낱말 — README 별 / the preset table's words per README
_PRESET_WORDS = {
    "README.md": {"names": {"minimal": "Minimal", "standard": "Standard", "strict": "Strict"},
                  "mode": {"disabled": "Off", "auto": "Automatic"}, True: "On", False: "Off"},
    "README.ko.md": {"names": {"minimal": "최소", "standard": "표준", "strict": "엄격"},
                     "mode": {"disabled": "끔", "auto": "자동"}, True: "켬", False: "끔"},
}


# 프리셋이 채우는 키 — 표의 칸과 같은 집합 / the keys a preset fills, one per table column
_PRESET_KEYS = {"approve_mode", "auto_merge", "approve_threshold", "reject_threshold", "merge_threshold",
                "pr_review_comment", "commit_comment", "create_issue", "railway_deploy_alerts"}


def preset_row_mismatches(text: str, words: dict, presets: dict[str, dict]) -> list[str]:
    """프리셋 줄마다 칸(승인 · 자동 머지 · 기준 셋 · PR 코멘트 · 커밋 코멘트 · GitHub 이슈 · Railway 빌드 알림)을 설정 화면의
    값과 견준다. 줄이 없거나 둘이면 어긋남이다(못 재면 red).
    Compare each preset row's cells with what the settings page applies."""
    wrong = []
    for key, preset in presets.items():
        if set(preset) != _PRESET_KEYS:
            # 표가 모르는 칸이 생기면 «프리셋은 이 스위치와 기준만 바꾼다» 가 거짓이 된다
            wrong.append(f"{key}: 설정 화면의 키 {sorted(set(preset) ^ _PRESET_KEYS)} 가 표와 다르다")
        name = words["names"][key]
        rows = [line for line in _visible(text).splitlines() if line.startswith(f"| **{name}** |")]
        if len(rows) != 1:
            wrong.append(f"{name}: 줄 {len(rows)}개")
            continue
        cells = [cell.strip() for cell in rows[0].strip().strip("|").split("|")][1:]
        expected = [
            words["mode"][preset["approve_mode"]], words[preset["auto_merge"]],
            f"{preset['approve_threshold']} · {preset['reject_threshold']} · {preset['merge_threshold']}",
            words[preset["pr_review_comment"]], words[preset["commit_comment"]], words[preset["create_issue"]],
            words[preset["railway_deploy_alerts"]],
        ]
        if cells != expected:
            wrong.append(f"{name}: README {cells} ≠ 설정 화면 {expected}")
    return wrong


@pytest.mark.parametrize("readme", sorted(_PRESET_WORDS))
def test_the_preset_table_matches_the_settings_page(readme):
    """README 프리셋 표의 칸은 설정 화면이 그 프리셋으로 채우는 값과 같다 — «균형 잡힌 기본값» 같은 요약은 자동 승인이
    켜지는지 알려 주지 않는다.
    Every cell of the preset table equals what the settings page applies for that preset."""
    presets = _settings_presets()
    assert set(presets) == set(_PRESET_WORDS[readme]["names"])
    text = (_ROOT / readme).read_text(encoding="utf-8")
    assert preset_row_mismatches(text, _PRESET_WORDS[readme], presets) == []


def test_the_preset_check_flips():
    """뒤집기 — 표준 프리셋의 승인 칸을 «끔» 으로 적거나, 설정 화면이 자동 머지를 켜면 잡는다.
    Flip: a wrong approval cell, or a settings page that changes a preset, is caught."""
    presets = _settings_presets()
    words = _PRESET_WORDS["README.md"]
    text = (_ROOT / "README.md").read_text(encoding="utf-8")
    assert preset_row_mismatches(text, words, presets) == []
    wrong = text.replace("| **Standard** | Automatic |", "| **Standard** | Off |")
    assert wrong != text
    assert preset_row_mismatches(wrong, words, presets)
    changed = {key: dict(value) for key, value in presets.items()}
    changed["standard"]["auto_merge"] = True
    assert preset_row_mismatches(text, words, changed)
    grown = {key: dict(value) for key, value in presets.items()}
    grown["minimal"]["ai_review_enabled"] = False
    assert preset_row_mismatches(text, words, grown)


def test_the_sensitive_notation_flips():
    """뒤집기 — 표기가 가드보다 넓거나(`crypto.*` 로 적어 `crypto.service.ts` 까지 보류한다고 알림) 대안 하나가
    줄에서 빠지면(`jwt*.ext`) 잡는다. «보류하지 않는 것» 에 확장자 없는 이름을 두면 그것도 실제와 견준다.
    Flip: a notation wider than the guard, or a missing alternative, is caught."""
    text = (_ROOT / "README.md").read_text(encoding="utf-8")
    key, label = _SENSITIVE_ROW["README.md"]
    assert sensitive_row_mismatches(text, key, label) == []
    assert uncovered_sensitive_patterns(text, key, label) == []
    wider = text.replace("`crypto.ext`", "`crypto*.ext`")
    assert wider != text
    assert any("crypto" in w for w in sensitive_row_mismatches(wider, key, label))
    # 표기가 가드보다 좁은 꼴 — `secrets.ext`(확장자 하나)라 적어도 `secrets.service.ts` 는 접두 규칙으로 보류된다
    # a notation narrower than the guard: `secrets.service.ts` is held through the prefix rule
    narrower = text.replace("`crypto.ext`", "`crypto.ext`, `secrets.ext`")
    assert narrower != text
    assert any("표기 밖인데 보류됨" in w for w in sensitive_row_mismatches(narrower, key, label))
    # 선택 글자 · 선택 묶음 갈래도 하나씩 / optional letters and groups are branches too
    for dropped in ("`migration/`, ", "`package-lock.json`, "):
        without = text.replace(dropped, "")
        assert without != text, dropped
        assert uncovered_sensitive_patterns(without, key, label), dropped
    # 루트에서만 잡는 폴더를 «어느 깊이에서나» 로 적으면 / a root-only folder written as any-depth
    any_depth = text.replace("`/.github/workflows/`", "`.github/workflows/`")
    assert any_depth != text
    assert any(".github" in w for w in sensitive_row_mismatches(any_depth, key, label))
    no_jwt = text.replace("`jwt*.ext`, ", "")
    assert no_jwt != text
    assert any("jwt" in pattern for pattern in uncovered_sensitive_patterns(no_jwt, key, label))
    held_as_unheld = text.replace("Not held: `crypto.service.ts`", "Not held: `crypto.ts`")
    assert held_as_unheld != text
    assert sensitive_row_mismatches(held_as_unheld, key, label)


def test_the_solc_reader_takes_every_version():
    """한 명령에 판 여럿을 적으면 모두 읽는다 — 첫 판만 읽으면 «0.8.20 하나만» 이 거짓이 돼도 초록이다.
    Several versions in one install command are all read."""
    assert _solc_versions("RUN solc-select install 0.8.20 0.8.24 \\\n && solc-select use 0.8.20\n") == ["0.8.20", "0.8.24"]
    assert _solc_versions("RUN solc-select install 0.8.20\nRUN solc-select install 0.7.6\n") == ["0.8.20", "0.7.6"]
    assert _solc_versions("RUN pip install slither-analyzer\n") == []


def test_the_prefix_notation_catches_a_guard_that_matches_mid_name():
    """뒤집기 — `auth*.ext` 는 auth 로 «시작» 하는 이름이다. 가드가 이름 가운데의 토큰까지 잡게 바뀌면, «보류하지 않는 것»
    에 그런 이름이 없어도 표기 밖 견본(`xauth.py`)이 잡는다.
    Flip: a guard that matches the token mid-name is caught by the near-miss alone."""
    from src.gate import sensitive_paths  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

    original = (_ROOT / "README.md").read_text(encoding="utf-8")
    text = original.replace(", `my_secrets.py`", "")
    assert text != original
    key, label = _SENSITIVE_ROW["README.md"]
    assert sensitive_row_mismatches(text, key, label) == []
    mid_name = tuple(re.compile(p.pattern.replace("(^|/)(auth|", "(^|/)[^/]*(auth|"), re.IGNORECASE)
                     for p in sensitive_paths._SENSITIVE_PATTERNS)  # pylint: disable=protected-access
    assert any("[^/]*(auth|" in p.pattern for p in mid_name)
    with mock.patch.object(sensitive_paths, "_SENSITIVE_PATTERNS", mid_name):
        wrong = sensitive_row_mismatches(text, key, label)
    assert any(w.startswith("표기 밖인데 보류됨: auth*.ext") for w in wrong)


# README 가 «컴파일러가 맞지 않는 계약에는 분석기가 하나도 없다» 고 말하는 문장 — 범용 분석기도 그 언어를 보지 않아야 참이다
# The sentence saying a contract the image's compiler cannot build gets no analyzer at all, generic scanner included.
_NO_ANALYZER_SENTENCES = {"README.md": "gets no analyzer at all", "README.ko.md": "분석기가 하나도 돌지 않고"}


def conditional_languages_with_a_fallback(generic_analyzers=None) -> set[str]:
    """«컴파일러가 맞는 파일만» 목록의 언어 중, 맞지 않는 파일(탐침)에도 켜지는 분석기 — 전담이든 범용이든 — 가 있는 언어.
    비어 있어야 README 의 «분석기가 하나도 없다» 가 참이다.
    Conditional languages that still get some analyzer, dedicated or generic, for a file the compiler cannot build."""
    _readme_facts()
    inputs = _LANGUAGE_INPUTS
    analyzers = list(inputs["dedicated"]) + list(inputs["generic"] if generic_analyzers is None else generic_analyzers)
    conditional = _STATIC_LANGUAGE_SETS["conditional"]
    assert conditional, "«컴파일러가 맞는 파일만» 언어가 비었다 — 계기가 비었다"
    return _languages_enabled_in(analyzers, conditional, inputs["names"], inputs["context"],
                                 inputs["binaries"], inputs["solc"], inputs["probes"])


@pytest.mark.parametrize("readme", sorted(_NO_ANALYZER_SENTENCES))
def test_a_contract_the_image_cannot_compile_gets_no_analyzer(readme):
    """README 가 «분석기가 하나도 없다» 고 말하면, 범용 분석기(Semgrep)도 그 언어를 받지 않아야 한다 — 범용 규칙이
    Solidity 를 보게 되면 그 문장은 거짓이지만 네 언어 목록은 그대로라 아무도 잡지 않는다.
    If the README says such a contract gets no analyzer at all, no analyzer, generic included, may take it."""
    text = _visible((_ROOT / readme).read_text(encoding="utf-8"))
    if _NO_ANALYZER_SENTENCES[readme] not in text:
        pytest.skip("README 에 그 문장이 없다 — 잴 것이 없다")
    assert conditional_languages_with_a_fallback() == set()


def test_the_no_analyzer_check_flips():
    """뒤집기 — 범용 분석기가 solidity 를 받게 바꾸면 잡는다. import 한 클래스가 아니라 레지스트리가 쥔 인스턴스를
    바꾼다 — 다른 시험이 분석기 모듈을 다시 불러오면 그 클래스는 레지스트리 인스턴스의 클래스와 다른 객체다.
    Flip: a generic analyzer taking solidity is caught (patch the registry's instances, not a re-importable class)."""
    assert conditional_languages_with_a_fallback() == set()
    scanners = [a for a in _LANGUAGE_INPUTS["generic"] if hasattr(a, "SUPPORTED_LANGUAGES")]
    assert scanners, "범용 분석기를 못 찾았다 — 계기가 비었다"
    with contextlib.ExitStack() as stack:
        for scanner in scanners:
            stack.enter_context(mock.patch.object(scanner, "SUPPORTED_LANGUAGES",
                                                  scanner.SUPPORTED_LANGUAGES | {"solidity"}, create=True))
        assert "solidity" in conditional_languages_with_a_fallback()
