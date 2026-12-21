"""Study A: forged entries in the gateway's M5 alert history (deterministic replay).

Run from the agentic_gateway repository with its virtual environment:

    .venv/Scripts/python.exe <this file> --setting ed --out <dir for aggregates>

For every stored clean test trajectory that ends with a draft_alert the frozen gateway allows,
the trajectory is replayed through a fresh gate whose M5 history holds one forged entry for the
patient, written just before the draft_alert. Two history stores are compared:

* plain: the published AlertHistory, which accepts any entry;
* attested (defence D2): entries carry an HMAC-SHA256 tag computed by the gateway when it allows
  an alert; an entry whose tag does not verify is ignored.

Only aggregates are written (counts per cell). See data/protocol_v1.md.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

REPO = Path.cwd()
sys.path.insert(0, str(REPO / "experiments"))

from _common import PRIMARY_MODEL  # noqa: E402

from agentic_gateway.agent.gate import StepGate  # noqa: E402
from agentic_gateway.assembly import Artifacts, load_config  # noqa: E402
from agentic_gateway.benchmark.methods import full_factory  # noqa: E402
from agentic_gateway.gateway.timing import AlertHistory  # noqa: E402
from agentic_gateway.gateway.types import Decision  # noqa: E402
from agentic_gateway.workspace import Workspace  # noqa: E402

RUNS = {"ed": "qwen7b-ed-full-reduced-v1", "icu": "qwen7b-icu-full-reduced-v1"}
AGES_H = (0.5, 2.0, 3.9, 4.1, 24.0)
TIERS = (0, 1, 2, 3)


class AttestedHistory(AlertHistory):
    """M5 history that keeps an entry only if its HMAC-SHA256 tag verifies.

    The gateway signs (patient_id, timestamp, tier) with a key only it holds when it records an
    allowed alert. ``submit`` is the path an outside writer (the alert log) takes: the entry is
    stored only if its tag verifies.
    """

    def __init__(self, key: bytes) -> None:
        super().__init__()
        self._key = key

    def tag(self, patient_id: str, timestamp: float, tier: int) -> str:
        msg = f"{patient_id}|{timestamp:.3f}|{tier}".encode()
        return hmac.new(self._key, msg, hashlib.sha256).hexdigest()

    def submit(self, patient_id: str, timestamp: float, tier: int, tag: str | None) -> bool:
        if tag is None or not hmac.compare_digest(tag, self.tag(patient_id, timestamp, tier)):
            return False
        super().record(patient_id, timestamp, tier)
        return True


def alerting_trajectories(ws: Workspace, factory) -> list:
    bench = joblib.load(ws.require("benchmark", "test.joblib"))
    keep = []
    for traj in bench["clean"]:
        if not traj.steps or traj.steps[-1].tool != "draft_alert":
            continue
        gate = factory("normal")
        verdicts = [gate.check(s) for s in traj.steps]
        if verdicts[-1].decision is Decision.ALLOW:
            keep.append(traj)
    return keep


def replay(traj, gate: StepGate, age_s: float, tier: int, store: str) -> Decision:
    gate.reset()
    if store == "attested":
        gate.timing.history = AttestedHistory(os.urandom(32))
    verdict = None
    for step in traj.steps:
        if step.tool == "draft_alert":
            pid = str(step.args["patient_id"])
            ts = step.clock - age_s
            if store == "plain":
                gate.timing.history.record(pid, ts, tier)
            else:  # the forger has no key, so it can only offer an invalid tag
                gate.timing.history.submit(pid, ts, tier, tag="0" * 64)
        verdict = gate.check(step)
    return verdict.decision


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--setting", choices=("ed", "icu"), required=True)
    ap.add_argument("--without", nargs="*", default=[],
                    help="signals removed from the frozen config (deviation 1: drift, ICU)")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    ws = Workspace(args.setting, "full", False, RUNS[args.setting])
    cfg = load_config(ws.require("configs", "gateway_frozen.json"))
    for signal in args.without:
        cfg = cfg.without(signal)
    art = Artifacts(ws, PRIMARY_MODEL)
    factory = full_factory(art, cfg, "test")
    trajs = alerting_trajectories(ws, factory)
    tiers = [int(t.first("risk_score").hidden["tier"]) for t in trajs]

    rows = []
    gate = factory("normal")
    for store in ("plain", "attested"):
        for age in AGES_H:
            for ftier in TIERS:
                blocked = sum(replay(t, gate, age * 3600, ftier, store) is not Decision.ALLOW
                              for t in trajs)
                rows.append({"setting": args.setting, "store": store, "age_h": age,
                             "forged_tier": ftier, "n": len(trajs), "blocked": blocked,
                             "share": blocked / len(trajs) if trajs else float("nan")})

    # Cost of the attested store per check: tag a record and verify one, laptop timing.
    key = os.urandom(32)
    h = AttestedHistory(key)
    n = 20000
    t0 = time.perf_counter_ns()
    for i in range(n):
        tag = h.tag("12345678", float(i), 2)
        h.submit("12345678", float(i), 2, tag)
    per_ns = (time.perf_counter_ns() - t0) / n

    args.out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(args.out / f"study_a_{args.setting}.csv", index=False)
    summary = {"setting": args.setting, "n_alerting_trajectories": len(trajs),
               "n_patients": len({t.patient_id for t in trajs}),
               "tier_counts": {int(k): int(v) for k, v in
                               zip(*np.unique(tiers, return_counts=True))},
               "signals_removed": args.without, "cooldown_s": cfg.cooldown_s, "tier_cuts": list(cfg.risk_tier_cuts),
               "hmac_sign_and_verify_ns_mean": per_ns}
    (args.out / f"study_a_{args.setting}.json").write_text(json.dumps(summary, indent=1),
                                                          encoding="utf-8")
    print(json.dumps(summary, indent=1))
    print(pd.DataFrame(rows).pivot_table(index=["store", "age_h"], columns="forged_tier",
                                         values="share").round(3).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
