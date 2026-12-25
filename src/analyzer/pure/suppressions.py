"""변경이 더한 검사 억제 표시를 센다 — 막지 않고 알림에 보이는 용도다(사용자 결정 2026-12-25).

Count the check-suppression directives a change adds. Shown in notices only; never blocks or changes the score.
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath

from src.analyzer.pure.language import detect_language, is_test_file

# 분석기 이름 → (그 분석기가 보는 언어, 그 언어의 주석 꼴로 쓴 억제 표기). 등록된 분석기 전부가 여기 있어야 한다
# (`tests/unit/analyzer/test_suppressions.py` 가 이름과 언어를 등록부와 대조한다).
# Analyzer -> (languages it reads, its suppression form in that language's comment syntax). A test compares the
# names and languages with the registry, so a new analyzer cannot be forgotten.
DIRECTIVES: dict[str, tuple[frozenset[str], str]] = {
    "pylint": (frozenset({"python"}), r"#.*?\bpylint:\s*(?:disable|skip-file)"),
    "flake8": (frozenset({"python"}), r"#.*?\b(?i:noqa)\b"),
    "bandit": (frozenset({"python"}), r"#.*?\bnosec\b"),
    "semgrep": (
        frozenset({"python", "javascript", "typescript", "java", "go", "csharp", "scala", "kotlin", "swift"}),
        r"(?:#|//|/\*).*?\bnosem(?:grep)?\b",
    ),
    "eslint": (frozenset({"javascript", "typescript"}), r"(?://|/\*)\s*eslint-disable"),
    "tsc": (frozenset({"typescript"}), r"(?://|/\*)\s*@ts-(?:ignore|expect-error|nocheck)\b"),
    "cppcheck": (frozenset({"c", "cpp"}), r"(?://|/\*)\s*cppcheck-suppress"),
    "golangci-lint": (frozenset({"go"}), r"//\s*(?:nolint\b|lint:(?:file-)?ignore\b)"),
    "clippy": (frozenset({"rust"}), r"#!?\[\s*(?:allow|expect)\s*\("),
    "rubocop": (frozenset({"ruby"}), r"#.*?\brubocop:\s*(?:disable|todo)\b"),
    "shellcheck": (frozenset({"shell"}), r"#\s*shellcheck\s.*?\bdisable="),
    "slither": (frozenset({"solidity"}), r"//\s*slither-disable"),
    "sqlfluff": (frozenset({"sql"}), r"--\s*noqa\b"),
    "yamllint": (frozenset({"yaml"}), r"#\s*yamllint\s+disable"),
    "hadolint": (frozenset({"dockerfile"}), r"#\s*hadolint\s+(?:global\s+)?ignore\s*="),
    "tflint": (frozenset({"terraform"}), r"(?:#|//|/\*)\s*tflint-ignore"),
    "ktlint": (frozenset({"kotlin"}), r"(?://|/\*)\s*ktlint-disable|@(?:file:)?Suppress\(.*\bktlint\b"),
    "phpstan": (frozenset({"php"}), r"(?:#|//|/?\*).*?@phpstan-ignore"),
    "stylelint": (frozenset({"css"}), r"(?://|/\*)\s*stylelint-disable"),
    "swiftlint": (frozenset({"swift"}), r"//\s*swiftlint:disable"),
    "dart_analyze": (frozenset({"dart"}), r"//\s*ignore(?:_for_file)?\s*:"),
    "buf_lint": (frozenset({"protobuf"}), r"//\s*buf:lint:ignore\b"),
    "htmlhint": (frozenset({"html"}), r"<!--\s*htmlhint\b"),
    "psscriptanalyzer": (frozenset({"powershell"}), r"\bSuppressMessage(?:Attribute)?\s*\("),
}

_BY_LANGUAGE: dict[str, re.Pattern[str]] = {
    language: re.compile("|".join(f"(?:{form})" for langs, form in DIRECTIVES.values() if language in langs))
    for language in {name for langs, _ in DIRECTIVES.values() for name in langs}
}

# 언어별 시험 파일 규칙이 없는 언어(C · Rust 등)도 있어, 시험 폴더는 이름으로도 거른다.
# Some languages have no test-file rule, so test folders are also recognised by name.
_TEST_DIRS = frozenset({"test", "tests", "spec", "specs", "__tests__"})


def count_added_suppressions(files: list) -> int:
    """더해진 줄 가운데 억제 표시가 든 줄의 수 — 시험 파일과 분석기가 보지 않는 언어는 세지 않는다.

    Number of added lines carrying a directive; test files and languages no analyzer reads are skipped.
    """
    total = 0
    for changed in files:
        language = detect_language(changed.filename, changed.content or "")
        pattern = _BY_LANGUAGE.get(language)
        folders = PurePosixPath(changed.filename).parts[:-1]
        if pattern is None or is_test_file(changed.filename, language) or _TEST_DIRS.intersection(folders):
            continue
        total += sum(
            1 for line in (changed.patch or "").splitlines()
            if line.startswith("+") and pattern.search(line, 1)
        )
    return total
