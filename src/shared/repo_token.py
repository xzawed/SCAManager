"""저장소의 GitHub 토큰 — 소유자가 로그인하며 준 것만 쓴다.
A repository's GitHub token: only the one its owner granted at login.
"""
from __future__ import annotations


def owner_token(repo) -> str | None:
    """소유자의 토큰. 저장소가 없거나 소유자 · 토큰이 없으면 None 이고, 부른 쪽은 GitHub 을 부르지 않는다.

    The owner's token; None without a repo, an owner or a token, and then the caller does not call GitHub.
    소유자 관계를 읽으므로 세션이 열려 있을 때 부른다. / Reads the owner relationship: call it while the session is open.
    """
    owner = repo.owner if repo is not None else None
    return (owner.plaintext_token or None) if owner is not None else None
