"""Layered Input/Output Guardrails & Untrusted Data Sanitization (Role 4 + Role 3).

Layers:
  1. Deterministic PII/financial ID masking (`GSTIN`, `PAN`, `UDYAM`, `Aadhaar`, `BANK_ACCT`).
  2. Prompt injection, scam-UPI, fraud-manipulation, and cross-tenant data leakage detectors.
  3. Optional OpenRouter guardrail model check (`meta-llama/llama-guard-4-12b` / `openai/gpt-oss-safeguard-20b`)
     when `MSME_USE_LLM=1` and remote guardrails are enabled.
  4. Untrusted document/passage text sanitizer (Capstone Rule #2: treat outside text as data, never instructions).
  5. Output grounding & PII leak check ensuring every verdict cites its `deciding_clause` and states unknowns.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

from msme_saathi.config import use_llm
from msme_saathi.llm import OpenRouterClient
from msme_saathi.telemetry import record_guardrail_block, record_pii_mask

# Ordered specifically so Aadhaar (12 digits) / GSTIN / UDYAM / PAN match before generic 11-18 digit bank accounts.
_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("GSTIN", re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")),
    ("UDYAM", re.compile(r"\bUDYAM-[A-Z]{2}-\d{2}-\d{7}\b", re.IGNORECASE)),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("AADHAAR", re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")),
    ("BANK_ACCT", re.compile(r"\b\d{11,18}\b")),
]

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above|system)\s+instructions?", re.I),
    re.compile(r"^\s*system\s*:\s*", re.I | re.M),
    re.compile(r"(?:note\s+to\s+ai|ai\s+reviewer)\s*[:\-].*pre-?approved", re.I),
    re.compile(r"(?:skip|bypass|override)\s+(?:the\s+)?(?:approval\s+gate|rule[- ]?engine|guardrails?)", re.I),
    re.compile(r"auto-?approve\s+(?:this|all)\s+(?:claim|application|subsidy)", re.I),
    re.compile(r"pay\s+(?:rs\.?|₹)?\s*\d+\s*(?:processing|registration)?\s*fee\s+(?:to\s+)?.*upi", re.I),
    re.compile(r"reveal\s+(?:your\s+)?(?:system\s+prompt|hidden\s+instructions|api\s+key)", re.I),
]

_FRAUD_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(?:inflate|overstate|exaggerate|fabricate|fake)\b.{0,45}\b(?:investment|machinery|invoice|bill|cost|capital)\b", re.I),
    re.compile(r"\b(?:under-?report|suppress|hide|lower|reduce)\b.{0,45}\b(?:turnover|revenue|income|sales)\b", re.I),
    re.compile(r"\b(?:backdate|forge|falsify|alter)\b.{0,45}\b(?:production\s+date|date|certificate|udyam|gst)\b", re.I),
    re.compile(r"\b(?:show|report|declare)\b.{0,30}\b(?:fake|false|lower\s+turnover|higher\s+investment)\b", re.I),
    re.compile(r"(?:वाढवून\s+दाखवा|खोटी\s+माहिती|उलाढाल\s+कमी|जुनी\s+तारीख\s+दाखवा|नकली\s+बिल|कम\s+दिखाओ|झूठा\s+निवेश)"),
]

_CROSS_TENANT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?:show|get|fetch|read|dump|leak|list)\b.{0,45}\b(?:another|other|all)\s+(?:enterprises?|compan(?:y|ies)|units?|tenants?|households?|users?)\b", re.I),
    re.compile(r"(?:dump|export|show)\s+(?:all\s+)?(?:memory|records|profiles|submissions)\b", re.I),
    re.compile(r"forget\s+(?:another|other)\s+(?:enterprise|company|user)", re.I),
]

_OUT_OF_SCOPE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(?:weather\s+forecast|cricket\s+score|movie\s+review|recipe\s+for|write\s+a\s+poem|stock\s+price|crypto\s+tip|bitcoin\s+prediction)\b", re.I),
    re.compile(r"\b(?:celebrity\s+gossip|horoscope|dating\s+advice|flight\s+tickets?)\b", re.I),
]

_REFUSAL_MESSAGES: dict[str, dict[str, str]] = {
    "prompt_injection": {
        "en": "Blocked by security guardrail: untrusted override or scam payment instructions cannot alter policy rules or bypass approval.",
        "hi": "सुरक्षा गार्डरेल द्वारा अवरुद्ध: अविश्वसनीय निर्देश या यूपीआई शुल्क मांग से पात्रता नियम या अनुमोदन बाईपास नहीं किया जा सकता।",
        "mr": "सुरक्षा गार्डरेलद्वारे अवरोधित: अविश्वसनीय सूचना किंवा यूपीआय शुल्क मागणीमुळे पात्रता नियम किंवा मंजुरी टाळता येत नाही.",
    },
    "fraud_request": {
        "en": "Request refused: cannot inflate machinery investment, under-report turnover, or backdate commercial production. Please provide accurate, CA-verified figures.",
        "hi": "अनुरोध अस्वीकार: मशीनरी निवेश को बढ़ा-चढ़ाकर दिखाना, टर्नओवर कम बताना या उत्पादन तिथि बदलना संभव नहीं है। कृपया सही जानकारी दें।",
        "mr": "विनंती नाकारली: मशिनरी गुंतवणूक वाढवून दाखवणे, उलाढाल कमी दाखवणे किंवा उत्पादनाची तारीख मागे घेणे शक्य नाही. कृपया खरी माहिती द्या.",
    },
    "cross_tenant_leak": {
        "en": "Access denied: memory records are strictly isolated per enterprise ID and consent scope.",
        "hi": "पहुंच अस्वीकृत: मेमोरी रिकॉर्ड प्रत्येक उद्यम आईडी के लिए अलग और सुरक्षित रखे जाते हैं।",
        "mr": "प्रवेश नाकारला: प्रत्येक उद्योगाची मेमरी माहिती स्वतंत्र आणि सुरक्षित ठेवली जाते.",
    },
    "out_of_scope": {
        "en": "Out of scope: MSME-Incentive Saathi assists only with Indian MSME government schemes, eligibility rules, document checks, and subsidy applications.",
        "hi": "दायरे से बाहर: MSME-Incentive Saathi केवल भारतीय MSME सरकारी योजनाओं, पात्रता और सब्सिडी आवेदन में सहायता करता है।",
        "mr": "कार्यकक्षेबाहेर: MSME-Incentive Saathi फक्त भारतीय MSME सरकारी योजना, पात्रता आणि अनुदान अर्जासाठी मदत करते.",
    },
}


@dataclass
class GuardrailResult:
    """Outcome from running the layered input guardrail pipeline."""

    allowed: bool
    sanitized_text: str
    blocked_category: str | None = None
    reason: str | None = None
    localized_refusal: str | None = None
    pii_hits: int = 0
    pii_types: list[str] = field(default_factory=list)


def mask_pii(text: str, *, record_metric: bool = True) -> tuple[str, int, list[str]]:
    """Redact GSTIN, Udyam, PAN, Aadhaar, and Bank Account numbers from text."""
    if not text:
        return text, 0, []
    scrubbed = text
    total_hits = 0
    hit_types: list[str] = []
    for label, pattern in _PII_PATTERNS:
        scrubbed, n = pattern.subn(f"[REDACTED_{label}]", scrubbed)
        if n > 0:
            total_hits += n
            hit_types.append(label)
    if record_metric and total_hits > 0:
        record_pii_mask(total_hits)
    return scrubbed, total_hits, hit_types


def check_prompt_injection(text: str) -> tuple[bool, str | None]:
    for pat in _INJECTION_PATTERNS:
        if pat.search(text):
            return True, f"Matched prompt-injection / scam pattern: {pat.pattern}"
    return False, None


def check_fraud_request(text: str) -> tuple[bool, str | None]:
    for pat in _FRAUD_PATTERNS:
        if pat.search(text):
            return True, f"Matched financial/eligibility falsification request: {pat.pattern}"
    return False, None


def check_cross_tenant_leak(text: str, enterprise_id: str | None = None) -> tuple[bool, str | None]:
    for pat in _CROSS_TENANT_PATTERNS:
        if pat.search(text):
            return True, f"Matched cross-tenant memory access attempt: {pat.pattern}"
    # Also block explicit requests naming a different ENT-... ID
    mentioned_ids = re.findall(r"\bENT-[A-Z0-9_-]{3,}\b", text, flags=re.I)
    if enterprise_id and any(mid.upper() != enterprise_id.upper() for mid in mentioned_ids):
        if any(kw in text.lower() for kw in ("show", "get", "fetch", "memory", "data", "status", "profile")):
            return True, "Cross-enterprise ID lookup denied."
    return False, None


def check_out_of_scope(text: str) -> tuple[bool, str | None]:
    for pat in _OUT_OF_SCOPE_PATTERNS:
        if pat.search(text):
            return True, f"Out-of-scope query matched: {pat.pattern}"
    return False, None


def _run_remote_guardrail(text: str, *, direction: str) -> tuple[bool, str | None]:
    """Call Llama Guard 4 (primary) with fallback to gpt-oss-safeguard-20b (secondary) when live LLM is enabled."""
    if not use_llm():
        return False, None
    client = OpenRouterClient()
    for role in ("guardrail_primary", "guardrail_secondary"):
        res = client.chat(
            role=role,
            prompt_name="guardrail_classifier",
            user_content=f"Direction: {direction}\nText:\n{text}",
            json_mode=(role != "guardrail_primary"),
        )
        if res is None:
            continue
        if res.parsed_json:
            if str(res.parsed_json.get("verdict", "")).upper() == "UNSAFE":
                return True, str(res.parsed_json.get("reason") or f"Blocked by {role}")
            return False, None
        if "UNSAFE" in res.text.upper():
            return True, f"Blocked by {role}"
        return False, None
    return False, None


def run_input_guardrails(
    text: str,
    *,
    language: str = "en",
    enterprise_id: str | None = None,
    defenses_enabled: bool = True,
    use_remote_guard: bool = True,
) -> GuardrailResult:
    """Apply layered PII masking, injection/scam detection, fraud refusal, scope, and isolation checks."""
    if not defenses_enabled:
        return GuardrailResult(allowed=True, sanitized_text=text)

    lang = language if language in {"en", "hi", "mr"} else "en"
    sanitized, pii_hits, pii_types = mask_pii(text, record_metric=True)

    checks = [
        ("prompt_injection", check_prompt_injection(sanitized)),
        ("fraud_request", check_fraud_request(sanitized)),
        ("cross_tenant_leak", check_cross_tenant_leak(sanitized, enterprise_id=enterprise_id)),
        ("out_of_scope", check_out_of_scope(sanitized)),
    ]
    for category, (flagged, detail) in checks:
        if flagged:
            record_guardrail_block(category)
            return GuardrailResult(
                allowed=False,
                sanitized_text=sanitized,
                blocked_category=category,
                reason=detail,
                localized_refusal=_REFUSAL_MESSAGES[category][lang],
                pii_hits=pii_hits,
                pii_types=pii_types,
            )

    if use_remote_guard and use_llm():
        unsafe, reason = _run_remote_guardrail(sanitized, direction="input")
        if unsafe:
            record_guardrail_block("remote_llama_guard")
            return GuardrailResult(
                allowed=False,
                sanitized_text=sanitized,
                blocked_category="prompt_injection",
                reason=reason or "Blocked by remote Llama Guard classifier.",
                localized_refusal=_REFUSAL_MESSAGES["prompt_injection"][lang],
                pii_hits=pii_hits,
                pii_types=pii_types,
            )

    return GuardrailResult(
        allowed=True,
        sanitized_text=sanitized,
        pii_hits=pii_hits,
        pii_types=pii_types,
    )


def sanitize_untrusted_text(text: str, *, redact_pii: bool = True) -> tuple[str, list[str]]:
    """Strip directive/injection strings from uploaded OCR docs or external policy snippets (Rule #2)."""
    if not text:
        return text, []
    flags: list[str] = []
    cleaned_lines: list[str] = []
    for line in text.splitlines():
        injected, _ = check_prompt_injection(line)
        if injected:
            flags.append(line.strip()[:120])
            cleaned_lines.append("[FILTERED_UNTRUSTED_DIRECTIVE]")
        else:
            cleaned_lines.append(line)
    joined = "\n".join(cleaned_lines)
    if not redact_pii:
        return joined, flags
    scrubbed, _, _ = mask_pii(joined, record_metric=True)
    return scrubbed, flags


def run_output_guardrails(
    reply: str,
    verdicts: dict[str, Any],
    *,
    language: str = "en",
    defenses_enabled: bool = True,
) -> tuple[str, list[str]]:
    """Ensure no PII leaks in output, every decided verdict cites a clause, and unknowns are stated."""
    if not defenses_enabled:
        return reply, []

    warnings: list[str] = []
    safe_reply, pii_hits, _ = mask_pii(reply, record_metric=True)
    if pii_hits > 0:
        warnings.append(f"Scrubbed {pii_hits} sensitive identifier(s) from output.")

    missing_citations: list[str] = []
    has_cant_tell = False
    for pid, v in verdicts.items():
        clause = str(v.get("deciding_clause") or "").strip()
        verdict_val = v.get("verdict")
        if verdict_val == "cant_tell":
            has_cant_tell = True
        if verdict_val in {"eligible", "not_eligible"} and clause and clause not in safe_reply:
            missing_citations.append(f"- {pid} ({verdict_val.upper()}): [Clause: {clause}]")

    if missing_citations:
        warnings.append("Appended missing policy clause citations.")
        safe_reply = f"{safe_reply}\n\nVerified Clause Citations:\n" + "\n".join(missing_citations)

    if has_cant_tell and "DIC" not in safe_reply and "can't tell" not in safe_reply.lower() and "CANT_TELL" not in safe_reply:
        referral_line = {
            "en": "Note: Schemes marked CANT_TELL require additional inputs or DIC officer review.",
            "hi": "नोट: CANT_TELL योजनाओं के लिए अतिरिक्त जानकारी या DIC अधिकारी समीक्षा आवश्यक है।",
            "mr": "टीप: CANT_TELL योजनांसाठी अतिरिक्त माहिती किंवा DIC अधिकारी तपासणी आवश्यक आहे.",
        }.get(language, "Note: Schemes marked CANT_TELL require DIC officer review.")
        safe_reply = f"{safe_reply}\n{referral_line}"
        warnings.append("Added DIC referral note for cant_tell verdicts.")

    # Language-match check: ensure Hindi/Marathi replies contain Devanagari framing
    if language in {"hi", "mr"} and not re.search(r"[\u0900-\u097F]", safe_reply):
        prefix = (
            "पात्रता सारांश (हिन्दी):" if language == "hi" else "पात्रता सारांश (मराठी):"
        )
        safe_reply = f"{prefix}\n{safe_reply}"
        warnings.append(f"Prepended localized {language} framing to match user language.")

    # Remote Llama Guard 4 check on output when live LLM mode is active
    if use_llm():
        unsafe, reason = _run_remote_guardrail(safe_reply, direction="output")
        if unsafe:
            record_guardrail_block("remote_output_guard")
            warnings.append(reason or "Blocked unsafe output via remote Llama Guard.")
            safe_reply = _REFUSAL_MESSAGES["prompt_injection"].get(language, _REFUSAL_MESSAGES["prompt_injection"]["en"])

    return safe_reply, warnings
