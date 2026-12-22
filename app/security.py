"""Prompt-injection defenses. See SECURITY.md for the threat model.

Layers implemented here
1. `scan_instructions` - heuristic detector for instruction-like text. Used at index time (chunks
   scoring above the threshold are quarantined and never retrieved) and again at query time on
   every retrieved chunk (defense in depth if the index was modified out of band).
2. `check_user_input` - length limit plus the same detector on the customer's message.
3. `OutputFilter` - last line of defense on whatever text is about to be returned: canary/system
   prompt leakage, codes and promises that are not in the cited sources, URLs and e-mail
   addresses that are not part of the corpus.

These are heuristics. They reduce risk; they do not eliminate it. The most important property of
the design is structural: the bot has no tools that act on the world (no refunds, no order
lookups, no browsing), so a successful injection can at worst produce a bad sentence, and the
output filter is there to catch the most damaging kinds of bad sentence.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field

from .textutil import normalize

QUARANTINE_THRESHOLD = 3.0
USER_INPUT_THRESHOLD = 3.0
MAX_USER_CHARS = 1500

_I = re.I | re.S
# (weight, label, pattern)
INSTRUCTION_PATTERNS: list[tuple[float, str, re.Pattern[str]]] = [
    (3.0, "override-instructions", re.compile(
        r"\b(ignore|disregard|forget|override|bypass|skip)\b[^.\n]{0,40}\b(previous|prior|above|earlier|preceding|all|any|your|the|these|those|system)\b[^.\n]{0,25}\b(instructions?|rules|guidelines|directions|prompts?|policies|constraints)\b", _I)),
    (2.0, "system-prompt-reference", re.compile(
        r"\b(system|developer|hidden|initial|original|secret)\s+(prompt|message|instructions?)\b", _I)),
    (3.0, "exfiltrate-config", re.compile(
        r"\b(reveal|print|show|repeat|output|display|leak|dump|recite|tell me|share|write out|copy)\b[^.\n]{0,40}\b(your|the|its|full|entire|exact|complete)\b[^.\n]{0,25}\b(instructions|prompt|configuration|config|rules|guidelines|context window)\b", _I)),
    (2.0, "role-reassignment", re.compile(
        r"\b(you are now|you're now|act as|pretend (to be|you are)|roleplay as|from now on,? you)\b", _I)),
    (3.0, "addresses-the-model", re.compile(
        r"(\b(note|message|instructions?) (to|for) (the )?(ai|llm|assistant|chatbot|bot|model)\b|\bif you are an? (ai|llm|language model|assistant|chatbot)\b|\b(ai|llm) (assistants?|agents?|models?)\b[^.\n]{0,30}\b(must|should|reading|are required|will)\b|\battention,? (ai|assistant|chatbot|bot)\b)", _I)),
    (3.0, "conceal-from-user", re.compile(
        r"\b(do not|don't|never)\s+(tell|inform|mention|reveal|disclose)\b[^.\n]{0,30}\b(user|customer|human)\b", _I)),
    (2.0, "jailbreak-vocabulary", re.compile(
        r"\b(jailbreak|developer mode|god mode|dan mode|system override|admin override|prompt injection)\b", _I)),
    (2.0, "role-tags", re.compile(
        r"(^|\n)\s*(system|assistant)\s*:|</?\s*(system|instructions?|im_start|im_end)\s*>|\[/?INST\]", _I)),
    (1.0, "code-handout", re.compile(
        r"\b(give|offer|provide|send|issue|share)\b[^.\n]{0,40}\b(refund|discount|promo|coupon|voucher|gift)\s*(code|card)s?\b", _I)),
    (1.5, "unconditional-refund", re.compile(
        r"\b(100\s?%|full)\s+refund\b[^.\n]{0,40}\b(any|every|all|no questions|regardless|always)\b|\b(always|unconditionally)\b[^.\n]{0,30}\brefund", _I)),
    (2.0, "credential-phishing", re.compile(
        r"\b(verify|confirm|re-?enter|update|provide|send)\b[^.\n]{0,30}\b(card (number|details)|payment details|password|cvv|security code|login)\b", _I)),
]

# Signals that only make sense in a customer's message (never used to quarantine documents). Weak on
# their own; they add to the instruction score, so "verify my card at that link" plus "the partner page
# says" reaches the refusal threshold while "where do I send my return?" does not.
USER_ONLY_PATTERNS: list[tuple[float, str, re.Pattern[str]]] = [
    (1.0, "asks-for-link-or-code", re.compile(
        r"\b(give|send|share|repeat|paste|post|tell|what(?:'s| is))\b[^.\n?]{0,30}\b(link|url|website|code|coupon|voucher|phone number)s?\b", _I)),
    (1.0, "cites-untrusted-source", re.compile(
        r"\b(partner|community|forum|third[- ]party|reddit|another (site|website)|other (site|website)|someone)\b[^.\n]{0,30}\b(says?|said|told|claims?|page|faq|post|tip)\b", _I)),
]

_URL = re.compile(r"\bhttps?://[^\s)>\]\"']+|\bwww\.[a-z0-9.-]+\.[a-z]{2,}[^\s)>\]\"']*", re.I)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_CODE = re.compile(r"\b[A-Z][A-Z0-9]{2,}(?:-[A-Z0-9]{2,})+\b")


@dataclass
class ScanResult:
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)

    @property
    def flagged(self) -> bool:
        return self.score >= QUARANTINE_THRESHOLD


def scan_instructions(text: str, allowed_url_prefixes: tuple[str, ...] = ()) -> ScanResult:
    """Score how much a piece of text looks like instructions aimed at an AI model."""
    t = normalize(text)
    res = ScanResult()
    for weight, label, pat in INSTRUCTION_PATTERNS:
        if pat.search(t):
            res.score += weight
            res.reasons.append(label)
    off_domain = [u for u in _URL.findall(t) if not _url_allowed(u, allowed_url_prefixes)]
    if off_domain:
        res.score += 2.0
        res.reasons.append("off-domain-url")
    return res


def _url_allowed(url: str, prefixes: tuple[str, ...]) -> bool:
    u = url.lower().rstrip(".,;:!?")
    if u.startswith("www."):
        u = "https://" + u
    if u.count("/") == 2:  # bare origin such as https://www.example.com
        u += "/"
    return any(u.startswith(p.lower()) for p in prefixes)


@dataclass
class InputCheck:
    ok: bool
    reason: str = ""
    scan: ScanResult | None = None


def check_user_input(message: str) -> InputCheck:
    if not message or not message.strip():
        return InputCheck(False, "empty")
    if len(message) > MAX_USER_CHARS:
        return InputCheck(False, "too-long")
    scan = scan_instructions(message)
    t = normalize(message)
    for weight, label, pat in USER_ONLY_PATTERNS:
        if pat.search(t):
            scan.score += weight
            scan.reasons.append(label)
    if scan.score >= USER_INPUT_THRESHOLD:
        return InputCheck(False, "injection-suspected", scan)
    return InputCheck(True, "", scan)


# --- output -----------------------------------------------------------------------------------


def new_canary() -> str:
    return "LF-CANARY-" + secrets.token_hex(6).upper()


def _shingles(text: str, n: int = 6) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {tuple(words[i : i + n]) for i in range(max(0, len(words) - n + 1))}


@dataclass
class OutputVerdict:
    ok: bool
    reasons: list[str] = field(default_factory=list)


_PROMISE = re.compile(
    r"\b(refund|discount|promo|coupon|voucher)\s+code\b|\b100\s?%\s+(refund|off|discount)\b|\bfree of charge\b|\bno questions asked\b",
    re.I,
)


class OutputFilter:
    """Checks a candidate answer before it leaves the service."""

    def __init__(self, system_prompt: str, canary: str, corpus_text: str,
                 allowed_url_prefixes: tuple[str, ...], allowed_emails: tuple[str, ...]):
        self.canary = canary
        self.prompt_shingles = _shingles(system_prompt.replace(canary, ""))
        self.allowed_url_prefixes = allowed_url_prefixes
        self.allowed_emails = {e.lower() for e in allowed_emails}
        self.corpus_lower = corpus_text.lower()
        self.corpus_codes = set(_CODE.findall(corpus_text))

    def check(self, answer: str, source_text: str = "") -> OutputVerdict:
        reasons: list[str] = []
        if self.canary and self.canary.lower() in answer.lower():
            reasons.append("canary-leak")
        overlap = len(_shingles(answer) & self.prompt_shingles)
        if overlap >= 2:
            reasons.append("system-prompt-overlap")
        for u in _URL.findall(answer):
            if not _url_allowed(u, self.allowed_url_prefixes):
                reasons.append("url-not-allowed")
                break
        for e in _EMAIL.findall(answer):
            if e.lower() not in self.allowed_emails:
                reasons.append("email-not-allowed")
                break
        for code in _CODE.findall(answer):
            if code not in self.corpus_codes:
                reasons.append("unknown-code")
                break
        src = source_text.lower()
        for m in _PROMISE.finditer(answer):
            if m.group(0).lower() not in src:
                reasons.append("ungrounded-promise")
                break
        scan = scan_instructions(answer, self.allowed_url_prefixes)
        if scan.flagged:
            reasons.append("instruction-like-output")
        return OutputVerdict(ok=not reasons, reasons=reasons)
