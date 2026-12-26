"""변경이 더한 검사 억제 표시를 센다 — 막지 않고 알림에 보인다(사용자 결정 2026-12-25).

Count the check-suppression directives a change adds; shown in notices, never blocking.
"""
from __future__ import annotations

import time

import pytest

from src.analyzer.io import static
from src.analyzer.pure import suppressions
from src.analyzer.pure.language import detect_language
from src.analyzer.pure.registry import REGISTRY, AnalyzeContext
from src.analyzer.pure.suppressions import DIRECTIVES, count_added_suppressions
from src.github_client.models import ChangedFile
from src.notifier.score_warnings import reliability_payload, unreliable_score_warning_lines

# import 만으로 분석기가 등록된다 — 사라지면 아래 대조가 빈 등록부를 본다.
# Importing it registers the analyzers.
if not callable(static.analyze_file) or not REGISTRY:
    raise RuntimeError("분석기 등록 import 소실 — 등록부가 비었다")


def _file(name, *lines):
    return ChangedFile(name, "", "@@ -1,3 +1,4 @@\n" + "\n".join(lines))


# 분석기마다 그 도구가 따르는 표기 하나 이상 / at least one honoured form per analyzer
_FORMS = [
    ("bandit", "a.py", "x = 1  # nosec"), ("bandit", "a.py", "x = 1  # noqa: E501  # nosec B602"),
    ("flake8", "a.py", "import os  # noqa: F401"), ("flake8", "a.py", "import os  # NOQA"),
    ("pylint", "a.py", "# pylint: disable=too-many-locals"), ("semgrep", "a.py", "x = 1  # nosemgrep: rule-id"),
    ("semgrep", "A.java", "x(); // nosemgrep"), ("eslint", "a.js", "// eslint-disable-next-line no-eval"),
    ("eslint", "a.js", "/* eslint-disable */"), ("tsc", "a.ts", "// @ts-ignore"),
    ("tsc", "a.ts", "// @ts-expect-error reason"), ("tsc", "a.ts", "// @ts-nocheck"),
    ("cppcheck", "a.c", "// cppcheck-suppress nullPointer"), ("golangci-lint", "a.go", "x() //nolint:gosec"),
    ("golangci-lint", "a.go", "//lint:ignore SA1019 reason"), ("clippy", "a.rs", "#[allow(clippy::unwrap_used)]"),
    ("rubocop", "a.rb", "x # rubocop:disable Lint/Eval"), ("shellcheck", "a.sh", "# shellcheck disable=SC2086"),
    ("slither", "a.sol", "// slither-disable-next-line reentrancy-eth"), ("sqlfluff", "a.sql", "SELECT 1 -- noqa: LT01"),
    ("yamllint", "a.yml", "key: v  # yamllint disable-line"), ("hadolint", "Dockerfile", "# hadolint ignore=DL3008"),
    ("hadolint", "Dockerfile", "# shellcheck disable=SC2086"),
    ("tflint", "a.tf", "# tflint-ignore: rule"), ("ktlint", "a.kt", "x // ktlint-disable no-wildcard-imports"),
    ("ktlint", "a.kt", '@Suppress("ktlint:standard:no-wildcard-imports")'),
    ("phpstan", "a.php", "// @phpstan-ignore-next-line"), ("stylelint", "a.css", "/* stylelint-disable */"),
    ("swiftlint", "a.swift", "// swiftlint:disable force_cast"), ("dart_analyze", "a.dart", "// ignore: avoid_print"),
    ("dart_analyze", "a.dart", "// ignore_for_file: avoid_print"),
    ("buf_lint", "a.proto", "// buf:lint:ignore ENUM_ZERO_VALUE_SUFFIX"),
    ("htmlhint", "a.html", "<!-- htmlhint tag-pair:false -->"),
    ("psscriptanalyzer", "a.ps1", "[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '')]"),
]


@pytest.mark.parametrize(("tool", "name", "line"), _FORMS)
def test_an_added_directive_is_counted(tool, name, line):
    assert detect_language(name, "") in DIRECTIVES[tool][0], "표본의 파일이 이 분석기의 언어가 아니다"
    assert count_added_suppressions([_file(name, "+" + line)]) == 1


def test_every_registered_analyzer_has_a_form_and_a_sample():
    """🔴 분석기를 더하고 억제 표기를 빠뜨리면 여기서 걸린다 — 이름도, 보는 언어도 등록부와 같아야 한다."""
    known = {name for languages, _ in DIRECTIVES.values() for name in languages}
    seen = {
        a.name: {x for x in known if a.supports(AnalyzeContext(
            filename="a.x", content="", language=x, is_test=False, tmp_path="a.x", repo_config=None))}
        for a in REGISTRY
    }
    assert seen, "등록된 분석기가 없다 — 이 시험이 재는 것이 없다"
    assert {tool: set(languages) for tool, (languages, _) in DIRECTIVES.items()} == seen
    assert {tool for tool, _, _ in _FORMS} == set(seen)


@pytest.mark.parametrize(("name", "line"), [
    ("a.py", " x = 1  # nosec"), ("a.py", "-x = 1  # nosec"), ("a.py", '+x = "nosec"'),
    ("a.py", "+x = 1  # this has nosecond meaning"), ("tests/test_a.py", "+import os  # noqa: F401"),
    ("README.md", "+Use `# nosec` to silence it"), ("a.py", "+disable = pylint"),
    ("a.py", '+q = "SELECT id FROM t -- noqa: LT01"'), ("tests/main.c", "+// cppcheck-suppress nullPointer"),
    ("a.tex", "+% text // nolint"), ("a.go", "+x() // eslint-disable"),
], ids=["그대로 있던 줄", "지운 줄", "주석이 아님", "다른 낱말의 일부", "시험 파일", "문서", "코드의 낱말",
        "다른 언어의 주석 꼴", "규칙 없는 언어의 시험 폴더", "분석기가 안 보는 언어", "다른 도구의 표기"])
def test_anything_else_is_not_counted(name, line):
    assert count_added_suppressions([_file(name, line)]) == 0


@pytest.mark.parametrize("name", [
    "app/tests.py", "Tests/MyLibTests/A.swift", "cypress/e2e/login.cy.js", "Foo.Tests.ps1", "My.Tests/UnitTest1.cs",
    "src/tests/main.c",
])
def test_test_files_of_any_language_are_skipped(name):
    lines = ["+x # noqa", "+// swiftlint:disable a", "+// eslint-disable-line", "+[SuppressMessageAttribute('a', '')]",
             "+// nosemgrep", "+// cppcheck-suppress a"]
    assert count_added_suppressions([_file(name, *lines)]) == 0
    assert count_added_suppressions([_file("src/contest" + name[name.rindex("."):], *lines)]) > 0, "전제 붕괴"


@pytest.mark.parametrize(("name", "line"), [
    ("a.rs", "+/// Use #[allow(dead_code)] on the method."),
    ("a.kt", '+@Suppress("UNCHECKED_CAST") // ktlint baseline'),
    ("a.ps1", "+# [SuppressMessageAttribute('PSAvoidUsingWriteHost', '')]"),
])
def test_an_attribute_quoted_in_a_comment_is_not_counted(name, line):
    assert count_added_suppressions([_file(name, line)]) == 0


# witness-corpus: 도구 문서에 있는 억제 표기인데 이 목록이 알아보지 못하는 것 — 드물게 쓰여 «알려진 한계» 로 둔다
_KNOWN_MISSES = [
    ("a.js", '/* eslint no-eval: "off" */'),
    ("a.rs", "#[cfg_attr(test, allow(clippy::unwrap_used))]"),
    ("a.sql", "-- sqlfluff:exclude_rules:LT01"),
    ("a.go", "// #nosec G404"),
    ("a.kt", 'val u = "https://x.test"; @Suppress("ktlint:standard:x") val a = 1'),
]


@pytest.mark.parametrize(("name", "line"), _KNOWN_MISSES)
def test_known_misses_stay_uncounted(name, line):
    """기록 시험 — 목록을 넓혀 이것이 세어지면 여기서 빼고 `_FORMS` 로 옮긴다.

    A record of known limits: when the catalog learns one of these, move it to `_FORMS`.
    """
    assert count_added_suppressions([_file(name, "+" + line)]) == 0


# witness-corpus: 시험에 딸린 파일인데 경로에 test · spec 낱말이 홀로 서지 않아 제품 코드로 세는 것 — «알려진 한계»
_KNOWN_TEST_PATHS = ["pkg/testdata/a.go", "src/__mocks__/api.js", "conftest_helpers/a.c"]


@pytest.mark.parametrize("name", _KNOWN_TEST_PATHS)
def test_known_test_support_paths_are_still_counted(name):
    lines = ["+x() //nolint", "+// eslint-disable-line", "+// cppcheck-suppress a"]
    assert count_added_suppressions([_file(name, *lines)]) == 1


def test_a_line_with_two_directives_counts_once_and_files_add_up():
    files = [_file("a.py", "+x = 1  # noqa: E501  # nosec", "+y = 2  # nosec"), _file("b.js", "+// eslint-disable-line")]
    assert count_added_suppressions(files) == 3


def test_a_file_without_a_patch_is_harmless():
    assert count_added_suppressions([ChangedFile("a.py", "", ""), ChangedFile("b.py", "", None)]) == 0


@pytest.mark.parametrize("flavor", ["md", "html", "plain"])
def test_the_notice_names_the_count(flavor):
    (line,) = [x for x in unreliable_score_warning_lines(
        {"static_suppressions_added": 3}, "ko", flavor=flavor) if x]
    assert "3" in line


def test_no_directive_no_notice():
    assert unreliable_score_warning_lines({"static_suppressions_added": 0}, "ko") == []


def test_the_machine_payload_does_not_change():
    """🔴 억제 표시는 점수를 못 믿을 까닭이 아니다 — 웹훅 · n8n 의 신뢰도 값은 그대로다."""
    assert reliability_payload({"static_suppressions_added": 3}) == {
        "score_unreliable": False, "reliability_reasons": []}


@pytest.mark.parametrize(("name", "line"), [
    ("MyAppTests/Foo.swift", "// swiftlint:disable all"),
    ("src/FooTests.cs", "// nosemgrep"),
    ("app/src/FooTest.kt", "// ktlint-disable"),
    ("core/FooSpec.scala", "// nosemgrep"),
    ("MyAppUITests/Login.swift", "// swiftlint:disable all"),
    ("src/E2ETests.cs", "// nosemgrep"),
    ("core/HTTPSpec.scala", "// nosemgrep"),
])
def test_camel_case_test_files_are_not_counted(name, line):
    """Swift · C# · Kotlin · Scala 의 시험 이름은 구분자 없이 붙는다."""
    assert count_added_suppressions([_file(name, "+" + line)]) == 0


@pytest.mark.parametrize(("name", "line"), [
    ("spec/openapi.yaml", "# yamllint disable-line"),
    ("api-spec.yml", "# yamllint disable-line"),
    ("spec/api.proto", "// buf:lint:ignore RPC_NAME"),
    ("src/Contests.cs", "// nosemgrep"),
    ("src/Latest.swift", "// swiftlint:disable all"),
])
def test_a_specification_or_a_lookalike_name_is_not_a_test(name, line):
    """`spec` 은 YAML · protobuf 에서 API 명세다. 낱말 속 test 도 시험이 아니다."""
    assert count_added_suppressions([_file(name, "+" + line)]) == 1


@pytest.mark.parametrize(("line", "count"), [
    ('@Suppress("ktlint:standard:no-wildcard-imports")', 1),
    ('@file:Suppress("ktlint")', 1),
    ('    @Volatile @Suppress("ktlint:standard:x") var a = 1', 1),
    ('// 예전에는 @Suppress("ktlint:standard:x") 를 붙였다', 0),
    (' * 쓰는 법: @Suppress("ktlint:standard:x")', 0),
    ('/* @Suppress("ktlint:standard:x") */', 0),
])
def test_a_kotlin_annotation_quoted_in_a_comment_is_not_a_directive(line, count):
    assert count_added_suppressions([_file("a.kt", "+" + line)]) == count


@pytest.mark.parametrize("language", ["ko", "en", "ja"])
def test_the_html_notice_carries_one_icon(language):
    """텔레그램 · 이메일에서 안내가 «⚠️ ℹ️» 로 겹쳐 경고처럼 보이지 않는다."""
    result = {"static_suppressions_added": 3, "static_uncovered_languages": ["dart"]}
    lines = unreliable_score_warning_lines(result, language, flavor="html")
    assert [line[0] for line in lines] == ["ℹ", "ℹ"] and not any("⚠" in line for line in lines)


# 식마다 «거의 맞다가 틀리는» 조각 — 되풀이하면 다시 훑기가 가장 많아진다 / near-misses that maximise rescanning
_HOSTILE = [
    "#", "//", "/*", "*", "-", " ", "@", "[", "# ", "// ", "-- ", "<!-- ", "# shellcheck ", "# hadolint ", "# yamllint ",
    "# pylint:", "# rubocop:", "# nose", "// ktlint ", "@Suppress(", "@Suppress(ktlin ", "@phpstan", "// @ts-", "// ignore",
    "[Suppress", "[a.SuppressMessage ", "#[ allow ", "/* stylelint ",
]


@pytest.mark.parametrize("language", sorted(suppressions._BY_LANGUAGE))
def test_the_cost_of_a_long_line_grows_linearly(language):
    """🔴 남이 올린 긴 줄 하나가 분석 자리를 붙잡지 못한다 — 첫 글자에 못 박기 전에는 `#` 2만 자 한 줄에 십여 초가 걸렸다.

    A single long line from an untrusted change must not hold an analysis slot.
    """
    pattern = suppressions._BY_LANGUAGE[language]
    slow = {}
    for piece in _HOSTILE:
        line = (piece * 8_000)[:8_000]
        started = time.process_time()
        pattern.search(line)
        spent = time.process_time() - started
        if spent > 0.25:
            slow[piece] = round(spent, 2)
    assert not slow, f"{language}: 8천 자 한 줄에 0.25초를 넘겼다 {slow}"
