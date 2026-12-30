"""tsc 어댑터 — 실물 tsc 로 «문법 오류와 중복 선언만 세고 타입은 세지 않는다» 를 잰다.

모의 출력으로는 실행 옵션의 잘못을 볼 수 없다. 아래 정상 코드는 모두 저장소의 tsconfig 나 다른 파일을 봐야 옳은지
아는 것이고, 타입 오류까지 세면 하나씩 오류가 된다.
Runs the real tsc: only syntax errors and duplicate declarations count. Every correct sample below needs the
repository's tsconfig or another file to be judged, and becomes an error as soon as type errors count.
"""
from __future__ import annotations

import subprocess  # nosec B404
from pathlib import Path
from unittest.mock import patch

import pytest

from src.analyzer.io.static import temp_suffix
from src.analyzer.io.tools.tsc import _TscAnalyzer
from src.analyzer.pure.registry import AnalyzeContext

_TSC_JS = Path(__file__).resolve().parents[2] / "node_modules" / "typescript" / "bin" / "tsc"
_REAL_RUN = subprocess.run

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(not _TSC_JS.is_file(), reason="node_modules/typescript 미설치 — `npm ci` 필요"),
]


def _run(tmp_path: Path, name: str, text: str) -> list[int]:
    """제품이 짓는 임시 이름과 인자 그대로, 바이너리만 리포의 tsc 로 바꿔 부른다. / Same argv, repo-local tsc."""
    target = tmp_path / f"analyze{temp_suffix(name, 'typescript')}"
    target.write_text(text, encoding="utf-8")
    ctx = AnalyzeContext(filename=name, content=text, language="typescript", is_test=False, tmp_path=str(target))

    def _local(cmd, **kwargs):
        assert cmd[0] == "tsc"
        return _REAL_RUN(["node", str(_TSC_JS), *cmd[1:]], **kwargs)  # nosec B603

    with patch("src.analyzer.io.tools.tsc.subprocess.run", side_effect=_local):
        return [issue.line for issue in _TscAnalyzer().run(ctx)]


_CORRECT = {
    "다른 파일 · 패키지": (
        "a.ts", "import { helper } from './helper';\nimport express from 'express';\nimport './a.scss';\n"
        "export const app = express().use((req, res) => helper(req, res, process.env.PORT));\n"),
    "strict 를 켜지 않은 저장소": ("c.ts", "export class Cat { readonly name: string; age: number; }\nexport const f = (a) => a;\n"),
    "넓힌 전역 타입": (
        "w.ts", "export const w = () => window.myApp + ''.up();\n"
        "export const g = () => fetch('/a', { next: { revalidate: 60 } });\n"),
    "데코레이터": (
        "d.ts", "export function Log(t: any, k: string, d: PropertyDescriptor) { return d; }\n"
        "export class S { @Log run() { return 1; } }\n"),
    "새 정규식 플래그": ("r.ts", "export const e = /\\p{RGI_Emoji}/v;\n"),
    "데코레이터 — 옛 방식": (
        "o.ts", "function Inject(): any {}\nexport class S { @Inject() p: string; constructor(@Inject() private x: string) {} }\n"),
    "합쳐지는 선언": (
        "m.ts", "export const U = { a: 1 };\nexport type U = typeof U;\nexport class B { v = 1 }\n"
        "export interface B { w: number }\nexport function o(a: string): void;\nexport function o(a: any) {}\n"),
    "모듈 표시가 없는 최상위 await": ("t.ts", "const r = await Promise.resolve(1);\nconsole.log(r);\n"),
    "선언 파일": ("i.d.ts", "/// <reference types=\"vite/client\" />\nexport const v: string;\nexport function p(i: string): string;\n"),
    "export =": ("e.ts", "import fs = require('fs');\nconst config = { port: 1, fs };\nexport = config;\n"),
    "브라우저 전역과 같은 이름": ("s.ts", "const name = 'x';\ninterface Node { value: number }\nconst n: Node = { value: 1 };\n"),
    "JSX": ("j.tsx", "export const App = (p: { id: string }) => <Row id={p.id}><b /></Row>;\n"),
    "갈래마다 같은 이름의 묶음": ("y.ts", "export const r = /(?<n>a)|(?<n>b)/;\n"),
    "부모를 모르는 super": (
        "u.ts", "import { P } from './p';\nexport class A extends P {\n  y: number;\n"
        "  constructor(a: any) { if (a) super(1); else super(2); this.y = 1; }\n}\n"),
    "구현이 있는 오버로드 · 추상 메서드": (
        "l.ts", "export function f(): void;\nexport function f(a?: any) {}\nexport namespace f { export const x = 1; }\n"
        "export abstract class A { abstract m(): void; abstract m(a: number): void; }\ndeclare class Z { constructor(); m(): void }\n"),
    "catch 변수와 같은 이름의 var": ("h.ts", "export function f() { try { f(); } catch (e) { var e = 1; } }\n"),
    "겹쳐 보이는 내보내기": ("q.ts", "export * from './k';\nexport const a = 1;\nexport type b = 1;\nconst b = 2;\nexport { b as c };\n"),
    "가져온 타입의 keyof 색인": (
        "z.ts", "import type { Row } from './k';\nexport interface M { [k: keyof Row]: unknown; [s: symbol]: unknown }\n"),
    "가운데 이름이 있는 선언 파일": ("m.d.wasm.ts", "export function add(a: number, b: number): number;\n"),
    "가운데 이름이 둘인 선언 파일": ("m.d.a.b.ts", "export function add(a: number, b: number): number;\n"),
    "생성자 안의 new.target": ("g.ts", "export class A { constructor() { const f = () => new.target; f(); } }\n"),
}


@pytest.mark.parametrize("name, text", _CORRECT.values(), ids=_CORRECT.keys())
def test_a_correct_file_seen_alone_loses_nothing(tmp_path, name, text):
    """🔴 저장소의 설정이나 다른 파일을 봐야 아는 것은 감점하지 않는다. / Nothing that needs the repository is deducted."""
    assert _run(tmp_path, name, text) == []


_BROKEN = {
    "닫지 않은 괄호": ("s.ts", "import { a } from './a';\nexport const s = (a;\n", [2]),
    "닫지 않은 태그": ("s.tsx", "export const A = () => <div><b></div>;\n", [1]),
    "async 없는 await": ("a.ts", "export function f(u: string) {\n  const r = await fetch(u);\n  return r;\n}\n", [2]),
    "초기값 없는 const": ("c.ts", "export function f() {\n  const a;\n  return a;\n}\n", [2]),
    "콜백 안의 continue": ("n.ts", "export const g = (u: number[]) =>\n  u.forEach((x) => { if (x) continue; });\n", [2]),
    "함수 안의 import": ("i.ts", "export function f() {\n  import x from 'x';\n  return x;\n}\n", [2]),
    "같은 이름의 const": ("d.ts", "const a = 1;\nconst a = 2;\nexport { a };\n", [1, 2]),
    "매개변수와 같은 이름": ("p.ts", "export function f(a: number) {\n  const a = 2;\n  return a;\n}\n", [1, 2]),
    "함수와 같은 이름": ("e.ts", "function f() {}\nconst f = 2;\nexport { f };\n", [1, 2]),
    "const 에 다시 대입": ("k.ts", "const a = 1;\na = 2;\nexport { a };\n", [2]),
    "부모 없는 JSX": ("p.tsx", "export const A = () => (\n  <b /> <i />\n);\n", [2]),
    "숫자 구분자": ("u.ts", "export const n = 1__0;\n", [1]),
    "선언 파일": ("s.d.ts", "export const a string;\n", [1]),
    "선언 파일처럼 보이는 폴더": ("x.d.lib/a.ts", "export function f(): void;\n", [1]),
}


@pytest.mark.parametrize("name, text, lines", _BROKEN.values(), ids=_BROKEN.keys())
def test_a_syntax_error_still_counts(tmp_path, name, text, lines):
    """대조 — 어느 저장소에서나 오류인 것은 센다. / What is wrong in every repository still counts."""
    assert sorted(set(_run(tmp_path, name, text))) == lines


# 줄마다 하나씩 적는다 — 한 실수를 두 번호로 겹쳐 세지 않는지까지 본다. / One entry per finding, so double counting shows.
_COUNTED = {
    "super 를 빠뜨림": (
        "s.ts", "class A {}\nexport class B extends A {\n  x = 1;\n  constructor() {\n    this.x = 2;\n    this.x = 3;\n  }\n}\n", [4]),
    "super 보다 앞선 this": (
        "t.ts", "class A {}\nexport class B extends A {\n  x = 1;\n  constructor() {\n    this.x = 2;\n    super();\n  }\n}\n", [5]),
    "super() 보다 앞선 super.f": (
        "f.ts", "class A { f() {} }\nexport class B extends A {\n  constructor() {\n    super.f();\n    super();\n  }\n}\n", [4]),
    "구현 없는 함수": ("i.ts", "export function f(): void;\n", [1]),
    "구현의 이름이 다름": ("j.ts", "function a(): void;\nfunction b() {}\nexport { b };\n", [2]),
    "구현 없는 생성자": ("k.ts", "export class A {\n  constructor();\n}\n", [2]),
    "catch 변수 재선언": ("c.ts", "export function f() {\n  try { f(); } catch (e) {\n    const e = 1;\n  }\n}\n", [3]),
    "콜백 안의 super()": (
        "a.ts", "class A {}\nexport class B extends A {\n  constructor() {\n    [1].map(() => { super(); });\n  }\n}\n", [4]),
    "super() 를 맨 뒤에": (
        "o.ts", "class A { f() {} }\nexport class B extends A {\n  x = 1;\n  constructor() {\n    this.x = 2;\n    this.x = 3;\n"
        "    super.f();\n    super();\n  }\n}\n", [5]),
    "두 번 내보냄": ("e.ts", "export const a = 1;\nexport { a };\n", [1, 2]),
    "타입을 두 번 내보냄": ("y.ts", "export type a = 1;\nexport { a };\n", [2]),
    "내보낸 함수를 두 번": ("d.ts", "export function a() {}\nexport function a() {}\n", [1, 2]),
    "super 없이 super.f": (
        "b.ts", "class A { f() {} }\nexport class B extends A {\n  constructor() {\n    super.f();\n  }\n}\n", [3]),
    "매개변수 기본값의 await": ("w.ts", "export async function f(a = await 1) {}\n", [1]),
    "async 도 아닌 함수의 기본값 await": ("v.ts", "export function f(a = await 1) {}\n", [1]),
    "매개변수 기본값의 yield": ("g.ts", "export function* f(a = yield) {}\n", [1]),
    "제너레이터가 아닌 함수의 기본값 yield": ("z.ts", "export function f(a = yield 1) { return a; }\n", [1]),
    "정규식 — 빠뜨린 <": ("u.ts", "export const r = /(?year>\\d{4})/;\n", [1]),
    "정규식 — 따옴표 없는 경로": ("l.ts", "export const r = /usr/local/bin;\n", [1]),
    "함수 밖 new.target": ("n.ts", "export const a = () => new.target;\n", [1]),
    "정규식 — 닫지 않은 괄호": ("r.ts", "export const r = /a)/;\n", [1]),
    "정규식 — 반복할 것이 없음": ("q.ts", "export const r = /+/;\nexport const s = /a**/;\n", [1, 2]),
    "정규식 — 뒤집힌 횟수": ("o.ts", "export const r = /a{2,1}/;\n", [1]),
    "정규식 — 모르는 플래그": ("p.ts", "export const r = /a/x;\n", [1]),
    "정규식 — 겹친 플래그": ("h.ts", "export const r = /a/gg;\n", [1]),
    "정규식 — 같은 이름의 묶음": ("m.ts", "export const r = /(?<n>a)(?<n>b)/;\n", [1]),
}


@pytest.mark.parametrize("name, text, lines", _COUNTED.values(), ids=_COUNTED.keys())
def test_one_mistake_is_counted_once_per_place(tmp_path, name, text, lines):
    """🔴 타입 검사를 끄며 놓치던 것도 센다 — 겹쳐 내는 번호는 한 번만. / Missed since type errors stopped counting; once each."""
    assert sorted(_run(tmp_path, name, text)) == lines


# 번호마다 하나 — 모두 JS 엔진도 거절한다. / One literal per listed code; JS engines reject every one of them.
_BAD_REGEXES = (
    "/a/x", "/a/gg", "/a/uv", "/(?-:a)/", "/a{,5}/u", "/a{2,1}/", "/+/", "/a)/", "/(?g:a)/", r"/\k/u", r"/\q/v", r"/\c/u",
    "/(?<n>a)(?<n>b)/", r"/[a-\d]/u", r"/[^\q{ab}]/v", "/[a--b&&c]/v", "/[a--]/v", r"/[\q]/v", "/[!!]/v", r"/\p/u", r"/\_/u",
)


def test_every_listed_regex_error_counts_once(tmp_path):
    """🔴 목록의 정규식 번호를 하나라도 빼면 그 줄이 빠진다. / Dropping any listed regex code drops its line."""
    text = "".join(f"export const r{i} = {regex};\n" for i, regex in enumerate(_BAD_REGEXES))
    assert sorted(_run(tmp_path, "r.ts", text)) == list(range(1, len(_BAD_REGEXES) + 1))


# witness-corpus: JS 엔진(node)이 받아들이는데 tsc 는 지적하는 정규식 — 번호 목록이 아니라 정규식 표본을 둘에 함께 물어 골랐다
_REGEXES_JS_ACCEPTS = [
    r"/\p{RGI_Emoji}/", r"/\p{Foo}/", r"/\1(a)\2/", r"/[\1]/", r"/[^0\8]/", r"/\k<n>/", r"/\k</", r"/\u{61}/", r"/[b-\u{61}]/",
    "/[a&]/v", r"/[\d&]/v", "/a{,5}/", "/{,x/",
]


def test_a_regex_the_engine_accepts_loses_nothing(tmp_path):
    """🔴 옛 TypeScript 를 쓰는 저장소에서는 오류가 아닌 정규식이다. / Older TypeScript never complains about these."""
    text = "".join(f"export const r{i} = {regex};\n" for i, regex in enumerate(_REGEXES_JS_ACCEPTS))
    assert _run(tmp_path, "r.ts", text) == []
