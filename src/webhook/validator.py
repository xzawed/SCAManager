"""HMAC-SHA256 GitHub webhook signature verification."""
import hashlib
import hmac
import re
from src.shared.secure_compare import secure_str_compare

_SIGNATURE = re.compile(r"sha256=[0-9a-f]{64}")


def has_signature_shape(signature_header: str | None) -> bool:
    """`sha256=` 뒤에 16진수 64자인가 — 본문을 읽기 전에 거르는 데 쓴다. / Cheap pre-check before reading the body."""
    return bool(signature_header and _SIGNATURE.fullmatch(signature_header))


def verify_github_signature(
    payload: bytes,
    signature_header: str | None,
    secret: str,
) -> bool:
    """HMAC-SHA256으로 GitHub Webhook 서명을 검증한다. 서명 불일치 또는 헤더 없으면 False."""
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"), payload, hashlib.sha256
    ).hexdigest()
    return secure_str_compare(expected, signature_header)
