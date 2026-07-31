"""Shared signed, time-limited token helper.

Used for links sent by email that need to prove the recipient owns the link
without a database-stored token: email verification (users app) and team
invitations (teams app). Both reuse this instead of building their own
signing scheme.
"""

from django.core import signing


def make_token(payload: dict, salt: str) -> str:
    """Serialize + sign `payload` into a URL-safe token scoped to `salt`."""
    return signing.dumps(payload, salt=salt)


def read_token(token: str, salt: str, max_age: int) -> dict | None:
    """Verify and decode a token made with `make_token`.

    Returns the original payload, or None if the token is invalid, tampered
    with, or older than `max_age` seconds.
    """
    try:
        return signing.loads(token, salt=salt, max_age=max_age)
    except signing.BadSignature:
        return None
