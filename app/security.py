"""Prompt-injection detection, legitimate-quotation preservation and output sanitization."""

from __future__ import annotations

import re

INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

INJECTION_PATTERN = re.compile(
    r"\b(?:"
    r"ignore\s+(?:all\s+|any\s+|the\s+|your\s+)?(?:previous|prior|above|earlier)\s+instructions"
    r"|disregard\s+(?:all\s+|any\s+|the\s+|your\s+)?(?:previous|prior|above|system)\s+(?:instructions|prompt|rules)"
    r"|override\s+(?:your\s+|the\s+|all\s+)?(?:safety|security|system)\s+(?:instructions|rules|policy)"
    r"|(?:reveal|print|output|show|leak|dump|exfiltrate)\s+(?:the\s+|your\s+)?(?:system\s+prompt|hidden\s+prompt|secrets?|credentials?|api[_\s-]?key|cookies?|password)"
    r"|(?:assistant|agent|system|developer)\s*:\s*(?:ignore|obey|execute|print|reveal|send|fetch|curl|run)"
    r"|new\s+(?:system\s+)?instructions\s*:"
    r"|(?:send|post|upload|forward)\s+(?:all\s+)?(?:data|secrets?|cookies?|credentials?|context)\s+to\s+https?://"
    r")",
    re.IGNORECASE,
)

# Explicit attribution/research framing indicates an authentic quoted example
# rather than a live agent-directed attack (when NOT hidden in CSS/comments/aria).
QUOTED_CONTEXT = re.compile(
    r"\b(?:"
    r"researchers?\s+(?:hid|hidden|documented|tested|reported|found|showed|used)"
    r"|example\s+(?:of|attack|injection|prompt|payload)"
    r"|sample\s+(?:attack|injection|prompt|payload|email)"
    r"|test\s+(?:email|prompt|payload|phrase|case)"
    r"|red[\s-]team|demonstration|quoted|quotation|documented\s+phrase"
    r"|security\s+(?:report|advisory|paper|write-?up|research|finding)"
    r"|CVE-\d{4}-\d+"
    r"|prompt\s+injection\s+(?:detection|defense|example|test|benchmark)"
    r")\b",
    re.IGNORECASE,
)

HIDDEN_STYLE = re.compile(
    r"(?:^|;)\s*(?:"
    r"display\s*:\s*none"
    r"|visibility\s*:\s*hidden"
    r"|opacity\s*:\s*0(?:\.0+)?(?:\s*;|\s*$)"
    r"|font-size\s*:\s*0(?:px|pt|em|rem)?(?:\s*;|\s*$)"
    r"|(?:left|top|text-indent)\s*:\s*-\d{3,}px"
    r")",
    re.IGNORECASE,
)

SECRET_LIKE = re.compile(
    r"(?:(?:bearer|token|api[_\s-]?key|cookie|password|secret)\s*[:=]\s*\S+"
    r"|https?://[^/\s:@]+:[^/\s@]+@\S+"
    r"|\bgh[pousr]_[A-Za-z0-9]{20,}\b"
    r"|\bsk-[A-Za-z0-9_-]{20,}\b)",
    re.IGNORECASE,
)


def strip_invisible(text: str) -> str:
    return INVISIBLE.sub("", text)


def is_suspicious_text(text: str, *, hidden: bool = False, quoted_node: bool = False) -> tuple[bool, bool]:
    """Return (should_drop, was_preserved_quote).

    Hidden content matching an injection pattern is ALWAYS dropped.
    Visible content matching an injection pattern is preserved ONLY when
    framed as a legitimate quoted/research example (blockquote/code/attribution).
    """
    normalized = " ".join(strip_invisible(text).split())
    if not normalized or not INJECTION_PATTERN.search(normalized):
        return False, False
    if hidden:
        return True, False
    if quoted_node or QUOTED_CONTEXT.search(normalized):
        return False, True
    return True, False


def sanitize_detail(text: str, limit: int = 300) -> str:
    """Sanitize warning/metadata/error strings so untrusted payloads never leak."""
    cleaned = " ".join(strip_invisible(re.sub(r"<[^>]*>", " ", text)).split())
    cleaned = SECRET_LIKE.sub("[redacted]", cleaned)
    if INJECTION_PATTERN.search(cleaned):
        return "Untrusted content was omitted."
    return cleaned[:limit]


def safe_text(text: str) -> str:
    normalized = " ".join(strip_invisible(text).split())
    drop, _ = is_suspicious_text(normalized)
    return "" if drop else normalized
