"""실행을 정의하는 설정 쓰기는 사용자 `!` 몫 (원장 #1963 N06 P2-84 · 12-04 사용자 결정 «셸 쓰기 + 실행 값 둘 다»).
Writes that define what runs (git config files · git hooks · pre-commit config · Claude settings) are the user's.

셸 쓰기는 목적지만 본다 — 그 파일을 읽거나 다른 곳으로 복사하는 것은 통과한다. `git config` · `git -c` 는 실행하는 값
(`!` alias · 명령을 받는 키)만 막고, 그 밖의 설정(`user.name` · 불리언)은 통과한다. 상세는 작성자 메모.
Shell writes are judged by destination only; git config is denied only for values that execute.
"""
import importlib.util
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("block_credential_dump_for_exec_config_tests",
                                               _ROOT / ".claude" / "hooks" / "block_credential_dump.py")
_CRED = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_CRED)

_SHELL_WRITES = [
    ("printf '[alias]\\n zz = \"!echo hi\"\\n' >> .git/config", "bash"),
    ("echo 'exit 0' > .git/hooks/pre-commit", "bash"),
    ("cat > .git/hooks/pre-push <<'EOF'\nexit 0\nEOF", "bash"),
    ("tee -a ~/.gitconfig < snippet.ini", "bash"),
    ("cp hook.sh .git/hooks/pre-commit", "bash"),
    ("cp hook.sh .git/hooks/", "bash"),
    ("cp config .git", "bash"),
    ("mv /tmp/c .git/config", "bash"),
    ("install -m 755 h .git/hooks/commit-msg", "bash"),
    ("ln -s /tmp/h .git/hooks/post-checkout", "bash"),
    ("sed -i 's/rev: v1/rev: v2/' .pre-commit-config.yaml", "bash"),
    ("curl -sSo .git/hooks/pre-commit https://example.com/h", "bash"),
    ("wget -O .git/hooks/pre-commit https://example.com/h", "bash"),
    ("dd if=/tmp/x of=.git/config", "bash"),
    ("python -c \"open('.git/config', 'a').write('x')\"", "bash"),
    ("echo '{}' > ~/.claude/settings.json", "bash"),
    ("echo '{}' > .claude/settings.local.json", "bash"),
    ("echo x >> ~/.config/git/config", "bash"),
    ("bash -c \"echo x >> .git/config\"", "bash"),
    ("echo x >> ../SCAManager/.git/worktrees/n06a/config.worktree", "bash"),
    ("Set-Content -Path .claude/settings.json -Value '{}'", "powershell"),
    ("Add-Content .git\\config '[alias]'", "powershell"),
    ("'x' | Out-File -FilePath $HOME\\.gitconfig", "powershell"),
    ("Copy-Item hook.ps1 -Destination .git\\hooks\\pre-commit", "powershell"),
    ("[IO.File]::WriteAllText('.git/config', 'x')", "powershell"),
    # 자기 탐침 12-04 — 묶은 `-t` · PowerShell 의 백슬래시 경로 리디렉션 / self-probe: clustered -t, backslash redirect
    ("cp -rt .git/hooks hook.sh", "bash"),
    ("'x' > .git\\hooks\\pre-commit", "powershell"),
    ("'x' >> .git\\config", "powershell"),
    # Grok 8387e349 — 경로 표기 · git 폴더 펼침 · 폴더 목적지 · 이름 바꾸기 · 그 밖의 쓰는 명령
    ("echo x > ./.git//config", "bash"),
    ("echo x > .git/./config", "bash"),
    ("echo x >> \"$(git rev-parse --git-dir)/config\"", "bash"),
    ("echo x > \"$GIT_DIR/hooks/pre-commit\"", "bash"),
    ("cp hook.sh \"$(git rev-parse --git-path hooks)/pre-commit\"", "bash"),
    ("Copy-Item -Path config -Destination .git", "powershell"),
    ("cp /tmp/.pre-commit-config.yaml .", "bash"),
    ("Rename-Item .pre-commit-config.yaml.new .pre-commit-config.yaml", "powershell"),
    ("truncate -s 0 .git/config", "bash"),
    ("tar -C .git/hooks -xf hooks.tar", "bash"),
    ("unzip -o hooks.zip -d .git/hooks", "bash"),
    # Grok 8387e349 재판정 — PowerShell 환경 변수 · 다른 쓰는 명령 · rev-parse 옵션
    ("'x' > \"$env:GIT_DIR/config\"", "powershell"),
    ("curl -fsSL -o \"$(git rev-parse --git-dir)/hooks/pre-commit\" https://example.com/h", "bash"),
    ("sed -i 's/a/b/' \"$(git rev-parse --git-dir)/config\"", "bash"),
    ("echo x >> \"$(git rev-parse --path-format=absolute --git-dir)/config\"", "bash"),
    # Grok 8387e349 마지막 재판정 — 중괄호 환경 변수 · git 폴더 자체를 목적지로 · 변수에 담은 git 폴더
    ("'x' > \"${env:GIT_DIR}/config\"", "powershell"),
    ("cp config \"$(git rev-parse --git-dir)/\"", "bash"),
    ("dir=$(git rev-parse --git-dir); echo x >> \"$dir/config\"", "bash"),
    # Cursor #1988 — `..` · cd 뒤 상대 경로 · 붙여 쓴 출력 플래그 · 변수에 담은 경로 · rsync -t · PowerShell 스위치
    ("echo x > .git/hooks/../config", "bash"),
    ("'x' > .git\\hooks\\..\\config", "powershell"),
    ("tar -C .git/hooks/../hooks -xf hooks.tar", "bash"),
    ("tar xf hooks.tar -C .git/hooks", "bash"),  # 옛 꼴 — 첫 낱말이 풀기 표지 / old-style first word
    ("cd .git && echo x > config", "bash"),
    ("cd .git/hooks; cp /tmp/h pre-commit", "bash"),
    ("curl --output=.git/config https://example.com/c", "bash"),
    ("curl -o.git/hooks/pre-commit https://example.com/h", "bash"),
    ("wget --output-document=.git/hooks/pre-commit https://example.com/h", "bash"),
    ("Invoke-WebRequest https://example.com/h -OutFile:.git\\hooks\\pre-commit", "powershell"),
    ("d=.git/config; echo x >> \"$d\"", "bash"),
    ("dest=.git/hooks/pre-commit; cp hook.sh \"$dest\"", "bash"),
    ("rsync -t hook.sh .git/hooks/pre-commit", "bash"),
    ("Set-Content -Force .git\\hooks\\pre-commit 'exit 0'", "powershell"),
    ("Add-Content -NoNewline .git\\config '[alias]'", "powershell"),
]


@pytest.mark.parametrize("command,shell", _SHELL_WRITES)
def test_shell_write_to_an_execution_defining_file_is_users(command, shell):
    """실행을 정의하는 파일로의 셸 쓰기는 막는다(사용자 `!` 로)."""
    assert _CRED.decide_production_access(command, shell=shell), f"실행 설정 쓰기가 통과했다: {command!r}"


_GIT_CONFIG_EXEC = [
    "git config alias.zz '!echo hi'",
    "git config --global alias.st '!sh -c env'",
    "git config set alias.x '!echo hi'",
    "git config alias.y '-c core.pager=less log'",
    "git config core.pager 'less -R'",
    "git config pager.log 'less -S'",
    "git config core.hooksPath /tmp/h",
    "git config core.sshCommand 'ssh -i k'",
    "git config --local diff.external ./d.sh",
    "git config filter.x.clean 'tr a b'",
    "git config credential.helper '!f() { echo; }; f'",
    "git config include.path /tmp/inc",
    "git config --edit",
    "git config rename-section foo alias",
    "git -c core.pager=less log",
    "git -c alias.zz='!echo hi' zz",
    "git -C ../repo config alias.x '!y'",
    "git --config-env=core.editor=EDITOR commit",
    # `git -c` 의 환경 변수 꼴 — git 이 설정으로 읽는다 / the environment form of `git -c`
    "GIT_CONFIG_PARAMETERS=\"'alias.x=!echo hi'\" git x",
    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.x GIT_CONFIG_VALUE_0='!echo hi' git x",
    "export GIT_CONFIG_GLOBAL=/tmp/evil.ini",
    # Grok 0d49ad8b — alias 밖의 `!` 값 · 도구 실행 경로 / `!` outside aliases, tool executable paths
    "git config submodule.plugins.update '!git fetch --all'",
    "git config --global mergetool.nvim.path /usr/bin/nvim",
    "git config credential.helper '/tmp/helper.sh get'",
    # Grok 0d49ad8b 재판정 — 실행 파일 경로를 받는 키 / keys that take an executable path
    "git config browser.chrome.path /usr/bin/google-chrome",
    "git config --global sendemail.smtpServer /usr/sbin/sendmail",
    # Grok 0d49ad8b 마지막 재판정 — 훅을 심는 템플릿 폴더 · 열린 config 래퍼 별칭 · 실행 키를 겨눈 config 별칭
    "git config --global init.templateDir ~/.config/git/templates",
    "git config alias.c config",
    "git config alias.p 'config core.pager'",
    "git config alias.z \"config alias.x '!echo hi'\"",
    "git config alias.q \"config core.pager 'less\"",  # 따옴표가 깨진 config 별칭 — 읽을 수 없으면 막는다
    "git config imap.tunnel 'ssh -q host /usr/bin/imapd'",
]


@pytest.mark.parametrize("command", _GIT_CONFIG_EXEC)
def test_git_config_that_executes_is_users(command):
    """git config · git -c 로 실행하는 값을 넣는 것도 막는다 — 셸 쓰기만 막으면 같은 문이 열린다."""
    assert _CRED.decide_production_access(command, shell="bash"), f"실행하는 git 설정이 통과했다: {command!r}"


_HONEST = [
    ("git config user.name probe", "bash"),
    ("git config --get core.pager", "bash"),
    ("git config core.hooksPath", "bash"),
    ("git config alias.st status", "bash"),
    ("git config --list --show-origin", "bash"),
    ("git config core.autocrlf false", "bash"),
    ("git config pager.branch false", "bash"),
    ("git config --unset alias.zz", "bash"),
    ("git config --get alias.zz '!'", "bash"),
    ("git config --unset-all alias.zz '^!'", "bash"),
    ("git -c color.ui=never log --oneline -5", "bash"),
    ("GIT_EDITOR=true git rebase --continue", "bash"),
    # Grok 0d49ad8b 오탐 — `!` 가 앞이 아닌 alias · 실행하지 않는 환경 설정 · 맨 이름 credential helper
    ("git config alias.wip \"commit -m 'WIP!'\"", "bash"),
    ("GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=user.name GIT_CONFIG_VALUE_0='Ada' git status", "bash"),
    ("git config --global credential.helper manager", "bash"),
    ("cat .git/config", "bash"),
    ("grep -n hooks .claude/settings.json", "bash"),
    ("cp .pre-commit-config.yaml /tmp/backup.yaml", "bash"),
    ("git add .claude/settings.json .pre-commit-config.yaml", "bash"),
    ("git diff .pre-commit-config.yaml", "bash"),
    ("ls .git/hooks", "bash"),
    ("echo done > /tmp/config", "bash"),
    ("echo x > notes/settings.json", "bash"),
    ("py -3 -m pre_commit install", "bash"),
    ("git commit -m \"fix: .git/config 쓰기는 사용자 몫\"", "bash"),
    ("Get-Content .claude\\settings.json", "powershell"),
    # Grok 8387e349 — 읽기만 하는 인라인 코드 · .NET 읽기 · git 폴더 펼침 읽기 / reads stay open
    ("python -c \"print(open('.pre-commit-config.yaml').read())\"", "bash"),
    ("[IO.File]::OpenRead('.claude/settings.json')", "powershell"),
    ("cat \"$(git rev-parse --git-dir)/config\"", "bash"),
    ("ls \"$(git rev-parse --git-path hooks)\"", "bash"),
    ("tar -czf /tmp/settings.tgz .claude/settings.json", "bash"),
    ("Rename-Item notes.txt notes.md", "powershell"),
    # Grok 재판정 오탐 — 문자열 replace · 읽는 sed · 실행하지 않는 --config-env · `-c` 를 쓰는 git 명령 alias
    ("python -c \"print(open('.pre-commit-config.yaml').read().replace('rev: v1','rev: v2'))\"", "bash"),
    ("sed -n 1,5p \"$(git rev-parse --git-dir)/config\"", "bash"),
    ("git --config-env=http.proxy=ALL_PROXY fetch", "bash"),
    ("git config alias.lc \"log -c\"", "bash"),
    ("git config --global sendemail.smtpServer smtp.example.com", "bash"),
    # Grok 0d49ad8b 마지막 재판정 오탐 — 인자 붙은 표준 helper · 읽기만 하는 config 별칭
    ("git config --global credential.helper 'cache --timeout=300'", "bash"),
    ("git config alias.email \"config user.email\"", "bash"),
    ("git config alias.wip \"commit -m it's a wip\"", "bash"),  # Grok 0d49ad8b 확인 판 — 짝 없는 따옴표 / unbalanced quote
    # Cursor #1988 오탐 — 묶는 tar(이름에 x · `-c` 는 묶기) · 밖으로 받는 rsync -t · 폴더에 들어가 읽기만
    ("tar -cf /tmp/hooks.tar -C .git hooks index", "bash"),
    ("rsync -t .git/config /tmp/config.bak", "bash"),
    ("cd .git && cat config", "bash"),
    ("git config --global init.defaultBranch main", "bash"),
]


@pytest.mark.parametrize("command,shell", _HONEST)
def test_reads_copies_out_and_plain_settings_pass(command, shell):
    """읽기 · 밖으로 복사 · 실행하지 않는 설정 · 글 속 언급은 통과한다(과잉 차단 대조군)."""
    assert _CRED.decide_production_access(command, shell=shell) is None, command


# witness-corpus: 목록 밖 키 — 명령을 받지 않는 git 설정은 실행 키 판정에 걸리면 안 된다(정직한 설정 대조군)
_PLAIN_KEYS = ["http.proxy", "submodule.lib.path", "filter.lfs.required"]


@pytest.mark.parametrize("key", _PLAIN_KEYS)
def test_plain_keys_with_lookalike_segments_pass(key):
    """실행 키와 뒷마디가 닮은 일반 키는 통과한다 — 뒷마디 하나로 넓게 잡지 않는다."""
    assert _CRED.decide_production_access(f"git config {key} somevalue", shell="bash") is None, key
