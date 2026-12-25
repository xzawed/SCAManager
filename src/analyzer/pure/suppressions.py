"""변경이 더한 검사 억제 표시를 센다 — 막지 않고 알림에 보이는 용도다(사용자 결정 2026-12-25).

Count the check-suppression directives a change adds. Shown in notices only; never blocks or changes the score.
"""
from __future__ import annotations

import re

from src.analyzer.pure.language import detect_language, is_test_file

# 주석 안의 억제 지시문 — 배포본에서 도는 분석기가 따르는 것만. 분석기를 더하면 여기도 더한다.
# Directives inside a comment, for the analyzers this product runs; extend it when an analyzer is added.
_DIRECTIVE = re.compile(
    r"(?:#|//|/\*|--).*?(?:"
    r"\bnosec\b|\bnosemgrep\b|\bnoqa\b|\bpylint:\s*(?:disable|skip-file)|\beslint-disable"
    r"|@ts-(?:ignore|expect-error|nocheck)\b|\bcppcheck-suppress|\bnolint\b|\bshellcheck\s+disable"
    r"|\brubocop:\s*(?:disable|todo)|\bhadolint\s+(?:global\s+)?ignore|\bslither-disable"
    r"|\byamllint\s+disable|\btflint-ignore|\bktlint-disable)"
)


def count_added_suppressions(files: list) -> int:
    """더해진 줄 가운데 억제 표시가 든 줄의 수 — 시험 파일과 코드가 아닌 파일은 세지 않는다.

    Number of added lines carrying a directive; test files and files that are not code are skipped.
    """
    total = 0
    for changed in files:
        language = detect_language(changed.filename, changed.content or "")
        if language == "unknown" or is_test_file(changed.filename, language):
            continue
        total += sum(
            1 for line in (changed.patch or "").splitlines()
            if line.startswith("+") and _DIRECTIVE.search(line, 1)
        )
    return total
