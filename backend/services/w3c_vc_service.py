# File: backend/services/w3c_vc_service.py
# Purpose: W3C Verifiable Credentials — Ed25519Signature2020 + URDNA2015
# Version: 1.0.0
# Dependencies: pyld, did_service, audit_ai
# Reference: https://www.w3.org/TR/vc-data-model/

import uuid
import json
import logging
from datetime import datetime, timezone

try:
    from pyld import jsonld
    PYLD_AVAILABLE = True
except ImportError:
    PYLD_AVAILABLE = False
    jsonld = None

from backend.services.did_service import (
    generate_ed25519_keypair, did_key_from_public, public_from_did_key,
    verification_method_id, sign_ed25519, verify_ed25519,
    signature_to_multibase, signature_from_multibase,
)
from backend.services import audit_ai as audit

logger = logging.getLogger(__name__)

VC_CONTEXT_V1 = "https://www.w3.org/2018/credentials/v1"
VC_TYPE = "VerifiableCredential"
PROOF_TYPE = "Ed25519Signature2020"
PROOF_PURPOSE = "assertionMethod"

# Minimal offline W3C VC v1 context (for tests / offline canonicalization)
_MINIMAL_VC_CONTEXT = {
    "@context": {
        "@version": 1.1,
        "@protected": True,
        "id": "@id",
        "type": "@type",
        "VerifiableCredential":
            "https://www.w3.org/2018/credentials#VerifiableCredential",
        "issuer": {
            "@id": "https://www.w3.org/2018/credentials#issuer",
            "@type": "@id",
        },
        "issuanceDate": {
            "@id": "https://www.w3.org/2018/credentials#issuanceDate",
            "@type": "http://www.w3.org/2001/XMLSchema#dateTime",
        },
        "expirationDate": {
            "@id": "https://www.w3.org/2018/credentials#expirationDate",
            "@type": "http://www.w3.org/2001/XMLSchema#dateTime",
        },
        "credentialSubject":
            "https://www.w3.org/2018/credentials#credentialSubject",
        "proof": {
            "@id": "https://w3id.org/security#proof",
            "@type": "@id",
            "@container": "@graph",
        },
        "Ed25519Signature2020":
            "https://w3id.org/security#Ed25519Signature2020",
        "verificationMethod": {
            "@id": "https://w3id.org/security#verificationMethod",
            "@type": "@id",
        },
        "proofPurpose": {
            "@id": "https://w3id.org/security#proofPurpose",
            "@type": "@vocab",
        },
        "assertionMethod": {
            "@id": "https://w3id.org/security#assertionMethod",
            "@type": "@id",
            "@container": "@set",
        },
        "created": {
            "@id": "http://purl.org/dc/terms/created",
            "@type": "http://www.w3.org/2001/XMLSchema#dateTime",
        },
        "proofValue": "https://w3id.org/security#proofValue",
    }
}

ACTION_VC_ISSUED = "vc.credential_issued"
ACTION_VC_VERIFIED = "vc.credential_verified"
ACTION_VC_REVOKED = "vc.credential_revoked"


def _utc_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _offline_loader(url, options=None):
    if url == VC_CONTEXT_V1:
        return {
            "contextUrl": None,
            "document": _MINIMAL_VC_CONTEXT,
            "documentUrl": url,
        }
    if PYLD_AVAILABLE:
        try:
            return jsonld.requests_document_loader(timeout=10)(url, options)
        except Exception as exc:
            logger.warning("document_loader_network_failed: %s", exc)
    raise RuntimeError("document_loader_unavailable: " + str(url))


def _canonicalize(doc):
    """URDNA2015 (W3C standard). Falls back to RFC 8785 JCS if pyld missing."""
    if PYLD_AVAILABLE:
        try:
            return jsonld.normalize(
                doc,
                {"algorithm": "URDNA2015", "format": "application/n-quads"},
                options={"documentLoader": _offline_loader},
            )
        except Exception as exc:
            logger.warning("urdna2015_failed: %s", exc)
    return json.dumps(doc, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)


def _proof_options(issuer_did):
    return {
        "type": PROOF_TYPE,
        "created": _utc_iso(),
        "verificationMethod": verification_method_id(issuer_did),
        "proofPurpose": PROOF_PURPOSE,
    }


def build_credential(issuer_did, subject_id, claims,
                     type_suffix="TradeCredential",
                     expiration=None, credential_id=None):
    if not isinstance(issuer_did, str) or not issuer_did.startswith("did:key:"):
        raise ValueError("issuer_must_be_did_key")
    if not subject_id:
        raise ValueError("missing_subject_id")
    if not isinstance(claims, dict):
        raise ValueError("claims_must_be_dict")

    vc = {
        "@context": [VC_CONTEXT_V1],
        "id": credential_id or ("urn:uuid:" + str(uuid.uuid4())),
        "type": [VC_TYPE, type_suffix],
        "issuer": issuer_did,
        "issuanceDate": _utc_iso(),
        "credentialSubject": {"id": subject_id, **claims},
    }
    if expiration:
        vc["expirationDate"] = expiration
    return vc


def sign_credential(vc, issuer_priv_raw):
    if not isinstance(vc, dict):
        raise ValueError("invalid_vc")
    issuer_did = vc.get("issuer")
    if not issuer_did:
        raise ValueError("missing_issuer")

    proof_opts = _proof_options(issuer_did)
    to_sign = {**vc, "proof": proof_opts}
    canonical = _canonicalize(to_sign)
    signature = sign_ed25519(issuer_priv_raw, canonical.encode("utf-8"))
    proof = {**proof_opts, "proofValue": signature_to_multibase(signature)}
    return {**vc, "proof": proof}


def verify_credential(vc):
    """Returns (ok: bool, errors: list[str])."""
    errors = []

    if not isinstance(vc, dict):
        return False, ["vc_not_dict"]
    if VC_TYPE not in (vc.get("type") or []):
        errors.append("missing_verifiable_credential_type")
    if not vc.get("issuer"):
        errors.append("missing_issuer")
    if not vc.get("issuanceDate"):
        errors.append("missing_issuance_date")
    if not vc.get("credentialSubject"):
        errors.append("missing_credential_subject")
    if not vc.get("proof"):
        errors.append("missing_proof")

    if errors:
        return False, errors

    proof = vc["proof"]
    if not isinstance(proof, dict):
        return False, ["proof_not_dict"]
    if proof.get("type") != PROOF_TYPE:
        return False, ["unsupported_proof_type: " + str(proof.get("type"))]
    if proof.get("proofPurpose") != PROOF_PURPOSE:
        return False, ["invalid_proof_purpose"]
    if not proof.get("proofValue"):
        return False, ["missing_proof_value"]

    # Expiration
    exp = vc.get("expirationDate")
    if exp:
        try:
            exp_dt = datetime.fromisoformat(str(exp).replace("Z", "+00:00"))
            if exp_dt < datetime.now(timezone.utc):
                return False, ["credential_expired"]
        except Exception:
            errors.append("invalid_expiration_date")

    issuer_did = vc["issuer"]
    try:
        pub_raw = public_from_did_key(issuer_did)
    except ValueError as exc:
        return False, ["invalid_issuer_did: " + str(exc)]

    try:
        signature = signature_from_multibase(proof["proofValue"])
    except Exception as exc:
        return False, ["invalid_proof_value_encoding: " + str(exc)]

    vc_copy = {k: v for k, v in vc.items() if k != "proof"}
    proof_opts = {k: v for k, v in proof.items() if k != "proofValue"}
    to_verify = {**vc_copy, "proof": proof_opts}
    canonical = _canonicalize(to_verify)

    if not verify_ed25519(pub_raw, signature, canonical.encode("utf-8")):
        errors.append("signature_invalid")

    return len(errors) == 0, errors


def issue_trade_credential(claims, subject_id=None, issuer_priv_raw=None):
    """Convenience: generate or reuse keypair, issue VC."""
    if issuer_priv_raw is None:
        priv, pub = generate_ed25519_keypair()
    else:
        priv = issuer_priv_raw
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        priv_obj = Ed25519PrivateKey.from_private_bytes(priv)
        pub = priv_obj.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
    issuer_did = did_key_from_public(pub)
    subject = subject_id or issuer_did
    vc = build_credential(issuer_did, subject, claims)
    signed = sign_credential(vc, priv)
    return {
        "credential": signed,
        "issuer_did": issuer_did,
        "private_key_hex": priv.hex(),
        "public_key_hex": pub.hex(),
    }


def build_audit_entry(action, vc, user_id=None, transaction_id=None,
                      previous_hash=None):
    if action not in (ACTION_VC_ISSUED, ACTION_VC_VERIFIED, ACTION_VC_REVOKED):
        raise ValueError("invalid_action")
    prev = previous_hash or audit.GENESIS_HASH
    payload = {
        "credential_id": vc.get("id"),
        "issuer": vc.get("issuer"),
        "proof_type": (vc.get("proof") or {}).get("type"),
        "issuance_date": vc.get("issuanceDate"),
    }
    return audit.build_entry(action, user_id, transaction_id, payload, prev)
