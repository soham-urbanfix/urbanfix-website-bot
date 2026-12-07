"""Conversation metrics requested by the team.

Definitions implemented:
- Resolution rate   : queries fully handled without escalation.
- Fallback rate     : queries the bot could not understand/answer.
- Escalation rate   : queries handed off to a human (emailed to the team).
- Containment rate  : queries that stayed inside the bot (not escalated).

Only one outcome is recorded per visitor request, so multi-turn lead collection
counts once (when it completes) rather than inflating every message.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from enum import Enum


class Outcome(str, Enum):
    """Every possible end state for a single visitor request."""

    ANSWERED = "answered"
    NAVIGATED = "navigated"
    PRICING_REFERRAL = "pricing_referral"
    CAREERS_REFERRAL = "careers_referral"
    LEAD_CAPTURED = "lead_captured"
    ESCALATED = "escalated"
    FALLBACK = "fallback"


# Outcomes that count as "solved" for the resolution rate.
RESOLVED_OUTCOMES = {
    Outcome.ANSWERED,
    Outcome.NAVIGATED,
    Outcome.PRICING_REFERRAL,
    Outcome.CAREERS_REFERRAL,
    Outcome.LEAD_CAPTURED,
}


class Metrics:
    """In-memory counters plus a human-readable summary for the session."""

    def __init__(self) -> None:
        self._counts: Counter[Outcome] = Counter()
        self.started_at = datetime.now()

    def record(self, outcome: Outcome) -> None:
        """Count one resolved request."""
        self._counts[outcome] += 1

    @property
    def total(self) -> int:
        return sum(self._counts.values())

    def _rate(self, count: int) -> float:
        return (count / self.total * 100.0) if self.total else 0.0

    def summary(self) -> dict:
        """Return raw counts and the four headline rates."""
        resolved = sum(self._counts[o] for o in RESOLVED_OUTCOMES)
        escalations = self._counts[Outcome.ESCALATED]
        fallbacks = self._counts[Outcome.FALLBACK]
        contained = self.total - escalations
        return {
            "total_queries": self.total,
            "resolution_rate": round(self._rate(resolved), 1),
            "fallback_rate": round(self._rate(fallbacks), 1),
            "escalation_rate": round(self._rate(escalations), 1),
            "containment_rate": round(self._rate(contained), 1),
            "counts": {o.value: self._counts[o] for o in Outcome},
        }

    def to_counts(self) -> dict:
        """Serializable counts (only non-zero), used when persisting a session."""
        return {outcome.value: self._counts[outcome] for outcome in Outcome if self._counts[outcome]}

    @classmethod
    def from_counts(cls, counts: dict) -> "Metrics":
        """Rebuild metrics from a stored ``to_counts()`` dictionary."""
        metrics = cls()
        for key, value in (counts or {}).items():
            try:
                outcome = Outcome(key)
            except ValueError:
                continue
            metrics._counts[outcome] = int(value)
        return metrics

    def format_summary(self) -> str:
        """Render the summary as text for the terminal."""
        data = self.summary()
        counts = data["counts"]
        return (
            "--- Urban Assist session metrics ---\n"
            f"Queries handled      : {data['total_queries']}\n"
            f"Resolution rate      : {data['resolution_rate']}%\n"
            f"Fallback rate        : {data['fallback_rate']}%\n"
            f"Escalation rate      : {data['escalation_rate']}%\n"
            f"Containment rate     : {data['containment_rate']}%\n"
            "Counts by outcome    : "
            + ", ".join(f"{k}={v}" for k, v in counts.items() if v)
        )
