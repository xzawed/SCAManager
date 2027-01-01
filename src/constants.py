"""SCAManager 전역 상수 — 점수 체계, 분석 도구, 파이프라인 설정.
SCAManager global constants — scoring system, analysis tools, pipeline configuration.
"""

# ── 점수 배점 ──────────────────────────────────────────────────────────────
# ── Scoring weights ────────────────────────────────────────────────────────
CODE_QUALITY_MAX = 25       # pylint + flake8 기반
SECURITY_MAX = 20           # bandit 기반
COMMIT_MSG_MAX = 15         # Claude AI 0-20 → 0-15 스케일링
AI_REVIEW_MAX = 25          # Claude AI 0-20 → 0-25 스케일링
TEST_COVERAGE_MAX = 15      # Claude AI 0-10 → 0-15 스케일링

# ── 정적 분석 감점 가중치 ────────────────────────────────────────────────
# ── Static analysis deduction weights ────────────────────────────────────
PYLINT_ERROR_PENALTY = 3    # code_quality error 1건당 감점
PYLINT_WARNING_PENALTY = 1  # code_quality warning 1건당 감점
CQ_WARNING_CAP = 25         # code_quality warning 감점 상한 (구 PYLINT+FLAKE8 합산)
BANDIT_HIGH_PENALTY = 7     # security error 1건당 감점
BANDIT_LOW_PENALTY = 2      # security warning 1건당 감점

# ── AI 기본값 (API 미설정·실패·empty_diff 시) ─────────────────────────
# ── AI defaults (when API key missing / call failure / empty diff) ───────
AI_DEFAULT_COMMIT = 13      # commit_score 기본값 (스케일링 후)
AI_DEFAULT_DIRECTION = 21   # ai_score 기본값 (스케일링 후)
AI_DEFAULT_TEST = 10        # test_score 기본값 (스케일링 후)
# AiReviewResult 생성 시 사용하는 raw 스케일 기본값 (스케일링 전) — hook.py(_coerce_ai_scores 폴백) +
# analyzer/io/ai_review.py(_default_result) 양쪽 사용.
# Raw-scale defaults for constructing AiReviewResult (before scaling) — used by both
# hook.py (_coerce_ai_scores fallback) and analyzer/io/ai_review.py (_default_result).
# 스케일링 후 결과가 파이프라인 기본값(AI_DEFAULT_*)과 일치하도록 역산
# Back-calculated so post-scaling values equal pipeline defaults (AI_DEFAULT_*)
AI_DEFAULT_COMMIT_RAW = 17  # raw 0-20 → round(17*15/20) = 13 = AI_DEFAULT_COMMIT
AI_DEFAULT_DIRECTION_RAW = 17  # raw 0-20 → round(17*25/20) = 21 = AI_DEFAULT_DIRECTION
AI_DEFAULT_TEST_RAW = 7     # raw 0-10 → round(7*15/10) = 10 = AI_DEFAULT_TEST

# ── 등급 임계값 ────────────────────────────────────────────────────────────
# ── Grade thresholds ────────────────────────────────────────────────────────
GRADE_THRESHOLDS: dict[str, int] = {"A": 90, "B": 75, "C": 60, "D": 45}
# F는 45 미만 (GRADE_THRESHOLDS 중 가장 낮은 값 미만)
# F is below 45 (below the lowest value in GRADE_THRESHOLDS)

# ── 등급 이모지 / 색상 (단일 출처 — notifier·CLI 모두 여기서 import) ──────
GRADE_EMOJI: dict[str, str] = {
    "A": "🟢", "B": "🔵", "C": "🟡", "D": "🟠", "F": "🔴",
}
# Discord embed color (integer)
GRADE_COLOR_DISCORD: dict[str, int] = {
    "A": 0x10B981, "B": 0x3B82F6, "C": 0xF59E0B, "D": 0xF97316, "F": 0xEF4444,
}
# CSS/HTML hex color
GRADE_COLOR_HTML: dict[str, str] = {
    "A": "#10b981", "B": "#3b82f6", "C": "#f59e0b", "D": "#f97316", "F": "#ef4444",
}
# ANSI terminal color code
GRADE_COLOR_ANSI: dict[str, int] = {
    "A": 32, "B": 34, "C": 33, "D": 33, "F": 31,
}

# ── AI 스코어 raw 범위 (Claude 반환 범위 — 스케일링 기준) ──────────────────
AI_RAW_COMMIT_MAX = 20      # commit_score raw 범위 상한 (0-20)
AI_RAW_DIRECTION_MAX = 20   # ai_score raw 범위 상한 (0-20)
AI_RAW_TEST_MAX = 10        # test_score raw 범위 상한 (0-10)

# ── 알림 채널 표시 한도 ─────────────────────────────────────────────────────
# ── Notification channel display limits ──────────────────────────────────────
COMMIT_SHA_DISPLAY_LENGTH = 7    # 커밋 SHA 표시 자릿수 (short hash)
NOTIFIER_MAX_ISSUES_SHORT = 5    # Telegram·Discord·Slack 이슈 표시 상한
NOTIFIER_MAX_ISSUES_LONG = 10    # Email·GitHub Comment 이슈 표시 상한
NOTIFIER_MESSAGE_TRUNCATE = 80   # 이슈 메시지 1건 최대 길이 (문자 수)

# ── 채널별 메시지 크기 한도 ─────────────────────────────────────────────────
# ── Per-channel message size limits ──────────────────────────────────────────
TELEGRAM_MAX_MESSAGE_LENGTH = 4096    # Telegram API sendMessage text 최대 길이
DISCORD_EMBED_DESC_MAX_LENGTH = 4096  # Discord embed description 최대 길이
N8N_BODY_MAX_BYTES = 8192            # n8n relay 시 issue body 최대 바이트

# ── HTTP 클라이언트 설정 ─────────────────────────────────────────────────────
# ── HTTP client configuration ────────────────────────────────────────────────
HTTP_CLIENT_TIMEOUT = 10.0  # 외부 API 호출 타임아웃 (초)
GITHUB_API = "https://api.github.com"  # GitHub REST API 기본 URL (단일 출처)

# ── Gate 기본 임계값 (단일 출처 — config_manager·api·models·ui 공유) ─────────
# ── Gate default thresholds (single source — shared by config_manager/api/models/ui) ──
GATE_DEFAULT_APPROVE_THRESHOLD = 75   # approve_threshold 기본값
GATE_DEFAULT_REJECT_THRESHOLD = 50    # reject_threshold 기본값
GATE_DEFAULT_MERGE_THRESHOLD = 75     # merge_threshold 기본값

# ── 이슈 집계 상한 (단일 출처 — 리포 인사이트 · 대시보드 카드 · MCP 도구 설명) ─────────
# ── Issue-aggregate cap (single source — repo insights, dashboard cards, MCP tool text) ──
# 이슈 집계(반복 이슈 · 보안 HIGH · 카테고리 · 문제 파일 · AI 제안)가 읽는 기간 안 최근 분석 수 — 결과 JSON 을 읽는
# Python 루프 O(N×이슈수) 상한. 점수 지표에는 걸지 않는다. 쓰는 쪽은 `constants.X` 로 **부를 때** 읽는다 — 시험이
# 이 한 곳만 바꿔 세 곳이 따라오는지 잰다(`tests/unit/services/test_issue_aggregate_cap_single_source.py`).
# Latest analyses in the window the issue aggregates read (caps the JSON loop); score metrics are not
# capped. Consumers read `constants.X` at call time so one patch here moves all three.
ISSUE_AGGREGATE_MAX_ANALYSES = 30

# ── AI 인사이트 생성 한도 (회고 원장 L17 P2-7 — `src/services/insight_cost_guard.py`) ─────────────
# ── AI insight generation limits (retro ledger L17 P2-7) ──────────────────────────────────────────
# 생성 기간은 화면이 주는 값으로만 — 그 밖은 덮는 가장 작은 값으로 맞춘다. 두 화면의 기간 링크가 이 값을 그린다.
# 하루 한도 = 그 사용자에게 귀속된 Claude 호출 수(UTC 하루) — 닿으면 마지막 결과와 «오늘 한도».
# Generation windows are the on-screen values only (others snap up); both pages draw their period links from
# these. The daily cap counts Claude calls attributed to the user in a UTC day.
INSIGHT_DAYS_DASHBOARD = (1, 7, 30, 90)
INSIGHT_DAYS_REPO = (7, 30, 90)
INSIGHT_GENERATIONS_PER_USER_PER_DAY = 50

# ── 언어 가이드 임계값 (review_prompt._select_guide_modes) ─────────────────
LANG_GUIDE_ALL_FULL_MAX = 3    # N<=3: 모든 언어 full 모드
LANG_GUIDE_TIER1_FULL_MAX = 6  # 4<=N<=6: Tier1 full, 나머지 compact
LANG_GUIDE_TOP3_FULL_MAX = 10  # 7<=N<=10: 상위 3개 full, 나머지 compact
LANG_GUIDE_COMPACT_LIMIT = 5   # N>10: 상위 5개만 compact, 나머지 이름만

# ── 머지 검증자 (2nd-LLM cross-vendor 거버넌스 가드) ─────────────────────
# ── Merge verifier (2nd-LLM cross-vendor governance guard) ────────────────
OPENAI_VERIFIER_TIMEOUT = 60.0      # OpenAI 검증 호출 타임아웃(초) — Claude review 60s 와 대칭
# OpenAI verifier call timeout (seconds) — symmetric with Claude review 60s
VERIFIER_DIFF_CHAR_CAP = 60000      # 검증자 diff 상한(문자, ~15k 토큰) — 초과 시 OpenAI 미호출 + fail-closed 차단(대형 PR 수동 머지)
# Verifier diff cap (chars, ~15k tokens) — over cap → skip OpenAI + fail-closed block (large PRs go to manual merge)
VERIFIER_MAX_OUTPUT_TOKENS = 8192   # 검증자 응답 토큰 상한 — 소형 JSON + (gpt-5 계열) reasoning 여유
# Verifier response token cap — small JSON + headroom for (gpt-5-class) reasoning (2048 risked exhaustion)

# ── 분석 도구 설정 ─────────────────────────────────────────────────────────
# ── Analysis tool configuration ───────────────────────────────────────────
# 도구 1개당 subprocess 타임아웃(초) — 전체 기한의 절반이라 멈춘 도구 하나가 나머지의 시간을 다 쓰지 못한다
# Per-tool subprocess timeout in seconds: half the overall deadline, so one stuck tool cannot use it all
STATIC_ANALYSIS_TIMEOUT = 45
# PIPELINE_ANALYSIS_TIMEOUT 단일 출처는 src/worker/pipeline.py (정합성 감사 — 미사용 중복 상수 제거)
# Single source for PIPELINE_ANALYSIS_TIMEOUT is src/worker/pipeline.py (integrity-audit — removed unused duplicate)
# 한 프로세스에서 동시에 도는 분석 파이프라인 수. 파이프라인은 이벤트 루프 위의 BackgroundTask 라 동기 DB 블록이
# 도는 동안 새 웹훅의 202 가 못 나간다 — DB 이전 전(왕복 ≈0.21s, `_save_and_gate` ≈2.3s) 활동 버스트에 ~15 개가
# 겹쳐 202 가 10~48s 늦었고 GitHub 10s 타임아웃이 7일에 256건 났다. 2 면 웹훅은 많아야 파이프라인 2 개의 동기
# 블록 뒤에 선다. DB 이전 뒤(왕복 ≈2ms) 그 블록은 작아졌지만 상한은 그대로 둔다 — 분석기 subprocess 의 CPU 도
# 이 상한이 묶는다(큰 번들 하나에 semgrep 이 2분을 넘긴다 — #1735). 나머지는 메모리에서 도착 순서대로 기다린다
# — 재배포 때 소실되지만, 리포 행이 있으면 기다리기 전에 흔적(analysis_attempts)을 남겨 고아 정리가 찾는다.
# Max analysis pipelines running at once in this process. Pipelines are BackgroundTasks on the event
# loop, so their sync DB blocks hold back new webhooks' 202: before the DB move (~0.21 s per round trip,
# `_save_and_gate` ~2.3 s) a burst of ~15 delayed it 10-48 s (256 GitHub 10 s timeouts in 7 days). With 2,
# a webhook waits behind at most two pipelines' sync blocks. After the move (~2 ms) those blocks shrank,
# but the cap stays: it also bounds analyzer subprocess CPU (#1735). The rest wait in memory, FIFO —
# lost on redeploy, but with a breadcrumb written before waiting (when the repo row exists) for the sweep.
PIPELINE_MAX_CONCURRENCY = 2

# ── Webhook 시크릿 캐시 설정 ─────────────────────────────────────────────────
WEBHOOK_SECRET_CACHE_TTL = 300  # per-repo webhook secret 캐시 TTL (초, 5분)
# 🔴 캐시 엔트리 상한 — 서명 검증 전(pre-auth) 위조 repository.full_name 으로 캐시가
# 무한 증가하는 메모리 고갈을 차단 (초과 시 만료분 정리 후 가장 빨리 만료될 엔트리 evict).
# Cache entry cap — bounds memory against pre-auth unbounded growth from forged
# repository.full_name (on overflow, purge expired then evict the soonest-expiring entry).
WEBHOOK_SECRET_CACHE_MAX = 2048

# ── Telegram OTP brute-force 방어 (C12) ──────────────────────────────────────
# per-telegram_user_id 슬라이딩 윈도우 — 잘못된 /connect 시도만 카운트한다.
# 8자리 숫자 OTP(공간 10^8, C12 — 6→8) + TTL 5분이라 무제한 추측 시 brute-force 가능 → 한도 차단.
# 리미터는 per-sender 라 계정 로테이션 시 전역 상한이 없으므로 자릿수 확대(_OTP_LENGTH)와 곱연산으로 방어.
# Per-telegram_user_id sliding window — counts only failed /connect attempts.
# An 8-digit OTP (10^8 space, C12 — 6→8) with a 5-min TTL is brute-forceable without a cap.
# The limiter is per-sender (no global ceiling under account rotation), so digit widening compounds it.
OTP_MAX_FAILED_ATTEMPTS = 5          # 윈도우 내 허용 실패 횟수 / allowed failures per window
OTP_ATTEMPT_WINDOW_SECONDS = 300     # 슬라이딩 윈도우(초) — OTP TTL(5분)과 동일 / window = OTP TTL
# 🔴 추적 키 상한 — telegram_user_id 가 많아져도 dict 무한 증가를 막는다(메모리 고갈 방지).
# Tracked-key cap — bounds dict growth across many telegram_user_ids (memory guard).
OTP_LIMITER_MAX_KEYS = 2048

# ── 파이프라인 이벤트 필터 ─────────────────────────────────────────────────
# ── Pipeline event filter ─────────────────────────────────────────────────
HANDLED_EVENTS: frozenset[str] = frozenset({"push", "pull_request", "issues", "check_suite"})
# check_suite: CI-aware Auto Merge 재시도 트리거 (Phase 12)
# check_suite: Trigger for CI-aware Auto Merge retry (Phase 12)
PR_HANDLED_ACTIONS: frozenset[str] = frozenset({
    "opened", "synchronize", "reopened", "closed",
    # 대상 브랜치를 바꾼 것만 처리한다 — 제목 · 본문 수정은 웹훅이 거른다(`is_base_change`)
    # Only base-branch changes are handled; title/body edits are filtered out by the webhook
    "edited",
    # Phase 3 PR-B1 — Tier 3 native auto-merge lifecycle 추적용
    # GitHub 가 force-push, required check 실패, 사용자 수동 해제 시 발사
    # Phase 3 PR-B1 — for tracking Tier 3 native auto-merge lifecycle
    # GitHub fires this on force-push, required check failure, or manual disable
    "auto_merge_disabled",
})

# ── 봇 발신 / 자기 분석 루프 방지 상수 ────────────────────────────────────
# ── Bot sender / self-analysis loop guard constants ────────────────────────
BOT_LOGIN_WHITELIST: frozenset[str] = frozenset({"github-actions[bot]", "dependabot[bot]"})
# 허용 봇 로그인 목록 — 분석 skip 제외 (CI/CD 봇은 정상 동작)
# Whitelisted bot logins — exempt from analysis skip (CI/CD bots operate normally)

MAX_BOT_EVENTS_PER_HOUR: int = 6
# 리포당 1시간 내 최대 허용 봇 이벤트 수 — 초과 시 분석 skip
# Max bot events per repo per hour — exceeded events are skipped

SKIP_CI_MARKERS: tuple[str, ...] = ("[skip ci]", "[skip-sca]", "[ci skip]")
# 커밋 메시지에 이 문자열이 포함되면 분석 skip
# If any of these strings appear in a commit message, analysis is skipped

# ── 점수 breakdown dict 키 (단일 출처 — 현재 calculator 전용, notifier·gate 확장 예정) ─────
# ── Score breakdown dict keys (single source — currently calculator only; notifier/gate extension planned) ──
BREAKDOWN_KEY_CODE_QUALITY = "code_quality"
BREAKDOWN_KEY_SECURITY = "security"
BREAKDOWN_KEY_COMMIT_MESSAGE = "commit_message"
BREAKDOWN_KEY_AI_REVIEW = "ai_review"
BREAKDOWN_KEY_TEST_COVERAGE = "test_coverage"

# 인사이트 서술(대시보드 · 저장소) 호출의 effort 와 출력 상한 — 짧은 요약이라 낮은 단계로 충분하다. 🔴 새 판의 생각
# 토큰도 상한에 들어간다: 리뷰용 effort(high)로 부르면 글이 나오기 전에 상한에서 멈춘다(#1940 P2-73).
# Effort and output cap for the insight narratives. Thinking counts against the cap, so the review effort (high)
# could hit it before any text.
INSIGHT_EFFORT = "low"
INSIGHT_MAX_TOKENS = 4096

# ── Claude AI 모델 목록 + 요금 (Anthropic 공식 기준, USD/1M 토큰) ─────────
# ── Claude AI model catalog + pricing (Anthropic official, USD per 1M tokens) ─
# 출처: platform.claude.com 모델 개요표 (2026-09 재확인 — 실제 청구와 다를 수 있음)
# Source: platform.claude.com models overview (reconfirmed 2026-09 — actual billing may differ)
# 2026-09 갱신: Claude 5 세대로 교체 — Sonnet 4.6 → Sonnet 5 ($3/$15 → **$2/$10**),
#   Opus 4.7 → Opus 5 ($5/$25 유지), Fable 5.1 신설 ($10/$50).
#   🔴 Sonnet 은 세대가 오르며 값이 «내렸다» — ID 만 올리면 추정이 50% 과대가 된다.
# 2026-09 update: moved to the Claude 5 generation; Sonnet's rate DROPPED with the generation.
# id 는 별칭으로 쓴다 — 날짜 스냅샷 id 와 섞으면 같은 모델이 두 이름이 된다(Haiku 4.5 = `claude-haiku-4-5`, 전체 id
# `claude-haiku-4-5-20251001` 과 같은 모델 · 저장값은 0050 이 옮겼다 · 사용자 11-17 결정). 더 새 세대로 바꾸는 것은
# 비용 · 품질 결정이라 여기서 하지 않는다. `tests/unit/test_claude_model_catalogue_ids.py` 가 날짜 id 를 막는다.
# Ids are aliases, never dated snapshots (one model, one name); the stored values were moved by 0050.
# 기본 카탈로그(`model_catalog.FALLBACK_CATALOG`)의 계열 대표 판 — 설정 화면 선택지는 이 표가 아니라
#   `model_catalog.catalog_choices` 에서 오고, 가격은 요율표(`claude_metrics.headline_rate`)에서 읽는다(#1905 ③b).
# 🔴 PARITY GUARD: 가격 SSOT = claude_metrics._MODEL_RATES(판 단위) — 여기 input/output_price 는 그것과 같아야
#   한다(test_pricing_parity.py 가 CI 차단 — 정책 4).
# The fallback catalog's one model per line; the settings selector comes from catalog_choices and reads prices from
#   the rate table. PARITY GUARD: these prices must equal claude_metrics._MODEL_RATES (test_pricing_parity.py).
CLAUDE_MODELS: list[dict] = [
    {
        "id": "claude-haiku-4-5",
        "label": "Claude Haiku 4.5 (빠름/저렴 · Fast/Cheap)",
        "input_price": 1.00,
        "output_price": 5.00,
    },
    {
        "id": "claude-sonnet-5",
        "label": "Claude Sonnet 5 (균형 · Balanced)",
        "input_price": 2.00,
        "output_price": 10.00,
    },
    {
        "id": "claude-opus-5",
        "label": "Claude Opus 5 (고품질 · High Quality)",
        "input_price": 5.00,
        "output_price": 25.00,
    },
    {
        "id": "claude-fable-5-1",
        "label": "Claude Fable 5.1 (최고 난도 추론 · Deep Reasoning)",
        "input_price": 10.00,
        "output_price": 50.00,
    },
]

# 🔴 셀렉터에서 «내렸지만» 여전히 흐르는 모델의 요율.
#
# `RepoConfig.review_model` 의 저장 검사(`model_catalog.validate_model_value`)는 값이 바뀔 때만 돈다. 그래서 예전에
# 고른 모델 id 는 카탈로그에서 빠진 뒤에도 계속 API 로 나가고 비용이 기록된다 — 운영자가
# 아무것도 바꾸지 않아도 그렇다. 그때 family 요율(sonnet=$2/$10)로 매기면 Sonnet 4.6 호출이
# **33% 과소 계상**된다. 세대가 오르며 값이 «내렸기» 때문이다.
#
# 여기 남기는 것은 «요율뿐» 이다 — `CLAUDE_MODELS`(셀렉터)에는 넣지 않는다. 목록(Models API)에 있는 판은
# `claude_metrics._LISTED_RATES` 에 두고, 여기는 셀렉터에서 내린 id 만 — 같은 id 를 두 곳에 두지 않는다(시험이 막는다).
# 어디에도 없는 id 는 같은 계열의 가장 새 판 요율로 «추정» 된다(`claude_metrics.is_estimated_rate`).
# 화면·기록 모두 `claude_metrics.estimate_claude_cost_usd` 하나로 매긴다.
# Retired-but-still-stored ids: rates only, never offered. Listed models live in claude_metrics._LISTED_RATES; never
# list an id in both (a test forbids it). An id in neither is estimated from its line's newest rate.
CLAUDE_RETIRED_MODEL_PRICING: dict[str, dict[str, float]] = {
    "claude-sonnet-4-6": {"input": 3.00, "output": 15.00},
}
