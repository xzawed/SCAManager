"""Shared data models for GitHub client and CLI diff collection."""
from dataclasses import dataclass


@dataclass
class ChangedFile:
    """Represents a single file changed in a commit or pull request."""

    filename: str
    content: str
    patch: str
    # 내용을 얻지 못해 분석하지 못한 파일인가 — API 오류(403 rate-limit/5xx) · 서브모듈이거나, 소스인데 글을 얻지 못했다.
    # True 면 content='' 가 '미분석'을 의미하므로 파이프라인이 incomplete 로 fail-closed 처리한다
    # (404 삭제 파일 · 글을 못 얻은 소스 아닌 파일은 정상 — False).
    # Whether the file went unanalyzed for lack of content: an API error (403 rate-limit/5xx), a submodule, or
    # a source file without readable text. When True the pipeline marks the analysis incomplete (fail-closed).
    # Deleted files (404) and non-source files without text are legitimate — False.
    fetch_failed: bool = False
