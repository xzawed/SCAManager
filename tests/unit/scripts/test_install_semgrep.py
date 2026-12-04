"""semgrep 을 자기 venv 에 깔고 PATH 에 잇는 스크립트(`scripts/install_semgrep.py`) — 가리는 pysemgrep 를 지지 않게.

## 사고

`semgrep`(파이썬 진입점)은 자기 venv 의 scripts 폴더를 PATH **맨 뒤**에 붙이고 `semgrep-core` 로 넘어간다. 그 `semgrep-core` 는
대부분의 명령을 `pysemgrep` 에게 **PATH 로** 다시 넘긴다. venv 의 `semgrep` 하나만 PATH 에 링크하면, 그 앞 폴더에 남은
옛 전역 `pysemgrep` 가 이겨 다른 판 · 깨진 의존성으로 돈다(한 PC 실측 — opentelemetry 충돌로 ImportError).

## 이 파일이 잠그는 것

1. POSIX — 설치한 `semgrep` 은 venv 의 bin 을 PATH **앞**에 두고 venv 의 semgrep 을 실행한다: 앞 폴더의 미끼 `pysemgrep`
   가 지지 않는다(옛 직접 링크는 진다 — 대조군). 옛 링크를 따라 venv 파일을 덮어쓰지 않는다.
2. Windows — 두 런처(`semgrep.exe` · `pysemgrep.exe`)를 함께 둔다. 옆 스크립트가 따로 있는 옛 런처는 복사하면 못 도니 거부한다.
3. 설치한 것이 PATH 에서 지면 경고한다(실패로 끝내지 않는다 — 설치 셸의 PATH 가 사용자 셸과 다를 수 있다).
4. venv · pip 가 실패하면 그 코드로 멈추고 잇지 않는다. Makefile `install` 은 이 스크립트를 부른다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

import pytest

from scripts import install_semgrep as inst

_ROOT = Path(__file__).resolve().parents[3]
_POSIX_ONLY = pytest.mark.skipif(os.name == "nt" or shutil.which("sh") is None,
                                 reason="POSIX 셸로 래퍼를 실제로 돌린다 — CI(리눅스)가 잰다")


def _executable(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    path.chmod(0o755)
    return path


def _fake_venv_bin(root: Path) -> Path:
    """`semgrep` 은 자기가 PATH 로 찾는 pysemgrep 를 찍는다 — 진짜 semgrep-core 가 그 이름을 PATH 로 찾는 자리다."""
    bin_dir = root / "v e'nv" / "bin"  # 빈칸 · 작은따옴표 — 래퍼의 따옴표 처리를 잰다 / exercises the wrapper's quoting
    _executable(bin_dir / "semgrep", "#!/bin/sh\ncommand -v pysemgrep\n")
    _executable(bin_dir / "pysemgrep", "#!/bin/sh\necho venv\n")
    return bin_dir


def _run(launcher: Path, path_dirs: list[Path]) -> str:
    env = {"PATH": os.pathsep.join([*map(str, path_dirs), "/usr/bin", "/bin"])}
    done = subprocess.run([str(launcher)], env=env, capture_output=True, text=True, timeout=30, check=True)
    return done.stdout.strip()


# ── 1. POSIX 래퍼 ─────────────────────────────────────────────────────────────────────────────────────────────


@_POSIX_ONLY
def test_the_wrapper_runs_the_venv_pysemgrep_even_with_a_decoy_earlier_on_path(tmp_path):
    bin_dir = _fake_venv_bin(tmp_path)
    decoy = _executable(tmp_path / "decoy" / "pysemgrep", "#!/bin/sh\necho decoy\n").parent
    dest = tmp_path / "local-bin"

    inst.link(bin_dir, dest, windows=False)

    assert _run(dest / "semgrep", [decoy, dest]) == str(bin_dir / "pysemgrep")


@_POSIX_ONLY
def test_the_old_direct_link_loses_to_the_decoy(tmp_path):
    """대조군 — 이 시험 파일이 고친 결함을 실제로 재는가: 옛 Makefile 처럼 venv 의 semgrep 만 링크하면 미끼가 이긴다."""
    bin_dir = _fake_venv_bin(tmp_path)
    decoy = _executable(tmp_path / "decoy" / "pysemgrep", "#!/bin/sh\necho decoy\n").parent
    old = tmp_path / "old-bin"
    old.mkdir()
    (old / "semgrep").symlink_to(bin_dir / "semgrep")

    assert _run(old / "semgrep", [decoy, old]) == str(decoy / "pysemgrep")


@_POSIX_ONLY
def test_an_old_link_into_the_venv_is_replaced_not_written_through(tmp_path):
    bin_dir = _fake_venv_bin(tmp_path)
    venv_semgrep = (bin_dir / "semgrep").read_bytes()
    dest = tmp_path / "local-bin"
    dest.mkdir()
    (dest / "semgrep").symlink_to(bin_dir / "semgrep")

    inst.link(bin_dir, dest, windows=False)

    assert (bin_dir / "semgrep").read_bytes() == venv_semgrep, "옛 링크를 따라 venv 의 semgrep 을 덮어썼다"
    assert not (dest / "semgrep").is_symlink()
    assert (dest / "semgrep").read_text(encoding="utf-8") == inst.wrapper_text(bin_dir)
    assert os.access(dest / "semgrep", os.X_OK)


def test_the_wrapper_prepends_the_venv_bin_and_execs_the_venv_semgrep():
    """래퍼 글자 — 셸이 없는 곳(Windows)에서도 꼴을 잰다. 실제 동작은 위의 POSIX 시험이 잰다."""
    bin_dir = PurePosixPath("/opt/x y/bin")
    lines = inst.wrapper_text(bin_dir).splitlines()

    assert lines[0] == "#!/bin/sh"
    assert "PATH='/opt/x y/bin':\"$PATH\"" in lines
    assert "export PATH" in lines
    assert lines[-1] == "exec '/opt/x y/bin/semgrep' \"$@\""


# ── 2. Windows 런처 ───────────────────────────────────────────────────────────────────────────────────────────


def _fake_scripts(root: Path) -> Path:
    scripts = root / ".venv-semgrep" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "semgrep.exe").write_bytes(b"MZ semgrep")
    (scripts / "pysemgrep.exe").write_bytes(b"MZ pysemgrep")
    return scripts


def test_windows_copies_both_launchers_over_old_copies(tmp_path):
    scripts = _fake_scripts(tmp_path)
    dest = tmp_path / "local-bin"
    dest.mkdir()
    (dest / "semgrep.exe").write_bytes(b"old")

    installed = inst.link(scripts, dest, windows=True)

    assert installed == [dest / "semgrep.exe", dest / "pysemgrep.exe"]
    assert (dest / "semgrep.exe").read_bytes() == b"MZ semgrep"
    assert (dest / "pysemgrep.exe").read_bytes() == b"MZ pysemgrep"


@pytest.mark.parametrize("name", ["semgrep", "pysemgrep"])
def test_windows_refuses_a_launcher_that_needs_a_sibling_script(tmp_path, name):
    scripts = _fake_scripts(tmp_path)
    (scripts / f"{name}-script.py").write_text("# old launcher body\n", encoding="utf-8")
    dest = tmp_path / "local-bin"

    with pytest.raises(inst.InstallError, match=f"{name}-script.py"):
        inst.link(scripts, dest, windows=True)
    assert not (dest / "semgrep.exe").exists(), "거부하기 전에 하나라도 복사했다"


@pytest.mark.parametrize("windows", [False, True])
def test_a_replace_that_fails_keeps_the_old_launcher_and_says_why(tmp_path, monkeypatch, windows):
    """바꿔 놓기가 실패하면(Windows 에서 실행 중인 런처는 잠겨 있다) 옛 런처가 그대로 남고, 사람이 읽는 사유로 끝난다 —
    먼저 지우고 복사하면 실패 때 옛 런처까지 사라진다(Grok b91ef81e 반례)."""
    bin_dir = _fake_scripts(tmp_path) if windows else _fake_venv_bin(tmp_path)
    dest = tmp_path / "local-bin"
    dest.mkdir()
    name = "semgrep.exe" if windows else "semgrep"
    (dest / name).write_bytes(b"old launcher")

    def locked(_src, _dst):
        raise PermissionError("in use")

    monkeypatch.setattr(inst.os, "replace", locked)
    with pytest.raises(inst.InstallError, match=name):
        inst.link(bin_dir, dest, windows=windows)
    assert (dest / name).read_bytes() == b"old launcher"
    assert sorted(p.name for p in dest.iterdir()) == [name], "임시 파일이 남았다"


def test_windows_replaces_both_launchers_or_neither(tmp_path, monkeypatch):
    """둘째 런처를 바꾸다 실패하면 첫째도 옛 것으로 되돌린다 — 새 semgrep 과 옛 pysemgrep 이 섞여 남지 않는다(Cursor #1983)."""
    scripts = _fake_scripts(tmp_path)
    dest = tmp_path / "local-bin"
    dest.mkdir()
    (dest / "semgrep.exe").write_bytes(b"old semgrep")
    (dest / "pysemgrep.exe").write_bytes(b"old pysemgrep")
    real_replace = os.replace

    def second_fails(src, dst):
        if Path(dst).name == "pysemgrep.exe" and Path(src).name.endswith(".installing"):
            raise PermissionError("in use")
        return real_replace(src, dst)

    monkeypatch.setattr(inst.os, "replace", second_fails)
    with pytest.raises(inst.InstallError, match="pysemgrep.exe"):
        inst.link(scripts, dest, windows=True)
    assert (dest / "semgrep.exe").read_bytes() == b"old semgrep", "첫째 런처만 바뀐 채 남았다"
    assert (dest / "pysemgrep.exe").read_bytes() == b"old pysemgrep"
    assert sorted(p.name for p in dest.iterdir()) == ["pysemgrep.exe", "semgrep.exe"], "임시 · 비켜 둔 파일이 남았다"


def test_a_failed_first_install_leaves_nothing_behind(tmp_path, monkeypatch):
    """옛 런처가 없던 자리 — 둘째가 실패하면 새로 놓은 첫째도 걷는다(반쪽 설치가 PATH 에 남지 않는다)."""
    scripts = _fake_scripts(tmp_path)
    dest = tmp_path / "local-bin"
    real_replace = os.replace

    def second_fails(src, dst):
        if Path(dst).name == "pysemgrep.exe":
            raise PermissionError("in use")
        return real_replace(src, dst)

    monkeypatch.setattr(inst.os, "replace", second_fails)
    with pytest.raises(inst.InstallError):
        inst.link(scripts, dest, windows=True)
    assert list(dest.iterdir()) == []


def test_a_leftover_backup_of_an_earlier_run_neither_blocks_nor_stays(tmp_path):
    """돌고 있어 못 지운 옛 런처의 비켜 둔 파일이 남아도 다음 설치는 부딪히지 않고, 지울 수 있게 되면 치운다(Grok b91ef81e)."""
    scripts = _fake_scripts(tmp_path)
    dest = tmp_path / "local-bin"
    dest.mkdir()
    (dest / "semgrep.exe").write_bytes(b"old semgrep")
    (dest / ".semgrep.exe.previous-1").write_bytes(b"older semgrep")

    inst.link(scripts, dest, windows=True)

    assert sorted(p.name for p in dest.iterdir()) == ["pysemgrep.exe", "semgrep.exe"]


def test_a_cleanup_that_fails_still_ends_with_the_reason(tmp_path, monkeypatch):
    """임시 파일을 못 지워도 사람이 읽는 사유로 끝난다 — 그 이름을 적는다(Grok b91ef81e)."""
    scripts = _fake_scripts(tmp_path)
    dest = tmp_path / "local-bin"
    real_unlink = Path.unlink

    def copy_fails(_src, _dst):
        raise OSError("disk full")

    def locked_temp(self, *args, **kwargs):
        if self.name.endswith(".installing"):
            raise PermissionError("scanner holds it")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(inst.shutil, "copy2", copy_fails)
    monkeypatch.setattr(inst.Path, "unlink", locked_temp)
    with pytest.raises(inst.InstallError, match=r"semgrep\.exe.*\.installing"):
        inst.link(scripts, dest, windows=True)


def test_a_successful_install_leaves_no_temporary_files(tmp_path):
    scripts = _fake_scripts(tmp_path)
    dest = tmp_path / "local-bin"
    dest.mkdir()
    (dest / "semgrep.exe").write_bytes(b"old semgrep")

    inst.link(scripts, dest, windows=True)

    assert sorted(p.name for p in dest.iterdir()) == ["pysemgrep.exe", "semgrep.exe"]
    assert (dest / "semgrep.exe").read_bytes() == b"MZ semgrep"


def test_the_success_line_says_how_to_check_from_a_new_shell(tmp_path, monkeypatch):
    """설치 셸의 PATH 만 볼 수 있다 — 별칭 · 함수 · 다른 셸의 PATH 는 사람이 새 셸에서 확인한다(Grok b91ef81e)."""
    monkeypatch.setattr(inst, "link", lambda bin_dir, dest, *, windows: [])
    lines: list[str] = []

    assert inst.main([], run=_Runs(), windows=False, venv=tmp_path / "v", home=tmp_path, which=lambda _name: None,
                     out=lines.append) == 0
    assert "semgrep --version" in lines[-1]


# ── 3. PATH 에서 지면 경고 ────────────────────────────────────────────────────────────────────────────────────


def test_no_warning_when_every_installed_name_wins(tmp_path):
    installed = [_executable(tmp_path / "semgrep.exe", ""), _executable(tmp_path / "pysemgrep.exe", "")]
    found = {"semgrep": installed[0], "pysemgrep": installed[1]}

    assert inst.shadow_warnings(installed, which=lambda name: str(found[name])) == []


def test_a_name_won_by_another_file_or_missing_from_path_is_warned(tmp_path):
    installed = [_executable(tmp_path / "bin" / "semgrep.exe", ""), _executable(tmp_path / "bin" / "pysemgrep.exe", "")]
    other = _executable(tmp_path / "global" / "pysemgrep.exe", "")
    found = {"semgrep": None, "pysemgrep": str(other)}

    warnings = inst.shadow_warnings(installed, which=found.get)

    assert len(warnings) == 2
    assert "semgrep" in warnings[0] and "PATH" in warnings[0]
    assert str(other) in warnings[1]


# ── 4. 순서 · 실패 · 배선 ─────────────────────────────────────────────────────────────────────────────────────


class _Runs:
    def __init__(self, codes: dict[str, int] | None = None):
        self.calls: list[list[str]] = []
        self.codes = codes or {}

    def __call__(self, argv: list[str]) -> int:
        self.calls.append(argv)
        return self.codes.get(Path(argv[0]).stem if argv[0] != sys.executable else "python", 0)


@pytest.mark.parametrize("windows, pip", [(False, Path("bin") / "pip"), (True, Path("Scripts") / "pip.exe")])
def test_main_makes_the_venv_installs_the_pin_then_links(tmp_path, monkeypatch, windows, pip):
    venv = tmp_path / ".venv-semgrep"
    monkeypatch.setattr(inst, "link", lambda bin_dir, dest, *, windows: [])
    runs = _Runs()

    code = inst.main([], run=runs, windows=windows, venv=venv, home=tmp_path, which=lambda _name: None, out=lambda _s: None)

    assert code == 0
    assert runs.calls == [[sys.executable, "-m", "venv", str(venv)],
                          [str(venv / pip), "install", "-r", str(inst.REQUIREMENTS)]]


def test_a_pip_failure_stops_with_its_code_and_links_nothing(tmp_path, monkeypatch):
    linked = []
    monkeypatch.setattr(inst, "link", lambda *args, **kwargs: linked.append(args) or [])
    lines: list[str] = []

    code = inst.main([], run=_Runs({"pip": 3}), windows=False, venv=tmp_path / "v", home=tmp_path,
                     which=lambda _name: None, out=lines.append)

    assert code == 3
    assert not linked
    assert any("pip" in line for line in lines)


def test_a_refused_launcher_ends_non_zero(tmp_path):
    venv = tmp_path / ".venv-semgrep"
    scripts = _fake_scripts(tmp_path)
    (scripts / "semgrep-script.py").write_text("", encoding="utf-8")
    lines: list[str] = []

    code = inst.main([], run=_Runs(), windows=True, venv=venv, home=tmp_path, which=lambda _name: None, out=lines.append)

    assert code == 1
    assert any("semgrep-script.py" in line for line in lines)


@pytest.mark.parametrize("key", ["version", "version_info"])
def test_a_venv_made_by_another_python_is_refused_before_touching_it(tmp_path, key):
    """다른 판 파이썬의 venv 에 `-m venv` 를 다시 돌리면 그 판의 확장 모듈 위에 이 판을 얹는다(Windows 는 site-packages
    경로에 판이 없다) — 손대기 전에 거부한다."""
    venv = tmp_path / ".venv-semgrep"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text(f"home = /x\n{key} = 2.7.18\n", encoding="utf-8")
    runs = _Runs()
    lines: list[str] = []

    code = inst.main([], run=runs, windows=False, venv=venv, home=tmp_path, which=lambda _name: None, out=lines.append)

    assert code == 1
    assert runs.calls == []
    assert any("2.7" in line for line in lines)


def test_a_venv_made_by_this_python_is_reused(tmp_path, monkeypatch):
    venv = tmp_path / ".venv-semgrep"
    venv.mkdir()
    here = ".".join(map(str, sys.version_info[:3]))
    (venv / "pyvenv.cfg").write_text(f"home = /x\nversion = {here}\n", encoding="utf-8")
    monkeypatch.setattr(inst, "link", lambda bin_dir, dest, *, windows: [])
    runs = _Runs()

    assert inst.main([], run=runs, windows=False, venv=venv, home=tmp_path, which=lambda _name: None,
                     out=lambda _s: None) == 0
    assert runs.calls[0] == [sys.executable, "-m", "venv", str(venv)]


def _make_install_recipe() -> list[str]:
    lines = (_ROOT / "Makefile").read_text(encoding="utf-8").splitlines()
    start = lines.index("install:")
    recipe = []
    for line in lines[start + 1:]:
        if not line.startswith("\t"):
            break
        recipe.append(line.strip())
    assert recipe, "Makefile install 레시피를 못 읽었다 — 판정이 공허하다"
    return recipe


def test_make_install_runs_this_script_and_no_longer_links_semgrep_itself():
    recipe = _make_install_recipe()

    assert any(line.split()[:2] == ["python", "scripts/install_semgrep.py"] for line in recipe)
    assert not [line for line in recipe if "semgrep" in line and "install_semgrep.py" not in line], \
        "Makefile 이 semgrep 을 따로 깔거나 링크한다 — 그 일은 scripts/install_semgrep.py 한 곳에서 한다"
