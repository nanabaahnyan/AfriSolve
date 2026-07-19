from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import models


def _get_fernet():
    key = getattr(settings, 'GHANA_CARD_ENCRYPTION_KEY', None)
    if not key:
        raise RuntimeError(
            "GHANA_CARD_ENCRYPTION_KEY is not configured. Set it in settings/environment "
            "before storing encrypted Ghana Card data."
        )
    if isinstance(key, str):
        key = key.encode()
    return Fernet(key)


class EncryptedCharField(models.CharField):
    """A CharField that transparently encrypts its value at rest (Fernet/AES).

    Values already in the database from before encryption was introduced are
    plain text; if decryption fails we fall back to returning the raw stored
    value so existing data keeps working until it is next saved (at which
    point it gets encrypted).
    """

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value is None or value == '':
            return value
        return _get_fernet().encrypt(value.encode()).decode()

    def from_db_value(self, value, expression, connection):
        if value is None or value == '':
            return value
        try:
            return _get_fernet().decrypt(value.encode()).decode()
        except (InvalidToken, ValueError):
            return value
