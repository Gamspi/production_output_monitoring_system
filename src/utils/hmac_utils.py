import hashlib
import hmac


def sign_payload(payload: bytes, secret_key: str) -> str:
    return hmac.new(secret_key.encode(), payload, hashlib.sha256).hexdigest()

def verify_signature(payload: bytes, signature: str, secret_key: str) -> bool:
    expected = sign_payload(payload, secret_key)
    return hmac.compare_digest(expected, signature)