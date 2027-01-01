## 이벤트 → 점수

진입 = `src/webhook/providers/github.py::add_task(run_analysis_pipeline` (BackgroundTask). 동시 상한 `src/constants.py::PIPELINE_MAX_CONCURRENCY` — 대기분은 리포 행이 있으면 대기 전에 흔적(3.)을 남긴다. 본문에서 재진입 금지. 이하 좌표는 `src/worker/pipeline.py`.

1. 메타 추출(`::def _extract_event_metadata`). sha 가 비었거나 all-zeros 면 슬롯 없이 반환(`::def _is_blank_sha`).
2. 소유자 · 토큰 확인 + sha 중복 판정(`::def _ensure_repo`). 등록하지 않는다 — 소유자나 토큰이 없으면 분석 없이 끝낸다. 중복이면 흔적만 지운다(`::def _clear_trace_of_analyzed_commit`). 이벤트보다 좁게 본 행 — CLI 훅 행, PR 이벤트가 만난 push 행, 대상 브랜치가 바뀐(`::def is_base_change`) 그 PR 의 행 — 은 중복이 아니라 제자리 교체 대상(`::def _yields_to`).
3. `_begin_attempt`(`::_begin_attempt(_review_repo_id`) 는 비싼 작업 **앞**, `_finish_attempt`(`::def _finish_attempt`) 는 정상 종료에서만 — 이 실행이 대신하는 흔적만 지운다(`src/repositories/analysis_attempt_repo.py::def _covered_by`).
4. 파일 수집(`::def _collect_files`) — 동기 I/O 는 `asyncio.to_thread` offload. PR 의 head 가 이 커밋이 아니면 다시 물은 뒤 건너뛴다(`src/github_client/diff.py::_HEAD_WAITS =`).
5. 병렬 실행(`::asyncio.gather(*`) — `_run_static_with_timeout` + `review_code`.
   - 정적: 파일별 순차(semgrep · pylint 는 여러 파일을 한 번에 — `src/analyzer/io/static.py::def tool_batches`), deadline(`::PIPELINE_ANALYSIS_TIMEOUT =`), 도구당(`src/constants.py::STATIC_ANALYSIS_TIMEOUT`). 초과 시 완료분 보존 + `incomplete`.
   - AI: `src/analyzer/io/ai_review.py::async def review_code`. diff 절단(`src/analyzer/pure/review_prompt.py::def _fit_diff`) · GitHub 이 빼고 준 diff(`src/github_client/diff.py::def _mark_omitted_patches`) → `truncated`, 모델 = 저장값을 푼 판(`src/shared/model_catalog.py::def resolve_model` · 기본값 `src/config.py::claude_review_model:`) · effort = 리포 값 → `CLAUDE_CALL_EFFORT` · 출력이 잘리면 낮은 effort 로 한 번 더(`src/analyzer/io/ai_review.py::async def _ask_again_if_cut`).
     Claude 호출은 `src/shared/claude_call.py::async def create_json_message` 로만(effort · 서버 대체 · 거절 재시도 · 새 판 거부 대체). 🔴 비용 행은 시도마다 하나 — 마지막 응답은 호출부가 파싱 뒤 `record_response`(잘려서 다시 물은 답은 묻기 전에 `error`), 취소 · 기한에 걸린 시도는 `Unfinished.flush`(빠뜨리면 행이 없다).
6. 채점(`::calculate_score(a`) → 저장·게이트(`::         await run_gate_check(`, PR 만 `run_gate_check`) → 알림(`::_send_notifications(notify_tasks:`).
   저장 직전 부른 분석기의 `--version` 을 루프 밖에서 읽어(`::await _probe_static_provenance(`) 행에 출처(`static_provenance`)를 싣는다.

## 점수

`src/scorer/calculator.py::def calculate_score` — 코드품질 25 + 보안 20 + 커밋 15 + 방향성 25 + 테스트 15.
감점(`AnalysisIssue.category` 기준, 도구명 무관): code_quality error −3 / warning −1(상한 25), security error −7 / warning −2. AI raw 20·20·10 → 15·25·15 스케일, 실패 시 기본값 13·21·10 + `ai_defaults_applied`. 등급 기준(`src/constants.py::GRADE_THRESHOLDS:`).

## 불완전 마커

미분석이 만점으로 머지되지 않게 `result` 에 실어 게이트로 넘긴다. 분석 · 등록 · 머지를 막는 조건을 바꾸면 README 두 벌의 «정적 분석이 미완료일 때» · «문제 해결» 표도 같은 PR 에서 고친다.

- `static_analysis_incomplete`(`::result_dict["static_analysis_incomplete"] = True`) — deadline 초과 · 분석기가 읽었을 파일이나 GitHub 이 답하지 않은 모르는 파일의 글을 못 얻음 · 언어를 아는 파일의 글도 diff 도 못 얻음(`src/github_client/diff.py::def _unread`) · 읽는 양의 상한 초과(`src/github_client/diff.py::_MAX_FILES =`) · 서브모듈 · 파일 하나라도 미완료(도구 타임아웃 · 크래시 · 깨진 파일 · 조달 분석기 부재 · 그 파일을 못 돎).
- `ai_review_truncated`(`::ai_review_truncated"`) — 입출력 절단. 점수는 유지한다.
- `static_uncovered_languages`(`::"static_uncovered_languages": sorted({`) — 지원 분석기 없음(글을 못 얻은 파일 · tflint 이 읽지 않는 `.hcl` 포함). 차단하지 않고 가시화만.
- `static_no_dedicated_observers`(`::def _aggregate_no_dedicated_observers`) — 지원은 되나 전담 분석기가
  하나도 안 돎(범용 semgrep 만 · 전담이 `src/analyzer/pure/registry.py::class FileNotReadable` 을 올림). 같은 계약 — 차단하지 않고 가시화만. 새 분석기가 범용이면
  클래스에 선언한다(`src/analyzer/io/tools/semgrep.py::is_generic = True`). 프로토콜 속성으로는
  선언하지 않는다 — `runtime_checkable` 이 인스턴스에 요구해 미선언 어댑터가 전부 떨어진다(실측 3건 red).
- `static_suppressions_added`(`src/analyzer/pure/suppressions.py::def count_added_suppressions`) — 더해진 검사 억제 주석의 줄 수. 알림에만 보인다(점수 · 게이트 · 신뢰도는 읽지 않는다).
- 신뢰도 판정 = `src/scorer/reliability.py` — `should_null_persist_score`(AI 실패만 컬럼 NULL) / `score_is_unreliable`(그 외는 집계만 제외 — 못 읽은 언어는 전담 분석기가 읽은 파일이 하나도 없을 때만).

## 분석기 추가

1. `src/analyzer/io/tools/<도구>.py` 작성 — `name`·`category` + `supports(ctx)`·`is_enabled(ctx)`(`shutil.which`)·`run(ctx)`. 본보기 `src/analyzer/io/tools/eslint.py::did not produce JSON`.
2. `run` 은 `subprocess.run(..., timeout=STATIC_ANALYSIS_TIMEOUT, check=False, env=tool_env())`(도구가 환경변수를 더 요구하면 `src/analyzer/io/tools/_common.py::_TOOL_ENV_NAMES =` 에 이름을 더한다). `TimeoutExpired` 는 `ctx.timed_out = True` 후 `[]` 반환(예외 금지). 비-JSON stdout 과 도구가 실패로 쓰는 종료 코드는 JSON 이 와도 `RuntimeError`(`src/analyzer/io/tools/semgrep.py::if r.returncode != 0:`).
3. 모듈 하단 `register(...)` + `static.py` 상단 import 1줄(로드 시 자동 등록).
4. 조달한 바이너리는 `src/analyzer/io/static.py::PROVISIONED_ANALYZERS:` 에 등재. 등재분 부재 = 배포 회귀 → `incomplete` 차단, 미등재분 부재 = 미제공 → 가시화만.
   등재분이 바이너리는 있는데 그 파일을 못 돌아 분석기가 0개여도 `incomplete` — 단 그 파일을 보는 도구를 `disabled_tools` 로 하나라도 껐으면 올리지 않는다. 끈 도구 자체는 부재로도 세지 않는다.
5. 새 언어면 `src/analyzer/pure/language.py::_EXTENSION_MAP:` 확장자 맵 + `review_guides/tier{N}/<lang>.py` + `src/analyzer/pure/review_guides/__init__.py::_GUIDE_MAP:` 1줄.
6. `tests/unit/scripts/test_analyzer_provenance.py::_PROVENANCE = ` 에 `(바이너리, 조달모드, optional 사유)` 를 등재한다 — 미등재는 CI FAIL. 조달하지 않으면 `optional_absent_ok` + 사유. 바이너리 이름이 도구명과 다르면
   `src/analyzer/io/static.py::_BINARY_OVERRIDES:` 에 매핑한다 — 없으면 조달했는데 부재로 판정되고 행의 판도 null 이다.

## 새 Claude 모델의 요율 넣기

비용이 «추정» 으로 표시되는 모델(`src/shared/claude_metrics.py::def is_estimated_rate`)이 생기면:

1. Anthropic 가격 페이지의 값을 `src/shared/claude_metrics.py::_LISTED_RATES: dict` 에 판 id 로 넣는다 — 캐시 읽기 · 프롬프트 길이 구간까지. `tests/unit/shared/test_claude_model_rates.py::def test_listed_model_rates_match_the_pricing_page` 에 같은 값을 더한다.
2. 추정에 쓴 요율(같은 계열의 가장 새 판)과 다르면 그 모델의 지난 비용 행을 다시 매기는 마이그레이션을 같은 PR 에 넣는다 — 본보기 `alembic/versions/0052_reprice_claude_calls_by_model.py`(요율은 그 파일에 고정).

## 검증

```bash
py -3 -m pytest tests/unit/analyzer tests/unit/scorer tests/unit/worker
py -3 -m pytest tests/integration/test_static_analyzer.py
```

외부 린터는 실바이너리 통합 테스트를 같은 PR 에 넣는다(`test_eslint_analyzer.py`) — mock 은 무분석을 못 잡는다.
분석기 판 · 고정 룰 · 설정을 바꾸면 CI docker 잡의 출력 오라클이 고정 시료(`tests/fixtures/analyzer_oracle/`) 결과를 기대값과 대조한다 — 달라지면 같은 이미지에서 기대값을 다시 만들어 같은 PR 에 커밋한다(명령은 `scripts/analyzer_oracle.py` 머리 · 그 diff 가 점수 영향 증거).
