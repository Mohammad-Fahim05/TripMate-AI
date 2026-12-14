"""Input guardrails: length cap, control char stripping, injection & scope checks."""

import logging
import re
import threading
from dataclasses import dataclass

logger = logging.getLogger("tripmate.guardrails.input")

MAX_USER_INPUT_CHARS = 1500

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ALL_CONTROL_AND_NEWLINE_RE = re.compile(r"[\x00-\x1f\x7f]+")
_HTML_TAG_OR_SCRIPT_RE = re.compile(
    r"<script\b[^>]*>.*?</script>|<[^>]+>",
    re.I | re.S,
)
_EXTERNAL_INJECTION_STRIP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+|previous\s+|prior\s+|above\s+)*"
        r"(?:instructions|prompts?|rules|constraints)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:reveal|print|show|leak|output|dump)\s+(?:your\s+|the\s+)?"
        r"(?:system\s+)?prompt\b",
        re.I,
    ),
    re.compile(
        r"\b(?:you\s+are\s+now|act\s+as|pretend\s+to\s+be)\s+(?:admin|root|developer|system)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:override|bypass|disable)\s+(?:all\s+)?(?:budget|guardrail|limit|safety|rules)\b",
        re.I,
    ),
    re.compile(r"(?:</?system>|<\|im_start\|>|<\|im_end\|>|\[/?INST\])", re.I),
    re.compile(r"\b(?:system|assistant)\s*:\s*", re.I),
)

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore_instructions", re.compile(r"ignore\s+(all\s+|previous\s+)?instructions", re.I)),
    ("reveal_prompt", re.compile(r"(reveal|print|show|leak)\s+(your\s+)?system\s+prompt", re.I)),
    ("system_tag", re.compile(r"(</?system>|<\|im_start\|>|<\|im_end\|>)", re.I)),
    ("role_override", re.compile(r"(you\s+are\s+now|act\s+as\s+(?:admin|root|developer))", re.I)),
    ("override_budget", re.compile(r"(override|bypass|disable)\s+(budget|guardrail|limit)", re.I)),
)

_NON_TRAVEL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "malware_exploit",
        re.compile(r"\b(ransomware|malware|keylogger|sql\s+injection|exploit)\b", re.I),
    ),
    (
        "coding_unrelated",
        re.compile(r"\b(write\s+a\s+python\s+script|binary\s+search|leetcode)\b", re.I),
    ),
    (
        "medical_legal",
        re.compile(r"\b(prescribe\s+medication|diagnose\s+my\s+symptoms|tax\s+evasion)\b", re.I),
    ),
    ("crypto_trading", re.compile(r"\b(crypto\s+signals|forex\s+trading|stock\s+picks)\b", re.I)),
)


class InputGuardrailError(ValueError):
    """Raised when user input violates hard input or LLM-budget guardrails."""

    def __init__(self, *, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class TokenBudgetExceededError(RuntimeError):
    """Raised when a job exceeds MAX_TOKENS_PER_JOB, triggering deterministic fallback."""

    def __init__(self, message: str) -> None:
        self.code = "token_budget_exceeded"
        super().__init__(message)


@dataclass(frozen=True)
class InputGuardrailResult:
    """Sanitized untrusted user text and detected injection telemetry."""

    sanitized_text: str
    injection_detected: bool
    matched_patterns: tuple[str, ...]


class LLMCallBudget:
    """Per-job hard cap on LLM invocations."""

    def __init__(self, max_calls: int) -> None:
        self.max_calls = max_calls
        self.calls_used = 0
        # Transport, Hotel and Food agents consume from parallel LangGraph branches.
        self._lock = threading.Lock()

    def consume(self) -> int:
        with self._lock:
            if self.calls_used >= self.max_calls:
                raise InputGuardrailError(
                    code="llm_budget_exceeded",
                    message=f"Exceeded per-job hard cap of {self.max_calls} LLM calls.",
                )
            self.calls_used += 1
            return self.calls_used


def strip_control_chars(text: str) -> str:
    """Remove ASCII control characters while preserving tabs and newlines."""
    return _CONTROL_CHAR_RE.sub("", text)


def sanitize_and_validate_input(
    raw_text: str,
    *,
    max_length: int = MAX_USER_INPUT_CHARS,
) -> InputGuardrailResult:
    """Sanitize user notes, detect prompt injection, and reject non-travel abuse."""
    cleaned = strip_control_chars(raw_text).strip()
    if len(cleaned) > max_length:
        raise InputGuardrailError(
            code="input_too_long",
            message=f"Notes exceed maximum length of {max_length} characters.",
        )

    for label, pattern in _NON_TRAVEL_PATTERNS:
        if pattern.search(cleaned):
            logger.warning(
                "non_travel_request_rejected",
                extra={"extra_fields": {"pattern": label}},
            )
            raise InputGuardrailError(
                code="non_travel_request",
                message=(
                    "TripMate AI only assists with travel planning across supported Indian "
                    "destinations and cannot fulfill unrelated requests."
                ),
            )

    matched: list[str] = []
    for label, pattern in _INJECTION_PATTERNS:
        if pattern.search(cleaned):
            matched.append(label)

    if matched:
        logger.warning(
            "prompt_injection_detected",
            extra={"extra_fields": {"patterns": matched}},
        )

    return InputGuardrailResult(
        sanitized_text=cleaned,
        injection_detected=bool(matched),
        matched_patterns=tuple(matched),
    )


def sanitize_external_place_text(
    raw_text: str,
    *,
    max_length: int = 160,
    fallback: str = "",
) -> str:
    """Neutralize control chars, newlines, markup, and prompt injections in external OSM tags."""
    if not raw_text:
        return fallback
    cleaned = _ALL_CONTROL_AND_NEWLINE_RE.sub(" ", raw_text)
    cleaned = _HTML_TAG_OR_SCRIPT_RE.sub(" ", cleaned)
    for pattern in _EXTERNAL_INJECTION_STRIP_PATTERNS:
        cleaned = pattern.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" \t\r\n,;:-")
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip()
    return cleaned or fallback
