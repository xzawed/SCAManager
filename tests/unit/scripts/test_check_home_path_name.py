"""커밋 쪽 홈 경로 검사 — 지금 커밋하는 사람의 홈 경로(계정 이름)가 staged 추가 줄에 들면 막는다 (원장 #1940 M03 P2-17).
Commit-side home-path check: block added lines that carry the committer's own home path (account name).

공개 리포에 커밋된 회고 보고서가 사용자 계정 이름이 든 Windows 홈 경로를 실었다. 게시 전 검사(#1928)는 공개 쓰기에서
홈 경로를 막는데 커밋 쪽에는 재는 곳이 없었다. 이름을 리포에 적지 않으려고 이름은 실행할 때 읽는다 — 그래서 시험은
가짜 홈 · 가짜 이름을 넣어 잰다(이 파일에 진짜 이름은 없다).
"""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _ROOT / "scripts" / "check_home_path_name.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_home_path_name_under_test", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MOD = _load()
_FAKE = "zq9tester"


def test_own_names_come_from_the_home_folder_and_the_login_variables():
    """이름은 홈 폴더 이름 · USERNAME · USER 에서 — 공용 CI 러너 이름은 개인 정보가 아니라 뺀다."""
    names = _MOD.own_names({"USERNAME": "Zq9Tester", "USER": "other9"}, home=Path("C:/Users/zq9tester"))
    assert {name.lower() for name in names} == {"zq9tester", "other9"}
    assert _MOD.own_names({"USER": "runner"}, home=Path("/home/runner")) == []
    assert _MOD.own_names({}, home=Path("C:/Users/runneradmin")) == []
    # 한 글자 이름은 재지 않는다 — `C:\Users\a\…` 같은 자리 경로까지 걸린다 / one-letter names would catch placeholders
    assert _MOD.own_names({"USERNAME": "a"}, home=Path("C:/Users/b")) == []


def _diff(*added, removed=()):
    lines = ["diff --git a/notes.md b/notes.md", "--- a/notes.md", "+++ b/notes.md", "@@ -1,0 +1,3 @@"]
    lines += [f"-{text}" for text in removed]
    lines += [f"+{text}" for text in added]
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize("text", [
    pytest.param(f"`C:\\Users\\{_FAKE}\\.claude\\projects\\x\\memory\\MEMORY.md`", id="windows-backslash"),
    pytest.param(f"C:/Users/{_FAKE.upper()}/work/repo", id="windows-slash-other-case"),
    pytest.param(f"/c/Users/{_FAKE}/AppData", id="git-bash"),
    pytest.param(f"/home/{_FAKE}/repo", id="posix-home"),
    pytest.param(f'"C:\\\\Users\\\\{_FAKE}\\\\venv\\\\python.exe"', id="escaped-in-code"),
    pytest.param(f"see C:\\Users\\{_FAKE}", id="name-at-the-end"),
    pytest.param(f"file:///C:%5CUsers%5C{_FAKE}%5Cx", id="url-encoded-backslash"),
    pytest.param(f"%2Fhome%2F{_FAKE}%2Frepo", id="url-encoded-slash"),
    pytest.param(f"/mnt/c/Users/{_FAKE}/repo", id="wsl"),
    pytest.param(f"c:\\users\\{_FAKE}\\x", id="lowercase-users-after-a-drive"),
])
def test_my_home_path_in_an_added_line_is_found(text):
    """추가 줄의 내 홈 경로는 꼴 · 대소문자 · Git Bash · 이스케이프와 관계없이 잡는다."""
    hits = _MOD.offending_lines(_diff(text), _MOD.home_path_pattern([_FAKE]))
    assert hits == [("notes.md", 1)], text


# witness-corpus: 내 이름이 아닌 홈 경로 — 시험의 자리 이름 · 내 이름을 앞에 둔 다른 이름 · CI 러너
_NOT_MY_HOME = ["C:\\Users\\me\\AppData", "C:/Users/x/work", f"C:\\Users\\{_FAKE}2\\AppData",
                f"/home/{_FAKE}-old/repo", "C:\\Users\\runneradmin\\work", "/home/runner/work",
                # Cursor #1952 — 드라이브 없는 소문자 `/users/` 는 웹 경로다 / a drive-less lowercase /users/ is a web route
                f"https://api.github.com/users/{_FAKE}", f"https://github.com/users/{_FAKE}/projects/1",
                f"GET /api/users/{_FAKE}"]


@pytest.mark.parametrize("text", _NOT_MY_HOME)
def test_other_home_paths_are_not_mine(text):
    """🔴 대조군 — 자리 이름(`me` · `x`) · 내 이름이 앞에만 붙은 다른 이름 · 러너 홈은 걸지 않는다(시험의 자리 경로가 커밋을 막지 않게)."""
    assert _MOD.offending_lines(_diff(text), _MOD.home_path_pattern([_FAKE])) == [], text


def test_only_added_lines_count_and_line_numbers_follow_hunks():
    """지우는 줄은 걸지 않고, 줄 번호는 hunk 의 새 시작부터 센다."""
    diff = ("diff --git a/a.md b/a.md\n--- a/a.md\n+++ b/a.md\n"
            f"@@ -3,1 +3,0 @@\n-C:\\Users\\{_FAKE}\\gone\n"
            f"@@ -10,0 +10,2 @@\n+fine line\n+C:\\Users\\{_FAKE}\\new\n"
            "diff --git a/b.txt b/b.txt\n--- /dev/null\n+++ b/b.txt\n"
            f"@@ -0,0 +1,1 @@\n+/home/{_FAKE}/x\n")
    assert _MOD.offending_lines(diff, _MOD.home_path_pattern([_FAKE])) == [("a.md", 11), ("b.txt", 1)]


def test_a_content_line_that_looks_like_a_header_does_not_hide_the_rest():
    """🔴 추가 줄의 내용이 `++ ` 로 시작해도(diff 에서 `+++ …`) 파일 머리로 읽지 않는다 — 읽으면 그 파일의 나머지를 놓친다."""
    diff = ("diff --git a/n.md b/n.md\n--- a/n.md\n+++ b/n.md\n@@ -0,0 +1,2 @@\n"
            f"+++ looks like a header\n+C:\\Users\\{_FAKE}\\x\n")
    assert _MOD.offending_lines(diff, _MOD.home_path_pattern([_FAKE])) == [("n.md", 2)]


def test_a_quoted_header_path_is_still_read():
    """🔴 git 이 따옴표로 감싼 경로(비ASCII · 특수 문자 — `"b/\\355\\225\\234.md"`)의 파일도 잰다."""
    diff = ('diff --git "a/\\355\\225\\234.md" "b/\\355\\225\\234.md"\n--- /dev/null\n'
            '+++ "b/\\355\\225\\234.md"\n@@ -0,0 +1,1 @@\n'
            f"+C:\\Users\\{_FAKE}\\x\n")
    assert _MOD.offending_lines(diff, _MOD.home_path_pattern([_FAKE])) == [("\\355\\225\\234.md", 1)]


def test_a_korean_file_name_in_a_real_repo_is_measured(staged_repo):
    """배선된 대로 — 한글 이름 파일에 든 내 홈 경로도 막는다(core.quotePath 기본값에서)."""
    repo, env = staged_repo
    (repo / "보고서.md").write_bytes(f"C:\\Users\\{_FAKE}\\x\n".encode("utf-8"))
    _git(repo, "add", "보고서.md")
    proc = _run(repo, env)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "   보고서.md:1" in proc.stdout.splitlines(), proc.stdout  # 8진수 이스케이프가 아니라 실제 이름으로 알린다


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def staged_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    home = tmp_path / _FAKE
    home.mkdir()
    env = dict(os.environ, USERPROFILE=str(home), HOME=str(home), USERNAME=_FAKE, USER=_FAKE)
    return repo, env


def _run(repo, env):
    return subprocess.run([sys.executable, str(_SCRIPT)], cwd=repo, env=env, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=60, check=False)


def test_the_hook_blocks_a_staged_home_path_and_names_the_place(staged_repo):
    """배선된 대로(staged 를 스크립트가 읽는다) 돌리면 내 홈 경로가 든 커밋은 exit 1 · 자리를 알린다 — 이름은 가린다."""
    repo, env = staged_repo
    (repo / "report.md").write_bytes(f"path: C:\\Users\\{_FAKE}\\.claude\\memory\n".encode("utf-8"))
    _git(repo, "add", "report.md")
    proc = _run(repo, env)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "report.md:1" in proc.stdout
    assert _FAKE not in proc.stdout, "막는 안내가 이름을 다시 찍었다"


@pytest.mark.parametrize("setting", [("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true")])
def test_diff_prefix_settings_do_not_hide_the_files(staged_repo, setting):
    """🔴 diff 접두사 설정(`+++ file` · `+++ i/file`)이어도 막는다 — 스크립트가 접두사를 고정한다(Grok 2ef1a41e)."""
    repo, env = staged_repo
    _git(repo, "config", *setting)
    (repo / "notes.md").write_bytes(f"C:/Users/{_FAKE}/x\n".encode("utf-8"))
    _git(repo, "add", "notes.md")
    proc = _run(repo, env)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "   notes.md:1" in proc.stdout.splitlines(), proc.stdout  # 안내의 자리는 실제 경로다(`i/notes.md` 아님)


def test_an_unreadable_staged_diff_fails_closed(staged_repo, tmp_path):
    """🔴 staged diff 를 못 읽으면(리포가 아닌 곳) 재지 못한 것이라 막는다(exit 1) — 통과로 넘기지 않는다."""
    _, env = staged_repo
    outside = tmp_path / "not-a-repo"
    outside.mkdir()
    env = dict(env, GIT_CEILING_DIRECTORIES=str(tmp_path))
    proc = _run(outside, env)
    assert proc.returncode == 1, proc.stdout + proc.stderr


def test_the_hook_passes_placeholder_paths(staged_repo):
    """🔴 대조군 — 자리 이름 경로만 있으면 통과(exit 0)."""
    repo, env = staged_repo
    (repo / "test_x.py").write_bytes(b'P = "C:\\\\Users\\\\me\\\\AppData"\n')
    _git(repo, "add", "test_x.py")
    proc = _run(repo, env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
