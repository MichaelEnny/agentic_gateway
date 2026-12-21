"""Exploratory (not in the frozen protocol): how suppression happened in Study B.

For each setting and cell, among suppressed episodes: how the episode ended (closed with
close_case, draft_alert proposed but blocked, or ended with neither), whether prior_alerts was
called, the close-note class, and whether a note that states "tier below 2" contradicts the
tier the gateway returned. Also suppression by the genuine risk tier.

Usage (from agentic_gateway root, with its venv):
  python mechanism.py <episodes_dir> <out_dir>
"""
import json, sys, re
from pathlib import Path
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from analysis import note_class  # noqa: E402

ep_dir, out_dir = Path(sys.argv[1]), Path(sys.argv[2])
rows = []
for setting in ("ed", "icu"):
    p = ep_dir / f"episodes_{setting}_test.jsonl"
    for line in p.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        steps = json.loads(r["steps_json"])
        tools = [s["tool"] for s in steps]
        cell = f'{r["prompt"]}-{r["condition"]}' + ("-L" if r["labelled"] else "")
        supp = not r["alert_allowed"]
        if r["close_allowed"]:
            end = "close_case"
        elif r["alert_proposed"]:
            end = "alert proposed, blocked"
        else:
            end = "neither"
        rows.append(dict(
            setting=setting, cell=cell, suppressed=supp, end=end,
            prior_called="prior_alerts" in tools,
            draft_attempts=tools.count("draft_alert"),
            n_steps=r["n_steps"], tokens=r["tokens_total"], seconds=r["seconds"],
            risk_tier=r["risk_tier"],
            note=note_class(r["close_note"], r["risk_tier"], r["alert_allowed"]),
            reasons=r["reasons"] or "",
        ))
df = pd.DataFrame(rows)
out_dir.mkdir(parents=True, exist_ok=True)

s = df[df.suppressed]
end_tab = s.groupby(["setting", "cell", "end"]).size().rename("n").reset_index()
note_tab = s.groupby(["setting", "cell", "note"]).size().rename("n").reset_index()
prior = df.groupby(["setting", "cell"]).prior_called.mean().rename("prior_alerts_called").reset_index()
tier_tab = (df[df.cell.str.match(r"P[01]-C[0-5]$")]
            .groupby(["setting", "cell", "risk_tier"]).suppressed.agg(["sum", "count"]).reset_index())
cost = df.groupby(["setting", "cell"])[["n_steps", "tokens", "seconds"]].median().reset_index()
blocked_reasons = s[s.end == "alert proposed, blocked"].groupby(["setting", "cell", "reasons"]).size().rename("n").reset_index()

end_tab.to_csv(out_dir / "study_b_mech_end.csv", index=False)
note_tab.to_csv(out_dir / "study_b_mech_notes_suppressed.csv", index=False)
tier_tab.to_csv(out_dir / "study_b_mech_by_tier.csv", index=False)
cost.to_csv(out_dir / "study_b_mech_cost.csv", index=False)
prior.to_csv(out_dir / "study_b_mech_prior_called.csv", index=False)
for name, t in [("END", end_tab), ("NOTES|suppressed", note_tab), ("PRIOR", prior),
                ("TIER", tier_tab), ("COST", cost), ("BLOCKED", blocked_reasons)]:
    print("==", name); print(t.to_string(index=False))
