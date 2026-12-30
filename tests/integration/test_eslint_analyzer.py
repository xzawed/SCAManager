"""eslint 분석기 실바이너리 통합 테스트 (#1226).

🔴 왜 이 파일이 필요한가 — `tests/unit/analyzer/tools/test_eslint.py` 는 `subprocess.run` 을
전부 mock 하므로 **"argv 에 경로 문자열이 들어갔는가" 만** 검증한다. 그래서 운영 분석기가
JS/TS 파일에 대해 **100% 무동작**인 동안에도 단위 테스트 40건이 전건 통과했고 CI 는 초록이었다
(= 점수 인플레가 게이트까지 전파). mock 이 원리적으로 못 잡는 결함 5종을 여기서 실바이너리로 잡는다:

  결함 1  설정 경로가 존재하지 않는 디렉토리(`src/analyzer/io/configs/`)를 가리킴
  결함 3  `.json` 설정은 eslint 9+ flat-config 로더가 import 불가 (ERR_IMPORT_ATTRIBUTE_MISSING)
  결함 4  `files` glob 부재 → .jsx/.ts/.tsx 미매칭 → 가짜 "File ignored" 경고 = 부당 감점
  결함 5  cwd 미지정 → 임시파일이 base path 밖 → "File ignored because outside of base path"
  (결함 2 `--no-eslintrc` 는 argv 검사로 충분해 단위 테스트가 담당)

Real-binary integration test for the eslint analyzer (#1226). The unit tests mock subprocess.run
entirely, so they only assert that a path *string* reached argv — which is why 40 unit tests stayed
green while the analyzer was 100% dead in production. The five defects above are only observable
against a real eslint binary.
"""
import json
import os
import pathlib
import shutil
import subprocess  # nosec B404
import tempfile

import pytest

from src.analyzer.io.tools.eslint import _CONFIG_PATH, _REACT_CONFIG_PATH, _UNUSED_DIRECTIVES_OFF, _ESLintAnalyzer
from src.analyzer.pure.registry import AnalyzeContext

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_ESLINT_JS = _REPO_ROOT / "node_modules" / "eslint" / "bin" / "eslint.js"
# 분석기 설정(`eslint.config.mjs`)은 `@typescript-eslint/parser` 를 import 한다 — node 는 그것을 **설정 파일 기준**으로
# 찾으므로, 리포 루트에 node_modules 가 없는 체크아웃(예: 역-뮤테이션 게이트의 임시 워크트리)에서는 전역 eslint 도 설정을
# 못 읽고 «Cannot find package» 로 죽는다 — 그때는 잴 수 없으니 건너뛴다(CI 본 체크아웃은 `npm ci` 로 있다).
# The analyzer config imports @typescript-eslint/parser, resolved next to the config file; without node_modules at the
# repo root (e.g. the reverse-mutation gate's temp worktree) even the global eslint cannot load it, so skip there.
_CONFIG_DEPS = _REPO_ROOT / "node_modules" / "@typescript-eslint" / "parser" / "package.json"
_NEEDS_CONFIG_DEPS = pytest.mark.skipif(
    not _CONFIG_DEPS.is_file(), reason="node_modules 의 @typescript-eslint/parser 없음 — 분석기 설정을 못 읽는다(`npm ci`)")

# 확장자별 (언어, 프로브 코드) — 각 코드는 no-var + eqeqeq 를 반드시 유발한다.
# .ts/.tsx 는 타입 주석을 포함해 @typescript-eslint/parser 가 실제로 물렸는지까지 검증한다.
# Per-extension (language, probe source); every probe must trigger no-var + eqeqeq. The .ts/.tsx
# probes carry type annotations so they also prove @typescript-eslint/parser is actually wired.
_PROBES = {
    ".js":  ("javascript", "var a = 1;\nif (a == 1) { a = 2; }\n"),
    ".mjs": ("javascript", "var a = 1;\nif (a == 1) { a = 2; }\nexport {};\n"),
    ".cjs": ("javascript", "var a = 1;\nif (a == 1) { a = 2; }\n"),
    ".jsx": ("javascript", "var a = 1;\nconst E = () => <b>{a == 1}</b>;\nexport default E;\n"),
    ".ts":  ("typescript", "var a: number = 1;\nif (a == 1) { a = 2; }\n"),
    ".tsx": ("typescript", "var a: number = 1;\nconst E = () => <b>{a == 1}</b>;\nexport default E;\n"),
}


def _config_for(ext: str) -> str:
    """분석기와 **동일한 분기**로 설정 파일을 고른다 (테스트가 독자 규칙을 만들지 않도록)."""
    return _REACT_CONFIG_PATH if ext in {".jsx", ".tsx"} else _CONFIG_PATH


@pytest.mark.slow
@pytest.mark.skipif(not _ESLINT_JS.is_file(), reason="node_modules/eslint 미설치 — `npm install` 필요")
@pytest.mark.parametrize("ext", sorted(_PROBES))
def test_real_eslint_reports_issues_for_every_supported_extension(ext, tmp_path):
    """실 eslint 가 6개 확장자 전부에서 **진짜 이슈**를 낸다 (결함 1·3·4·5 동시 봉인).

    분석기가 쓰는 실제 설정 상수(`_CONFIG_PATH`/`_REACT_CONFIG_PATH`)와 동일한 인자·cwd 계약으로
    호출한다 — 합성 설정을 만들면 실경로를 검증하지 못한다.
    """
    language, source = _PROBES[ext]
    target = tmp_path / f"analyze{ext}"
    target.write_text(source, encoding="utf-8")

    proc = subprocess.run(  # nosec B603
        ["node", str(_ESLINT_JS), "--format=json", "--no-config-lookup",
         "-c", _config_for(ext), str(target)],
        cwd=str(tmp_path),          # 결함 5 — base path 안에서 실행해야 린트된다
        capture_output=True, text=True, timeout=180, check=False,
    )

    assert proc.stdout.strip().startswith("["), (
        f"{ext}: eslint 가 JSON 을 내지 못했다 (분석기는 이 상태에서 조용히 [] 를 반환했다).\n"
        f"exit={proc.returncode}\nstderr={proc.stderr[:400]}"
    )
    messages = json.loads(proc.stdout)[0]["messages"]

    # 결함 4·5 — ruleId 가 없는 비-fatal 메시지 = 파일이 린트되지 않았다는 뜻
    not_linted = [m for m in messages if m.get("ruleId") is None and not m.get("fatal")]
    assert not not_linted, f"{ext}: 파일이 린트되지 않았다 — {not_linted[0]['message']}"

    # 결함 1·3 — 설정이 실제로 로드됐다면 규칙이 발화한다
    fired = {m["ruleId"] for m in messages if m.get("ruleId")}
    assert {"no-var", "eqeqeq"} <= fired, f"{ext}: 설정이 로드되지 않았다 (발화 규칙: {sorted(fired)})"


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("eslint") is None, reason="전역 eslint 미설치")
@_NEEDS_CONFIG_DEPS
@pytest.mark.skipif(os.name == "nt", reason="Windows 는 .cmd 를 CreateProcess 로 실행 불가 (CI=Linux 가 담당)")
def test_analyzer_run_end_to_end_with_global_eslint():
    """`_ESLintAnalyzer().run()` 전 경로 — 운영과 동일하게 전역 `eslint` 바이너리를 호출한다.

    위 테스트가 설정·인자 계약을 덮고, 이 테스트는 그것이 **분석기 진입점에서 실제로 도달하는지**
    를 확인한다 (정의 ≠ 배선).
    """
    with tempfile.TemporaryDirectory() as tmpdir:      # static.py 와 동일한 배치
        tmp_path = os.path.join(tmpdir, "analyze.js")
        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write("var a = 1;\nif (a == 1) { a = 2; }\n")
        ctx = AnalyzeContext(
            filename="analyze.js", content="", language="javascript",
            is_test=False, tmp_path=tmp_path,
        )
        issues = _ESLintAnalyzer().run(ctx)

    assert issues, "전역 eslint 로 실행했는데 이슈가 0건 — 분석기가 무동작이다"
    assert all(i.tool == "eslint" and i.category == "code_quality" for i in issues)


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("eslint") is None, reason="전역 eslint 미설치")
@_NEEDS_CONFIG_DEPS
@pytest.mark.skipif(os.name == "nt", reason="Windows 는 .cmd 를 CreateProcess 로 실행 불가 (CI=Linux 가 담당)")
def test_unknown_rule_disable_does_not_deduct_score_end_to_end():
    """🔴 실바이너리 — 대상 리포가 **자기 설정의 룰**로 disable 을 달아도 감점되지 않는다 (R22).

    우리는 `--no-config-lookup` + 10-룰 최소 설정이라, 리포 고유 룰명은 eslint 에 미등록이다.
    eslint 는 그것을 `ruleId=<문자열>` · `severity=2` · `Definition for rule '…' was not found.`
    로 보고하는데(Grok `019fbaa0` 실측), 우리 코드가 그걸 **없는 결함**으로 집계해 점수를 깎았다.

    🔴 단위 테스트는 이 payload 를 **손으로 적어** 검증한다 — 그 형태가 eslint 버전에 따라
    바뀌면 단위는 초록인 채 운영만 깨진다. 여기서 **실제 eslint 가 그 형태를 내는지**까지 고정한다
    (`#1226` 이 남긴 교훈: mock 은 이 클래스를 원리적으로 못 잡는다).
    Real-binary counterpart: the unit test hard-codes the measured payload, so only this test can
    catch eslint changing that message shape.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = os.path.join(tmpdir, "analyze.js")
        with open(tmp_path, "w", encoding="utf-8") as fh:
            # 리포 고유 룰(우리 설정에 없음) + 실제 결함 1건(no-var·eqeqeq 발화)
            fh.write(
                "// eslint-disable-next-line some-repo-local-rule\n"
                "var a = 1;\nif (a == 1) { a = 2; }\n"
            )
        ctx = AnalyzeContext(
            filename="analyze.js", content="", language="javascript",
            is_test=False, tmp_path=tmp_path,
        )
        issues = _ESLintAnalyzer().run(ctx)

    assert issues, "실제 결함이 있는데 이슈 0건 — 분석기 무동작"
    meta = [i for i in issues if "was not found" in i.message]
    assert not meta, (
        f"설정 메타 메시지가 이슈로 집계됐다 — 정상 코드가 감점된다: {[i.message for i in meta]}"
    )
    fired = {i.message for i in issues}
    assert any("var" in m or "==" in m for m in fired), (
        f"실제 결함(no-var/eqeqeq)이 사라졌다 — 드롭이 과도하다: {sorted(fired)}"
    )


# 출력 오라클 시료 — 지시문 주석 7꼴(쓰이지 않는 disable · 여러 줄 disable-line · 무효 · 못 읽는 인라인 설정 · 무효 global 값 ·
# 같은 룰 두 번 설정 · eslint 가 지운 옛 룰 이름) + 진짜 결함 2건. 오라클(운영 이미지)과 이 시험(CI 전역 eslint)이 같은 글자를 본다.
# The oracle sample: seven directive-comment shapes plus two real defects, shared with the image-level oracle.
_INLINE_DIRECTIVES_SAMPLE = (
    _REPO_ROOT / "tests" / "fixtures" / "analyzer_oracle" / "javascript" / "inline_directives.js.sample"
)


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("eslint") is None, reason="전역 eslint 미설치")
@_NEEDS_CONFIG_DEPS
@pytest.mark.skipif(os.name == "nt", reason="Windows 는 .cmd 를 CreateProcess 로 실행 불가 (CI=Linux 가 담당)")
def test_directive_comments_neither_deduct_nor_unanalyze_end_to_end():
    """🔴 실바이너리 — 분석 대상의 지시문 주석이 감점도 «미분석» 도 만들지 않는다 (회고 원장 R-10).

    단위 테스트는 eslint 10.14.0 실측 payload 를 손으로 적는다 — eslint 가 그 꼴을 바꾸면 단위는 초록인 채 운영만
    깨진다. 여기서는 실제 eslint 가 낸 출력으로 **진짜 결함 2건만** 남는지 본다(지시문 메시지가 하나라도 남거나
    «미린트» 로 올라가면 red).
    Real-binary counterpart of the unit tests: only the two real defects may survive.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = os.path.join(tmpdir, "analyze.js")
        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write(_INLINE_DIRECTIVES_SAMPLE.read_text(encoding="utf-8"))
        ctx = AnalyzeContext(
            filename="analyze.js", content="", language="javascript",
            is_test=False, tmp_path=tmp_path,
        )
        issues = _ESLintAnalyzer().run(ctx)

    assert sorted((i.line, i.message, str(i.severity)) for i in issues) == [
        (2, "'count' is never reassigned. Use 'const' instead.", "warning"),
        (10, "Unexpected var, use let or const instead.", "warning"),
    ]


# ── 정상 코드를 결함으로 세지 않는다 (회고 2026-12-29 P2-6) ─────────────────


def _lint(ext: str, source: str, tmp_path) -> list[tuple[str, int]]:
    """분석기의 설정으로 리포의 eslint 를 돌려 (룰, 줄) 을 낸다."""
    target = tmp_path / f"analyze{ext}"
    target.write_text(source, encoding="utf-8")
    proc = subprocess.run(  # nosec B603
        ["node", str(_ESLINT_JS), "--format=json", "--no-config-lookup", _UNUSED_DIRECTIVES_OFF, "-c", _config_for(ext),
         str(target)],
        cwd=str(tmp_path), capture_output=True, text=True, timeout=180, check=False,
    )
    assert proc.stdout.strip().startswith("["), proc.stderr[:400]
    return [(m.get("ruleId") or m["message"], m["line"]) for m in json.loads(proc.stdout)[0]["messages"]]


_CORRECT = {
    "표준 이름": (".js", "export async function get(u) {\n  const r = await fetch(new URL(u, 'https://example.com'));\n"
                  "  setTimeout(() => localStorage.setItem('k', Buffer.from('1')), 10);\n  return r.json();\n}\n"),
    "시험 도구 이름": (".js", "describe('a', () => {\n  beforeEach(() => {});\n  it('b', () => {\n"
                      "    expect(vi.fn()).toBe(jest);\n  });\n});\n"),
    "서비스 워커": (".js", "importScripts('/lib.js');\nself.addEventListener('install', () => skipWaiting());\n"
               "self.addEventListener('push', (e) => e.waitUntil(registration.showNotification(e.data.text())));\n"
               "self.addEventListener('notificationclick', (e) => e.waitUntil(clients.openWindow('/')));\n"),
    "서비스 워커 도우미": (".js", "export const fire = (r) => new FetchEvent('fetch', { request: r, clientId: clients.x });\n"),
    "ts 서비스 워커": (".ts", "addEventListener('activate', (e) => {\n  (e as ExtendableEvent).waitUntil(clients.claim());\n});\n"),
    "Jasmine": (".ts", "describe('a', () => {\n  it('b', () => {\n    spyOn(console, 'log');\n"
                "    expect(jasmine.any(String)).toBeTruthy();\n  });\n});\n"),
    "Jest 의 목 파일": (".js", "module.exports = {\n  ...jest.requireActual('x'),\n  f: jest\n    .fn(),\n};\n"),
    "Jasmine 도우미": (".ts", "export const f = (p: Promise<unknown>) => expectAsync(p).toBeRejected();\n"
                    "export const g = () => fail('x');\n"),
    "메시지만 듣는 서비스 워커": (".js", "self.addEventListener('message', async (e) => {\n"
                        "  (await clients.get(e.source.id)).postMessage(registration.scope);\n});\n"),
    "표로 쓴 시험": (".js", "describe.each`a\n${1}`('x', () => {\n  context('y', () => {});\n});\n"),
    "ts 가 넓힌 전역": (".ts", "declare global {\n  var cachedDb: string | undefined;\n  function track(n: string): void;\n}\n"
                 "export const db = cachedDb ?? 'x';\ntrack(db);\n"),
    "나눠 쓴 namespace": (".ts", "export namespace N {\n  export const z = 1;\n  export function g() { return z; }\n}\n"
                      "export namespace N {\n  export const y = z + g();\n}\n"),
    "점으로 이은 namespace": (".ts", "export namespace A {\n  export const q = 1;\n  export namespace B { export const r = 2; }\n}\n"
                         "export namespace A.B {\n  export const s = q + r;\n}\n"),
    "선언만 있는 namespace": (".ts", "declare namespace Lib { const v: number; }\nnamespace Lib { export const w = v; }\n"
                         "export const u = Lib.w;\n"),
    "선언 파일의 var": (".d.ts", "declare var FOO: string;\ndeclare module 'x' {\n  export var y: string;\n}\n"),
    "선언 파일에서 no-var 를 끈 주석": (".d.ts", "// eslint-disable-next-line no-var\ndeclare var FOO: string;\n"),
    "이름을 알리는 주석": (".js", "/* global describe, it, fetch */\ndescribe(it, fetch);\n"),
    "jQuery": (".js", "$(function () { $('#a').on('click', () => jQuery.ajax({ url: '/x' })); });\n"),
    "옛 JSX 변환의 React": (".jsx", "import React from 'react';\nexport const App = () => <b>x</b>;\n"),
    "Preact": (".jsx", "import { h, Fragment } from 'preact';\nexport const A = () => <><b>x</b></>;\n"),
    "파일이 정한 JSX 함수": (".tsx", "/** @jsx make */\nimport { make } from './x';\nexport const A = () => <b>x</b>;\n"),
    "ts 의 합쳐지는 선언": (
        ".ts", "export const User = { id: 1 };\nexport type User = typeof User;\nexport class Box { v = 1 }\n"
        "export interface Box { w: number }\nexport function mk() { return 1; }\nexport namespace mk { export const k = 1; }\n"),
    "함수 안의 React": (
        ".jsx", "jest.mock('./x', () => {\n  const React = require('react');\n  return () => <b>x</b>;\n});\n"),
    "인자로 받은 h": (".tsx", "export default { render(h: unknown) { return <b>x</b>; } };\n"),
    "타입에만 쓰는 상수": (".ts", "const ROLES = ['a', 'b'] as const;\nexport type Role = (typeof ROLES)[number];\n"),
    "전역 선언 파일": (".d.ts", "interface User { id: string }\ntype Role = 'a' | 'b';\ndeclare const V: string;\n"),
    "js 안의 JSX": (".js", "export const App = () => <b>hi</b>;\n"),
    "jsx 의 표준 이름": (".jsx", "export const App = () => <b>{new URLSearchParams('a=1').get('a')}</b>;\n"),
    "ts 의 타입 이름과 전역": (".ts", "export const load = (init: RequestInit): Promise<Response> => fetch('/a', init);\n"),
    "다른 곳에서 선언한 타입": (".ts", "export const f = (e: BufferEncoding, x: Express.Multer.File, m: google.maps.Map) =>\n"
                       "  [e, x, m] satisfies Shape;\nexport class A implements Iface {}\nexport type T = typeof Cfg | typeof Lib.value;\n"),
    "있는지 묻는 이름": (".ts", "export const onDeno = typeof Deno !== 'undefined';\n"),
    "ts 오버로드": (".ts", "export function f(a: string): string;\nexport function f(a: number): number;\n"
                  "export function f(a: unknown): unknown {\n  return a;\n}\n"),
    "ts 생성자 속성 · enum · 함수 타입": (".ts", "export class A {\n  constructor(private readonly db: string) {}\n}\n"
                                "export enum Kind {\n  One,\n  Two,\n}\nexport type On = (event: string) => void;\n"),
    "ts 에서 코어 이름으로 끈 no-undef": (".ts", "/* eslint-disable no-console, no-undef -- 빌드가 넣는다 */\nexport const v = BUILD_ID;\n"),
    "ts 에서 다음 줄만 끈 no-undef": (".ts", "// eslint-disable-next-line no-undef\nexport const v = BUILD_ID;\n"),
    "ts 에서 코어 이름으로 끈 no-unused-vars": (
        ".ts", "import { a } from './a'; // eslint-disable-line no-unused-vars\nexport {};\n"),
    "tsx 에서 코어 이름으로 끈 no-unused-vars": (
        ".tsx", "/* eslint-disable no-unused-vars */\nexport const App = (p: number) => <b />;\n"),
    "모듈 선언 안에서 넓힌 전역": (".ts", "declare module 'x' {\n  global {\n    var inner: string;\n  }\n}\nfetch(inner);\n"),
    "넓힌 전역에서 쓴 모듈의 이름": (".ts", "declare module 'x' {\n  const k: unique symbol;\n}\n"
                       "declare module 'x' {\n  global {\n    interface Window { [k]: string }\n  }\n}\n"),
    "따옴표가 다른 같은 모듈": (".d.ts", "declare module 'x' {\n  const k: unique symbol;\n}\n"
                       "declare module \"x\" {\n  interface I { [k]: string }\n}\n"),
    "tsx": (".tsx", "export const App = (p: { ref: HTMLDivElement }) => <b>{p.ref.id}</b>;\n"),
}

_WRONG = {
    "js 오타": (".js", "export const f = (total) => totl + 1;\n", ("no-undef", 1)),
    "js 안 쓴 이름": (".js", "import a from './a';\nexport {};\n", ("no-unused-vars", 1)),
    "ts 오타": (".ts", "import { a } from './a';\nexport const f = (total: number) => a(totl);\n", ("scamanager/no-undef", 2)),
    "tsx 오타": (".tsx", "export const App = (p: { id: string }) => <b>{q.id}</b>;\n", ("scamanager/no-undef", 1)),
    "쓰지 않은 Fragment": (
        ".jsx", "import React, { Fragment } from 'react';\nexport const A = () => <b>x</b>;\n", ("no-unused-vars", 1)),
    "JSX 없는 파일의 React": (".js", "import React from 'react';\nexport const a = 1;\n", ("no-unused-vars", 1)),
    "서비스 워커의 오타": (".js", "self.addEventListener('install', () => skipWating());\n", ("no-undef", 1)),
    "넓힌 전역의 타입을 값으로": (".ts", "declare global {\n  interface Conf { a: string }\n}\nexport const c = Conf;\n",
                         ("scamanager/no-undef", 4)),
    "내보내지 않은 이름": (".ts", "export namespace N {\n  const z = 1;\n  export const a = z;\n}\n"
                    "export namespace N {\n  export const y = z;\n}\n", ("scamanager/no-undef", 6)),
    "다른 namespace 의 이름": (".ts", "export namespace N {\n  export const z = 1;\n}\n"
                         "export namespace M {\n  export const y = z;\n}\n", ("scamanager/no-undef", 5)),
    "끈 줄 다음의 같은 이름": (".ts", "// eslint-disable-next-line no-undef\nexport const v = BUILD_ID;\nexport const w = BUILD_ID;\n",
                     ("scamanager/no-undef", 3)),
    "모두 끈 줄 다음의 같은 이름": (".ts", "export const v = BUILD_ID; // eslint-disable-line\nexport const w = BUILD_ID;\n",
                        ("scamanager/no-undef", 2)),
    "다시 켠 뒤": (".ts", "/* eslint-disable no-undef */\nexport const v = A1;\n/* eslint-enable no-undef */\nexport const w = A2;\n",
               ("scamanager/no-undef", 4)),
    "모두 다시 켠 뒤": (".ts", "/* eslint-disable no-undef */\nexport const v = A1;\n/* eslint-enable */\nexport const w = A2;\n",
                  ("scamanager/no-undef", 4)),
    "모두 끄고 바꿔 끼운 이름으로 다시 켠 뒤": (
        ".ts", "/* eslint-disable */\nconst a = 1;\n/* eslint-enable @typescript-eslint/no-unused-vars */\nconst b = 2;\nexport {};\n",
        ("@typescript-eslint/no-unused-vars", 4)),
    "다른 룰을 끈 줄": (".ts", "// eslint-disable-next-line no-undef-init\nexport const v = BUILD_ID;\n", ("scamanager/no-undef", 2)),
    "끄기 앞의 줄": (".ts", "export const v = BUILD_ID;\n/* eslint-disable no-undef */\n", ("scamanager/no-undef", 1)),
    "모듈 안에만 있는 이름": (".ts", "declare module 'x' {\n  var inner: string;\n}\nexport const a = inner;\n",
                      ("scamanager/no-undef", 4)),
    "ts 의 var": (".ts", "export var a = Math.random();\n", ("no-var", 1)),
    "ts 안 쓴 import": (".ts", "import { a } from './a';\nexport {};\n", ("@typescript-eslint/no-unused-vars", 1)),
    "tsx 안 쓴 변수": (".tsx", "export const App = () => {\n  const x = 1;\n  return <b />;\n};\n",
                   ("@typescript-eslint/no-unused-vars", 2)),
}


@pytest.mark.slow
@pytest.mark.skipif(not _ESLINT_JS.is_file(), reason="node_modules/eslint 미설치 — `npm install` 필요")
@pytest.mark.parametrize(("ext", "source"), _CORRECT.values(), ids=_CORRECT.keys())
def test_correct_code_is_not_reported(ext, source, tmp_path):
    """🔴 정상 코드는 지적 0건이다 — 하나마다 점수가 깎인다."""
    assert _lint(ext, source, tmp_path) == []


@pytest.mark.slow
@pytest.mark.skipif(not _ESLINT_JS.is_file(), reason="node_modules/eslint 미설치 — `npm install` 필요")
@pytest.mark.parametrize(("ext", "source", "expected"), _WRONG.values(), ids=_WRONG.keys())
def test_real_defects_are_still_reported(ext, source, expected, tmp_path):
    """대조 — 이름을 많이 알게 해도 오타와 안 쓴 이름은 잡는다."""
    assert expected in _lint(ext, source, tmp_path)
