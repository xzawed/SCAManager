"""tsc 어댑터 — 실물 tsc 로 «문법 오류만 세고 타입은 보지 않는다» 를 잰다.

모의 출력으로는 실행 옵션의 잘못을 볼 수 없다. 아래 정상 코드는 모두 저장소의 tsconfig 나 다른 파일을 봐야 옳은지
아는 것이고, 타입 검사를 켜면 하나씩 오류가 된다.
Runs the real tsc: only syntax errors count. Every correct sample below needs the repository's tsconfig or another file
to be judged, and turns into an error as soon as type checking is on.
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
    "선언 파일": ("s.d.ts", "export const a string;\n", [1]),
}


@pytest.mark.parametrize("name, text, lines", _BROKEN.values(), ids=_BROKEN.keys())
def test_a_syntax_error_still_counts(tmp_path, name, text, lines):
    """대조 — 문법 오류는 어느 저장소에서나 오류다. / A syntax error is an error in any repository."""
    assert sorted(set(_run(tmp_path, name, text))) == lines
