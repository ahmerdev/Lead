"""
Small helper to store secrets (SMTP password, API keys) encrypted in the database.

The key is derived from Django's SECRET_KEY. Old keys listed in SECRET_KEY_FALLBACKS
(env var, comma separated) are still accepted when DECRYPTING, so you can rotate
SECRET_KEY without making saved passwords/API keys unreadable:

    1. Put the OLD key in  SECRET_KEY_FALLBACKS=old-key
    2. Put the NEW key in  SECRET_KEY=new-key
    3. Values are always encrypted with the NEW key; old values stay readable and are
       re-encrypted with the new key the next time they are saved in Settings.

With no fallbacks configured, behaviour is identical to before.
Requires:  pip install cryptography
"""
import base64
import hashlib

from django.conf import settings


def _derive(secret):
    return base64.urlsafe_b64encode(hashlib.sha256(str(secret).encode("utf-8")).digest())


def _fernet():
    try:
        from cryptography.fernet import Fernet, MultiFernet
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "The 'cryptography' package is required to store passwords/API keys securely. "
            "Run:  pip install cryptography"
        ) from exc
    secrets = [settings.SECRET_KEY] + [k for k in getattr(settings, "SECRET_KEY_FALLBACKS", []) if k]
    keys = []
    for secret in secrets:
        key = _derive(secret)
        if key not in keys:
            keys.append(key)
    # The first key encrypts; every key is tried when decrypting.
    return MultiFernet([Fernet(k) for k in keys])


def encrypt(value):
    if not value:
        return ""
    return _fernet().encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt(token):
    if not token:
        return ""
    try:
        from cryptography.fernet import InvalidToken
        return _fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return ""
