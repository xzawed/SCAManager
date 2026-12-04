"""semgrep 을 자기 venv(`.venv-semgrep`)에 깔고 `~/.local/bin` 에 잇는다 — Makefile `install` 이 부르고, make 이 없는
Windows 는 `py -3 scripts/install_semgrep.py` 로 직접 부른다.

`semgrep` 은 자기 venv 의 scripts 폴더를 PATH **맨 뒤**에 붙이고 `semgrep-core` 로 넘어가며, `semgrep-core` 는 대부분의
명령을 `pysemgrep` 에게 PATH 로 다시 넘긴다. 그래서 venv 의 `semgrep` 만 PATH 에 두면 앞 폴더의 옛 `pysemgrep` 가 이긴다.
- POSIX: venv 의 bin 을 PATH 앞에 두고 venv 의 semgrep 을 실행하는 래퍼를 쓴다(옛 링크는 먼저 지운다 — 따라가 덮어쓰지 않게).
- Windows: 두 런처(`semgrep.exe` · `pysemgrep.exe` — 실행 파일 안에 venv python 경로와 스크립트를 품는다)를 함께 둔다.
설치한 것이 PATH 에서 지면 경고만 한다 — 설치하는 셸의 PATH 가 사용자 셸과 다를 수 있다.

Install semgrep into its own venv and put it on PATH so the venv's `pysemgrep` wins: a wrapper that prepends the
venv bin on POSIX, both launchers on Windows. A name that loses on PATH is warned about, not failed.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path, PurePath

ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv-semgrep"
REQUIREMENTS = ROOT / "requirements-semgrep.txt"
_WINDOWS_LAUNCHERS = ("semgrep.exe", "pysemgrep.exe")


class InstallError(Exception):
    """잇지 못한다 — 사유는 사람이 읽는 한 줄 / Cannot link; the message says why."""


def wrapper_text(bin_dir: PurePath) -> str:
    """POSIX 래퍼 — venv 의 bin 을 PATH 앞에 두고 venv 의 semgrep 을 실행한다 / prepend the venv bin, exec its semgrep."""
    return ("#!/bin/sh\n"
            "# scripts/install_semgrep.py 가 썼다 — semgrep 이 PATH 로 찾는 pysemgrep 도 이 venv 것이게 bin 을 앞에 둔다.\n"
            "# Written by scripts/install_semgrep.py: the venv bin goes first so semgrep finds this venv's pysemgrep.\n"
            f"PATH={shlex.quote(str(bin_dir))}:\"$PATH\"\n"
            "export PATH\n"
            f"exec {shlex.quote(str(bin_dir / 'semgrep'))} \"$@\"\n")


def _put_all(fills: dict[Path, Callable[[Path], None]]) -> list[Path]:
    """모두 바꿔 놓거나 하나도 바꾸지 않는다 — 옆 임시 파일을 다 채운 뒤, 파일마다 옛 것을 비켜 두고(`.previous-<pid>`) 새 것을
    `os.replace` 로 놓는다. 이름(링크 포함)만 옮겨 옛 링크를 따라 venv 파일을 덮어쓰지 않는다. 어느 단계든 실패하면 이미
    바꾼 것을 옛 것으로 되돌린다 — 새 semgrep 과 옛 pysemgrep 이 섞여 남지 않는다(Cursor #1983).
    Replace every file or none: stage temps, move each old file aside, move the new one in; roll back on any failure."""
    # 지난 실행이 남긴 비켜 둔 파일(그때 돌고 있어 못 지운 옛 런처)을 먼저 치운다 — 못 지우면 그대로 둔다. 이번 실행의
    # 비켜 둘 이름은 실행마다 달라 그것과 부딪히지 않는다(Grok b91ef81e).
    # Sweep backups left by earlier runs; this run's backup names are unique, so a stuck one never blocks it.
    for target in fills:
        for leftover in target.parent.glob(f".{target.name}.previous-*"):
            _quietly_remove(leftover)
    staged = [(target.with_name(f".{target.name}.installing"), target) for target in fills]
    done: list[tuple[Path, Path | None]] = []
    current: Path | None = None
    try:
        for temp, target in staged:
            current = target
            fills[target](temp)
        for temp, target in staged:
            current = target
            backup = None
            if target.exists() or target.is_symlink():
                backup = target.with_name(f".{target.name}.previous-{os.getpid()}")
                os.replace(target, backup)
            done.append((target, backup))
            os.replace(temp, target)
    except OSError as exc:
        stuck = []
        for target, backup in reversed(done):
            try:
                if backup is not None:
                    os.replace(backup, target)  # 새 것(있으면)을 옛 것으로 덮는다 / the old file goes back over the new one
                else:
                    target.unlink(missing_ok=True)  # 옛 것이 없었다 — 새 것을 걷는다 / there was none: remove the new one
            except OSError:
                stuck.append(f"{target}(되돌리지 못함)")
        stuck += [f"{temp}(남음)" for temp, _target in staged if not _quietly_remove(temp)]
        undone = " · ".join(stuck) if stuck else "옛 런처로 되돌렸다"
        raise InstallError(f"{current} 를 바꾸지 못했다({type(exc).__name__}) — {undone}. "
                           "그 semgrep 이 돌고 있으면 닫고 다시 돌린다") from exc
    for _target, backup in done:
        if backup is not None:
            _quietly_remove(backup)  # Windows 에서 도는 옛 런처는 지금 못 지운다 — 다음 설치가 치운다 / swept next time
    return [target for _temp, target in staged]


def _quietly_remove(path: Path) -> bool:
    """지운다(없으면 그만) — 못 지우면 False / Remove if present; False when it cannot be removed."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return False
    return True


def _write_wrapper(bin_dir: Path) -> Callable[[Path], None]:
    def fill(temp: Path) -> None:
        temp.write_bytes(wrapper_text(bin_dir).encode("utf-8"))
        temp.chmod(0o755)
    return fill


def link(bin_dir: Path, dest_dir: Path, *, windows: bool) -> list[Path]:
    """venv 의 semgrep 을 `dest_dir` 에 잇고 놓은 파일들을 돌려준다 / Put semgrep into `dest_dir`; return what was installed."""
    if windows:
        # 옆에 `<이름>-script.py` 가 있는 옛 런처는 그 스크립트를 상대 경로로 찾아 복사본이 돌지 않는다 — 하나도 복사하기 전에 거부
        # An old launcher reads a sibling script and breaks when copied; refuse before copying anything.
        for name in _WINDOWS_LAUNCHERS:
            sibling = bin_dir / f"{Path(name).stem}-script.py"
            if sibling.exists():
                raise InstallError(f"{sibling} 가 있다 — 옛 꼴 런처라 복사하면 못 돈다. venv 를 지우고 최신 pip 으로 다시 만든다")
        dest_dir.mkdir(parents=True, exist_ok=True)
        return _put_all({dest_dir / name: (lambda temp, src=bin_dir / name: shutil.copy2(src, temp))
                         for name in _WINDOWS_LAUNCHERS})
    dest_dir.mkdir(parents=True, exist_ok=True)
    return _put_all({dest_dir / "semgrep": _write_wrapper(bin_dir)})


def _same_file(found: str, target: Path) -> bool:
    try:
        return os.path.samefile(found, target)
    except OSError:
        return False


def shadow_warnings(installed: list[Path], which: Callable[[str], str | None] = shutil.which) -> list[str]:
    """놓은 이름이 PATH 에서 이기지 못하면 한 줄씩 / One line per installed name that does not win on PATH."""
    warnings = []
    for target in installed:
        name = Path(target).stem
        found = which(name)
        if found is None:
            warnings.append(f"⚠️ {name}: PATH 에 없다 — {target.parent} 를 PATH 맨 앞에 넣는다")
        elif not _same_file(found, target):
            warnings.append(f"⚠️ {name}: PATH 에서 {found} 가 먼저 잡힌다 — {target.parent} 를 그보다 앞에 넣는다")
    return warnings


def _venv_python_mismatch(venv: Path) -> str | None:
    """이미 있는 venv 를 만든 파이썬이 지금 것과 판(major.minor)이 다르면 그 판 — 거기에 `-m venv` 를 다시 돌리면 다른 판의
    확장 모듈 위에 이 판을 얹는다(Windows 는 site-packages 경로에 판이 없다). / The existing venv's other Python version."""
    try:
        text = (venv / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    here = f"{sys.version_info.major}.{sys.version_info.minor}"
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key.strip() in ("version", "version_info"):
            made = ".".join(value.strip().split(".")[:2])
            return made if made != here else None
    return None


def main(argv: list[str] | None = None, *, run: Callable[[list[str]], int] = subprocess.call,
         windows: bool = os.name == "nt", venv: Path = VENV, home: Path | None = None,
         which: Callable[[str], str | None] = shutil.which, out: Callable[[str], None] = print) -> int:
    del argv  # 인자를 받지 않는다 / takes no arguments
    made = _venv_python_mismatch(venv)
    if made:
        out(f"❌ {venv} 는 파이썬 {made} 로 만들었다 — 그 판으로 이 스크립트를 돌리거나, venv 를 지우고 다시 돌린다")
        return 1
    bin_dir = venv / ("Scripts" if windows else "bin")
    steps = [("venv", [sys.executable, "-m", "venv", str(venv)]),
             ("pip", [str(bin_dir / ("pip.exe" if windows else "pip")), "install", "-r", str(REQUIREMENTS)])]
    for label, command in steps:
        code = run(command)
        if code:
            out(f"❌ {label} 실패(종료 {code}) — semgrep 을 잇지 않았다")
            return code
    dest = (home or Path.home()) / ".local" / "bin"
    try:
        installed = link(bin_dir, dest, windows=windows)
    except InstallError as exc:
        out(f"❌ {exc}")
        return 1
    for line in shadow_warnings(installed, which):
        out(line)
    # 이 스크립트는 자기 셸의 PATH 만 본다 — 별칭 · 함수 · 다른 셸의 PATH 는 새 셸에서 사람이 확인한다
    # Only this process's PATH is visible here; aliases, functions and other shells are checked from a new shell.
    out("✅ semgrep 설치 · 연결: " + " · ".join(str(path) for path in installed)
        + " — 새 셸에서 `semgrep --version` 이 핀 판인지 본다")
    return 0


def _make_stdout_safe() -> None:
    """Windows 콘솔(cp949)에서 ✅ · ⚠️ 를 찍다 죽지 않게 / Do not die printing ✅ or ⚠️ on a cp949 console."""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        return  # 캡처된 stream — reconfigure 미지원 / captured stream


if __name__ == "__main__":
    _make_stdout_safe()
    sys.exit(main(sys.argv[1:]))
