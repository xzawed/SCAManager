"""repo-integrity 체커 스크립트 회귀 가드 — check_docs_sync.

현재 repo 에서 통과(pre-commit 이 현 상태를 막지 않음) + 합성 위반 적발(실제 drift 차단)을
양방향 고정한다. 축 = pylint 값(`test_lint_badge_truth.py`).
의존성 판 · 테스트 수는 이 체커가 보지 않는다 — 문서에 적지 않는다(원천 = 실행 결과 · `e2e/EXPECTED_COUNT`).
"""
import re
import sys
from pathlib import Path

# 스크립트 임포트 경로 설정 / Script import path setup (기존 test_extract_design_tokens 패턴)
_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_ROOT / "scripts"))

import check_docs_sync  # noqa: E402


def test_docs_sync_main_passes_on_this_tree():
    """🔴 테스트 수 사본이 없는 트리에서 통과한다 — 이 체커는 테스트 수를 읽지 않는다.

    STATE · README 의 수치 줄을 찾던 판은 그 줄이 없으면 fail-closed 로 red 였다.
    """
    assert check_docs_sync.main() == 0


def test_docs_sync_main_fails_when_only_lint_axis_fails(monkeypatch, capsys):
    """집계 배선 — pylint 축 하나만 실패해도 exit 1 이다(위 핀 축 시험의 짝)."""
    monkeypatch.setattr(
        check_docs_sync, "check_lint_badge", lambda _root: (False, ["❌ pylint 축 실패"])
    )
    assert check_docs_sync.main() == 1
    assert "pylint 축 실패" in capsys.readouterr().out


def test_precommit_hook_watches_every_file_the_check_reads():
    """🔴 배선 — pre-commit `files` 패턴이 스크립트가 읽는 파일 전건을 덮는가.

    좁은 패턴은 훅을 **조용히 안 돌게** 한다. 산문 대조가 아니라
    실제 `files` 정규식을 뽑아 각 입력 경로에 매칭시킨다.
    """
    config = (_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    block = config.split("- id: check-docs-sync", 1)[1]
    pattern = re.search(r'^\s*files:\s*"(.+)"\s*$', block, re.MULTILINE).group(1)
    compiled = re.compile(pattern.replace("\\\\", "\\"))
    for path in ("docs/STATE.md", "README.md", "README.ko.md"):
        assert compiled.match(path), f"pre-commit files 패턴이 {path} 를 놓친다"


def test_the_readme_badges_carry_no_dependency_version():
    """🔴 배지가 판을 복사하면 Dependabot PR 마다 사람이 손 커밋을 붙여야 했다 — 판은 `requirements.txt` 만 갖는다."""
    for name in ("README.md", "README.ko.md"):
        text = (_ROOT / name).read_text(encoding="utf-8")
        labels = re.findall(r"img\.shields\.io/badge/FastAPI-([^?\s)\"]*)\?", text)
        assert labels == ["009688"], f"{name}: {labels}"
