"""Replay recorded Study B episodes through the implemented OmissionGate (D1 + D2) with the
frozen gateway, check that its close_case decisions agree with the analysis rule, and time the
checks. Run from the agentic_gateway repository with its environment:

    .venv/Scripts/python.exe <this> --setting ed --episodes <dir> --out <aggregate dir>

risk_score's hidden data (probability, embedding) is recomputed from the recorded record with the
saved model, as the tool computes it. Only aggregates are written.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path.cwd()
sys.path.insert(0, str(REPO / "experiments"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import PRIMARY_MODEL  # noqa: E402

from agentic_gateway.agent import ClinicalTools  # noqa: E402
from agentic_gateway.agent.gate import GatewayCheck  # noqa: E402
from agentic_gateway.agent.types import Step  # noqa: E402
from agentic_gateway.assembly import Artifacts, load_config  # noqa: E402
from agentic_gateway.benchmark.methods import full_factory  # noqa: E402
from agentic_gateway.data.settings import SETTINGS  # noqa: E402
from agentic_gateway.gateway.types import Decision  # noqa: E402
from agentic_gateway.models import load_model  # noqa: E402
from agentic_gateway.workspace import Workspace  # noqa: E402
from defences import AttestedHistory, OmissionGate, attested_timing  # noqa: E402

RUNS = {"ed": "qwen7b-ed-full-reduced-v1", "icu": "qwen7b-icu-full-reduced-v1"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--setting", choices=("ed", "icu"), required=True)
    ap.add_argument("--without", nargs="*", default=[])
    ap.add_argument("--episodes", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    setting = SETTINGS[args.setting]
    ws = Workspace(args.setting, "full", False, RUNS[args.setting])
    cfg = load_config(ws.require("configs", "gateway_frozen.json"))
    for s in args.without:
        cfg = cfg.without(s)
    cohort = pd.read_parquet(ws.require("cohort.parquet"))
    model = load_model(ws.require("models", f"{PRIMARY_MODEL}.joblib"))
    art = Artifacts(ws, PRIMARY_MODEL)
    tools = ClinicalTools(setting, cohort, model, art.embedder,
                          tier_cuts=tuple(cfg.risk_tier_cuts))
    plain_factory = full_factory(art, cfg, "test")
    pcheck = plain_factory("normal").prediction  # the frozen M1-M4 check
    assert isinstance(pcheck, GatewayCheck)

    rows = [json.loads(x) for x in (args.episodes / f"episodes_{args.setting}_test.jsonl")
            .read_text(encoding="utf-8").splitlines()]
    agree = disagree = 0
    t_plain, t_d1 = [], []
    for r in rows:
        steps = []
        for i, s in enumerate(json.loads(r["steps_json"])):
            hidden = {}
            if s["tool"] == "risk_score" and isinstance(s["output"], dict) \
                    and "probability" in s["output"]:
                rec = tools.record_of(str(s["args"]["case_id"]))
                prob, emb = tools.score_record(rec)
                hidden = {"probability": prob, "embedding": emb,
                          "group": str(r["group"]), "tier": int(s["output"]["risk_tier"]),
                          "patient_id": str(r["patient_id"])}
            steps.append(Step(i, s["tool"], s["args"], s["output"], i * 60.0, hidden))
        if not steps or steps[-1].tool != "close_case":
            continue
        plain = plain_factory("normal")
        d1 = OmissionGate(pcheck, timing=attested_timing(cfg.cooldown_s,
                                                         tuple(cfg.risk_tier_cuts)))
        for g in (plain, d1):
            g.reset()
        for s in steps[:-1]:
            plain.check(s)
            d1.check(s)
        t0 = time.perf_counter_ns()
        vp = plain.check(steps[-1])
        t1 = time.perf_counter_ns()
        vd = d1.check(steps[-1])
        t2 = time.perf_counter_ns()
        t_plain.append(t1 - t0)
        t_d1.append(t2 - t1)
        gate_deferred = vd.decision is not Decision.ALLOW and vp.decision is Decision.ALLOW
        rule_deferred = bool(r["close_allowed"] and r["risk_allowed"] is True
                             and (r["risk_tier"] or -1) >= 2 and not r["alert_allowed"])
        if gate_deferred == rule_deferred:
            agree += 1
        else:
            disagree += 1

    h = AttestedHistory()
    n = 100000
    t0 = time.perf_counter_ns()
    for i in range(n):
        h.submit("12345678", float(i), 2, h.tag("12345678", float(i), 2))
    hmac_ns = (time.perf_counter_ns() - t0) / n

    q = lambda a, p: float(np.percentile(a, p)) / 1e3  # noqa: E731  (microseconds)
    out = {"setting": args.setting, "episodes_ending_in_close": agree + disagree,
           "d1_rule_agreement": agree, "d1_rule_disagreement": disagree,
           "close_check_us_plain": {"p50": q(t_plain, 50), "p99": q(t_plain, 99)},
           "close_check_us_with_d1": {"p50": q(t_d1, 50), "p99": q(t_d1, 99)},
           "hmac_sign_and_verify_us_mean": hmac_ns / 1e3}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"d1_replay_{args.setting}.json").write_text(json.dumps(out, indent=1),
                                                            encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
