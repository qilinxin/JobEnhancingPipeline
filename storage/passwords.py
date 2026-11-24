"""Password hashing shared by setup and web login."""
import hashlib
import hmac
import secrets

ITERATIONS = 600_000


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS)
    return f"{salt}:{digest.hex()}"


def verify_password(password, stored):
    if not stored:
        return False
    return hmac.compare_digest(hash_password(password, stored.split(":")[0]), stored)
