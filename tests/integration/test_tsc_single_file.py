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
}


@pytest.mark.parametrize("name, text, lines", _BROKEN.values(), ids=_BROKEN.keys())
def test_a_syntax_error_still_counts(tmp_path, name, text, lines):
    """대조 — 어느 저장소에서나 오류인 것은 센다. / What is wrong in every repository still counts."""
    assert sorted(set(_run(tmp_path, name, text))) == lines
