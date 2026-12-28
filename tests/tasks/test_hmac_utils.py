import hashlib
import hmac

from utils.hmac_utils import sign_payload, verify_signature


def test_sign_matches_reference():
    expected = hmac.new(b"k", b"body", hashlib.sha256).hexdigest()
    assert sign_payload(b"body", "k") == expected


def test_verify_ok_and_wrong_signature_secret_payload():
    sig = sign_payload(b"body", "k")
    assert verify_signature(b"body", sig, "k")
    assert not verify_signature(b"body", "0" * 64, "k")
    assert not verify_signature(b"body", sig, "other")
    assert not verify_signature(b"other", sig, "k")


def test_empty_payload():
    assert verify_signature(b"", sign_payload(b"", "k"), "k")
