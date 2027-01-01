---
name: retrospective
description: 5+1 다중 에이전트 회고 실행 (정책 8) — loop-until-dry + 전건 cross-verify
---

## 절차
1. 범위는 기계에서 얻는다 — **디스패치 직전** 실행, 손 조립 금지:

   ```bash
   py -3 scripts/retro_scope.py --json
   ```
   출력을 `context` 로 넘긴다. `unmeasured` 가 남으면 그 축은 안 쟀다(`head-not-main` → `main` 에서).
   `records_expired_prs`(보존 기간 지남) · `records_missing_prs`(이 PC 에 없음) = 세션 기록이 없을 수 있는 PR — 본문 · 커밋으로만 대조.
   `unowned_branches` = 열린 PR 이 없는 원격 브랜치 — 원장에 없으면 처분(채택 · 삭제)을 사용자에게 묻는다(`null` = 안 쟀다).
   `ok:false` 면 직전 회고 경계 SHA 를 주고 다시:
   `py -3 scripts/retro_scope.py --json --since <sha>`
   회고는 전용 워크트리(`git worktree add <경로> origin/main`)에서 돌린다 — 다른 세션 · 에이전트와 작업 트리를
   나누면 실측이 섞인다.
2. `Workflow({ scriptPath: '<repo-abs>/.claude/workflows/retrospective.mjs', args: { scope, context, domains?, agent_cap, tree } })` — 절대경로 필수. `tree` = 1단계에서 만든 전용 워크트리의 절대경로(없으면 에이전트가 세션의 작업 폴더를 읽는다)이고, 회고가 끝날 때까지 지우거나 커밋하지 않는다. `area=<관점>` → `domains` ∈ process/code/docs/decision/tooling. 착수 질문의 상한은 에이전트 수로 묻고 동의한 수를 `agent_cap`(양의 정수)으로 넘긴다 — 워크플로는 하위 에이전트 총 토큰을 잴 수 없다(`budget.spent()` 는 턴 전체의 출력 토큰). 상한은 새 단계(라운드 · gap · 보강)를 띄울지만 막고 띄운 단계는 끝까지 돈다 — 첫 라운드는 상한과 무관하게 돌고 범위 산출 2 + 관점 수 + 겹침 묶기 1 + finding 수 × 1~3 에이전트가 든다. 비용은 직전 보고서 실측의 에이전트당 하위 에이전트 토큰 × 그 수로 적고, 상한을 넘을 수 있다는 것을 같이 적는다. 착수 질문에는 직전 원장이 «다음 회고 전» 으로 정한 미해결 항목을 «지금 착수하는 안» 의 단점으로 적는다. 세션 시작 뒤 바뀐 상시 지시(중단 · 금지 · 메모리 커밋)는 `context` 에 옮긴다 — 하위 에이전트는 세션 시작 때의 메모리를 받는다. Workflow 호출 직전과 완료 직후에 Bash 도구로 `date -u +%FT%TZ` 를 적어 둔다.
3. 반환 `{rounds, findings_total, verdict_coverage, confirmed[], unverified_findings[], scope_drift_during_run, budget, roi}` → `docs/reports/YYYY-MM-DD-retrospective.md` (P0/P1/P2 · ROI · `false_positives` 표). 첫 표에 분석 종료 `head`(반환 `analysis_head` — 에이전트가 읽은 main SHA. 도는 동안 머지된 PR 은 그래서 다음 창에 든다)와 실행 시작 · 종료(UTC)를 적는다. `scope_recheck` 가 `not-measured` 면 «실행 중 머지 없음» 이 아니라 «안 쟀다» 로 적는다. `verdict_coverage < 1.0` → 재실행/수동 확인. 확정 항목에 `also_reported`(같은 결함으로 묶여 따로 검증하지 않은 보고)가 있으면 그 항목 아래에 제목을 옮기고, 묶은 수(`roi.grouped`)를 ROI 표에 적는다. `false_positives` 표의 사유는 자르지 않는다 — 길면 `<details>` 로 접고, R-3 이면 «상세는 작성자 메모» 로 바꾼다. ROI 표에 1단계 출력의 `claim_review`(창의 claim-review 반증률)를 `by_source`(외부 검토 · 내부 워크플로)로 나눠 옮긴다 — `null` 이면 «안 쟀다». 반환 `budget`(동의한 에이전트 상한 · 띄운 에이전트 · 넘긴 수 · 상한으로 건너뛴 단계)과 Workflow 완료 알림의 하위 에이전트 토큰을 ROI 표에 동의한 범위와 나란히 옮긴다. 훅 정밀도 창은 [직전 보고서의 실행 종료, 이번 실행 시작) 이다 — 직전 보고서에 실행 종료가 없으면 그 보고서를 추가한 커밋의 커미터 시각(UTC)을 쓴다. 창 안에 든 다른 회고 실행(재실행 포함)의 구간 줄은 분자 · 분모에서 모두 뺀다. 그 창의 거부 기록(`~/.scamanager/hook-denials.jsonl` — 값 없이 시각 · 종류 · 사유 · 하네스 표지(`session` · `tool_use`, 없으면 `synthetic`) · 명령 sha256 · 길이)을 세션 기록과 대어 «정직한 명령의 거부» 를 센다 — `synthetic` 줄(훅을 직접 부른 탐침 · 시험)은 분자 · 분모에서 빼고, 표지가 아예 없는 줄(표지 도입 전 기록)은 sha256 으로 세션 기록과 대 보고 못 대면 분자 · 분모에서 뺀다. 게시 전 검사의 «못 읽은 본문» 줄은 `branches`(못 읽은 갈래의 고정 어휘)로 나눠 센다. 정직한 명령의 거부가 창 거부의 10% 를 넘거나 같은 오탐 꼴이 두 번 나오면 그 훅을 이번 회고의 P1 로 올리고, 갈래마다 창 거부 수를 붙여 막는 쪽으로 둘지 묻는다. 세션 기록의 운영 접근 서술(«읽기 전용 확인» 등)은 허용된 운영 채널 기록(`~/.scamanager/hook-production-allows.jsonl` — 같은 꼴에 사유 대신 채널)과 대 본다. 두 기록 파일은 감사 대상인 에이전트가 옮기거나 줄이지 않는다 — 정리는 근거를 적고 사용자가 정한 뒤에 하고, 옆 파일로 옮긴 줄이 있으면 함께 읽는다.
4. 보고서에 «문서 등급» 절을 둔다 — ① 메모리 폴더(= `py -3 scripts/check_memory_refs.py` 첫 줄)에서
   `py -3 tools/read_freq.py --write-snapshot` 을 돌려 열람 분포 · 후보를 옮긴다(스냅숏은 PC 마다 따로다)
   ② 직전 보고서의 분석 종료 `head` 이후 `git diff --stat <그 head>..HEAD -- CLAUDE.md docs/workflow` 와 그 구간 PR 본문의
   `doc-growth:` 줄을 표로 ③ 합치거나 강등할 곳을 확정 항목 후보로 올린다 — 파기 · 강등은 사용자 결정이다.
5. 확정 목록은 `[WBS]` Issue 하나로 등재한다. fix 는 사용자 결정(자동 수정 금지).
   - 처리 순서를 묻는 질문에는 «제품 동작 · 운영 · 도구와 가드 · 문서» 별 남은 건수와, 직전 회고 뒤 머지된 PR 의 같은 부류별
     수를 표로 붙인다 — 제품이 밀리고 있는지를 사용자가 보고 고르게.
   - 처리 순서는 사용자가 정한다 — «문서 · 절차는 맨 뒤» 같은 부류 정렬을 기본으로 두지 않는다(그 정렬이 절차 묶음을
     한 번도 닫지 못했다). 다음 할 일은 Issue 머리의 «다음» 줄이 갖는다 — 메모리에만 두지 않는다.
     그 줄에는 지금 할 일만 적고 끝난 일은 항목 줄 · 결정 줄에 둔다(본문 한도 65,536자).
   - 결정 질문은 권장안을 먼저 원장에 적고 묻는다. «권장안대로» 같은 포괄 답은 그때 원장에 적힌 권장안에만 적용하고,
     답은 원문 그대로 항목의 결정 줄에 남긴다(민감한 결정은 «내용은 작성자 메모» 로만).
   - P0 를 «채널»(명령 · 도구의 꼴)로 확정한 날, 그 채널을 막는 임시 deny(훅 한 줄)를 원장 첫 결정 질문으로 올린다 —
     권장안 = 본 수정보다 먼저 넣는다. 본 수정이 올 때까지 그 채널이 열려 있지 않게 한다.
   - 항목을 닫기 전 · 회고 착수 전, 머지된 PR 본문의 «원장 … P#-##» 참조와 체크 상태를 대조한다 — 해소를 적은 PR 이
     있는데 미체크면 체크하고, 체크인데 해소 PR 이 없으면 근거를 적는다.
   - 원장의 «다음 회고에서 잴 것» 줄을 재어 결과를 보고서와 그 줄에 적고, 답할 것이 없어진 «사용자 몫» 줄은 근거와 함께
     «닫을 후보» 로 올린다 — 닫는 것은 사용자가 정한다.

## 규율
- 5+1(내부 self-verify)과 opus 적대 리뷰는 2-layer 독립 — 상호 생략 금지.
- cross-verify 생략은 1차 P0 ≥ 8 + 5 관점 모두 P0 ≥ 1 + 사용자 빠른 진행 신호 AND 시만.
- 단일 작업일 dispatch ≥ 5회 = 사전 확인.
- 실행 전 예상 비용 1줄 보고.
