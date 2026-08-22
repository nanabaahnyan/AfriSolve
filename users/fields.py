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


# CharField that encrypts at rest (Fernet); unused since Ghana Card removal, kept only so old migrations (0002, 0007) stay importable.
class EncryptedCharField(models.CharField):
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
