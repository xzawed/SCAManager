"""tsc 어댑터 — 실물 tsc 로 «떼어 본 정상 파일은 감점하지 않고, 파일 안에서 끝난 오류는 센다» 를 잰다.

모의 출력으로는 실행 옵션의 잘못을 볼 수 없다 — 저장소의 tsconfig 를 모른 채 고른 옵션이 정상 코드를 오류로 만든다.
Runs the real tsc: options chosen without the repository's tsconfig can turn correct code into errors, and a mocked
output cannot show that.
"""
from __future__ import annotations

import subprocess  # nosec B404
from pathlib import Path
from unittest.mock import patch

import pytest

from src.analyzer.io.static import temp_suffix
from src.analyzer.io.tools.tsc import _TscAnalyzer
from src.analyzer.pure.registry import AnalyzeContext, FileNotReadable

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


# 떼어 본 정상 파일 — 읽었으면 0건, 못 읽으면 `FileNotReadable`. 어느 쪽이든 감점은 없다.
# Correct files seen alone: either read with no issue or reported as unreadable, never a deduction.
_CORRECT = {
    "strict 를 켜지 않은 저장소의 DTO": ("cat.dto.ts", "export class Cat { readonly name: string; age: number; }\n"),
    "strict 를 켜지 않은 저장소의 함수": ("add.ts", "export function add(a, b) { return a + b; }\n"),
    "strict 를 켠 저장소의 추론": (
        "times.ts", "export class D {\n"
        "  static T: Record<string, { t: number; times: number[]; avg: number | null }> = {};\n"
        "  static log = (n: string) => {\n"
        "    const { times } = (D.T[n] = D.T[n] || { t: 0, times: [] });\n    times.push(1);\n  };\n}\n"),
    "선언 파일": ("index.d.ts", "export function parse(input: string): string;\nexport class A { constructor(a: string); }\n"),
    "타입 패키지 참조": ("vite-env.d.ts", '/// <reference types="vite/client" />\ninterface ImportMeta { a: string }\n'),
    "파일 참조": ("a.ts", '/// <reference path="./globals.d.ts" />\nexport const a = 1;\n'),
    "export =": ("config.ts", "const config = { port: 1 };\nexport = config;\n"),
    "브라우저 전역과 같은 이름": ("script.ts", "const name = 'x';\nconst status = 1;\nconsole.log(name, status);\n"),
    "문자열에 더한 메서드": ("t.ts", "export const t = (s: string) => s.toTitleCase();\n"),
    "문서에 더한 속성": ("d.ts", "export const d = (doc: Document) => doc.myApp;\n"),
    "스크립트가 스스로 넓힌 창": ("w.ts", "interface Window { myApp: string }\nwindow.myApp = 'x';\n"),
    "스크립트가 스스로 넓힌 문자열": (
        "s.ts", "interface String { up(): string }\nString.prototype.up = function () { return this.toUpperCase(); };\n"),
    "여러 파일이 나눠 넓힌 창": (
        "g.ts", "declare global { interface Window { a: string } }\nexport const b = () => window.a + window.b;\n"),
    "여러 파일이 나눠 쓴 전역 타입": ("u.ts", "interface User { id: string }\nconst f = (u: User) => u.name;\n"),
    "var 로 쓴 브라우저 전역": ("v.ts", "var name = 5;\nvar top = 'x';\nconsole.log(name, top);\n"),
    "브라우저 타입과 같은 이름의 타입": (
        "n.ts", "interface Node { value: number; next: Node | null }\nconst n: Node = { value: 1, next: null };\n"
        "console.log(n.value);\n"),
    "모듈 표시가 없는 최상위 await": ("m.ts", "const r = await Promise.resolve(1);\nconsole.log(r);\n"),
    "넓힌 창으로 제약한 타입 매개변수": ("t.ts", "export const f = <T extends Window>(w: T) => w.myApp;\n"),
    "창에 더한 이벤트": (
        "e.ts", "window.addEventListener('cart:add', (e: CustomEvent<string>) => console.log(e.detail));\nexport {};\n"),
}


@pytest.mark.parametrize("name, text", _CORRECT.values(), ids=_CORRECT.keys())
def test_a_correct_file_seen_alone_loses_nothing(tmp_path, name, text):
    """🔴 저장소의 설정이나 다른 파일을 봐야 아는 것은 감점하지 않는다."""
    try:
        assert _run(tmp_path, name, text) == []
    except FileNotReadable:
        pass


_WRONG = {
    "타입": ("a.ts", "export const a = 1;\nexport const n: number = 'x';\n", [2]),
    "파일 안 타입의 없는 속성": (
        "p.ts", "interface P { a: string }\nexport const f = (p: P) => p.b;\nclass K {}\nexport const k = new K().q;\n", [2, 4]),
    "타입 매개변수의 없는 속성": ("g.ts", "export function f<T>(x: T) { return x.foo; }\nexport const n: number = 'x';\n", [1, 2]),
    "같은 이름 두 번": ("d.ts", "const a = 1;\nconst a = 2;\nexport { a };\n", [1, 2]),
    "스크립트의 같은 이름 두 번": ("e.ts", "const abc = 1;\nconst abc = 2;\n", [1, 2]),
    "다른 타입으로 다시 선언": (
        "r.ts", "var a = 1;\nvar a = 'x';\nexport const n: number = 'y';\n", [2, 3]),
    "객체의 없는 속성": ("o.ts", "export const o = { a: 1 }.zz;\n", [1]),
    "인자 수": ("c.ts", "const f = (a: number) => a;\nexport const c = f(1, 2);\n", [2]),
    "문법": ("s.ts", "import { a } from './a';\nexport const s = (a;\n", [2]),
    "선언 파일의 문법": ("s.d.ts", "export const a string;\n", [1]),
}


@pytest.mark.parametrize("name, text, lines", _WRONG.values(), ids=_WRONG.keys())
def test_an_error_settled_inside_the_file_still_counts(tmp_path, name, text, lines):
    """대조 — 파일 안에서 판정이 끝난 오류와 문법 오류는 그대로 센다. / Errors settled inside the file still count."""
    assert sorted(set(_run(tmp_path, name, text))) == lines
