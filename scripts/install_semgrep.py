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
        installed = []
        for name in _WINDOWS_LAUNCHERS:
            target = dest_dir / name
            target.unlink(missing_ok=True)
            shutil.copy2(bin_dir / name, target)
            installed.append(target)
        return installed
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / "semgrep"
    # 옛 Makefile 의 링크(→ venv 의 semgrep)를 따라 쓰면 venv 의 진입점을 덮어쓴다 — 먼저 지운다
    # Writing through the old symlink would overwrite the venv's entry point; remove it first.
    if target.is_symlink() or target.exists():
        target.unlink()
    target.write_bytes(wrapper_text(bin_dir).encode("utf-8"))
    target.chmod(0o755)
    return [target]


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


def main(argv: list[str] | None = None, *, run: Callable[[list[str]], int] = subprocess.call,
         windows: bool = os.name == "nt", venv: Path = VENV, home: Path | None = None,
         which: Callable[[str], str | None] = shutil.which, out: Callable[[str], None] = print) -> int:
    del argv  # 인자를 받지 않는다 / takes no arguments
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
    out("✅ semgrep 설치 · 연결: " + " · ".join(str(path) for path in installed))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
