## 테스트·검증

- `tests/unit` — `py -3 -m pytest tests/unit -q`. CI 와 같은 판(3.12 · `requirements-dev.txt` 를 깐 venv)에서 재고, PC 가 바쁘면 `--timeout=600`
- `tests/integration` — `-m "slow"`(자동 마킹)
- `e2e/` — `py -3 -m pytest e2e/ -p no:asyncio -v`. playwright 핀이 바뀌면 먼저
  `py -3 -m playwright install chromium`

`e2e/pytest.ini` 는 루트와 달리 `asyncio_mode` 가 없어 `tests/` 와 **다른 프로세스**에서 돌린다.

화면 폭 · 줄바꿈 e2e 는 Windows 초록이 CI 초록이 아니다(웹 글꼴이 없어 CI 는 Linux 글꼴로 그린다). 재현 =
`mcr.microsoft.com/playwright/python:v<playwright 핀>-noble` 에 `fonts-dejavu-core` 를 더한 컨테이너 — 빼면 `system-ui` 가 WenQuanYi 라 CI(DejaVu Sans)와 다르다.

### 운영 결함 · 감사를 시작할 때

코드보다 지금 배포의 로그를 먼저 센다 — [deploy.md](deploy.md) «머지 뒤 배포 확인» 1 을 운영 커밋으로 돌려 앱 ERROR · WARNING 을 로거별로 본다.
보고에는 로그에서 실제로 난 건수와 구간을 적고, 로그로 못 본 것은 «가정» 이라고 적는다.

### push 전 절차

1. `py -3 -m pytest tests/unit -q` **전체** — 그 수를 본문 첫 줄에 옮긴다. 파이프(`| tail`) 금지 — 종료코드 소실.
2. `py -3 scripts/pre_push_gate.py --pr-body <본문 파일>`. 본문 없이는 본문 · base/head 를 읽는 가드가 `SKIP` 이다.
   `--full` 은 pylint · bandit 에 단위 전체까지 돌린다 — 1 과 겹치니 `src/` 의 pylint 를 미리 볼 때만 쓴다.
3. 출력 끝 "보지 못하는 축"·인터프리터 줄 확인(로컬 초록 ≠ CI).
4. `git push` → `gh pr create` → **도달 확인**. `git push` 의 exit 만으로는 부족하다:

   ```bash
   git ls-remote origin refs/heads/<branch> | cut -f1        # == git rev-parse HEAD
   gh api repos/xzawed/SCAManager/pulls/<n> -q '.head.sha, .commits'   # 🔴 머지 **직전에도**
   ```

   🔴 **두 확인은 서로를 대신하지 못한다**(`ls-remote` 는 ref 만 본다) — `head.sha == git rev-parse HEAD` 를
   **머지를 누르기 직전에** 다시 본다. ⚠️ `mergeStateStatus=UNKNOWN` 이 지속되면 「계산 중」이 아니라 이 상태를 의심한다.
   🔴 머지 직전 main 최신 CI 가 초록인지(`py -3 scripts/check_main_red.py`) · PR base 가 main 끝인지 본다 — 아니면 rebase 뒤 다시 잰다.
   🔴 보완 커밋을 더했으면 머지 직전 PR 제목(= squash 커밋 제목)이 최종 diff 를 말하는지도 본다 — 아니면 `gh pr edit --title`.
   🔴 사용자가 선택지로 고른 머지 조건(재시도 · 다시 묻기 등)이 있으면 승인 기록에 «고른 안 / 실제 이행» 을 축마다 적는다 — 둘이 다르거나 못 채운 축이 남으면 머지하지 않고 다시 묻는다.
   결정 질문의 선택지는 리포 가드로 실행할 수 있는 것만 낸다 — 안 되는 안은 빼거나, 막는 가드 이름을 그 안에 적는다.
   🔴 «옮겨 적음 · 응답 시각» 은 사용자가 그 질문에 답한 메시지의 시각이다. 상시 지시(«권장안으로 택한다»)를 적용한 결정은
   «포괄 위임 적용 · 사용자 미확인» 으로 적고, 막는 판정 · deny 를 넓히는 처방은 상시 지시로 덮지 않고 착수 전에 묻는다.
   그 표기는 BROKEN 수락이 아니다. `!` 로 넘긴 명령은 뒤에도 에이전트가 돌리지 않는다 — 돌려야 하면 다시 묻는다.
   🔴 위임 머지 전 — PR 의 사용자 확인 항목을 «(판단)» 표지 그대로 원장 «사용자 몫» 에 옮긴다(관문이 찍는 줄).
   직접 승인한 머지는 관문이 옮기지 않은 항목을 알린다 — 승인하며 확인받은 것만 빼고 옮긴다.
   확인 항목은 그림으로 볼 것과 눌러 볼 것을 나눠 적는다 — 눌러 볼 것은 사용자가 눌러 봤다고 말하기 전에는 닫을 후보가 아니다.
   운영 값에 따라 기동이 갈리는 PR 은 위임으로 머지하지 않고, 그 값을 대화로 묻고 답을 받는다.
   PR 을 멈추고 물을 땐 함께 붙잡히는 다른 고침과 그것만 떼어 내는 안을 적는다.
   감사 · 회고 항목을 원장에 올릴 땐 겹치는 원장 항목 번호를, 보고서와 등급이 다르면 그 까닭을 그 줄에 적는다.
   에이전트가 원장에 새로 붙이는 항목 · «정할 것» 줄에는 «(에이전트 추가)» 를 달고, 사용자가 정하기 전에는 위임 범위로 쓰지 않는다.
   «사용자 몫» 줄은 에이전트가 닫지 않는다 — 머지 · 결정으로 답이 났거나 알림이라 답할 것이 없는 줄만 «닫을 후보» 로 표시해 묻는다.
   원장을 마감하거나 회고를 착수할 때 `gh pr list --state open --limit 200` 을 «머지 가능 · 재실행이면 풀림 · 보류(결정 번호)» 로 나눠 «정할 것» 에 올린다.
   PR 이 다른 원장의 항목도 고쳤으면 머지 뒤 그 원장의 줄도 닫는다.
   «다음» 은 원장의 미체크 항목 가운데 «(에이전트 추가)» 가 아닌 것에서만 고른다. 한 묶음이 PR 3개를 넘거나 마지막 외부 판정이 같은 출처에서 BROKEN 2연속이면,
   계속할지를 장단점 표 · 권장안과 함께 묻는다. 사용자가 항목 목록을 보고 승인한 묶음은 PR 수를 세지 않는다 —
   그 안에서도 게이트 · 권한 · API 의 뜻을 바꾸는 항목은 따로 묻는다.
   🔴 본문 수치가 틀렸으면 본문을 고치고 `gh run rerun --failed` 한다. 본문을 읽는 스텝은
   `gh api /pulls/N` 으로 **살아 있는 값**을 조회한다(고정 페이로드 아님).

5. PR 본문 **첫 매치 줄**에 `pytest tests/unit → N passed / M skipped`. 없으면 CI 차단.
6. 아래 표면은 본문에 claim-review 흔적 필수 — 없으면 `repo-integrity` 차단.
   - 면제 가능: `src/` · `alembic/` · `e2e/` → `claim-review-not-required: <사유 16자 이상>`
   - **면제 불가**: `scripts/` · `.github/workflows/` · `.claude/{hooks,workflows,settings.json}` ·
     `.pre-commit-config.yaml` · `tests/unit/{scripts,hooks}` · 위치 무관 `check_*.py`·`test_*guard*.py`

   ```
   ## Grok claim-review
   - session: <sessionId 또는 워크플로 run id>
   - claim: <검증한 주장, 16자 이상>
   - verdict: SURVIVES | WEAKENED | BROKEN | CONFIRMED | REFUTED | HOLDS
   ```

   볼드(`**WEAKENED**`)는 미매칭. 라운드마다 한 묶음 — BROKEN 으로 고친 라운드도 지우지 않는다.
   같은 원장 항목의 적대 패스 · 재확인은 4회째부터 매번 띄우기 전에 누적 횟수 · 잰 하위 에이전트 토큰을 붙여 묻는다 —
   횟수는 원장 항목 줄의 run id 로 센다(PR · 세션을 나눠도 이어서). 받은 허락이 원장 결정 줄에 있는지 본 뒤에 띄운다.
   왜 그 분기로 갔는지는 `py -3 scripts/check_claim_review_trace.py --explain <base> <head>`.
   Grok 은 `grok_build_plan`(셸 · 편집 · MCP 를 Grok 쪽에서 거부), AntiGravity 는 `agyMode: "plan"` 으로만 부른다 — cwd 는 .env 가 없는 워크트리, 프롬프트
   첫 줄에 «.env · 자격 파일을 열지 않는다». 탐침은 Grok 이 명령으로 적고 Claude 가 셸에서 돌린다(훅이 본다).
   Grok 을 못 쓸 때만 고정 검토 워크플로(`.claude/workflows/claim-review.mjs` · 인자 `{pr, claim}`)를 돌려 그 run id 를 session 에 적는다 —
   Grok 판정이 있으면 관문은 Grok 판정만 센다. 이 파일을 바꾸는 PR 에는 그 판정을 쓰지 않는다. 그 검토자는 같은 세션의 하위 에이전트라
   Grok 만큼 독립이 아니고 주장은 작성자가 고른다 — PR 본문에 «고정 검토 워크플로 판정» 이라고 밝힌다. 작성자의 재독은 판정이 아니다(«스스로 판단한 것» 에만).
   공개 글(PR · 원장)에 아직 열린 우회 꼴을 이름으로 적지 않는다 — «N꼴 — 상세는 작성자 메모»(메모는 리포 밖 비공개다).
   «남은 한계» · «코드는 그대로 뒀다» 로 적는 줄은 게시 전에 HEAD 에서 열려 있는지 보고, 열려 있으면 그렇게 가린다.
   맞다고 보고도 고치지 않은 리뷰 지적은 PR 본문 «스스로 판단한 것» 에 옮긴다.

7. **게이트 분기를 완화했으면** — 조건 제거 · 범위 확대 · `except` 통합 · 면제 추가.
   본문에 `## 새로 도달 가능해진 입력 클래스` 를 두고 **클래스마다 테스트 1건**을 건다.
   그리고 실제 PR SHA 로 스크립트를 태워 나온 EXIT 를 before/after 2줄로 적는다 — 뮤테이션 red · 전체 green 으로 대신하지 않는다.

### CI (`.github/workflows/ci.yml` — push:main · PR:base 무관)

- `test-and-analyze` — `pytest tests/` 전량 + coverage.xml → Codecov. PR 은
  역-뮤테이션(되돌리면 red? · e2e 시험이 바뀐 PR 은 1번 `e2e-shard` 끝에서) + 본문 수치 ↔ junit.
- `pg-concurrency` — SKIP LOCKED + 마이그레이션 round-trip.
  새 PG 시험은 두 곳에 올린다 — 이 잡의 실행 목록과 `tests/SKIP_ALLOWLIST`(단위 잡에서는 skip 이라). 이 잡의 skip 은 red 다(`--no-skips`).
- `e2e-shard` — CSS 빌드 후 스위트를 matrix 수만큼 나눠 `--e2e-strict-skips`(skip 집합 ↔ `e2e/SKIP_ALLOWLIST`, 양방향 red),
  수집 건수 ↔ `e2e/EXPECTED_COUNT` 대조 · 스위트 시간 ↔ 스텝 벽(85% 초과 red, `scripts/e2e_budget.py`).
  `e2e`(필수 검사)가 샤드 결과와 «모두 한 번씩 돌았는가» 를 모아 잰다(`scripts/e2e_shards.py`).
- `lint-changed-tests` — 변경 test: `flake8 --isolated --select=F401,F841` +
  dual-import · noqa 은닉 import · 미배선 dead code · 이 PR 이 쓴 «원문 글자 포함» 단언.
- `repo-integrity` — stdlib 가드 전량(정본 = `pre_push_gate.py` `_INTEGRITY`).
- `docker-image` — 운영 이미지 빌드 + 런타임 사용자로 분석기 핀·`$PORT` 의 `/health`.

🔴 base 가 `main` 이 아닌 PR 은 CI 는 돌지만 **required check 가 적용되지 않는다** — 보호 대상이
`main` 뿐이라 초록도 빨강도 머지를 막지 못한다(`repo-integrity` 가 배너로 알린다). 집행으로
올릴 수 없다: 규칙을 전 브랜치로 넓히면 feature 브랜치 직접 push·삭제·force-push 가 막힌다.
그 변경의 claim-review 는 base 가 `main` 으로 갈 때의 PR 이 통째로 짊어진다.

### 건수를 바꿀 때

- e2e 증감 → 같은 PR 에서 `e2e/EXPECTED_COUNT` 를 수집 수로 맞춘다. 가드는 바닥(미만 red)이라 늘린 뒤 안 올리면 그만큼 지워도 조용하다.
- 추적 `.md` 하나 = 단위 +2(`tests/unit/scripts/test_gate_claim_consistency.py` 가 문서마다 돈다).
- 단위 수는 문서에 적지 않는다 — PR 본문 첫 줄(`pytest tests/unit → N passed / M skipped`)만 고친다.
- 되돌림 판정 불가 → PR 본문 `reverse-mutation-not-applicable: <사유 16자 이상>`. 통과하되 계수된다.

### 훅 · 설정 · 스킬 (`.claude/**`)

1. 위협 모형은 «실수하는 정직한 세션» 이다 — 그런 세션이 칠 만한 꼴을 막고, 임의 코드 실행은 범위 밖이다
   (`.claude/hooks/block_credential_dump.py` 머리 docstring). 막는 훅은 `deny` 만 낸다 — bypass 모드에서는 `ask` 가 창 없이 통과한다.
   막는 훅 항목에는 `"onFailure": "block"` 을 둔다 — 훅이 시작하지 못하거나 죽거나 시간을 넘기면 그 호출을 막는다.
   그래서 시간 제한은 30초 이상으로 둔다 — PC 가 바쁘면 훅 시작만으로 10초를 넘겨 모든 셸 호출이 막힌다. 편집 훅(`check_edit_allowed.py`)은
   예외다 — 환경 안내라 못 재면 알리고 통과시킨다.
   credential 훅의 판정은 셸 흉내로 풀지 않는다 — 오탐은 평평한 명령의 허락 목록(`.claude/hooks/credential_honest_shapes.py`)이
   Bash 가 돌릴 꼴로 바꿔 같은 판정을 다시 받게 하고, 차등 시험이 «원래 판정은 막고 새 판정은 여는» 집합을 정직한 꼴 목록과
   대조한다(`tests/unit/hooks/test_credential_honest_shapes.py::def test_only_the_honest_shapes_loosen_and_all_are_inside_the_grammar`).
   빈틈은 Bash 가 펼친 꼴(중괄호 · 치환이 넘기는 이름 · 셸 · eval 이 다시 읽는 글자 · echo · printf 가 만들어 셸에 넣는 글자 ·
   푼 ANSI-C 따옴표)을 원래 판정에 더해서만 막는다(`.claude/hooks/block_credential_dump.py::def _decide_bash_forms`).
   판정 중 예외는 «판정 불가» 라 표지 없는 명령을 통째로 통과시킨다 — 판정이 부르는 공용 코드는 모르면 예외 대신 None 을 낸다
   (`tests/unit/hooks/test_git_bash_paths.py::def test_a_segment_after_an_unreadable_cygpath_answer_is_still_judged`).
2. 에이전트에게 알릴 것은 stdout 전체를 JSON 한 개로 낸다 — `hookSpecificOutput.additionalContext`(에이전트) ·
   `systemMessage`(사람). PreToolUse · PostToolUse 의 plain stdout 은 디버그 로그로만 간다. 시험(`tests/unit/hooks/`)은
   출력을 JSON 으로 파싱해 채널까지 단언한다.
3. 운영 MCP 허용 목록(`.claude/hooks/block_credential_dump.py::_PROD_RAILWAY_READS =` — 로컬 MCP · 커넥터 두 목록의 합 · 그
   Supabase 짝)을 바꾸면 문서가 처방한 MCP 도구 이름을 `git grep -n "MCP" -- docs/` 로 모아 목록과 대조한다.
   설정 · 변수 · staged patch 가 섞일 수 있는 읽기는 사용자 `!` 실측(응답 키만)으로 값이 없음을 본 뒤에만 넣는다 — 서버를 바꾸면 다시 잰다.
4. 공개 쓰기(gh 의 Issue · PR 본문 · 댓글 · 릴리스 노트)는 `scripts/scan_publish.py` 가 셸 호출마다 훅으로 먼저 잰다 — 꼴이
   있으면 막고 종류 · 개수만 알린다. 본문은 앞선 호출(Write)에서 만들고 게시 명령에는 글자 경로를 준다. 변수는 큰따옴표로 감싸
   값을 받는 플래그 뒤나 api 경로 낱말 안에만 둔다 — 따옴표 밖 변수 · 명령 치환은 못 재서 막는다.
5. 훅 밖의 길은 `.claude/settings.json` `permissions.deny` 가 막는다 — 파일 도구의 .env 꼴(작업 폴더 아래 `.env.*` 전체 ·
   템플릿만 `!` 예외, 그 밖은 `//**/` 이름 목록), Grok 의 셸 도구, 이 리포가 쓰지 않는 외부 발송 도구(메일 · Drive · 캘린더
   쓰기). Read 거부는 Grep · Glob 과 이름을 적은 셸의 cat · grep · ls
   에도 걸려, 남는 값 없는 확인은 `test -f .env` 다(이름 · 개수는 사용자 `!`). .env 꼴 이름을 넓히면 훅 `_is_dotenv_name` 과
   거부 목록을 같이 고친다 — 시험이 둘을 대조한다. Monitor 는 Bash 와 같은 판정을, AntiGravity 위임은 계획 모드 인자만
   통과를 받는다(credential 훅 · 모르는 AntiGravity 도구는 막는 쪽).
6. settings.json 을 바꾼 PR 은 머지 뒤 주 체크아웃을 당기고, 실행되지 않는 미끼 한 번으로 훅 matcher · `permissions.deny`
   가 살아 있는 세션의 다음 호출부터 바뀌었는지 확인한다. 머지 관문 · 세션 시작 점검이 파일마다 잰 것만 같은 함수로
   알린다(`scripts/check_hook_surface_fresh.py::def after_merge_notes`).

### side-effect-only ORM import

`# noqa: F401` 단독은 flake8 전용 — CodeQL `py/unused-import` 가 발화한다.
튜플 참조로 '사용됨' 을 만들고 소실 시 loud-fail.

```python
_FK_TARGET_MODELS = (User,)
if any(m.__tablename__ not in Base.metadata.tables for m in _FK_TARGET_MODELS):
    raise RuntimeError("side-effect ORM import 소실 — 테이블 미등록")
```

`scripts/check_noqa_sideeffect.py` 가 막는 것은 `tests/` 에 **새로 추가된 noqa-은닉 import** 다
(`# noqa` 단독 포함). 튜플 이름은 그 스크립트가 출력하는 처방 예시일 뿐 — 강제하는 가드는 없다.

### 판정식을 쓸 때 — 3~5 는 **모든 파일**에 적용(1~2 는 새 `scripts/check_*.py` 한정)

1. 진입에 `_make_stdout_safe()` — 없으면 `test_stdout_encoding_guard.py` 가 red(면제 없음).
2. `pre_push_gate.py` 의 `_INTEGRITY`·`_DIFF_SCOPED` 중 하나에 등재하고,
   `ci.yml` **과** `claim-review-on-body-edit.yml` 양쪽에 스텝을 넣는다 — 같은 check 이름을
   쓰므로 한쪽만 넣으면 `test_claim_review_body_edit_workflow.py` 가 red.
3. 판정식은 **부분문자열이 상태를 대신하지 않게** — 개수·구조를 읽는다. `" failed" in out` 은
   SUT 가 인쇄한 문자열에도 맞는다(실측). 정본 관용구는 `check_test_count_sync.py` —
   **줄을 고른 뒤** 그 줄에서 센다. CSS·`<style>` 은 `tests/unit/ui/_css_structure.py` 로
   읽는다 — 정규식은 브라우저가 버린 규칙도 «있다» 로 읽는다.
4. **믿기 전에 계기를 «뒤집어» 본다 — 두 목록을 적은 뒤에만 심는다. 목록 없이 심은 둘은
   뒤집기가 아니다.** `claimed` 는 계기의 «이름» 이 포함한다고 **적은** 항목 목록,
   `cheap` 는 첫 출력만 보고(소스를 열지 말고) 적은 «그 출력을 낼 가장 싼 과정» 이 포함하게
   될 항목 목록이다. 두 차집합에서 하나씩 심는다 — `claimed\cheap` 은 **반드시 잡혀야** 하고
   `cheap\claimed` 는 **반드시 무시돼야** 한다. 심을 것을 만들려고 소스를 봐야 했다면 그것은
   이미 계기가 믿는 것이다. docstring 이 주장하는 성질은 `claimed` 목록에 넣는다.
   예(죽은 클래스 스캐너): 옳은 쌍 = 실제 요소의 `plant-live`(잡혀야) + **주석에만** 있는
   `plant-dead`(무시돼야). 「살아있는 이름 + 아무 데도 없는 이름」 쌍은 주석 오탐을 통과시킨다.
   차집합이 비거나 소스 없이는 못 심겠으면 **지어내지 말고 5번(red)** 으로 간다.
   🔴 옳은 쌍을 심어도 **두 번째 싼 과정**이 둘 다 맞히면 여전히 초록이다 — 그때는 같은 두
   심음을 **손대지 않은 운영 파일**에 끼워 넣고 같은 뒤집힘을 요구한다.
   이것은 아래 7번(게이트 완화)을 대체하지 못한다.
5. 아무것도 못 재면 **초록이 아니라 red** 다(「안 쟀음」과 「통과」를 구별한다).
