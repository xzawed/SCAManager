"""Shared data models for GitHub client and CLI diff collection."""
from dataclasses import dataclass


@dataclass
class ChangedFile:
    """Represents a single file changed in a commit or pull request."""

    filename: str
    content: str
    patch: str
    # 내용을 얻지 못해 분석하지 못한 파일인가 — 분석기가 읽었을 파일의 글을 못 얻었거나, 서브모듈이거나,
    # 언어도 모른 채 API 오류가 났거나, 한 번에 읽는 양의 상한을 넘었다.
    # True 면 content='' 가 '미분석'을 의미하므로 파이프라인이 incomplete 로 fail-closed 처리한다
    # (404 삭제 파일 · 글을 못 얻은 소스 아닌 파일은 정상 — False).
    # Whether the file went unanalyzed for lack of content: no text for a file some analyzer would have read, a
    # submodule, an API error on a file of unknown language, or past the limit on what one run reads.
    # When True the pipeline marks the analysis
    # incomplete (fail-closed). Deleted files (404) and non-source files without text are legitimate — False.
    fetch_failed: bool = False
    # 글을 얻지 못했고 등록된 분석기도 없는 언어의 이름 — 막지 않고 `static_uncovered_languages` 로 드러낸다.
    # Language of a file without text that no registered analyzer covers; surfaced, never blocking.
    uncovered_language: str | None = None
    # GitHub 이 diff 를 빼고 준 파일인가 — `patch=''` 가 «바뀐 줄이 없다» 가 아니라 «못 받았다» 다.
    # GitHub left this file's diff out: an empty `patch` means "not delivered", not "nothing changed".
    patch_omitted: bool = False
