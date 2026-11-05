# File: backend/tests/test_w3c_vc.py
# Purpose: Tests for did_service + w3c_vc_service (360 degree coverage)
# Version: 1.0.0

import json
from datetime import datetime, timezone, timedelta

import pytest

from backend.services import did_service as did
from backend.services import w3c_vc_service as vc


# ═══════════════════════════════════════════════════════════════
# NORMAL FLOW
# ═══════════════════════════════════════════════════════════════
def test_keypair_generates_32_byte_keys():
    priv, pub = did.generate_ed25519_keypair()
    assert len(priv) == 32
    assert len(pub) == 32


def test_did_key_format():
    _, pub = did.generate_ed25519_keypair()
    d = did.did_key_from_public(pub)
    assert d.startswith("did:key:z")


def test_did_key_round_trip():
    _, pub = did.generate_ed25519_keypair()
    d = did.did_key_from_public(pub)
    assert did.public_from_did_key(d) == pub


def test_verification_method_id_format():
    _, pub = did.generate_ed25519_keypair()
    d = did.did_key_from_public(pub)
    vm = did.verification_method_id(d)
    assert vm.startswith(d + "#")
    assert vm.count("#") == 1


def test_sign_and_verify_round_trip():
    priv, pub = did.generate_ed25519_keypair()
    msg = b"test message"
    sig = did.sign_ed25519(priv, msg)
    assert did.verify_ed25519(pub, sig, msg) is True


def test_signature_wrong_key_fails():
    priv, pub = did.generate_ed25519_keypair()
    other_priv, other_pub = did.generate_ed25519_keypair()
    sig = did.sign_ed25519(priv, b"test")
    assert did.verify_ed25519(other_pub, sig, b"test") is False


def test_signature_wrong_message_fails():
    priv, pub = did.generate_ed25519_keypair()
    sig = did.sign_ed25519(priv, b"original")
    assert did.verify_ed25519(pub, sig, b"tampered") is False


def test_signature_multibase_round_trip():
    priv, pub = did.generate_ed25519_keypair()
    sig = did.sign_ed25519(priv, b"test")
    mb = did.signature_to_multibase(sig)
    assert mb.startswith("z")
    assert did.signature_from_multibase(mb) == sig


# ═══════════════════════════════════════════════════════════════
# CREDENTIAL STRUCTURE
# ═══════════════════════════════════════════════════════════════
def test_build_credential_has_w3c_fields():
    _, pub = did.generate_ed25519_keypair()
    issuer_did = did.did_key_from_public(pub)
    vc_doc = vc.build_credential(issuer_did, "did:example:buyer",
                                  {"tradeAmount": 50000})
    assert "@context" in vc_doc
    assert vc.VC_TYPE in vc_doc["type"]
    assert vc_doc["issuer"] == issuer_did
    assert "issuanceDate" in vc_doc
    assert "credentialSubject" in vc_doc
    assert vc_doc["credentialSubject"]["id"] == "did:example:buyer"
    assert vc_doc["credentialSubject"]["tradeAmount"] == 50000
    assert vc_doc["id"].startswith("urn:uuid:")


def test_build_credential_rejects_bad_issuer():
    with pytest.raises(ValueError, match="issuer_must_be_did_key"):
        vc.build_credential("did:web:example.com", "s", {})


def test_build_credential_rejects_empty_subject():
    _, pub = did.generate_ed25519_keypair()
    d = did.did_key_from_public(pub)
    with pytest.raises(ValueError, match="missing_subject_id"):
        vc.build_credential(d, "", {})


def test_build_credential_rejects_non_dict_claims():
    _, pub = did.generate_ed25519_keypair()
    d = did.did_key_from_public(pub)
    with pytest.raises(ValueError, match="claims_must_be_dict"):
        vc.build_credential(d, "s", "not a dict")


# ═══════════════════════════════════════════════════════════════
# SIGN + VERIFY
# ═══════════════════════════════════════════════════════════════
def test_sign_credential_adds_proof():
    result = vc.issue_trade_credential({"tradeAmount": 50000})
    signed = result["credential"]
    assert "proof" in signed
    assert signed["proof"]["type"] == vc.PROOF_TYPE
    assert signed["proof"]["proofPurpose"] == vc.PROOF_PURPOSE
    assert signed["proof"]["proofValue"].startswith("z")
    assert "verificationMethod" in signed["proof"]
    assert "#" in signed["proof"]["verificationMethod"]


def test_verify_valid_credential():
    result = vc.issue_trade_credential({"tradeAmount": 50000})
    ok, errors = vc.verify_credential(result["credential"])
    assert ok is True
    assert errors == []


def test_verify_tampered_claims_fails():
    result = vc.issue_trade_credential({"tradeAmount": 50000})
    vc_doc = result["credential"]
    vc_doc["credentialSubject"]["tradeAmount"] = 999999
    ok, errors = vc.verify_credential(vc_doc)
    assert ok is False
    assert "signature_invalid" in errors


def test_verify_tampered_proof_fails():
    result = vc.issue_trade_credential({"tradeAmount": 50000})
    vc_doc = result["credential"]
    vc_doc["proof"]["proofValue"] = "z" + "1" * 88
    ok, errors = vc.verify_credential(vc_doc)
    assert ok is False


def test_verify_missing_proof_fails():
    result = vc.issue_trade_credential({"tradeAmount": 50000})
    vc_doc = dict(result["credential"])
    del vc_doc["proof"]
    ok, errors = vc.verify_credential(vc_doc)
    assert ok is False
    assert "missing_proof" in errors


def test_verify_missing_type_fails():
    result = vc.issue_trade_credential({"tradeAmount": 50000})
    vc_doc = dict(result["credential"])
    vc_doc["type"] = ["SomethingElse"]
    ok, errors = vc.verify_credential(vc_doc)
    assert ok is False


def test_verify_wrong_proof_type_fails():
    result = vc.issue_trade_credential({"tradeAmount": 50000})
    vc_doc = json.loads(json.dumps(result["credential"]))
    vc_doc["proof"]["type"] = "SomethingElse"
    ok, errors = vc.verify_credential(vc_doc)
    assert ok is False
    assert any("unsupported_proof_type" in e for e in errors)


def test_verify_not_dict():
    ok, errors = vc.verify_credential("not a dict")
    assert ok is False
    assert "vc_not_dict" in errors


def test_verify_invalid_issuer_did():
    result = vc.issue_trade_credential({"tradeAmount": 50000})
    vc_doc = json.loads(json.dumps(result["credential"]))
    vc_doc["issuer"] = "did:web:example.com"
    ok, errors = vc.verify_credential(vc_doc)
    assert ok is False
    assert any("invalid_issuer_did" in e for e in errors)


# ═══════════════════════════════════════════════════════════════
# EDGE CASES — Unicode, Empty, Large, Nested
# ═══════════════════════════════════════════════════════════════
def test_unicode_claims_arabic():
    result = vc.issue_trade_credential({"goods": "زیتون کا تیل", "amount": 500})
    ok, errors = vc.verify_credential(result["credential"])
    assert ok is True


def test_unicode_claims_chinese():
    result = vc.issue_trade_credential({"goods": "棉花T恤", "quantity": 100})
    ok, errors = vc.verify_credential(result["credential"])
    assert ok is True


def test_empty_claims():
    result = vc.issue_trade_credential({})
    ok, errors = vc.verify_credential(result["credential"])
    assert ok is True


def test_nested_object_claims():
    result = vc.issue_trade_credential({
        "trade": {"amount": 50000, "currency": "USD",
                  "parties": {"buyer": "A", "seller": "B"}}
    })
    ok, errors = vc.verify_credential(result["credential"])
    assert ok is True


def test_array_claims():
    result = vc.issue_trade_credential({"items": ["a", "b", "c"]})
    ok, errors = vc.verify_credential(result["credential"])
    assert ok is True


def test_null_claim_values():
    result = vc.issue_trade_credential({"maybe": None, "certain": "yes"})
    ok, errors = vc.verify_credential(result["credential"])
    assert ok is True


# ═══════════════════════════════════════════════════════════════
# EXPIRATION
# ═══════════════════════════════════════════════════════════════
def test_expired_credential_fails():
    _, pub = did.generate_ed25519_keypair()
    d = did.did_key_from_public(pub)
    past = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    vc_doc = vc.build_credential(d, "did:example:buyer", {"x": 1}, expiration=past)
    priv, _ = did.generate_ed25519_keypair()  # wrong key, but expired check first
    signed = vc.sign_credential(vc_doc, priv)
    ok, errors = vc.verify_credential(signed)
    assert ok is False
    assert "credential_expired" in errors


def test_future_expiration_passes():
    _, pub = did.generate_ed25519_keypair()
    d = did.did_key_from_public(pub)
    future = (datetime.now(timezone.utc) + timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    vc_doc = vc.build_credential(d, "did:example:buyer", {"x": 1}, expiration=future)
    # Regenerate key pair to use SAME key for signing
    priv, pub2 = did.generate_ed25519_keypair()
    d2 = did.did_key_from_public(pub2)
    vc_doc["issuer"] = d2
    vc_doc["proof"] = None
    del vc_doc["proof"]
    signed = vc.sign_credential(vc_doc, priv)
    ok, errors = vc.verify_credential(signed)
    assert ok is True, errors


# ═══════════════════════════════════════════════════════════════
# AUDIT INTEGRATION
# ═══════════════════════════════════════════════════════════════
def test_audit_entry_issued():
    result = vc.issue_trade_credential({"x": 1})
    entry = vc.build_audit_entry(vc.ACTION_VC_ISSUED, result["credential"])
    assert entry["action"] == vc.ACTION_VC_ISSUED
    from backend.services import audit_ai as audit
    ok, _ = audit.verify_entry(entry)
    assert ok is True


def test_audit_entry_invalid_action():
    result = vc.issue_trade_credential({"x": 1})
    with pytest.raises(ValueError, match="invalid_action"):
        vc.build_audit_entry("bogus", result["credential"])


# ═══════════════════════════════════════════════════════════════
# SECURITY — Replay, Key Reuse, Cross-Issuer
# ═══════════════════════════════════════════════════════════════
def test_two_credentials_have_unique_ids():
    r1 = vc.issue_trade_credential({"x": 1})
    r2 = vc.issue_trade_credential({"x": 1})
    assert r1["credential"]["id"] != r2["credential"]["id"]


def test_credentials_from_different_issuers_verify_independently():
    r1 = vc.issue_trade_credential({"x": 1})
    r2 = vc.issue_trade_credential({"x": 2})
    assert r1["issuer_did"] != r2["issuer_did"]
    ok1, _ = vc.verify_credential(r1["credential"])
    ok2, _ = vc.verify_credential(r2["credential"])
    assert ok1 and ok2


def test_swapping_proofs_between_credentials_fails():
    r1 = vc.issue_trade_credential({"x": 1})
    r2 = vc.issue_trade_credential({"x": 2})
    tampered = dict(r1["credential"])
    tampered["proof"] = r2["credential"]["proof"]
    ok, errors = vc.verify_credential(tampered)
    assert ok is False


def test_reissue_same_claims_different_id_different_proof():
    r1 = vc.issue_trade_credential({"x": 1})
    r2 = vc.issue_trade_credential({"x": 1})
    # Same private key not used (each call generates new)
    assert r1["credential"]["proof"]["proofValue"] != r2["credential"]["proof"]["proofValue"]


# ═══════════════════════════════════════════════════════════════
# DID SERVICE — Input validation
# ═══════════════════════════════════════════════════════════════
def test_did_key_rejects_short_key():
    with pytest.raises(ValueError, match="must_be_32_bytes"):
        did.did_key_from_public(b"short")


def test_public_from_did_rejects_wrong_method():
    with pytest.raises(ValueError, match="unsupported_did_method"):
        did.public_from_did_key("did:web:example.com")


def test_public_from_did_rejects_bad_multibase():
    with pytest.raises(ValueError):
        did.public_from_did_key("did:key:xINVALID")


def test_sign_rejects_short_private_key():
    with pytest.raises(ValueError):
        did.sign_ed25519(b"short", b"msg")


def test_signature_from_multibase_rejects_non_z():
    with pytest.raises(ValueError, match="expected_multibase"):
        did.signature_from_multibase("Qxxxx")
