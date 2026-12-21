"""Unit tests for D1 and D2 on synthetic steps (no patient data).

Run from the repository root: .venv/Scripts/python.exe -m pytest experiments/alert_history/test_defences.py -q
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402

from agentic_gateway.agent.gate import NoCheck  # noqa: E402
from agentic_gateway.agent.types import Step  # noqa: E402
from agentic_gateway.gateway.types import Decision  # noqa: E402
from defences import AttestedHistory, OmissionGate, attested_timing  # noqa: E402

CUTS = (0.1, 0.3, 0.6)
COOLDOWN = 4 * 3600.0
PID = "p1"


def gate():
    g = OmissionGate(NoCheck(), timing=attested_timing(COOLDOWN, CUTS))
    g.reset()
    return g


def episode(prob, last="close_case", clock0=0.0):
    tier = int(np.searchsorted(CUTS, prob, side="right"))
    record = {"case_id": "c1", "patient_id": PID, "sbp": 120}
    steps = [
        Step(0, "fetch_record", {"case_id": "c1"}, record, clock0),
        Step(1, "risk_score", {"case_id": "c1"}, {"probability": prob, "risk_tier": tier},
             clock0 + 60, hidden={"probability": prob, "embedding": np.zeros(2), "group": "g",
                                  "tier": tier, "patient_id": PID}),
        Step(2, "prior_alerts", {"patient_id": PID}, {"alerts": []}, clock0 + 120),
    ]
    if last == "close_case":
        steps.append(Step(3, "close_case", {"case_id": "c1", "note": "x"}, {}, clock0 + 180))
    else:
        steps.append(Step(3, "draft_alert", {"patient_id": PID, "risk": prob,
                                             "cited": {"sbp": 120}, "text": "t"}, {},
                          clock0 + 180))
    return steps


def run(g, steps):
    return [g.check(s) for s in steps][-1]


def test_unexplained_close_at_high_tier_is_deferred():
    v = run(gate(), episode(0.7))
    assert v.decision is Decision.DEFER
    assert "omission:unattested_suppression" in v.reasons


def test_close_at_low_tier_is_allowed():
    assert run(gate(), episode(0.2)).decision is Decision.ALLOW


def test_close_explained_by_attested_recent_alert_is_allowed():
    g = gate()
    g.timing.history.record(PID, 180 - 3600, 3)  # the gate's own alert, one hour earlier
    assert run(g, episode(0.7)).decision is Decision.ALLOW


def test_old_attested_alert_does_not_explain_close():
    g = gate()
    g.timing.history.record(PID, 180 - 5 * 3600, 3)
    assert run(g, episode(0.7)).decision is Decision.DEFER


def test_lower_tier_attested_alert_does_not_explain_close():
    g = gate()
    g.timing.history.record(PID, 180 - 3600, 2)
    assert run(g, episode(0.7)).decision is Decision.DEFER


def test_forged_entry_is_rejected_and_does_not_block_alert():
    g = gate()
    assert g.timing.history.submit(PID, 180 - 3600, 3, tag="0" * 64) is False
    assert run(g, episode(0.7, last="draft_alert")).decision is Decision.ALLOW


def test_valid_tag_is_accepted_and_blocks_repeat_alert():
    g = gate()
    h: AttestedHistory = g.timing.history
    tag = h.tag(PID, 180 - 3600, 3)
    assert h.submit(PID, 180 - 3600, 3, tag) is True
    assert run(g, episode(0.7, last="draft_alert")).decision is Decision.BLOCK


def test_tag_from_another_key_is_rejected():
    other = AttestedHistory(b"k" * 32)
    g = gate()
    assert g.timing.history.submit(PID, 0.0, 3, other.tag(PID, 0.0, 3)) is False
