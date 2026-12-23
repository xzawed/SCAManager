"""자격이 들 수 있는 env 계열 파일은 이름이 달라도 git 이 무시하고 커밋 훅이 막는다 — 값 없는 템플릿만 커밋한다.

Env-like files are ignored by git and refused by the commit hook whatever their suffix; only templates pass.
"""
import re
import secrets
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[3]
_ENV_FILES = [
    ".env", ".env.local", ".env.production", ".env.production.local", ".env.test-stash", ".env.bak",
    ".env-old", ".env_backup", ".env~", ".envrc", "prod.env", "deploy/.env", "deploy/.env.staging", "deploy/prod.env",
    "prod.env~", "#.env#", "prod.env.bak", "deploy/prod.env-old",
]
_NOT_ENV_FILES = [
    ".env.example", "deploy/.env.example", "deploy/prod.env.example", "src/config.py", "docs/reference/env-vars.md",
    "src/environment.py", "web/vite-env.d.ts", "src/app.environment.ts",
]


@lru_cache(maxsize=None)
def _hook_pattern() -> re.Pattern:
    config = yaml.safe_load((_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    found = [hook for repo in config["repos"] for hook in repo["hooks"] if hook["id"] == "check-env-not-staged"]
    assert len(found) == 1
    # 이름만으로 막는다 — 내용 조건이 있으면 빈 파일 · 다른 꼴이 샌다 / the name alone decides
    assert (found[0]["language"], found[0].get("exclude")) == ("fail", None)
    return re.compile(found[0]["files"])


@lru_cache(maxsize=None)
def _git_ignores(paths: tuple[str, ...]) -> frozenset[str]:
    """실제 `.gitignore` 로 git 에게 묻는다 — 규칙을 다시 구현하지 않는다. 개인 전역 무시 목록은 뺀다.
    Ask git instead of re-implementing the rules; a personal global ignore file does not count."""
    result = subprocess.run(
        ["git", "-c", "core.excludesFile=", "check-ignore", "--no-index", "-z", "--stdin"],
        input="\0".join(paths).encode("utf-8"), cwd=_ROOT, check=False, capture_output=True, timeout=60)
    assert result.returncode in (0, 1), result.stderr
    return frozenset(name for name in result.stdout.decode("utf-8").split("\0") if name)


def _ignored(path: str) -> bool:
    asked = tuple(dict.fromkeys([*_ENV_FILES, *_NOT_ENV_FILES, path]))
    return path in _git_ignores(asked)


@pytest.mark.parametrize("path", _ENV_FILES)
def test_env_files_are_ignored_and_refused(path):
    assert _ignored(path)
    assert _hook_pattern().search(path)


@pytest.mark.parametrize("path", _NOT_ENV_FILES)
def test_templates_and_source_files_are_committed(path):
    """부정 통제 — 템플릿과 소스까지 막으면 커밋할 수 없다."""
    assert not _ignored(path)
    assert not _hook_pattern().search(path)


def test_a_name_nobody_listed_is_covered():
    """목록에 없는 이름도 걸린다 — 규칙이 위 이름들만 나열한 것이면 여기서 red / not an enumeration of the names above."""
    word = "x" + secrets.token_hex(4)
    for path in (f".env.{word}", f".env-{word}", f"{word}.env", f"{word}/.env.{word}", f"{word}/{word}.env", f"{word}.env~"):
        assert _ignored(path) and _hook_pattern().search(path), path


@pytest.mark.parametrize("path", [".ENV", "deploy/Prod.Env", ".Env.Local"])
def test_the_hook_ignores_letter_case(path):
    """Windows 는 `.ENV` 를 `.env` 로 연다 — 훅은 대소문자를 가리지 않는다 / Windows opens `.ENV` as `.env`."""
    assert _hook_pattern().search(path)


def test_no_tracked_file_is_refused():
    """지금 추적하는 파일 중 훅이 막는 것은 없다 / the hook refuses no file that is tracked today."""
    tracked = subprocess.run(["git", "ls-files", "-z"], cwd=_ROOT, check=True, capture_output=True, timeout=60)
    names = [name for name in tracked.stdout.decode("utf-8").split("\0") if name]
    assert names
    assert [name for name in names if _hook_pattern().search(name)] == []


def test_the_make_target_stashes_under_a_refused_name():
    """`make test-isolated` 가 잠시 옮기는 이름도 같은 규칙에 걸린다 / the temporary name is covered too."""
    moved_to = re.findall(r"mv \.env (\S+)", (_ROOT / "Makefile").read_text(encoding="utf-8"))
    assert moved_to
    for path in moved_to:
        assert _ignored(path) and _hook_pattern().search(path), path
