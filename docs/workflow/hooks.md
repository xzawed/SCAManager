## 훅 · 설정 · 스킬 (`.claude/**`)

push · 검토 · 판정식은 [verify.md](verify.md) 를 따른다.

1. 위협 모형은 «실수하는 정직한 세션» 이다 — 그런 세션이 칠 만한 꼴을 막고, 임의 코드 실행은 범위 밖이다
   (`.claude/hooks/block_credential_dump.py` 머리 docstring). 막는 훅은 `deny` 만 낸다 — bypass 모드에서는 `ask` 가 창 없이 통과한다.
   막는 훅 항목에는 `"onFailure": "block"` 을 둔다 — 훅이 시작하지 못하거나 죽거나 시간을 넘기면 그 호출을 막는다.
   그래서 시간 제한은 30초 이상으로 둔다 — PC 가 바쁘면 훅 시작만으로 10초를 넘겨 모든 셸 호출이 막힌다. 편집 훅(`check_edit_allowed.py`)은
   예외다 — 환경 안내라 못 재면 알리고 통과시킨다.
   credential 훅의 판정은 셸 흉내로 풀지 않는다 — 오탐은 평평한 명령의 허락 목록(`.claude/hooks/credential_honest_shapes.py`)이
   Bash 가 돌릴 꼴로 바꿔 같은 판정을 다시 받게 하고, 차등 시험이 «원래 판정은 막고 새 판정은 여는» 집합을 정직한 꼴 목록과
   대조한다(`tests/unit/hooks/test_credential_honest_shapes.py::def test_only_the_honest_shapes_loosen_and_all_are_inside_the_grammar`).
   두 번째 길은 명령이 아닌 heredoc 본문을 걷는 것이다 — 글(`.claude/hooks/block_credential_dump.py::def _without_text_heredocs`)과 코드(`.claude/hooks/block_credential_dump.py::def _without_code_heredocs`). 경계를 모르면 아무것도, 쓰임을 모르면 그 본문을 걷지 않는다. 고치면 `tests/unit/hooks/` 의 `test_credential_*heredoc*` 에 더한다.
   빈틈은 Bash 가 펼친 꼴(중괄호 · 치환이 넘기는 이름 · 셸 · eval 이 다시 읽는 글자 · echo · printf 가 만들어 셸에 넣는 글자 ·
   푼 ANSI-C 따옴표)을 원래 판정에 더해서만 막는다(`.claude/hooks/block_credential_dump.py::def _decide_bash_forms`).
   판정 중 예외는 «판정 불가» 라 표지 없는 명령을 통째로 통과시킨다 — 판정이 부르는 공용 코드는 모르면 예외 대신 None 을 낸다
   (`tests/unit/hooks/test_git_bash_paths.py::def test_a_segment_after_an_unreadable_cygpath_answer_is_still_judged`).
2. 에이전트에게 알릴 것은 stdout 전체를 JSON 한 개로 낸다 — `hookSpecificOutput.additionalContext`(에이전트) ·
   `systemMessage`(사람). PreToolUse · PostToolUse 의 plain stdout 은 디버그 로그로만 간다. 시험(`tests/unit/hooks/`)은
   출력을 JSON 으로 파싱해 채널까지 단언한다. 뒤에서 도는 훅(`asyncRewake` — 편집 시험)은 종료 코드 2 와 stderr 로만 닿는다.
3. 운영 MCP 허용 목록(`.claude/hooks/block_credential_dump.py::_PROD_RAILWAY_READS =` — 로컬 MCP · 커넥터 두 목록의 합 · 그
   Supabase 짝)을 바꾸면 문서가 처방한 MCP 도구 이름을 `git grep -n "MCP" -- docs/` 로 모아 목록과 대조한다.
   설정 · 변수 · staged patch 가 섞일 수 있는 읽기는 사용자 `!` 실측(응답 키만)으로 값이 없음을 본 뒤에만 넣는다 — 서버를 바꾸면 다시 잰다.
4. 공개 쓰기(gh 의 Issue · PR 본문 · 댓글 · 릴리스 노트)는 `scripts/scan_publish.py` 가 셸 호출마다 훅으로 먼저 잰다 — 꼴이
   있으면 막고 종류 · 개수만 알린다. 본문은 앞선 호출(Write)에서 만들고 게시 명령에는 글자 경로를 준다. 변수는 큰따옴표로 감싸
   `_VALUE_FLAGS`(`scripts/scan_publish.py::def _expands_into_arguments`)의 플래그 뒤(그 밖은 값을 글자로)나 api 경로 낱말 안에만 둔다 — 따옴표 밖 변수 · 명령 치환은
   못 재서 막는다(출력을 저장할 파일 이름, 읽기 호출이면 항목이 숫자뿐인 `for` 의 변수도 된다).
5. 훅 밖의 길은 `.claude/settings.json` `permissions.deny` 가 막는다 — 파일 도구의 .env 꼴(작업 폴더 아래 `.env.*` 전체 ·
   템플릿만 `!` 예외, 그 밖은 `//**/` 이름 목록), Grok 의 셸 도구, 로컬에서 코드를 돌리는 MCP 도구 둘, 이 리포가 쓰지 않는 외부 발송 도구(메일 · Drive · 캘린더
   쓰기). Read 거부는 Grep · Glob 과 이름을 적은 셸의 cat · grep · ls
   에도 걸려, 남는 값 없는 확인은 `test -f .env` 다(이름 · 개수는 사용자 `!`). .env 꼴 이름을 넓히면 훅 `_is_dotenv_name` 과
   거부 목록을 같이 고친다 — 시험이 둘을 대조한다. Monitor 는 Bash 와 같은 판정을 받고, 위임(AntiGravity ·
   Grok)은 .env 꼴이 없는 폴더의 계획 모드만 통과한다(credential 훅 · 모르는 AntiGravity 도구 · 못 재는 폴더는 막는 쪽).
6. settings.json 을 바꾼 PR 은 머지 뒤 주 체크아웃을 당기고, 실행되지 않는 미끼 한 번으로 훅 matcher · `permissions.deny`
   가 살아 있는 세션의 다음 호출부터 바뀌었는지 확인한다. 머지 관문 · 세션 시작 점검이 파일마다 잰 것만 같은 함수로
   알린다(`scripts/check_hook_surface_fresh.py::def after_merge_notes`).
