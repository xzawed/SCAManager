# 새 PC 셋업 — 리포 밖 자산

리포 안 절차 = [README §Running the server](../../README.md#running-the-server). 아래는 clone 밖 자산만.

1. **`.env`** — `cp .env.example .env`, 의미 = [env-vars.md](../reference/env-vars.md).
   값은 비-AI 채널로만(AI 세션·Issue·PR 붙여넣기 금지).
2. **메모리 · 전역 규칙** — 이 리포에서 Claude Code 를 한 번 연 뒤 `py -3 scripts/check_memory_refs.py` 를
   돌리면 첫 줄이 이 머신의 메모리 디렉토리다. 아직 없으면 «탐색 위치» · «기대 슬러그» 를 찍는다 — 그 아래
   `memory` 가 자리다. 거기에 **private** 메모리 리포를 `git clone` 한다(폴더 복사 금지 — 두 PC 의 메모리가
   갈라진다). 스크립트를 다시 돌려 찍히는 훅 설치 명령을 `!` 로 친다. 그 뒤로는 시작할 때 pull, 고치면
   바로 commit · push 다(자동 동기 없음). `%USERPROFILE%\.claude\CLAUDE.md` 는 private 경로로 옮긴다.
   메모리가 없어도 세션은 뜬다 — 없는 것은 이 스크립트만 알린다.
3. **MCP** — 리포에 `.mcp.json` 없음. 서버는 사용자 스코프(`~/.claude.json`)에 재등록(토큰 §1).
4. **`gh`** — `gh auth status` 에 `workflow` scope 없으면 `.github/workflows/**` PR 거부.
5. **`railway`** — `npm i -g @railway/cli` → 사용자가 `!` 로 `railway login` · 주 체크아웃에서 `railway link`. 없으면 머지 뒤 배포를 확인할 수 없다
   (연결 확인 = `railway status`).

## 검증 — 빠지면 실패 아니라 침묵

- `python -c "print(1)"` 이 exit 49 면 Store 스텁 — 훅·문서·명령은 `py -3` 만.
- `py -3 -m pytest tests/unit` · `py -3 scripts/pre_push_gate.py` 전건 통과
  (`--full` 은 pylint·bandit·단위까지). `make gate` 는 CI 동일 기준이 아니다.
- `py -3 -m pre_commit run --all-files` → 훅이 돈다(미등록 = 무반응 = 무보호).
- `src/static/css/dist/tailwind.css` 없으면 `base.html` 링크 404.
- 시작 배너에 `check_main_red.py` · `check_precommit_installed.py` 출력. advisory 라
  없어도 정상 진행 — 배선 의심.
