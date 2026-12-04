import hmac
import secrets


def session_hash(session_id: str, key: bytes) -> str:
    return "sh_" + hmac.digest(key, session_id.encode(), "sha256").hex()[:16]


def generate_session_id() -> str:
    return "s_" + secrets.token_urlsafe(24)
