"""배포 빌드 정본 = 루트 `Dockerfile` — 기동·빌드 컨텍스트 계약.

The root Dockerfile is the build source: start command and build-context contract.

## 왜 (Railway 문서, 2026-09-29 확인)

- 루트 `Dockerfile` 은 대시보드 빌더와 무관하게 매 배포 자동 감지된다 — 저장소에 있는 유일한
  배포 정의다. 시작 명령·헬스체크·pre-deploy 는 Railway 대시보드에 있다(`docs/workflow/deploy.md`).
- 🔴 Dockerfile 빌드의 시작 명령은 **exec 형**이라 `$PORT` 를 확장하지 않는다. 문서 처방:
  `/bin/sh -c "exec python main.py --port $PORT"`. 대시보드 Start Command 를 비우면 이미지 `CMD`
  가 적용되므로 CMD 도 스스로 `$PORT` 를 확장해야 한다.

Railway always builds a detected Dockerfile; deploy settings live in the dashboard. Exec-form start
commands never expand `$PORT`, and a cleared dashboard start command falls back to the image CMD.
"""
import ast
import re
import secrets
import shlex

import pytest

from tests.unit.scripts._dockerfile import (
    DOCKERFILE,
    DOCKERIGNORE,
    all_invocations,
    dockerignore_patterns,
    final_check_script,
    instructions,
    or_operators,
    run_steps,
    runtime_home,
    serves_injected_port,
    start_argv,
)
from tests.unit.scripts._env_files import ENV_FILES, NOT_ENV_FILES


def _dockerfile() -> str:
    assert DOCKERFILE.is_file(), "루트 Dockerfile 이 없다 — Railway 가 Dockerfile 빌드를 할 수 없다"
    return DOCKERFILE.read_text(encoding="utf-8")


# ── 판정식 자기검증 — 심은 입력으로 뒤집어 본다 ───────────────────────────


@pytest.mark.parametrize("dockerfile, expected", [
    # 🔴 exec 형 + $PORT = 글자 그대로 전달 — 이 PR 이 막으려는 형태
    ('CMD ["uvicorn", "src.main:app", "--port", "$PORT"]', False),
    # 셸 형은 Docker 가 /bin/sh -c 로 감싼다
    ("CMD exec uvicorn src.main:app --port ${PORT:-8000}", True),
    # exec 형이라도 명시 셸 래핑이면 확장된다
    ('CMD ["/bin/sh", "-c", "exec uvicorn src.main:app --port $PORT"]', True),
    # 🔴 셸 형이지만 포트가 고정 — 「셸 형인가」만 보는 싼 판정은 통과시킨다
    ("CMD exec uvicorn src.main:app --port 8000", False),
    # 🔴 주석 속 올바른 CMD 는 무시돼야 한다 — 실제 CMD 는 exec 형 $PORT
    ('# CMD exec uvicorn src.main:app --port $PORT\nCMD ["uvicorn", "--port", "$PORT"]', False),
    # 🔴 마지막 CMD 만 유효하다
    ('CMD exec uvicorn a:b --port $PORT\nCMD ["uvicorn", "a:b", "--port", "$PORT"]', False),
    # SHELL 지시어 뒤 셸 형은 그 셸로 감싼다
    ('SHELL ["/bin/bash", "-o", "pipefail", "-c"]\nCMD exec uvicorn a:b --port ${PORT:-8000}', True),
])
def test_port_judgement_on_planted_dockerfiles(dockerfile, expected):
    assert serves_injected_port(start_argv(dockerfile)) is expected


@pytest.mark.parametrize("start, expected", [
    ("uvicorn src.main:app --host 0.0.0.0 --port $PORT --proxy-headers", False),
    ('/bin/sh -c "exec uvicorn src.main:app --host 0.0.0.0 --port $PORT --proxy-headers"', True),
    # 🔴 따옴표 없는 래핑 — `-c` 스크립트가 `exec` 한 단어가 된다. 접두사만 보는 판정은 통과시킨다
    ("/bin/sh -c exec uvicorn src.main:app --port $PORT", False),
])
def test_port_judgement_on_planted_start_commands(start, expected):
    assert serves_injected_port(shlex.split(start)) is expected


# ── 이미지 기동 ────────────────────────────────────────────────────────────


def test_image_start_command_serves_the_injected_port():
    """🔴 이미지 CMD 가 `$PORT` 를 확장한다 — 대시보드 Start Command 를 비우면 이것이 적용된다."""
    argv = start_argv(_dockerfile())
    assert argv, "Dockerfile 에 CMD 가 없다"
    assert serves_injected_port(argv), (
        f"CMD 가 $PORT 를 확장하지 않는다: {argv}\n"
        "→ shell 형 `CMD exec uvicorn … --port ${PORT:-8000} …` 또는 `sh -c` 래핑으로 쓸 것."
    )


def test_image_has_no_entrypoint():
    """ENTRYPOINT 가 있으면 Railway Start Command 가 그 **인자**가 될지 대체할지 문서에 없다."""
    assert all(keyword != "ENTRYPOINT" for keyword, _ in instructions(_dockerfile()))


def _venv_of_run(run: str) -> tuple[str, list[str]] | None:
    """RUN 하나가 만드는 venv 경로와 그 RUN 의 토큰 — venv 를 안 만들면 None."""
    tokens = shlex.split(run.replace("&&", " && "))
    for i in range(1, len(tokens) - 1):
        if tokens[i] == "venv" and tokens[i - 1] == "-m":
            # 경로 = 뒤의 첫 «옵션 아닌» 토큰 / the first non-option token after `-m venv`
            paths = [t for t in tokens[i + 1:] if not t.startswith("-")]
            if paths:
                return paths[0], tokens
    return None


def test_image_puts_the_venv_on_path():
    """🔴 pre-deploy `alembic upgrade head` 는 exec 형이다 — **앱** venv bin 이 PATH 앞에 있어야 풀린다.

    venv 는 둘이다 — 앱(`-r requirements.txt`) · semgrep(자기 venv · CLI 만 링크, 회고 원장 L09). 앱이 아닌
    venv 의 bin 은 PATH 에 오르면 안 된다(그 python 이 앱 python 을 가린다).
    """
    text = _dockerfile()
    made = [v for a in (a for k, a in instructions(text) if k == "RUN") if (v := _venv_of_run(a))]
    app = [path for path, tokens in made
           if any(tokens[i:i + 2] == ["-r", "requirements.txt"] for i in range(len(tokens) - 1))]
    assert len(app) == 1, f"앱 venv(`-r requirements.txt` 를 까는 venv) 생성 단계가 정확히 하나여야 한다: {made}"
    path_env = " ".join(a for k, a in instructions(text) if k == "ENV")
    assert f"PATH={app[0]}/bin:" in path_env, (
        f"ENV PATH 가 앱 venv bin({app[0]}/bin)을 앞에 두지 않는다 — alembic·uvicorn 이 안 풀린다"
    )
    others = [path for path, _ in made if path != app[0]]
    leaked = [path for path in others if f"{path}/bin" in path_env]
    assert not leaked, f"앱 밖 venv 의 bin 이 PATH 에 있다 — 그 python 이 앱을 가린다: {leaked}"


def test_image_does_not_run_as_root():
    """분석기는 PR 의 신뢰할 수 없는 코드를 돈다 — 마지막 USER 는 root 가 아니어야 한다."""
    users = [args for keyword, args in instructions(_dockerfile()) if keyword == "USER"]
    assert users, "USER 지시어가 없다 — 컨테이너가 root 로 돈다"
    assert users[-1].split(":")[0] not in ("root", "0")


@pytest.mark.parametrize("dockerfile, expected", [
    ("RUN useradd --create-home app\nENV HOME=/home/app\nUSER 10001", "/home/app"),
    ("ENV A=1 HOME=/home/app\nUSER 10001", "/home/app"),
    ("ENV HOME /home/app\nUSER 10001", "/home/app"),  # 옛 형식 / legacy form
    # 🔴 RUN 앞 — root 로 도는 빌드 단계가 그 디렉터리에 root 소유 캐시를 남긴다
    ("ENV HOME=/home/app\nRUN npm ci\nUSER 10001", None),
    # 🔴 비슷한 이름·주석은 HOME 이 아니다
    ("ENV HOMEDIR=/home/app\nUSER 10001", None),
    ("# ENV HOME=/home/app\nUSER 10001", None),
])
def test_runtime_home_judgement_on_planted_dockerfiles(dockerfile, expected):
    assert runtime_home(dockerfile) == expected


def test_runtime_user_has_a_pinned_home():
    """🔴 HOME 이 비면 golangci-lint 가 빌드 캐시를 못 만들어 Go 파일이 조용히 「문제 없음」이 된다.

    Docker·runc 는 /etc/passwd 로 채워 주지만 모든 런타임이 그렇다는 보장은 없다(리뷰 실측).
    Without HOME, golangci-lint cannot create its cache and every Go file silently looks clean.
    """
    text = _dockerfile()
    assert runtime_home(text) == "/home/app"
    useradds = [argv for argv in all_invocations(text) if argv[:1] == ["useradd"]]
    assert len(useradds) == 1, useradds
    assert "--create-home" in useradds[0], useradds[0]
    assert useradds[0][-1] == "app", useradds[0]


# ── 조달 계약을 빌드가 집행한다 — 실패한 Railway 빌드는 옛 배포를 유지한다 ─────────

_CHECK = (
    "from src.analyzer.io.static import PROVISIONED_ANALYZERS as P, _binary_is_absent as a; "
    "import sys; m = [t for t in P if a(t)]; sys.exit(1 if m else 0)"
)


def _enforces_provisioning(script: str | None) -> bool:
    """스크립트가 `PROVISIONED_ANALYZERS` 를 읽고 **상수가 아닌** 값으로 `sys.exit` 하는가(AST)."""
    if script is None:
        return False
    nodes = list(ast.walk(ast.parse(script)))
    reads = any(
        isinstance(n, ast.ImportFrom) and n.module == "src.analyzer.io.static"
        and any(alias.name == "PROVISIONED_ANALYZERS" for alias in n.names)
        for n in nodes
    )
    exits = [
        n for n in nodes
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "exit"
        and isinstance(n.func.value, ast.Name) and n.func.value.id == "sys"
    ]
    return reads and any(call.args and not isinstance(call.args[0], ast.Constant) for call in exits)


@pytest.mark.parametrize("dockerfile, expected", [
    (f'COPY . .\nRUN npm run build && python -c "{_CHECK}"', True),
    # 🔴 소스 복사 전 — 그 시점엔 src 가 없다
    (f'RUN python -c "{_CHECK}"\nCOPY . .\nRUN npm run build', False),
    # 🔴 늘 0 으로 끝난다 — 분석기가 빠져도 빌드가 초록
    ('COPY . .\nRUN python -c "from src.analyzer.io.static import PROVISIONED_ANALYZERS; '
     'import sys; sys.exit(0)"', False),
    # 🔴 주석 속 확인은 실행되지 않는다
    (f'COPY . .\n# RUN python -c "{_CHECK}"\nRUN npm run build', False),
])
def test_provisioning_check_judgement_on_planted_dockerfiles(dockerfile, expected):
    assert _enforces_provisioning(final_check_script(dockerfile)) is expected


def test_build_fails_when_a_contracted_analyzer_is_missing():
    """🔴 소스 복사 뒤 마지막 RUN 이 조달 계약을 확인하고, 빠진 도구가 있으면 빌드를 실패시킨다."""
    assert _enforces_provisioning(final_check_script(_dockerfile())), (
        "마지막 RUN 에 PROVISIONED_ANALYZERS 확인(sys.exit(<판정>))이 없다 — 분석기가 빠진 이미지가 배포된다"
    )


@pytest.mark.parametrize("dockerfile, expected", [
    ("RUN curl -fsSL x -o y || echo 'WARNING: disabled'", 1),
    ("RUN curl -fsSL x -o y \\\n ||true", 1),  # 줄 이음 뒤 · 공백 없이도 연산자
    ('RUN python -c "print(1 || 2)"', 0),  # 따옴표 안 — 연산자가 아니다
    ("# RUN curl x || echo WARNING\nRUN curl -f x && tar xf y | tee z", 0),  # 주석 · 다른 연산자
])
def test_or_operator_judgement_on_planted_dockerfiles(dockerfile, expected):
    assert sum(or_operators(step) for step in run_steps(dockerfile)) == expected


def test_install_steps_never_swallow_a_failure():
    """🔴 설치 실패를 `|| echo WARNING` 으로 삼키지 않는다 — 삼킨 실패는 레이어 캐시에 박혀 이후 빌드로 배포된다."""
    swallowing = [step[:80] for step in run_steps(_dockerfile()) if or_operators(step)]
    assert not swallowing, f"RUN 에 `||` 가 있다 — 실패가 삼켜진다: {swallowing}"


# ── 빌드 컨텍스트 ─────────────────────────────────────────────────────────


def _docker_regex(pattern: str) -> re.Pattern:
    """`.dockerignore` 한 줄을 Docker(moby patternmatcher) 규칙의 정규식으로 옮긴다.

    `*` 는 `/` 를 넘지 않고 `**` 만 넘는다. 글자 모음의 부정은 `[^…]` 뿐이고 `[!…]` 의 `!` 는 그냥 글자다
    (`fnmatch` · `.gitignore` 와 다르다).
    Translate one line the way Docker does: only `**` crosses `/`, and only `[^…]` negates a class.
    """
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "[":
            end = pattern.index("]", i + 1) + 1
            out, i = out + pattern[i:end], end
        else:
            out, i = out + {"*": "[^/]*", "?": "[^/]"}.get(pattern[i], re.escape(pattern[i])), i + 1
    return re.compile(out)


def _excluded(path: str, patterns: list[str]) -> bool:
    """패턴이 경로 자신이나 상위 디렉토리에 맞으면 제외. 부정 패턴(`!`)은 이 저장소에서 쓰지 않는다(아래 단언)."""
    parts = path.split("/")
    candidates = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    return any(_docker_regex(pattern).fullmatch(cand) for pattern in patterns for cand in candidates)


def test_dockerignore_judgement_on_planted_patterns():
    """판정식 뒤집기 — 상위 디렉토리 제외는 하위를 덮고, 비슷한 이름·다른 깊이는 덮지 않는다."""
    assert _excluded("docs/workflow/deploy.md", ["docs"]) is True
    assert _excluded("src/x/__pycache__/a.pyc", ["**/__pycache__"]) is True
    assert _excluded(".env.local", [".env.*"]) is True
    assert _excluded("src/env_utils.py", [".env", ".env.*"]) is False
    assert _excluded("alembic.ini", ["alembic"]) is False
    assert _excluded("src/docs/x.md", ["docs"]) is False
    # `*` 는 폴더를 넘지 않는다 · `[!…]` 는 부정이 아니다 / `*` stays in one folder, `[!…]` does not negate
    assert _excluded("a/b.db", ["*.db"]) is False
    assert _excluded("a/b.db", ["**/*.db"]) is True
    assert _excluded("b.db~", ["*.db[!a-z]"]) is False
    assert _excluded("b.db~", ["*.db[^a-z]"]) is True


def test_dockerignore_keeps_secrets_out_of_the_image():
    """🔴 로컬 빌드 컨텍스트에는 개발 `.env` 가 있다 — 이미지에 실리면 레이어에 영구히 남는다.

    이름은 커밋 훅 시험과 한 목록을 쓴다 — 한쪽만 넓히면 여기서 red / the commit-hook tests share this list.
    """
    patterns = dockerignore_patterns()
    assert not any(p.startswith("!") for p in patterns), "부정 패턴은 아래 판정이 모른다"
    word = "x" + secrets.token_hex(4)  # 목록에 없는 이름 / names nobody listed
    unlisted = (f".env-{word}", f"{word}/.env.{word}", f"{word}/{word}.env", f"{word}.env~")
    carried = [name for name in (*ENV_FILES, *unlisted, ".git/config", ".dbpw") if not _excluded(name, patterns)]
    assert not carried, f"빌드 컨텍스트에 들어간다: {carried}"


@pytest.mark.parametrize("needed", [
    "src/main.py", "alembic/env.py", "alembic.ini", "requirements.txt",
    "package.json", "package-lock.json", "setup.cfg",
    *(path for path in NOT_ENV_FILES if path.startswith("src/")),
])
def test_dockerignore_keeps_what_the_runtime_reads(needed):
    """런타임·빌드가 읽는 경로를 빼면 이미지가 조용히 달라진다(setup.cfg = flake8·pylint 설정)."""
    assert DOCKERIGNORE.is_file(), ".dockerignore 가 없다"
    assert not _excluded(needed, dockerignore_patterns()), f"{needed} 이 빌드 컨텍스트에서 빠진다"
