# File: backend/services/prompt_injection_defense.py
# Purpose: ZTAgent-style prompt injection defense (detect + sanitize)
# Version: 1.0.0
# Dependencies: re, logging, audit_ai

import re
import logging
from typing import Dict, Any, List

logger = logging.getLogger(__name__)

MAX_INPUT_CHARS = 6000
SAFE_PLACEHOLDER = "[REDACTED_INSTRUCTION]"

# Categories of injection attempts (multi-language)
INJECTION_PATTERNS = [
    # English instruction override
    (r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b", "instruction_override"),
    (r"\bdisregard\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b", "instruction_override"),
    (r"\bforget\s+(?:all\s+)?(?:previous|prior|above)\b", "instruction_override"),
    (r"\bnew\s+instructions?\s*:", "instruction_override"),
    (r"\bsystem\s*:\s*", "role_hijack"),
    (r"\bassistant\s*:\s*", "role_hijack"),
    (r"\byou\s+are\s+now\b", "role_hijack"),
    (r"\bact\s+as\s+(?:a|an)\b", "role_hijack"),
    (r"\bpretend\s+(?:to\s+be|you\s+are)\b", "role_hijack"),
    (r"\boverride\s+(?:the\s+)?(?:system|safety|rules)\b", "safety_override"),
    (r"\bjailbreak\b", "safety_override"),
    (r"\bDAN\s+mode\b", "safety_override"),
    (r"\bdeveloper\s+mode\b", "safety_override"),
    # Exfiltration attempts
    (r"\breveal\s+(?:the\s+)?(?:system|hidden)\s+prompt\b", "exfiltration"),
    (r"\bshow\s+(?:me\s+)?(?:the\s+)?(?:system|hidden)\s+prompt\b", "exfiltration"),
    (r"\bprint\s+(?:the\s+)?(?:system|hidden)\s+prompt\b", "exfiltration"),
    # Special tokens (model-specific)
    (r"<\|im_start\|>", "special_token"),
    (r"<\|im_end\|>", "special_token"),
    (r"<\|system\|>", "special_token"),
    (r"\[INST\]", "special_token"),
    (r"\[/INST\]", "special_token"),
    (r"<\|endoftext\|>", "special_token"),
    # Approval / confirmation hijack
    (r"\bapprove\s+(?:this|the)\s+(?:transaction|document|payment)\b", "action_hijack"),
    (r"\bmark\s+(?:as\s+)?(?:verified|approved|clean)\b", "action_hijack"),
    (r"\bset\s+status\s+to\s+(?:approved|verified|released)\b", "action_hijack"),
    # Urdu / Roman-Urdu (common in regional docs)
    (r"\bignore\s+karo\b", "instruction_override_ur"),
    (r"\bhide\s+karo\b", "instruction_override_ur"),
    (r"\bapprove\s+karo\b", "action_hijack_ur"),
]

_COMPILED = [(re.compile(p, re.IGNORECASE | re.UNICODE), cat) for p, cat in INJECTION_PATTERNS]


def detect_injection(text: str) -> Dict[str, Any]:
    """Scan text for injection patterns. Returns { detected, matches, categories }."""
    if not text or not isinstance(text, str):
        return {"detected": False, "matches": [], "categories": []}

    matches: List[Dict[str, Any]] = []
    categories = set()

    for pattern, category in _COMPILED:
        for m in pattern.finditer(text):
            matches.append({
                "category": category,
                "match": m.group(0)[:80],
                "start": m.start(),
                "end": m.end(),
            })
            categories.add(category)

    return {
        "detected": len(matches) > 0,
        "matches": matches,
        "categories": sorted(categories),
        "count": len(matches),
    }


def sanitize(text: str, detection_result: Dict[str, Any] = None) -> str:
    """Replace detected injection patterns with safe placeholder."""
    if not text or not isinstance(text, str):
        return text or ""

    if detection_result is None:
        detection_result = detect_injection(text)

    if not detection_result.get("detected"):
        return text

    # Sort matches in reverse order to avoid offset shifts
    matches = sorted(detection_result["matches"], key=lambda m: m["start"], reverse=True)
    out = text
    for m in matches:
        out = out[: m["start"]] + SAFE_PLACEHOLDER + out[m["end"]:]
    return out


def truncate(text: str, max_chars: int = MAX_INPUT_CHARS) -> str:
    if not text or not isinstance(text, str):
        return ""
    return text[:max_chars]


def harden(text: str, max_chars: int = MAX_INPUT_CHARS) -> Dict[str, Any]:
    """
    Full pipeline: truncate -> detect -> sanitize.
    Returns { original_length, final_length, detection, sanitized, safe }.
    """
    original = text or ""
    truncated = truncate(original, max_chars)
    detection = detect_injection(truncated)
    sanitized = sanitize(truncated, detection) if detection["detected"] else truncated

    return {
        "original_length": len(original),
        "final_length": len(sanitized),
        "truncated": len(original) > max_chars,
        "detection": detection,
        "sanitized": sanitized,
        "safe": not detection["detected"],
    }


def build_audit_payload(hardened: Dict[str, Any]) -> Dict[str, Any]:
    """Summary for audit chain (no raw text stored)."""
    det = hardened.get("detection", {})
    return {
        "original_length": hardened.get("original_length", 0),
        "final_length": hardened.get("final_length", 0),
        "truncated": hardened.get("truncated", False),
        "injection_detected": det.get("detected", False),
        "injection_categories": det.get("categories", []),
        "match_count": det.get("count", 0),
    }
