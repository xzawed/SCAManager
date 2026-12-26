// 회고 Workflow — 정책 8 (5+1 다중 에이전트 회고) 의 결정론적 코드화.
// Retrospective workflow — deterministic codification of policy 8 (5+1 multi-agent retrospective).
//
// loop-until-dry 정본: .claude/workflows/_lib/loop-until-dry.template.mjs (인라인 복사 + 가드 테스트).
// cross-verify 강화: 모든 finding 이 verdict 를 받도록 강제 (verdict=finding) — 단일 패스 회고의
//   "13건 중 8건만 검증" 한계 해소.
// loop-until-dry canonical: _lib/loop-until-dry.template.mjs (inline copy + guard test).
// Cross-verify hardening: every finding must receive a verdict (verdict=finding) — fixes the
//   single-pass retro limitation where only 8 of 13 findings were verified.
export const meta = {
  name: 'retrospective',
  description: 'SCAManager 5+1 회고 — 다관점 finder loop-until-dry + 전건 cross-verify (verdict=finding 강제)',
  phases: [
    { title: 'Scope' },
    { title: 'Discover' },
    { title: 'Verify' },
    { title: 'Completeness' },
    { title: 'Report' },
  ],
}

// ── 회고 관점 도메인 (정책 8 — 비중복 5종) ──
// Retrospective perspective domains (policy 8 — 5 non-overlapping lenses)
// 🔴 UX/시각 회귀는 별도 6번째 도메인 대신 'code' focus 에 명시 편입 (정책 8 "5종" 프레임 보존).
//    #1041 form= 데이터손실·#1039 count-up cross-closure 같은 UX 회귀가 회고 blind spot 이던 갭 봉인.
// 🔴 UX/visual regressions folded into the 'code' focus rather than a 6th domain (preserve policy-8 "5 lenses").
const DEFAULT_DOMAINS = [
  { id: 'process', focus: '정책 준수·협업 흐름·사이클 종료 신호 / policy compliance, collaboration flow, cycle-close signals' },
  { id: 'code', focus: '코드 품질·회귀·테스트 커버리지·시간차 결함·UX/시각/템플릿 회귀(form= 미제출·hx-boost 클로저 오염·i18n 키 drift·CSS :has 종속) / code quality, regressions, coverage, time-lag defects, UX/visual/template regressions (form= non-submit, hx-boost closure corruption, i18n key drift, CSS :has dependencies)' },
  { id: 'docs', focus: '문서 정합·drift·STATE/README 동기화 / doc consistency, drift, STATE/README sync' },
  { id: 'decision', focus: '의사결정 추적성·위임 경계·자율 판단 보고 / decision traceability, delegation, autonomy reporting' },
  { id: 'tooling', focus: '도구·자동화·워크플로우·훅 ROI·운영 배포(머지마다 재시작 · 기동 경로 결함 · 겹침 창)·공급망 예외(pip-audit 무시 근거·재검토 조건)·보안 기능 서비스(CodeQL·Dependabot·비밀 스캔) 상태 / tooling, automation, workflows, hook ROI, production deploys (restarts per merge, startup-path defects, overlap window), supply-chain exceptions, security-feature service state' },
]

// ── 순수 헬퍼 ────────────────────────────────────────────
// Pure helpers

// args 는 객체 또는 JSON 문자열로 도달할 수 있음 — 정규화.
// args may arrive as an object or a JSON string — normalize to an object.
function parseArgs(a) {
  if (typeof a === 'string') {
    try { return JSON.parse(a) } catch { return {} }
  }
  return a ?? {}
}

// 🔴 `context` 는 문자열로 만든다. 객체(예: `retro_scope.py --json` 을 파싱한 값)를 그대로 두면
//    프롬프트에 «[object Object]» 가 들어가 전 에이전트가 세션 맥락을 잃고, 범위 대조는 전건
//    오경보가 된다(회고 2026-09-16 P1-1).
// Coerce context to text — an object renders as "[object Object]" in every prompt.
function contextText(raw) {
  if (raw == null) return null
  return typeof raw === 'string' ? raw : JSON.stringify(raw, null, 2)
}

// 🔴 PR 소속은 정수 집합으로 본다. 부분문자열로 보면 `'#16842'.includes('1684')` 가 참이라
//    빠진 PR 이 «언급됨» 으로 숨는다(회고 2026-09-16 P2-28).
// PR membership by integer set — a substring test hides a missing PR inside a longer number.
function prNumbersIn(text) {
  return new Set(Array.from(String(text ?? '').matchAll(/\b\d+\b/g), (m) => Number(m[0])))
}

// 🔴 key · priorList 는 정본(_lib/loop-until-dry.template.mjs)과 글자 그대로 같아야 한다 —
//    tests/unit/scripts/test_workflow_loop_sync.py 가 소스를 비교한다.
// key · priorList must match the canonical template verbatim (the guard test compares source).

// finding 정규화 키 — 중복 제거용 (위치 + 제목, 대소문자·공백 정규화). 관점(domain)은 넣지 않는다 —
// 같은 위치 · 같은 제목을 두 관점이 따로 내면 같은 결함이고, domain 은 에이전트가 쓴 자유 문자열이다.
// 위치가 없는 프로세스 항목은 제목만으로 가른다.
// Dedup key: location + normalized title. Domain is left out (free-form, per lens) — the same
// defect reported by two lenses is one finding.
function key(f) {
  const loc = f.file ? `${String(f.file).toLowerCase().trim()}:${f.line ?? ''}` : ''
  return `${loc}|${String(f.title).toLowerCase().trim().replace(/\s+/g, ' ')}`
}

// 이번 라운드의 신규 — 이전 라운드에 나온 것(seen)과 이번 라운드 안의 중복을 함께 거른다. 1라운드는 모든
// 관점이 동시에 돌아, 두 관점이 같은 결함을 내면 seen 만으로는 둘 다 남았다(Grok claim-review 반증).
// This round's new findings: drop keys seen in earlier rounds AND repeats within this round.
function freshOf(found, seen) {
  const local = new Set()
  return found.filter((f) => {
    if (seen.has(key(f)) || local.has(key(f))) return false
    local.add(key(f))
    return true
  })
}

// 2라운드부터 finder 와 완전성 비평가에 넘길 «이미 다룬 항목» 목록. 지시만 하고 목록을 안 주면 같은
// 결함을 라운드마다 다시 센다(loop-until-dry 가 마르지 않는다). 상한에서 자르고 뺀 건수를 말한다.
// The already-covered list for round-2+ finders and the critic; capped, stating how many were left out.
function priorList(items, cap = 150) {
  const lines = items.slice(0, cap).map((f) =>
    `- [${f.severity ?? '?'}] ${String(f.title).slice(0, 120)}` + (f.file ? ` @ ${f.file}:${f.line ?? ''}` : ''))
  if (items.length > cap) lines.push(`- … 외 ${items.length - cap}건 (같은 결함은 다른 말로도 다시 보고하지 말 것)`)
  return lines.join('\n')
}

function dedupe(findings) {
  const seen = new Set()
  const out = []
  for (const f of findings) {
    const k = key(f)
    if (!seen.has(k)) { seen.add(k); out.push(f) }
  }
  return out
}

// 심각도별 카운트 (SEVERITY_ADJUST 시 조정된 심각도 우선).
// Count by severity (prefer adjusted severity when SEVERITY_ADJUST).
function count(findings, sev) {
  return findings.filter((f) => (f.adjusted_severity ?? f.severity) === sev).length
}

// ── 구조화 스키마 (StructuredOutput 강제 — 파싱 0) ──
// Structured output schemas

const FINDINGS_SCHEMA = {
  type: 'object',
  properties: {
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          domain: { type: 'string' },
          severity: { type: 'string', enum: ['P0', 'P1', 'P2'] },
          title: { type: 'string' },
          file: { type: 'string' },   // 선택 — 프로세스/의사결정 finding 은 N/A / optional
          line: { type: 'integer' },  // 선택 / optional
          claim: { type: 'string' },
          evidence: { type: 'string' },
          recommendation: { type: 'string' },
        },
        required: ['domain', 'severity', 'title', 'claim'],
      },
    },
  },
  required: ['findings'],
}

// cross-verify verdict — 모든 finding 이 받아야 함 (verdict=finding 강제).
// Cross-verify verdict — every finding must receive one (verdict=finding enforcement).
const VERDICT_SCHEMA = {
  type: 'object',
  properties: {
    verdict: { type: 'string', enum: ['CONFIRMED', 'FALSE_POSITIVE', 'SEVERITY_ADJUST'] },
    adjusted_severity: { type: 'string', enum: ['P0', 'P1', 'P2'] },
    reason: { type: 'string' },
    citation_verified: { type: 'boolean' },
    not_same: { type: 'array', items: { type: 'integer' } },  // 묶인 보고 가운데 다른 결함의 번호 / grouped reports that differ
  },
  required: ['verdict', 'reason'],
}

// 한 라운드에서 같은 결함을 가리키는 보고의 번호 묶음.
// Groups of report numbers that describe the same defect within one round.
const GROUPS_SCHEMA = {
  type: 'object',
  properties: { groups: { type: 'array', items: { type: 'array', items: { type: 'integer' } } } },
  required: ['groups'],
}

// completeness critic 가 식별한 미검증 영역(gap) 목록 스키마.
// Gap list schema — uncovered areas surfaced by the completeness critic.
const GAPS_SCHEMA = {
  type: 'object',
  properties: {
    items: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          domain: { type: 'string' },
          modality: { type: 'string' },
          why: { type: 'string' },
        },
        required: ['domain', 'modality', 'why'],
      },
    },
  },
  required: ['items'],
}

// ── 프롬프트 빌더 ────────────────────────────────────────
// Prompt builders

// 🔴 실행 제약 — 분석 에이전트 브리프 넷(finder · verify · completeness · gap)에 모두 싣는다(원장 #1963 N03 P1-5 ·
//    P2-18 · P2-20 · P2-21). 11-30 회고 브리프에 운영 접근 · 비밀값 인용 · 쓰기 금지가 없었고, 분석관이 훅을 실제 셸에서
//    재현해 실제 거부 기록에 탐침 줄이 쌓였으며, scratchpad 한 곳을 나눠 써서 계기 파일이 덮였다.
// 폴더는 `nextFolder` 가 에이전트마다 순번을 붙여 만든다 — 라벨만으로는 겹친다(verify 라벨은 제목 24자 · 한글은 `-` 로 접혀
// 11-30 제목으로 verify 94개가 폴더 73개에 모였다 — 패스 wf_7ebdc174-11f). 폴더가 없으면 브리프를 만들지 않는다(조용히
// 기본 폴더로 겹치지 않게).
// Run rules carried by every analysis brief; the folder is unique per agent (nextFolder) and required.
function runRules(folder) {
  if (!folder) throw new Error('runRules: scratch 폴더가 없다 — nextFolder(label) 로 만들어 넘긴다')
  const safe = String(folder).replace(/[^A-Za-z0-9_-]+/g, '-')
  return [
    '🔴 읽기만: 리포 · 다른 워크트리의 파일을 고치지 않고, 커밋 · push · gh 쓰기(Issue · PR 편집 · 댓글 · 머지)를 하지 않는다.',
    '🔴 운영: 배포 · 로그 · 상태 읽기만 한다 — railway ssh · run · 배포 · 변수 변경 · 운영 DB 직접 접속은 하지 않는다.',
    '🔴 비밀값: .env · 자격 증명 · 토큰 값을 읽거나 finding 에 인용하지 않는다 — 이름 · 개수 · 위치만 적는다.',
    '🔴 탐침: 훅 판정을 재현하려면 pytest 시험이나 훅 스크립트를 하위 프로세스로 부르고, 그 환경의 SCAMANAGER_HOOK_LOG · ' +
      'SCAMANAGER_HOOK_AUDIT_LOG 를 자기 scratch 폴더의 파일로 돌린다. 막힐 명령을 실제 셸에 그대로 치지 않는다 — 쳤다면 그 ' +
      '시각(UTC)과 명령 sha256 을 evidence 에 «탐침» 으로 적는다(회고가 정밀도 집계에서 뺀다).',
    `🔴 scratch: scratchpad 안 \`${safe}/\` 하위 폴더에만 쓴다(다른 에이전트의 계기 파일을 덮지 않게). 그 폴더가 이미 있으면(같은 ` +
      '세션의 이전 실행) 안에 새 하위 폴더를 만들어 쓰고 있던 파일은 건드리지 않는다. 판정 근거가 된 ' +
      '계기 스크립트는 그 경로와 sha256 을 evidence 에 적는다.',
  ]
}

function finderPrompt(domain, context, round, prior, folder) {
  return [
    `당신은 SCAManager 회고 분석관입니다. 관점 "${domain.id}" 로 직전 작업/사이클을 회고합니다.`,
    `회고 초점: ${domain.focus}`,
    context ? `세션 컨텍스트: ${context}` : '',
    round > 1
      ? `이전 라운드에서 이미 보고된 항목 ${prior.length}건(모든 관점) — 다시 보고하지 마세요(같은 결함을 다른 말로 적는 것도). 더 깊은/놓친 항목만:\n${priorList(prior)}`
      : '',
    '각 항목은 P0(운영 사고/정책 위반)/P1(정합성·프로세스 결함)/P2(개선 기회) 로 분류.',
    '🔴 정책 6: 코드/문서 인용 시 file:line 을 `grep -n` 실측 후 작성(추정 금지). 프로세스 항목은 사용자 발화·커밋·PR 을 인용.',
    'self-contained: 다른 에이전트 결과에 의존하지 말 것 (병렬성 보호).',
    'false-positive 회피: 추측·취향이 아닌 실제 영향·근거 있는 항목만. findings 배열 반환(없으면 빈 배열).',
    ...runRules(folder),
  ].filter(Boolean).join('\n')
}

// 한 라운드의 관점들은 동시에 돌아 같은 결함을 다른 말로 낸다 — 글자 키(freshOf)로는 못 거른다(원장 #2027 P2-39).
// Lenses run at once and word the same defect differently, which the literal key cannot catch.
function groupPrompt(fresh, folder) {
  return [
    '아래는 서로 다른 관점이 같은 라운드에 낸 회고 보고입니다. **같은 결함** 을 가리키는 보고의 번호를 묶으세요.',
    '같은 결함 = 한 번 고치면 둘 다 해소되고 근거가 되는 사실도 같다. 주제나 파일만 같으면 묶지 않는다. 확실하지 않으면 묶지 않는다.',
    '사실인지 · 심각도가 맞는지는 판정하지 않는다. 둘 이상인 묶음만 `groups` 로 반환(없으면 빈 배열).',
    ...fresh.map((f, i) => `${i + 1}. [${f.severity}] (${f.domain}) ${f.title}` + (f.file ? ` @ ${f.file}:${f.line ?? ''}` : '') +
      ` — ${String(f.claim).slice(0, 500)}`),
    ...runRules(folder),
  ].join('\n')
}

// 묶음마다 심각도가 가장 높은 보고가 대표가 되고 나머지는 also_reported 에 실린다. 못 쓸 묶음(하나뿐 · 범위 밖 · 되풀이 ·
// 이미 다른 묶음에 든 번호)은 통째로 버린다 — 버린 보고는 따로 검증받는다.
// The most severe report represents its group; unusable groups are dropped whole, so their reports are verified alone.
function applyGroups(fresh, groups) {
  const used = new Set()
  const others = new Map()
  for (const g of Array.isArray(groups) ? groups : []) {
    if (!Array.isArray(g) || g.length < 2 || new Set(g).size !== g.length) continue
    if (!g.every((n) => Number.isInteger(n) && n >= 1 && n <= fresh.length && !used.has(n))) continue
    g.forEach((n) => used.add(n))
    const [rep, ...rest] = [...g].sort((a, b) => fresh[a - 1].severity.localeCompare(fresh[b - 1].severity) || a - b)
    others.set(rep, rest.map((n) => fresh[n - 1]))
  }
  const absorbed = new Set([...others.values()].flat())
  return fresh.flatMap((f, i) => absorbed.has(f) ? [] : [others.has(i + 1) ? { ...f, also_reported: others.get(i + 1) } : f])
}

// 묶기 에이전트 하나 — 실패하면 묶지 않고 전건을 검증한다 / one grouping agent; on failure nothing is grouped
async function groupRound(found, name) {
  // also_reported 는 여기서만 단다 — 관점이 달고 온 값은 버린다 / only this step sets also_reported
  const fresh = found.map((f) => ({ ...f, also_reported: undefined }))
  if (fresh.length < 2) return fresh
  const label = `group:${name}`
  try {
    const r = await spawn(groupPrompt(fresh, nextFolder(label)), { label, phase: 'Verify', schema: GROUPS_SCHEMA, effort: 'low' })
    const out = applyGroups(fresh, r?.groups)
    if (out.length < fresh.length) log(`${label}: 같은 결함 ${fresh.length - out.length}건을 묶어 검증 ${out.length}건`)
    return out
  } catch (e) {
    log(`${label} 실패 — 묶지 않고 ${fresh.length}건을 모두 검증한다: ${e?.message ?? e}`)
    return fresh
  }
}

function verifyPrompt(f, context, folder) {
  return [
    '당신은 회고 cross-verify 검증관입니다 (5+1 의 +1 역할). 기본 입장은 회의적입니다.',
    `주장된 항목: [${f.severity}] ${f.title} (관점 ${f.domain})` + (f.file ? ` @ ${f.file}:${f.line ?? ''}` : ''),
    `근거: ${f.claim}` + (f.evidence ? ` / 증거: ${f.evidence}` : ''),
    f.also_reported?.length
      ? '같은 결함으로 묶인 다른 보고 — 판정은 위 항목으로 하고, 다른 결함이면 그 번호를 `not_same` 에 넣으세요(따로 검증한다):\n' +
        f.also_reported.map((o, i) => `  ${i + 1}. [${o.severity}] ${o.title}` + (o.file ? ` @ ${o.file}:${o.line ?? ''}` : '') + ` — ${o.claim}`).join('\n')
      : '',
    context ? `세션 컨텍스트: ${context}` : '',
    '판정 의무: CONFIRMED(실제 결함/개선) / FALSE_POSITIVE(근거 부족·추측·이미 해소) / SEVERITY_ADJUST(실제이나 심각도 조정 — adjusted_severity 명시).',
    'FALSE_POSITIVE 는 주장 그 자체를 반증할 때만 낸다 — 인용과 결함이 실재하는데 인접한 다른 질문(누구 탓인가 · 창 안에서 생겼나)에 답해 기각하지 않는다. 그럴 땐 CONFIRMED 나 SEVERITY_ADJUST 다.',
    '인용된 file:line 이 있으면 grep 으로 존재 재확인 후 citation_verified 에 반영.',
    '반드시 verdict 1건 반환 — 모든 finding 은 검증받아야 함 (verdict=finding 강제).',
    ...runRules(folder),
  ].filter(Boolean).join('\n')
}

// completeness 비평가 — 5+1 의 +1 cross-verify 역할 (미검증 관점/양식 식별).
// Completeness critic — the +1 of the 5+1 pattern (surface uncovered perspectives/modalities).
function completenessPrompt(domains, verified, scope, folder) {
  return [
    '당신은 회고 완전성 비평가입니다 (5+1 의 +1 역할).',
    `회고 scope: ${scope}. 커버된 관점: ${domains.map((d) => d.id).join(', ')}.`,
    `현재까지 검증된 항목 ${verified.length}건 — 아래 주제는 이미 다뤘으니 gap 으로 다시 고르지 마세요:\n${priorList(verified)}`,
    '다음 미검증 영역을 식별하라:',
    '(a) 깊이 점검 안 된 관점',
    '(b) 미검증 양식 — 정책 cross-reference 누락, 시간차 누적 결함(재시작 수 × 기동 경로 결함 포함), 메모리/docs drift, 회귀 가드 부재 등',
    '각 gap 은 {domain, modality, why}. 진짜 누락만 — 추측 금지. 없으면 빈 배열.',
    ...runRules(folder),
  ].join('\n')
}

function gapFinderPrompt(gap, context, folder) {
  return [
    '당신은 표적 회고 분석관입니다. 다음 gap 을 집중 회고하세요:',
    `관점: ${gap.domain} / 미검증 양식: ${gap.modality} / 사유: ${gap.why}`,
    context ? `세션 컨텍스트: ${context}` : '',
    '🔴 정책 6: file:line 인용 시 `grep -n` 실측. findings 배열 반환(없으면 빈 배열).',
    ...runRules(folder),
  ].filter(Boolean).join('\n')
}

// 🔴 동의한 상한 — 에이전트 수로 받는다(`args.agent_cap`, 원장 #1963 N03 P1-6 · P1-8 · P1-9 처방 «대신 쓸 상한(라운드 ·
//    에이전트 수)»). 워크플로는 하위 에이전트의 총 토큰을 잴 수 없다 — budget.spent() 는 턴 전체의 «출력» 토큰이고, 사용자가
//    동의하는 비용은 하위 에이전트 총 토큰이다(패스 wf_7ebdc174-11f). 양의 정수(또는 그 글자)만 받고, 왔는데 못 읽으면 그 사실을 남긴다.
// The agreed cap as an agent count; budget.spent() counts the turn's output tokens only, not subagent totals.
function agentCap(raw) {
  if (raw == null) return { cap: null, unreadable: false }
  const text = typeof raw === 'number' ? String(raw) : typeof raw === 'string' ? raw.trim() : ''
  return /^[1-9][0-9]*$/.test(text) ? { cap: Number(text), unreadable: false } : { cap: null, unreadable: true }
}

// 에이전트마다 scratch 폴더 순번 — 재시도는 같은 폴더를 쓴다 / one numbered scratch folder per agent; retries reuse it
let briefSeq = 0
function nextFolder(label) {
  briefSeq += 1
  return `${String(briefSeq).padStart(3, '0')}-${label}`
}

// 띄운 에이전트 수 — 동의한 상한과 견준다 / agents spawned, compared with the agreed cap
let agentsUsed = 0
// 분석 트리 — 하위 에이전트는 세션의 작업 폴더에서 뜬다. 그 폴더가 진행 중인 다른 워크트리면 고치는 중인 파일을 근거로 읽고,
// 도중에 지워지기도 한다(원장 #1999 M01). 그래서 띄우는 자리 한 곳에서 모든 브리프 앞에 붙인다.
// Subagents start in the session's folder, which may be another live worktree; name the tree in every brief.
let analysisTree = null
function treeNote() {
  return analysisTree
    ? `🔴 분석 트리: \`${analysisTree}\` — 파일 읽기 · git · 스크립트를 모두 이 경로에서 한다(Bash 는 명령마다 \`cd "${analysisTree}" &&\`). ` +
      '지금 작업 폴더가 다른 워크트리여도 그 파일을 근거로 쓰지 않는다. 이 경로가 없으면 분석하지 말고 그 사실을 적는다.\n'
    : ''
}
function spawn(prompt, options) {
  agentsUsed += 1
  return agent(treeNote() + prompt, options)
}

// finding 1건을 cross-verify — 고동시성 StructuredOutput 누락(flake) 대비 최대 3회 재시도.
// 재시도 소진 시 UNVERIFIED 로 명시 표기(조용한 누락 방지 — 13/8 한계 해소).
// Cross-verify one finding — up to 3 retries for high-concurrency StructuredOutput misses.
// On exhaustion, mark UNVERIFIED explicitly (avoid silent gaps — fixes the 13/8 limitation).
async function crossVerify(f, context) {
  const label = `verify:${f.domain}:${String(f.title).slice(0, 24)}`
  const folder = nextFolder(label)  // 재시도도 같은 폴더 / retries share the folder
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const v = await spawn(verifyPrompt(f, context, folder), {
        label: `${label}${attempt ? `:retry${attempt}` : ''}`,
        phase: 'Verify', schema: VERDICT_SCHEMA,
      })
      // 판정의 칸만 받는다 — 답에 섞인 다른 칸이 보고의 제목 · 묶음을 덮으면 그 보고가 결과에서 사라진다
      // Take only the verdict's own fields, so a stray field cannot overwrite the finding and lose it.
      if (v && v.verdict) {
        const { verdict, reason, adjusted_severity, citation_verified, not_same } = v
        return { ...f, verdict, reason, adjusted_severity, citation_verified, not_same }
      }
    } catch {
      // StructuredOutput 누락/오류 — 재시도로 넘어감 / missed StructuredOutput — fall through to retry
    }
  }
  return { ...f, verdict: 'UNVERIFIED', reason: 'verdict 미수신 (재시도 소진) / no verdict after retries' }
}

// 묶음의 대표가 확정이 아니면 묶였던 보고 전부를, 확정이면 «다른 결함» 이라는 번호만 떼어 낸다 — 떼어 낸 것은 따로 검증한다.
// Split a group: all members unless the representative was confirmed, else only those the verifier called different.
function splitGroup(v) {
  if (!v.also_reported?.length) return [v, []]
  const real = v.verdict === 'CONFIRMED' || v.verdict === 'SEVERITY_ADJUST'
  const different = new Set(Array.isArray(v.not_same) ? v.not_same : [])
  const loose = v.also_reported.filter((_, i) => !real || different.has(i + 1))
  return [{ ...v, also_reported: v.also_reported.filter((o) => !loose.includes(o)) }, loose]
}

// fresh finding 전건을 소배치로 순차 cross-verify — 고동시성 StructuredOutput 누락 차단.
// Cross-verify every fresh finding in small sequential batches — avoids high-concurrency misses.
async function verifyAll(fresh, context) {
  const split = (await verifyBatches(fresh, context)).map(splitGroup)
  const loose = split.flatMap(([, l]) => l)
  return [...split.map(([v]) => v), ...(loose.length ? await verifyBatches(loose, context) : [])]
}

async function verifyBatches(fresh, context) {
  const BATCH = 6
  const out = []
  for (let i = 0; i < fresh.length; i += BATCH) {
    const chunk = fresh.slice(i, i + BATCH)
    out.push(...(await parallel(chunk.map((f) => () => crossVerify(f, context)))).filter(Boolean))
  }
  return out
}

// ── 오케스트레이션 ──
// Orchestration
const opts = parseArgs(args)
const scope = opts.scope ?? 'session'
const context = contextText(opts.context ?? opts.mergeCommits ?? null)
const dryRun = opts.dryRun === true
const domains = Array.isArray(opts.domains) && opts.domains.length
  ? DEFAULT_DOMAINS.filter((d) => opts.domains.includes(d.id))
  : DEFAULT_DOMAINS

analysisTree = typeof opts.tree === 'string' && opts.tree.trim() ? opts.tree.trim() : null

phase('Scope')
if (!analysisTree) log('🔴 분석 트리가 넘어오지 않았다(args.tree) — 에이전트는 세션의 작업 폴더를 읽는다. 보고서에 그 사실을 적을 것')
log(`회고 scope=${scope} → 관점 [${domains.map((d) => d.id).join(', ')}]` + (context ? ` / 컨텍스트 有` : ''))

if (dryRun) {
  return { scope, dryRun: true, domains: domains.map((d) => d.id), context }
}

// ── 🔴 범위는 기계에서 얻는다 — 호출자 문자열을 믿지 않는다 (2026-08-14 회고 P0-B) ──
//
// 정책 8-(5)의 SSOT 는 `scripts/retro_scope.py` 이고 그 스크립트는 매 실행 말미에
// *"회고 착수 직전에 다시 실행할 것"* 을 인쇄한다. 그런데 이 워크플로에는 그 값을
// 가져오는 배선이 **없었다** — `scope`/`context` 를 호출자 문자열로만 받았고, 집행은
// `.claude/skills/retrospective/SKILL.md` 의 산문 한 줄이었다. 결과: 2026-08-08 은 17 vs 18,
// 2026-08-14 는 #1347 이 통째로 빠졌다(하필 범위 안 PR 의 결함을 수습한 PR). **2회 연속
// 같은 자리**이고, 두 번 다 도구는 옳은 값을 인쇄했으며 사람이 옮겨 적는 단계만 깨졌다.
//
// 🔴 **이 스크립트는 파일시스템도 자식 프로세스 실행도 할 수 없다**(워크플로 런타임 제약).
//    그래서 "진입부에서 retro_scope.py 를 직접 실행" 하는 방식은 구현 불가다.
//    대신 **Scope 단계에 에이전트를 세워** 그 명령을 실제로 돌리고 값을 받아온다 —
//    에이전트는 Bash 를 쓸 수 있다. 산문 대신 실행이 남는다.
//
// The workflow runtime has no filesystem or subprocess access, so the scope is obtained by
// an agent that actually runs the machine oracle, then compared against the caller's string.
// 🔴 `unmeasured` 를 **required** 로 둔다. 스크립트가 「이 축은 안 쟀다」를 내도 여기서
//    읽지 않으면 누락이 다시 조용해진다 — 관측만 하고 집행하지 않는 가드가 이 리포의
//    반복 결함이었다. 스키마가 이름을 요구해야 배선이 끊겼을 때 red 가 난다.
const SCOPE_SCHEMA = {
  type: 'object', additionalProperties: false,
  required: ['ok', 'pr_count', 'prs', 'head', 'raw', 'unmeasured'],
  properties: {
    ok: { type: 'boolean' },
    pr_count: { type: 'integer' },
    prs: { type: 'array', items: { type: 'integer' } },
    head: { type: 'string' },
    raw: { type: 'string', description: 'retro_scope.py --json 의 stdout 원문' },
    unmeasured: {
      type: 'array', items: { type: 'string' },
      description: '값이 비어야 정상 — 비어 있지 않으면 그 축은 «안 쟀음»(초록 아님)',
    },
  },
}

const machineScope = await spawn(
  '이 리포에서 아래 한 줄을 **그대로 실행**하고 그 출력을 보고하세요. 다른 조사·수정 금지.\n\n' +
  '```\nPYTHONIOENCODING=utf-8 py -3 scripts/retro_scope.py --json\n```\n\n' +
  '· 출력 JSON 의 `pr_count`·`prs`·`head`·`unmeasured` 를 그대로 옮기고, stdout 전문을 `raw` 에 넣으세요.\n' +
  '· `unmeasured` 가 출력에 없으면 빈 배열이 아니라 `["field-absent"]` 로 보고하세요 — 없는 것과 빈 것은 다릅니다.\n' +
  '· 명령이 실패하면 `ok: false` 로 하고 `raw` 에 stderr 를 넣으세요. **추정값을 만들지 마세요.**',
  { label: 'scope:machine', phase: 'Scope', schema: SCOPE_SCHEMA, effort: 'low' },
)

let scopeNote = ''
if (!machineScope || machineScope.ok !== true) {
  scopeNote = '🔴 기계 범위 산출 실패 — 호출자 범위로 진행(정직 기준: 이 회고의 범위는 미검증)'
  log(scopeNote)
} else {
  // 🔴 안 잰 축을 회고 맥락에 실어 보낸다 — 이 창의 범위가 «완전하다» 고 읽히면 안 된다.
  const unmeasured = machineScope.unmeasured ?? ['field-absent']
  if (unmeasured.length) {
    scopeNote +=
      `🔴 **범위 산출에서 재지 못한 축이 있다**: ${unmeasured.join(', ')}. ` +
      '그 축이 가리는 PR 은 이 목록에 없을 수 있다 — 「없다」가 아니라 「안 쟀다」로 다룰 것. ' +
      '(github-cross-check = GitHub 머지 목록과 대조하지 못했다, report-merge-gap = 직전 리포트가 ' +
      '분석 종료 HEAD 를 기록하지 않아 리포트 머지 직전 구간을 못 가린다, head-not-main = 작업 트리가 ' +
      'main 끝이 아니다, origin-main-not-fetched = origin/main 을 새로 받지 못했다, records-not-on-this-pc = 그 PR 의 ' +
      '세션 기록이 이 PC 에 없다)\n'
    log(scopeNote)
  }
  const mentioned = prNumbersIn(context)
  const missing = machineScope.prs.filter((n) => !mentioned.has(n))
  if (missing.length) {
    // 🔴 덮어쓰지 않고 **주입**한다 — 호출자 맥락(무엇을 왜 의심할지)에는 사람의 판단이
    //    들어 있고 그것을 버리면 회고 품질이 떨어진다. 빠진 범위만 강제로 얹는다.
    // 🔴 `+=` 다 — `=` 로 두면 위의 «안 잰 축» 경고를 덮어 그 축이 다시 조용해진다.
    scopeNote +=
      `🔴 **호출자 범위가 기계 산출과 다르다** — 브리프에 없는 PR ${missing.length}건: ` +
      `${missing.map((n) => '#' + n).join(', ')}. 기계값(HEAD ${machineScope.head} · ` +
      `${machineScope.pr_count}건)을 범위에 **추가**한다. 정책 8-(5): 가장 검증 덜 된 산출물이 회고를 피한다.`
    log(scopeNote)
  } else {
    log(`✅ 범위 일치 — 기계 산출 ${machineScope.pr_count}건 (HEAD ${machineScope.head})`)
  }
}

const scopedContext = [context, scopeNote && `\n\n---\n${scopeNote}\n기계 산출 원문:\n${machineScope?.raw ?? ''}`]
  .filter(Boolean).join('')

// ── loop-until-dry — 정본 파라미터 (정본: _lib/loop-until-dry.template.mjs) ──
// 🔴 정본 값과 동일 유지 의무 — drift 는 tests/unit/scripts/test_workflow_loop_sync.py 가드 차단.
// Canonical params — must match _lib/loop-until-dry.template.mjs (drift blocked by the guard test).
const DRY_THRESHOLD = 2            // 연속 신규-0 라운드 N회 시 종료 / stop after N consecutive dry rounds
const MAX_ROUNDS_WITH_BUDGET = 5   // budget 설정 시 라운드 상한 / round cap with budget
const MAX_ROUNDS_NO_BUDGET = 3     // budget 미설정 시 보수적 상한 / conservative cap without budget
const BUDGET_FLOOR = 60_000        // 잔여 budget 하한 / remaining-budget floor

// seen = 발견된 모든 finding 키 (재출현·무한루프 차단) / every surfaced finding key (blocks re-emergence/infinite loop)
const seen = new Set()
// surfaced = 지금까지 나온 finding 전부 — 2라운드부터 finder 가 받는 «다시 보고하지 말 목록» / every finding so far
const surfaced = []
// verified = verdict 를 받은 모든 finding (CONFIRMED/FP/SEVERITY_ADJUST/UNVERIFIED) / all findings that got a verdict
const verified = []
let dry = 0
let round = 0
const MAX_ROUNDS = budget.total ? MAX_ROUNDS_WITH_BUDGET : MAX_ROUNDS_NO_BUDGET
// 동의한 에이전트 상한 — «새 단계를 띄울지» 만 막는다. 띄운 단계(라운드 · gap · 보강)는 끝까지 돈다 — 찾은 finding 은 모두
// 검증받는다(verdict=finding). 그래서 실제 수는 마지막에 띄운 단계만큼 상한을 넘을 수 있고, 반환 budget 이 그 수를 그대로 싣는다.
// agent_cap 과 무관하게 첫 라운드는 돈다(0 라운드 회고는 회고가 아니다 — 턴 지시 budget.total 의 하한은 기존 그대로다).
// The agent cap only decides whether a NEW step starts; a started step finishes, so the real count may pass the cap.
const { cap: AGENT_CAP, unreadable: capUnreadable } = agentCap(opts.agent_cap)
const underCap = () => AGENT_CAP == null || agentsUsed < AGENT_CAP
const skippedByCap = []
if (capUnreadable) log(`🔴 상한 값을 읽지 못했다(agent_cap=${JSON.stringify(opts.agent_cap)}) — 상한 없이 라운드 상한만 묶는다`)
else if (AGENT_CAP == null) log('🔴 동의한 에이전트 상한이 넘어오지 않았다(args.agent_cap) — 라운드 상한만 묶는다. 보고서에 그 사실을 적을 것')

phase('Discover')
while (dry < DRY_THRESHOLD && round < MAX_ROUNDS && (!budget.total || budget.remaining() > BUDGET_FLOOR)) {
  if (round > 0 && !underCap()) {
    skippedByCap.push(`discover-round-${round + 1}`)
    log(`🔴 에이전트 상한 ${AGENT_CAP} 에 닿아 라운드 ${round + 1} 을 띄우지 않는다 — 띄운 에이전트 ${agentsUsed}`)
    break
  }
  round++
  const found = (await parallel(domains.map((d) => () => {
    const label = `retro:${d.id}:r${round}`
    return spawn(finderPrompt(d, scopedContext, round, surfaced, nextFolder(label)), { label, phase: 'Discover', schema: FINDINGS_SCHEMA })
  }))).filter(Boolean).flatMap((r) => r.findings ?? [])

  const fresh = freshOf(found, seen)
  if (!fresh.length) { dry++; log(`라운드 ${round}: 신규 0 (dry ${dry}/${DRY_THRESHOLD})`); continue }
  dry = 0
  fresh.forEach((f) => seen.add(key(f)))
  surfaced.push(...fresh)
  log(`라운드 ${round}: 신규 ${fresh.length}건 → cross-verify`)

  verified.push(...(await verifyAll(await groupRound(fresh, `r${round}`), scopedContext)))
  if (AGENT_CAP != null && agentsUsed > AGENT_CAP) {
    log(`🔴 라운드 ${round} 이 상한을 넘겼다 — 띄운 에이전트 ${agentsUsed} / 상한 ${AGENT_CAP}(띄운 라운드의 검증은 끝까지 돈다)`)
  }
}

// ── completeness critic + 표적 gap 라운드 ──
// Completeness critic + targeted gap round
// completeness/gap 라운드는 best-effort — API 오류(예: 일시 500)가 이미 검증된 verified[] 와
// Report 단계를 무효화하지 않도록 격리 (C10: 2026-06-23 회고가 마지막 500 으로 gap 라운드 소실).
// Completeness/gap is best-effort — isolate API errors (e.g. a transient 500) so they can't void the
// already-verified findings or the Report phase (C10: the 2026-06-23 retro lost its gap round to a 500).
phase('Completeness')
const gapSkipped = !underCap()
if (gapSkipped) {
  skippedByCap.push('completeness')
  log(`🔴 에이전트 상한 ${AGENT_CAP} 에 닿아 completeness · gap 라운드를 건너뛴다 — 띄운 에이전트 ${agentsUsed}`)
}
try {
  const gaps = gapSkipped ? null : await spawn(completenessPrompt(domains, verified, scope, nextFolder('completeness')), { label: 'completeness', phase: 'Completeness', schema: GAPS_SCHEMA })
  if (gaps?.items?.length) {
    log(`completeness: gap ${gaps.items.length}건 → 표적 라운드`)
    const gapFound = freshOf((await parallel(gaps.items.map((g) => () => {
      const label = `gap:${g.domain}`
      return spawn(gapFinderPrompt(g, scopedContext, nextFolder(label)), { label, phase: 'Discover', schema: FINDINGS_SCHEMA })
    }))).filter(Boolean).flatMap((r) => r.findings ?? []), seen)
    gapFound.forEach((f) => seen.add(key(f)))
    if (gapFound.length) verified.push(...(await verifyAll(await groupRound(gapFound, 'gap'), scopedContext)))
  }
} catch (e) {
  // 검증된 verified[] 는 그대로 Report 로 진행 — 부분 결과 보존 (조용한 전체 실패 방지).
  // Proceed to Report with verified[] intact — preserve partial results (avoid silent total failure).
  log(`completeness 라운드 실패 — best-effort 건너뜀 (verified ${verified.length}건 보존): ${e?.message ?? e}`)
}

// ── coverage<1.0 보강: UNVERIFIED 만 1회 bounded 재검증 (C10-d 반자동→자동) ──
// 고동시성 StructuredOutput flake 로 verdict 미수신된 소수만 추가 1라운드 — 토큰 비용 최소(UNVERIFIED 한정).
// One bounded re-verify pass over only the UNVERIFIED findings to raise verdict_coverage toward 1.0
// (C10-d). Low cost — re-runs just the few StructuredOutput-flake misses, not the whole set.
const unresolved = verified.filter((v) => v.verdict === 'UNVERIFIED')
if (unresolved.length && !underCap()) {
  skippedByCap.push('coverage-boost')
  log(`🔴 에이전트 상한 ${AGENT_CAP} 에 닿아 UNVERIFIED ${unresolved.length}건의 coverage 보강을 건너뛴다`)
} else if (unresolved.length) {
  log(`UNVERIFIED ${unresolved.length}건 → coverage 보강 1회 bounded 재검증`)
  const reResolved = new Map(
    (await verifyAll(unresolved, scopedContext))
      .filter((v) => v.verdict !== 'UNVERIFIED')
      .map((v) => [key(v), v]),
  )
  if (reResolved.size) {
    verified.forEach((v, i) => {
      if (v.verdict === 'UNVERIFIED' && reResolved.has(key(v))) verified[i] = reResolved.get(key(v))
    })
    log(`재검증으로 ${reResolved.size}건 verdict 해소 (coverage ↑)`)
  }
}

// ── Report (구조화 데이터 반환 — 리포트 파일 작성은 호출자/스킬 책임) ──
// Report (returns structured data — writing the report file is the caller/skill's job)
phase('Report')

// ── 🔴 종료 시 범위 재확인 — **디스패치 시점 신탁으로는 원리적으로 못 잡는 축** ──
//
// 2026-08-14 회고 P0-B 의 실제 기전은 *"범위를 손으로 적었다"* 가 아니었다.
// 오라클(`retro_scope.py`)은 디스패치 **직전에 실행됐고 그 값이 맞았다**.
// 그 뒤 **회고가 3시간 도는 동안 세션이 `#1347` 을 새로 머지**했다 —
// 진입 시점의 어떤 검사도 미래의 머지를 볼 수 없다.
// (2026-08-08 의 17 vs 18 은 다른 기전 — 그쪽은 스킬이 손 조립을 지시했고
//  `tests/unit/scripts/test_retro_scope_is_machine_derived.py` 가 이미 닫았다.)
//
// 그래서 **끝에서 다시 잰다.** 회고 중 늘어난 분은 이 회고가 보지 못했다는 사실을
// 산출물에 실어, 다음 회고 하한으로 이월한다. 닫는 것이 아니라 **드러내는** 축이다.
//
// Dispatch-time oracles cannot see merges that happen *during* the run; re-measure at the end
// and surface the delta as the next retrospective's floor.
let scopeDriftDuringRun = null
let scopeRecheck = 'not-measured'  // 못 잰 것은 «이동 없음» 이 아니다 / unmeasured is not "no drift"
try {
  const closing = await spawn(
    '이 리포에서 아래를 **그대로 실행**하고 출력을 보고하세요. 다른 조사·수정 금지.\n\n' +
    '```\nPYTHONIOENCODING=utf-8 py -3 scripts/retro_scope.py --json\n```\n\n' +
    '실패하면 `ok: false` + stderr 를 `raw` 에 넣으세요. **추정값을 만들지 마세요.**',
    { label: 'scope:closing', phase: 'Report', schema: SCOPE_SCHEMA, effort: 'low' },
  )
  if (closing?.ok === true && Array.isArray(closing.prs) && machineScope?.ok === true && Array.isArray(machineScope.prs)) {
    scopeRecheck = 'measured'
    const started = new Set(machineScope.prs)
    const added = closing.prs.filter((n) => !started.has(n))
    if (added.length) {
      scopeDriftDuringRun = { added, head_at_start: machineScope.head, head_at_end: closing.head }
      log(`🔴 **회고 실행 중 머지 ${added.length}건** — 이 회고 범위 밖이다: ` +
          `${added.map((n) => '#' + n).join(', ')}. 다음 회고 하한으로 이월할 것.`)
    }
  }
} catch (e) {
  log(`종료 시 범위 재확인 실패 — best-effort 건너뜀: ${e?.message ?? e}`)
}
if (scopeRecheck !== 'measured') log('🔴 종료 시 범위를 못 쟀다 — «실행 중 머지 없음» 이 아니라 «안 쟀다» 로 보고서에 적을 것')
const all = dedupe(verified)
const confirmed = all.filter((v) => v.verdict === 'CONFIRMED' || v.verdict === 'SEVERITY_ADJUST')
const falsePositives = all.filter((v) => v.verdict === 'FALSE_POSITIVE')
const unverified = all.filter((v) => v.verdict === 'UNVERIFIED')
// verdict 커버리지 = 검증받은 / 전체 (1.0 == 모든 finding 검증됨 — 13/8 한계 해소 지표).
// Verdict coverage = verified / total (1.0 == every finding verified — the 13/8-limitation metric).
const coverage = all.length ? (all.length - unverified.length) / all.length : 1
log(`종료: 라운드 ${round} / finding ${all.length} / confirmed ${confirmed.length} / fp ${falsePositives.length}` +
    ` / unverified ${unverified.length} / verdict 커버리지 ${(coverage * 100).toFixed(0)}%`)
return {
  scope,
  rounds: round,
  findings_total: all.length,
  verdict_coverage: coverage,
  confirmed: confirmed.map((f) => ({
    domain: f.domain, severity: f.adjusted_severity ?? f.severity,
    // SEVERITY_ADJUST 시 조정 심각도를 명시 노출(미수신이면 null — count 는 원 severity 로 graceful).
    // Surface the adjusted severity on SEVERITY_ADJUST (null if absent — count falls back gracefully).
    adjusted_severity: f.adjusted_severity ?? null, title: f.title,
    file: f.file ?? null, line: f.line ?? null, claim: f.claim,
    // evidence·citation_verified 환류 — 회고 보고서 추적성 (C10: 이전엔 출력에서 소실).
    // Surface evidence·citation_verified — retro report traceability (C10: previously dropped).
    evidence: f.evidence ?? null, citation_verified: f.citation_verified ?? null,
    recommendation: f.recommendation ?? null, verdict: f.verdict, reason: f.reason,
    // 같은 결함으로 묶여 따로 검증하지 않은 보고 / reports grouped under this one, not verified separately
    also_reported: (f.also_reported ?? []).map((o) => ({
      domain: o.domain, severity: o.severity, title: o.title, file: o.file ?? null, line: o.line ?? null, claim: o.claim,
    })),
  })),
  unverified_findings: unverified.map((f) => ({ domain: f.domain, severity: f.severity, title: f.title })),
  // 🔴 **FP 객체를 싣는다** (#1443 b) — 종전에는 `roi.fp_blocked` **개수만** 나갔다.
  //    개수는 「이번에 몇 건을 걸렀나」는 말해 주지만 **무엇이 왜 FP 였는지**는 말하지 않는다.
  //    그래서 다음 회고가 같은 오탐을 처음부터 다시 판정한다 — loop-until-dry 가 매번
  //    같은 바닥을 다시 긁는 이유다. `reason` 이 핵심이다(무엇을 근거로 기각했는가).
  // Carry the FP objects, not just the count: the next run needs to know WHAT was rejected and WHY,
  // otherwise it re-adjudicates the same false positives from scratch every time.
  false_positives: falsePositives.map((f) => ({
    // 🔴 전부 `?? null` — 코얼레스가 없으면 undefined 키가 JSON.stringify 에서 **사라져**
    //    payload 가 채워진 것처럼 보이면서 비어 있다 (Grok `01a01536` 적발).
    domain: f.domain ?? null, severity: f.severity ?? null, title: f.title ?? null,
    file: f.file ?? null, line: f.line ?? null, claim: f.claim ?? null,
    reason: f.reason ?? null, verdict: f.verdict ?? null,
  })),
  // 🔴 회고가 도는 동안 머지된 분 — 이 회고는 그것을 보지 못했다. 다음 회고 하한이다.
  //    null 의 뜻은 `scope_recheck` 가 가른다 — measured 면 이동 없음, not-measured 면 못 쟀다.
  // PRs merged *during* this run — outside this retrospective's evidence base.
  scope_drift_during_run: scopeDriftDuringRun,
  scope_recheck: scopeRecheck,
  // 에이전트가 읽은 트리와 그 시작 head — 보고서의 분석 head 는 이 값이라야 도는 동안 머지된 PR 이 다음 창에 든다
  // The tree the agents read and its head at the start; the report records this head so later merges fall in the next window.
  analysis_tree: analysisTree,
  analysis_head: machineScope?.ok === true ? machineScope.head : null,
  // 동의한 에이전트 상한 · 띄운 에이전트 · 상한으로 건너뛴 단계 — 보고서 ROI 표가 옮긴다. agent_cap null = 상한 없이 돌았다.
  // The agreed agent cap, agents spawned and steps skipped by the cap, for the report's ROI table; null = uncapped.
  budget: {
    agent_cap: AGENT_CAP, agents_used: agentsUsed, cap_unreadable: capUnreadable,
    // cap_reached = 상한이 실제로 무언가를 멈췄다 · agents_over_cap = 띄운 단계가 끝까지 돌며 넘긴 수
    // cap_reached = the cap actually stopped a step; agents_over_cap = how far finished steps went past it
    cap_reached: skippedByCap.length > 0, skipped_by_cap: skippedByCap,
    agents_over_cap: AGENT_CAP != null ? Math.max(0, agentsUsed - AGENT_CAP) : 0,
    // 턴 전체의 출력 토큰 — 하위 에이전트 총 토큰이 아니다(그 값은 Workflow 알림의 usage 가 준다)
    // the turn's output tokens, not subagent totals (the Workflow notification's usage has those)
    output_tokens_spent: budget.spent(),
  },
  roi: {
    fp_blocked: falsePositives.length,
    confirmed: confirmed.length,
    grouped: all.reduce((n, f) => n + (f.also_reported?.length ?? 0), 0),  // 묶여서 검증을 아낀 보고 수
    severity_adjusted: all.filter((v) => v.verdict === 'SEVERITY_ADJUST').length,
    p0: count(confirmed, 'P0'),
    p1: count(confirmed, 'P1'),
    p2: count(confirmed, 'P2'),
  },
}
