"""훅 시험 공통 — 스모크 훅의 차례 표시를 시험마다 따로 둔다.
Shared by hook tests: each test gets its own smoke-hook state folder."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / ".claude" / "hooks"))

import posttool_pytest_smoke as smoke  # noqa: E402


@pytest.fixture(autouse=True)
def _own_smoke_state(tmp_path_factory, monkeypatch):
    """진짜 훅이 이 시험들을 돌리는 중이면 같은 잠금을 기다리다 멈춘다 — 그래서 폴더를 가른다."""
    monkeypatch.setattr(smoke, "_STATE_DIR", tmp_path_factory.mktemp("smoke-state"))
