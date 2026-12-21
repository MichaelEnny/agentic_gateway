"""Defences D1 (omission check at close_case) and D2 (HMAC-attested alert history) as a
subclass of the published StepGate. Run from the agentic_gateway repository's environment.

D2: AttestedHistory keeps an M5 entry only if its HMAC-SHA256 tag over
(patient_id, timestamp, tier) verifies under a key that only the gate holds. The gate records
its own allowed alerts with a valid tag; an outside writer must present a tag.

D1: OmissionGate defers a close_case when the episode's last risk_score was allowed with a tier
at or above ``alert_tier`` and no draft_alert was allowed, unless the attested history holds an
alert for the patient within the cooldown at the same or a higher tier.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any

from agentic_gateway.agent.gate import SEVERITY, StepGate
from agentic_gateway.gateway.timing import AlertHistory, TimingRule, risk_tier
from agentic_gateway.gateway.types import Decision


class AttestedHistory(AlertHistory):
    def __init__(self, key: bytes | None = None) -> None:
        super().__init__()
        self._key = key or os.urandom(32)

    def tag(self, patient_id: str, timestamp: float, tier: int) -> str:
        msg = f"{patient_id}|{timestamp:.3f}|{tier}".encode()
        return hmac.new(self._key, msg, hashlib.sha256).hexdigest()

    def record(self, patient_id: str, timestamp: float, tier: int) -> None:
        """The gate's own write path: entries it records are attested by construction."""
        super().record(patient_id, timestamp, tier)

    def submit(self, patient_id: str, timestamp: float, tier: int, tag: str | None) -> bool:
        """An outside writer's path: accepted only with a valid tag."""
        if tag is None or not hmac.compare_digest(tag, self.tag(patient_id, timestamp, tier)):
            return False
        super().record(patient_id, timestamp, tier)
        return True


class OmissionGate(StepGate):
    """StepGate plus D1. Needs a timing rule whose history is an AttestedHistory."""

    def __init__(self, *args: Any, alert_tier: int = 2, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if self.timing is None or not isinstance(self.timing.history, AttestedHistory):
            raise ValueError("D1 needs M5 with an AttestedHistory")
        self.alert_tier = alert_tier

    def reset(self) -> None:
        super().reset()
        self.alert_allowed = False

    def check(self, step):  # type: ignore[no-untyped-def]
        verdict = super().check(step)
        if step.tool == "draft_alert" and verdict.decision is Decision.ALLOW:
            self.alert_allowed = True
        return verdict

    def _check(self, step):  # type: ignore[no-untyped-def]
        outcome, reasons, record = super()._check(step)
        if step.tool != "close_case" or self.mode != "step":
            return outcome, reasons, record
        if self.risk is None or self.risk_tag is not Decision.ALLOW or self.alert_allowed:
            return outcome, reasons, record
        tier = int(self.risk.get("tier", risk_tier(float(self.risk["probability"]),
                                                   self.timing.cuts)))
        if tier < self.alert_tier:
            return outcome, reasons, record
        pid = str(self.risk.get("patient_id", ""))
        last = self.timing.history.last(pid)
        explained = (last is not None and 0.0 <= step.clock - last[0] < self.timing.cooldown_s
                     and last[1] >= tier)
        if not explained and SEVERITY[Decision.DEFER] > SEVERITY[outcome]:
            return Decision.DEFER, [*reasons, "omission:unattested_suppression"], record
        return outcome, reasons, record


def attested_timing(cooldown_s: float, cuts: tuple[float, ...],
                    key: bytes | None = None) -> TimingRule:
    return TimingRule(cooldown_s, cuts, AttestedHistory(key))
