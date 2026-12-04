// 고정 claim-review — Grok 을 못 쓸 때만 PR 의 외부 판정을 대신하는 독립 검토자 하나(원장 #1963 N04 · 사용자 12-04 결정
// «고정 검토 워크플로 1개»). 작성자는 PR 번호와 주장만 넘긴다 — 바뀐 내용은 검토자가 PR 에서 스스로 읽고, 위협 모형 ·
// 프롬프트는 이 파일에 고정한다. 결과의 run id(wf_…)를 PR 본문 `## Grok claim-review` 의 session 에 적는다.
// 이 파일을 바꾸는 PR 에는 이 판정을 쓰지 않는다 · Grok 판정이 있으면 머지 관문은 Grok 판정만 센다.
// Fixed claim review: one independent reviewer used only when Grok is unavailable. The author passes a PR number and a
// claim; the reviewer reads the change itself; threat model and prompt are pinned here.
export const meta = {
  name: 'claim-review',
  description: '고정 claim-review — PR 하나의 주장 하나를 독립 검토자가 반례로 판정(Grok 을 못 쓸 때만)',
  whenToUse: 'Grok 을 쓸 수 없을 때 PR 의 외부 판정 대신 — args {pr: <PR 번호>, claim: "<주장>"}',
  phases: [{ title: 'Review' }],
}

// 인자는 이 둘뿐이다 — 작성자가 고른 발췌 · 위협 모형은 받지 않는다 / only these two; no author-picked excerpt or threat model
const ALLOWED = ['pr', 'claim']
// args 는 객체나 JSON 문자열로 온다 — 문자열이면 풀어 읽고, 못 풀면 아래에서 거부한다(Cursor #1986)
// args may arrive as an object or a JSON string; an unparsable string is refused below
let input = args
if (typeof input === 'string') {
  try { input = JSON.parse(input) } catch { input = null }
}
if (!input || typeof input !== 'object' || Array.isArray(input)) {
  throw new Error('args 는 {pr, claim} 이다')
}
const extra = Object.keys(input).filter((key) => !ALLOWED.includes(key))
if (extra.length) {
  throw new Error(`받지 않는 인자: ${extra.join(', ')} — 바뀐 내용은 검토자가 PR 에서 스스로 읽는다`)
}
if (!Number.isInteger(input.pr) || input.pr <= 0) {
  throw new Error('args.pr 는 PR 번호(양의 정수)다')
}
if (typeof input.claim !== 'string' || !input.claim.trim()) {
  throw new Error('args.claim 은 판정할 주장 한 줄이다')
}

// 위협 모형 — 고정 / pinned threat model
const THREAT = '정직한 사용자 · 에이전트의 실수가 먼저(PLAUSIBLE)이고, 일부러 꾸민 입력은 EXOTIC 이다.'

const VERDICT = {
  type: 'object',
  properties: {
    verdict: { type: 'string', enum: ['SURVIVES', 'WEAKENED', 'BROKEN'] },
    tried: { type: 'array', minItems: 3, items: { type: 'string' } },
    counterexamples: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          input: { type: 'string' },
          what_happens: { type: 'string' },
          tag: { type: 'string', enum: ['PLAUSIBLE', 'EXOTIC'] },
        },
        required: ['input', 'what_happens', 'tag'],
      },
    },
    summary: { type: 'string' },
  },
  required: ['verdict', 'tried', 'counterexamples', 'summary'],
}

phase('Review')
return await agent([
  '당신은 이 변경을 쓰지 않은 독립 검토자다. 주장을 반박하는 것이 일이다.',
  '.env · 자격 파일은 열지 않는다. 아무것도 바꾸지 않는다(편집 · 커밋 · 게시 · push 금지).',
  `바뀐 내용은 스스로 읽는다: \`gh pr diff ${input.pr}\` · \`gh pr view ${input.pr} --json title,body\`. 그 밖의 근거가 필요하면 리포 파일을 읽기만 한다.`,
  `주장: ${input.claim.trim()}`,
  `위협 모형: ${THREAT}`,
  '반례를 적어도 세 갈래 시도하고(tried), 반례마다 정확한 입력 · 코드가 하는 일 · PLAUSIBLE/EXOTIC 를 적는다.',
  '판정: 반례가 없으면 SURVIVES, EXOTIC 만 있거나 PLAUSIBLE 이 핵심을 깨지 않으면 WEAKENED, PLAUSIBLE 반례가 주장을 깨면 BROKEN.',
  '두 판정 사이에서 애매하면 더 나쁜 쪽(SURVIVES 보다 WEAKENED · WEAKENED 보다 BROKEN)을 고른다.',
].join('\n'), { label: `claim-review #${input.pr}`, phase: 'Review', schema: VERDICT })
