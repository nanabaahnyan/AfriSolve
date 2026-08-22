# Signed, time-limited token helper for email-verification and team-invite links — avoids a token DB table.

from django.core import signing

# Serialize + sign `payload` into a URL-safe token scoped to `salt`.
def make_token(payload: dict, salt: str) -> str:
    return signing.dumps(payload, salt=salt)

# Decodes a token from make_token, or None if invalid, tampered, or expired.
def read_token(token: str, salt: str, max_age: int) -> dict | None:
    try:
        return signing.loads(token, salt=salt, max_age=max_age)
    except signing.BadSignature:
        return None
