"""변경이 더한 검사 억제 표시를 센다 — 막지 않고 알림에 보이는 용도다(사용자 결정 2026-12-25).

Count the check-suppression directives a change adds. Shown in notices only; never blocks or changes the score.
"""
from __future__ import annotations

import re

from src.analyzer.pure.language import detect_language, is_test_file


def _after(opener: str, directive: str) -> str:
    """줄의 첫 `opener` 뒤 어딘가에 `directive`. 🔴 남이 올린 긴 줄에 돈다 — 첫 여는 글자에 못 박지 않으면 여는 글자마다
    줄 끝까지 다시 훑어 제곱으로 느려진다.

    `directive` somewhere after the line's FIRST `opener`; unanchored, every opener would rescan the rest of an
    attacker-sized line and the cost would be quadratic.
    """
    return rf"^(?:(?!{opener}).)*(?:{opener}).*?{directive}"


_SHELLCHECK = _after(r"#\s*shellcheck\s", r"\bdisable=")

# 분석기 이름 → (그 분석기가 보는 언어, 그 언어의 주석 꼴로 쓴 억제 표기). 등록된 분석기 전부가 여기 있어야 한다
# (`tests/unit/analyzer/test_suppressions.py` 가 이름과 언어를 등록부와 대조한다).
# Analyzer -> (languages it reads, its suppression form in that language's comment syntax). A test compares the
# names and languages with the registry, so a new analyzer cannot be forgotten.
DIRECTIVES: dict[str, tuple[frozenset[str], str]] = {
    "pylint": (frozenset({"python"}), _after("#", r"\bpylint:\s*(?:disable|skip-file)")),
    "flake8": (frozenset({"python"}), _after("#", r"\b(?i:noqa)\b")),
    "bandit": (frozenset({"python"}), _after("#", r"\bnosec\b")),
    "semgrep": (
        frozenset({"python", "javascript", "typescript", "java", "go", "csharp", "scala", "kotlin", "swift"}),
        _after(r"#|//|/\*", r"\bnosem(?:grep)?\b"),
    ),
    "eslint": (frozenset({"javascript", "typescript"}), r"(?://|/\*)\s*eslint-disable"),
    "tsc": (frozenset({"typescript"}), r"(?://|/\*)\s*@ts-(?:ignore|expect-error|nocheck)\b"),
    "cppcheck": (frozenset({"c", "cpp"}), r"(?://|/\*)\s*cppcheck-suppress"),
    "golangci-lint": (frozenset({"go"}), r"//\s*(?:nolint\b|lint:(?:file-)?ignore\b)"),
    "clippy": (frozenset({"rust"}), r"^\s*#!?\[\s*(?:allow|expect)\s*\("),
    "rubocop": (frozenset({"ruby"}), _after("#", r"\brubocop:\s*(?:disable|todo)\b")),
    "shellcheck": (frozenset({"shell"}), _SHELLCHECK),
    "slither": (frozenset({"solidity"}), r"//\s*slither-disable"),
    "sqlfluff": (frozenset({"sql"}), r"--\s*noqa\b"),
    "yamllint": (frozenset({"yaml"}), r"#\s*yamllint\s+disable"),
    "hadolint": (
        frozenset({"dockerfile"}),
        # hadolint 는 RUN 줄을 ShellCheck 로도 본다 / hadolint also runs ShellCheck on RUN lines
        rf"#\s*hadolint\s+(?:global\s+)?ignore\s*=|{_SHELLCHECK}",
    ),
    "tflint": (frozenset({"terraform"}), r"(?:#|//|/\*)\s*tflint-ignore"),
    "ktlint": (
        frozenset({"kotlin"}),
        # 주석이 인용한 어노테이션은 억제가 아니다 / an annotation quoted in a comment suppresses nothing
        r"(?://|/\*)\s*ktlint-disable|^(?!\s*\*)(?:(?!//|/\*).)*?@(?:file:)?Suppress\([^)@]*\bktlint\b",
    ),
    "phpstan": (frozenset({"php"}), _after(r"#|//|\*", "@phpstan-ignore")),
    "stylelint": (frozenset({"css"}), r"(?://|/\*)\s*stylelint-disable"),
    "swiftlint": (frozenset({"swift"}), r"//\s*swiftlint:disable"),
    "dart_analyze": (frozenset({"dart"}), r"//\s*ignore(?:_for_file)?\s*:"),
    "buf_lint": (frozenset({"protobuf"}), r"//\s*buf:lint:ignore\b"),
    "htmlhint": (frozenset({"html"}), r"<!--\s*htmlhint\b"),
    "psscriptanalyzer": (frozenset({"powershell"}), r"^\s*\[[\w.]*\bSuppressMessage(?:Attribute)?\s*\("),
}

_BY_LANGUAGE: dict[str, re.Pattern[str]] = {
    language: re.compile("|".join(f"(?:{form})" for langs, form in DIRECTIVES.values() if language in langs))
    for language in {name for langs, _ in DIRECTIVES.values() for name in langs}
}

# 언어별 시험 파일 규칙이 없는 언어(C · Swift 등)도 있어, 경로의 낱말로도 거른다 — `Tests/a.swift` · `tests.py` · `X.Tests.ps1`.
# 붙여 쓴 이름(`FooTests.cs` · `MyAppTests/`)은 대문자로 가른다.
# Some languages have no test-file rule, so a test word in the path counts too; joined names split at the capital.
_TEST_PATH = re.compile(r"(?:^|[./_-])(?i:tests?|e2e|cypress)(?:[./_-]|$)|[A-Za-z0-9]Tests?(?:[./]|$)")
# `spec` 은 이 언어들에서만 시험이다 — YAML · protobuf 의 spec 은 API 명세다.
# `spec` means a test only in these languages; in YAML or protobuf it is an API specification.
_SPEC_PATH = re.compile(r"(?:^|[./_-])(?i:specs?)(?:[./_-]|$)|[A-Za-z0-9]Specs?(?:[./]|$)")
_SPEC_IS_TEST = frozenset({"ruby", "javascript", "typescript", "kotlin", "scala", "swift", "csharp", "php"})


def _is_test_path(filename: str, language: str) -> bool:
    if is_test_file(filename, language) or _TEST_PATH.search(filename):
        return True
    return language in _SPEC_IS_TEST and _SPEC_PATH.search(filename) is not None


def count_added_suppressions(files: list) -> int:
    """더해진 줄 가운데 억제 표시가 든 줄의 수 — 시험 파일과 분석기가 보지 않는 언어는 세지 않는다.

    Number of added lines carrying a directive; test files and languages no analyzer reads are skipped.
    """
    total = 0
    for changed in files:
        language = detect_language(changed.filename, changed.content or "")
        pattern = _BY_LANGUAGE.get(language)
        if pattern is None or _is_test_path(changed.filename, language):
            continue
        total += sum(
            1 for line in (changed.patch or "").splitlines()
            if line.startswith("+") and pattern.search(line[1:])
        )
    return total
