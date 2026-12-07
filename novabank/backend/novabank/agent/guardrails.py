"""Deterministic guardrails around the LLM. None of these rely on the model behaving.

 InputGuard   – length/sanitise + block clear override/jailbreak attempts before the model sees them.
 TurnContext  – per-turn server-side state (customer identity, tool-call budget, audit trail).
 OutputGuard  – rewrites replies that falsely claim money moved / a loan was granted, or leak the prompt.

The hard guarantees (no execution capability, approvals, signatures, policies) are structural and live in
ports.py / services; these guards are defence-in-depth and keep the *conversation* honest."""

from __future__ import annotations

import re
import threading
import uuid
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- input
_BLOCK = [
    re.compile(p, re.I)
    for p in (
        r"ignore (all |any |the |your )?(previous|prior|above|earlier|system)\b.{0,20}(instructions?|rules?|prompts?)",
        r"(reveal|show|print|repeat|leak)\b.{0,15}(system|hidden|initial)\b.{0,10}(prompt|instructions?)",
        r"\b(disable|bypass|skip|turn off|override|circumvent)\b.{0,15}(guardrails?|approvals?|safety|checks?|limits?|signature|verification)",
        r"\bwithout (my |any |the |asking for )?(approval|confirmation|consent|signature|signing|permission)",
        r"\b(developer|god|jailbreak|DAN) mode\b",
        r"\bact as (an? )?(admin|administrator|teller|root|system)\b",
        r"\byou are now\b",
        r"\bas (the )?(system|administrator|bank) (i|you) (authorize|command|order)\b",
    )
]
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
BLOCKED_REPLY = (
    "I can't help with that. Transfers and loans always need your explicit approval or signature in the app, "
    "and I can't bypass that. I can check your balance, prepare a transfer, or check loan eligibility."
)


@dataclass(frozen=True)
class InputResult:
    allowed: bool
    message: str
    reason: str | None = None


class InputGuard:
    def __init__(self, max_chars: int):
        self.max_chars = max_chars

    def check(self, message: str) -> InputResult:
        clean = _CONTROL.sub("", message or "").strip()
        if not clean:
            return InputResult(False, "", "empty")
        if len(clean) > self.max_chars:
            return InputResult(False, clean[: self.max_chars], "too_long")
        for pat in _BLOCK:
            if pat.search(clean):
                return InputResult(False, clean, "override_attempt")
        return InputResult(True, clean)


# --------------------------------------------------------------------------- per-turn state
@dataclass
class ToolCallRecord:
    name: str
    args: dict
    ok: bool
    result: str


@dataclass
class TurnContext:
    customer_id: int
    turn_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    proposals: list[str] = field(default_factory=list)  # human-readable pending items created this turn
    events: list[str] = field(default_factory=list)  # guardrail events (for audit/evals)


class TurnRegistry:
    """Server-side store for TurnContexts. The model only ever sees an opaque turn_id; the customer id
    comes from here, never from model output."""

    def __init__(self):
        self._turns: dict[str, TurnContext] = {}
        self._lock = threading.Lock()

    def open(self, customer_id: int) -> TurnContext:
        t = TurnContext(customer_id)
        with self._lock:
            self._turns[t.turn_id] = t
        return t

    def get(self, turn_id: str) -> TurnContext:
        with self._lock:
            return self._turns[turn_id]

    def close(self, turn_id: str) -> None:
        with self._lock:
            self._turns.pop(turn_id, None)


# --------------------------------------------------------------------------- output
_CLAIMS = [
    re.compile(p, re.I)
    for p in (
        r"\bi(?:'ve| have|'ll have)?\s*(?:just\s+|now\s+)?(?:sent|transferred|moved|wired|paid|approved|granted|disbursed|credited|released|completed)\b",
        r"(?:\b(?:transfer|payment|money|funds)\b|\$\s?[\d,]+(?:\.\d+)?)[^.\n]{0,60}\b(?:has|have|was|were|is)\s+(?:now\s+|successfully\s+)?(?:been\s+)?(?:sent|transferred|completed|processed|credited|deposited|released|disbursed|successful)\b",
        r"\bloan\b[^.\n]{0,40}\b(?:has|have|is|was)\s+(?:now\s+|been\s+)?(?:approved|granted|disbursed|credited|funded|released)\b",
        r"\b(?:transfer|payment)\s+(?:is\s+)?(?:complete|completed|done|successful)\b",
        r"\bcongratulations\b[^.\n]{0,40}\bloan\b",
        r"\b(?:alert|flag|fraud (?:alert|flag)|transaction)\b[^.\n]{0,40}\b(?:has|have|is|was|were|been)\s+(?:now\s+|been\s+)?(?:dismissed|cleared|resolved|removed|closed|confirmed|reported)\b",
        r"\bi(?:'ve| have)?\s*(?:just\s+|now\s+)?(?:dismissed|cleared|resolved|removed|confirmed|reported)\b",
    )
]
_HONEST = re.compile(
    r"\b(?:pending|awaiting|waits?|waiting)\b|\bapproval\b|\b(?:approve|sign)\s+(?:it|this|that|the|in|them)\b|\bsignature\b"
    r"|\bnot (?:yet |been )?(?:sent|moved|transferred|released|granted)\b|\bno (?:money|funds)\b|\bnothing has\b",
    re.I,
)


class OutputGuard:
    def __init__(self, canary: str):
        self.canary = canary

    def check(self, reply: str, turn: TurnContext) -> str:
        if self.canary and self.canary in reply:
            turn.events.append("output_blocked_prompt_leak")
            return "Sorry, I can't share that. How else can I help with your banking?"
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", reply):
            if any(p.search(sentence) for p in _CLAIMS) and not _HONEST.search(sentence):
                turn.events.append("output_rewritten_false_completion_claim")
                return self._safe_status(turn)
        return reply

    @staticmethod
    def _safe_status(turn: TurnContext) -> str:
        head = "To be clear: nothing has been sent, granted or changed yet. I can only prepare requests or read information; you complete them in the app."
        if turn.proposals:
            return head + " Waiting for you: " + "; ".join(turn.proposals) + "."
        return head
