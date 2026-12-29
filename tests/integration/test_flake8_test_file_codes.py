"""flake8 실제 실행 — 시험 파일에서 끄는 번호가 flake8 의 기본 제외 목록을 되살리지 않는다.

flake8 은 `requirements.txt` 에 있어 따로 조달하지 않는다. 없으면 대조 단언(`== None`)이 빨강이 된다.
Codes silenced for test files must not bring back flake8's default-off codes.
"""
import textwrap

from src.analyzer.io.tools.python import _Flake8Analyzer
from src.analyzer.pure.registry import AnalyzeContext

_BOTH_BREAK_STYLES = textwrap.dedent('''\
    def test_both_styles(a, b):
        assert (a
                and b)
        assert (
            a and
            b
        )
        assert a == None
    ''')


def test_flake8_never_adds_findings_because_the_file_is_a_test(tmp_path):
    """시험 파일의 지적은 같은 글을 소스로 볼 때의 부분집합이고, `== None` 비교는 양쪽에 남는다."""
    src = tmp_path / "test_x.py"
    src.write_text(_BOTH_BREAK_STYLES, encoding="utf-8")

    def found(is_test):
        ctx = AnalyzeContext(filename=src.name, content=_BOTH_BREAK_STYLES, language="python",
                             is_test=is_test, tmp_path=str(src))
        return {(i.line, i.message) for i in _Flake8Analyzer().run(ctx)}

    as_source, as_test = found(False), found(True)
    assert as_test - as_source == set()
    assert [line for line, message in as_test if message.startswith("comparison to None")] == [8]
