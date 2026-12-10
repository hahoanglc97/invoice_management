import base64
import hashlib
import hmac
import secrets
import time

PASSWORD_SCRYPT_N = 2**14
PASSWORD_SCRYPT_R = 8
PASSWORD_SCRYPT_P = 1
PASSWORD_HASH_BYTES = 32


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=PASSWORD_SCRYPT_N,
        r=PASSWORD_SCRYPT_R,
        p=PASSWORD_SCRYPT_P,
        dklen=PASSWORD_HASH_BYTES,
    )
    return (
        f"scrypt:{PASSWORD_SCRYPT_N}:{PASSWORD_SCRYPT_R}:{PASSWORD_SCRYPT_P}:"
        f"{salt.hex()}:{digest.hex()}"
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, n_text, r_text, p_text, salt_hex, digest_hex = encoded.split(":")
        n, r, p = int(n_text), int(r_text), int(p_text)
        salt, expected = bytes.fromhex(salt_hex), bytes.fromhex(digest_hex)
        if (
            algorithm != "scrypt"
            or len(salt) < 8
            or len(expected) != PASSWORD_HASH_BYTES
            or n < 2
            or n > 1_048_576
            or n & (n - 1)
            or not 1 <= r <= 32
            or not 1 <= p <= 16
        ):
            return False
        actual = hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=len(expected)
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, MemoryError):
        return False


def issue_session(secret_key: str, session_days: int, now: int | None = None) -> str:
    expires_at = (int(time.time()) if now is None else now) + session_days * 24 * 60 * 60
    payload = f"{expires_at}.{secrets.token_urlsafe(18)}".encode("ascii")
    signature = hmac.new(secret_key.encode("utf-8"), payload, hashlib.sha256).digest()
    return f"{_encode(payload)}.{_encode(signature)}"


def valid_session(token: str, secret_key: str, now: int | None = None) -> bool:
    try:
        payload_text, signature_text = token.split(".", 1)
        payload = _decode(payload_text)
        signature = _decode(signature_text)
        expected = hmac.new(secret_key.encode("utf-8"), payload, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            return False
        expires_text, nonce = payload.decode("ascii").split(".", 1)
        expires_at = int(expires_text)
        current_time = int(time.time()) if now is None else now
        return bool(nonce) and expires_at > current_time
    except (ValueError, UnicodeDecodeError):
        return False


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
