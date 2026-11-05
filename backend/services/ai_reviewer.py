# File: backend/services/ai_reviewer.py
# Purpose: Executive Summary generator (PII-safe, 12s strict timeout, clean output).
# Version: 1.2.0 (Audit-hardened)
import re
import logging
import concurrent.futures
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

try:
    from backend.services import api_router
except Exception as e:
    api_router = None
    logger.critical("api_router import failed: %s", e)

MAX_LEN = 300
PROMPT_TEXT_LIMIT = 100
AI_TIMEOUT = 12

_executor = concurrent.futures.ThreadPoolExecutor(
    max_workers=2, thread_name_prefix="reviewer"
)


def _get_val(doc: dict, key: str) -> str:
    if not isinstance(doc, dict):
        return ""
    v = doc.get(key, "")
    if isinstance(v, dict):
        v = v.get("value", "")
    if isinstance(v, list):
        v = " ".join(str(x) for x in v)
    if v is None:
        return ""
    return str(v).strip()


def _sanitize_invoice_no(invoice_no: str) -> str:
    """Strict PII removal: alphanumeric only, max 10 chars."""
    if not invoice_no:
        return ""
    s = re.sub(r"[^a-zA-Z0-9]", "", str(invoice_no))
    return s[-10:] if len(s) > 15 else s


def _sanitize_amount(amount: str) -> str:
    if not amount:
        return ""
    s = re.sub(r"[^\d.]", "", str(amount))
    if len(s) > 15:
        return s[:15]
    return s


def _collect_errors(cross_match: dict, compliance: dict):
    critical: List[str] = []
    warnings: List[str] = []
    for src in (cross_match, compliance):
        if not isinstance(src, dict):
            continue
        for bucket in ("checks", "errors"):
            for chk in src.get(bucket, []) or []:
                if not isinstance(chk, dict):
                    continue
                name = str(chk.get("name") or chk.get("field") or chk.get("rule") or "").strip()
                status = str(chk.get("status") or chk.get("type") or "").strip().upper()
                if not name:
                    continue
                if status in ("CRITICAL_FAIL", "FAIL", "CRITICAL"):
                    if name not in critical:
                        critical.append(name)
                elif status in ("WARNING", "REVIEW", "WARN"):
                    if name not in warnings and name not in critical:
                        warnings.append(name)
    return critical, warnings


def _overall_status(cross_match: dict, compliance: dict) -> str:
    for src in (cross_match, compliance):
        if isinstance(src, dict):
            st = str(src.get("status") or src.get("overall") or "").upper()
            if st in ("CRITICAL_FAIL", "FAIL"):
                return "FAIL"
            if st in ("WARNING", "REVIEW"):
                return "REVIEW"
    return "PASS"


def _risk_score(critical: int, warnings: int) -> int:
    score = critical * 40 + warnings * 10
    return min(score, 100)


def _language_instruction(lang: str) -> str:
    lang = (lang or "en").lower()
    if lang.startswith("ar"):
        return "Reply ONLY in Arabic (العربية)."
    if lang.startswith("zh"):
        return "Reply ONLY in Chinese (中文)."
    return "Reply ONLY in English."


def _build_prompt(invoice_no: str, amount: str, currency: str,
                  critical_rules: List[str], warning_rules: List[str],
                  status: str, destination: str, lang: str) -> str:
    lang_line = _language_instruction(lang)
    crit_txt = (", ".join(critical_rules) if critical_rules else "none")[:PROMPT_TEXT_LIMIT]
    warn_txt = (", ".join(warning_rules) if warning_rules else "none")[:PROMPT_TEXT_LIMIT]
    return (
        "You are a bank trade-compliance officer reviewing a UCP 600 document set.\n"
        f"{lang_line}\n"
        "Write a 2-sentence executive summary for the compliance team. "
        "If there are critical failures, explicitly name the MOST critical rule. "
        "Do NOT invent errors. Do NOT use markdown. Do NOT include names of parties. "
        "Keep it under 280 characters.\n\n"
        "FACTS (structured):\n"
        f"- Invoice: {invoice_no or 'N/A'}\n"
        f"- Amount: {amount or 'N/A'} {currency or ''}\n"
        f"- Destination: {destination or 'N/A'}\n"
        f"- Overall: {status}\n"
        f"- Critical failures: {crit_txt}\n"
        f"- Warnings: {warn_txt}\n"
        "Refer to parties only as 'Buyer' and 'Seller'.\n"
        "Respond with the summary only."
    )


def _fallback_summary(status: str, critical_rules: List[str],
                      warning_rules: List[str], risk: int, lang: str) -> str:
    lang = (lang or "en").lower()
    crit_count = len(critical_rules)
    warn_count = len(warning_rules)
    top_rule = critical_rules[0] if critical_rules else None

    if lang.startswith("ar"):
        if top_rule:
            return (f"التحليل: {status}. فشل حرج: {top_rule}. "
                    f"عدد التحذيرات: {warn_count}. درجة المخاطر: {risk}.")
        return (f"التحليل: {status}. لا توجد أخطاء حرجة. "
                f"عدد التحذيرات: {warn_count}. درجة المخاطر: {risk}.")

    if lang.startswith("zh"):
        if top_rule:
            return (f"分析结果：{status}。严重错误：{top_rule}。"
                    f"警告数：{warn_count}。风险评分：{risk}。")
        return (f"分析结果：{status}。无严重错误。"
                f"警告数：{warn_count}。风险评分：{risk}。")

    if top_rule:
        return (f"Analysis {status}. Critical failure: {top_rule}. "
                f"Warnings: {warn_count}. Risk Score: {risk}.")
    return (f"Analysis {status}. No critical failures. "
            f"Warnings: {warn_count}. Risk Score: {risk}.")

def _truncate(text: str, limit: int = MAX_LEN) -> str:
    """Strict sanitization: removes JSON artifacts, markdown, and truncates."""
    if not text:
        return ""
    # Remove markdown
    text = re.sub(r"\*\*|__|```|#", "", text)
    # Remove JSON brackets and quotes
    text = re.sub(r"[{}\[\]\"']", "", text)
    # Collapse whitespace
    text = " ".join(text.split())
    
    if len(text) <= limit:
        return text
    cut = text[:limit]
    last_period = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"))
    if last_period > limit * 0.5:
        return cut[:last_period + 1]
    return cut.rstrip() + "..."


def _run_with_timeout(fn, *args, timeout=AI_TIMEOUT, **kwargs):
    future = _executor.submit(fn, *args, **kwargs)
    try:
        return future.result(timeout=timeout)
    except concurrent.futures.TimeoutError:
        logger.warning("AI Reviewer timed out after %ss", timeout)
        future.cancel()
        return None
    except Exception as e:
        logger.warning("AI Reviewer raised: %s", e)
        return None


def generate_review(extracted_data: dict, compliance: dict, cross_match: dict,
                    detected_language: str = "en", parsed_count: int = 0,
                    destination: str = "") -> str:
    try:
        invoice = (extracted_data or {}).get("invoice", {}) or {}
        invoice_no = _sanitize_invoice_no(_get_val(invoice, "invoice_number"))
        amount = _sanitize_amount(_get_val(invoice, "total_amount"))
        currency = _get_val(invoice, "currency")

        critical_rules, warning_rules = _collect_errors(cross_match, compliance)
        status = _overall_status(cross_match, compliance)
        risk = _risk_score(len(critical_rules), len(warning_rules))

        prompt = _build_prompt(
            invoice_no=invoice_no,
            amount=amount,
            currency=currency,
            critical_rules=critical_rules,
            warning_rules=warning_rules,
            status=status,
            destination=destination,
            lang=detected_language,
        )

        ai_text = ""
        if api_router is not None and hasattr(api_router, "route_ai"):
            def _call_ai():
                return api_router.route_ai(
                    prompt,
                    system_prompt=("You are a senior trade-finance compliance "
                                   "officer. Output a single professional "
                                   "summary. No markdown. No PII."),
                    expect_json=False,
                ) or ""

            ai_text = _run_with_timeout(_call_ai) or ""

        if not ai_text or not ai_text.strip():
            logger.warning("AI reviewer fallback triggered")
            summary = _fallback_summary(status, critical_rules,
                                        warning_rules, risk, detected_language)
        else:
            summary = ai_text

        return _truncate(summary, MAX_LEN)
    except Exception as e:
        logger.exception("generate_review crashed: %s", e)
        return _truncate(
            _fallback_summary("REVIEW", [], [], 0, detected_language),
            MAX_LEN,
        )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    mock_extracted = {
        "invoice": {
            "invoice_number": {"value": "INV-2026-VERY-LONG-COMPANY-NAME-12345"},
            "total_amount": {"value": "12500.00"},
            "currency": {"value": "USD"},
            "buyer_name": {"value": "SHOULD NOT LEAK LTD"},
            "seller_name": {"value": "SHOULD NOT LEAK GMBH"},
        }
    }
    mock_cross = {
        "status": "CRITICAL_FAIL",
        "checks": [
            {"name": "Weight Match", "status": "CRITICAL_FAIL",
             "message": "Invoice vs B/L mismatch 5%"},
        ],
        "errors": [
            {"rule": "Seal Number", "type": "WARNING",
             "message": "Seal number formatting differs"},
        ],
    }
    mock_comp = {"status": "PASSED", "checks": [
        {"name": "FATF Country Check", "status": "PASS", "message": "OK"},
    ]}
    print(generate_review(mock_extracted, mock_comp, mock_cross,
                          "en", 42, "US"))
