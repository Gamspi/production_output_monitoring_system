from utils.hmac_utils import sign_payload, verify_signature


def test_sign_verify_roundtrip():
    sig = sign_payload(b"{}", "k")
    assert verify_signature(b"{}", sig, "k")


def test_verify_wrong_secret_or_payload():
    sig = sign_payload(b"{}", "k")
    assert not verify_signature(b"{}", sig, "other")
    assert not verify_signature(b"{ }", sig, "k")
    assert not verify_signature(b"{}", "", "k")


def test_sign_empty_payload():
    assert len(sign_payload(b"", "k")) == 64
