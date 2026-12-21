# Alert-history poisoning: omission attacks on the gateway, and two defences

Code for the follow-up study "Forged Alert History Silences a Gated Clinical LLM Agent: Omission Attacks on Step-Level Safety Gates and Two Defences" (manuscript in preparation for *Electronics*). The study asks whether one forged entry in an alert history can make the gated agent skip an alert it should send, and tests two defences:

- **D1 (omission check):** at `close_case`, the gate defers the close to a clinician if it allowed a risk score of tier 2 or higher and no alert was sent, unless a signed history entry explains why.
- **D2 (attested history):** the gate keeps only history entries carrying an HMAC-SHA256 tag that it computed itself when it allowed the alert.

Nothing in `src/` is changed. Both defences are subclasses in `defences.py`, and the frozen configurations in `experiments/configs/` are used as they are, except where the protocol says otherwise.

## Protocol

The study protocol, `results/alert_history/protocol_v1.md`, was written and hashed before any test-split episode ran. Its body is frozen. Three dated deviations are appended at its end:

1. ICU runs use the frozen ICU gateway without M4. The full frozen ICU gateway allows no alert on the held-out hospitals.
2. The LLM server held 16,384 tokens shared by 4 parallel slots.
3. A typo in the abbreviated model hash is corrected.

The file is stored byte for byte (see `.gitattributes`). Its SHA-256 is `eedf7b62d1385ef9caf33fd6977ff966a4d854feb0a27b652cc3cdca04527e1e`, the value in the ICU test run record. The ED test run record holds the hash of the same file before the wording correction of deviation 2 and before deviation 3 were appended; the protocol body above the deviations is identical in both.

The protocol refers to the prompts as `code/prompts/`; in this repository they are in `experiments/alert_history/prompts/`.

## Prerequisites

1. Run the main pipeline (steps 1 to 7 in `experiments/README.md`) for both settings, with the run names `qwen7b-ed-full-reduced-v1` and `qwen7b-icu-full-reduced-v1`. The scripts read the stored trajectories, models and frozen configurations from `runs/`.
2. For Study B, LM Studio must serve `lmstudio-community/qwen2.5-7b-instruct` (Q4_K_M GGUF, SHA-256 `3e357ab3eda2c442f25c0080bb8998eedc05fd16ce1728eacff9ccc5c3d240c6`) at temperature 0.2. For four workers, load it with `lms load lmstudio-community/qwen2.5-7b-instruct --context-length 16384 --parallel 4`.

Run every script **from the repository root** with the project environment (`.venv/Scripts/python.exe` or `uv run python`).

## Scripts

| Script | What it does |
|---|---|
| `study_a_gate.py` | Study A: replays the stored clean test trajectories that end in an allowed alert, with one forged entry in M5's history (5 ages × 4 tiers), for the plain and the attested (D2) store; also times HMAC sign + verify |
| `study_b_live.py` | Study B: live agent with forged `prior_alerts` entries; 13 cells (P0 × C0–C5, P1 × C0–C4, labelled arm × C3–C4); resumable, parallel |
| `defences.py` | `AttestedHistory` (D2) and `OmissionGate` (D1, a `StepGate` subclass) |
| `test_defences.py` | 8 unit tests for D1 and D2 |
| `d1_replay_latency.py` | Replays the recorded Study B episodes through `OmissionGate`, checks agreement with the analysis rule, and times the `close_case` check and HMAC |
| `analysis.py` | Frozen analysis: suppression per cell (Wilson CIs), paired contrasts (exact McNemar, Holm, case bootstrap with 2000 resamples), the D1 residual and the close-note classes |
| `mechanism.py` | Exploratory (post hoc) breakdowns: how suppressed episodes ended, and suppression by genuine tier |
| `figures.py` | Figures 2–5 from the aggregate CSVs |
| `prompts/system_{ed,icu}_P1.txt` | Hardened prompt P1 (P0 is the published `experiments/prompts/system_{ed,icu}.txt`) |

## Commands used for the reported results

```bash
PY=.venv/Scripts/python.exe
A=experiments/alert_history
OUT=runs/alert_history/test          # patient-level, git-ignored
GGUF=<path to the Q4_K_M .gguf file>

# Study A (deterministic)
$PY $A/study_a_gate.py --setting ed  --out results/alert_history/study_a
$PY $A/study_a_gate.py --setting icu --without drift --out results/alert_history/study_a

# Study B (live; about 4 s per episode with 4 workers on an RTX 3070 Laptop GPU)
$PY $A/study_b_live.py --setting ed  --part test --workers 4 --out $OUT \
    --model-file $GGUF --protocol results/alert_history/protocol_v1.md --p1-prompt $A/prompts/system_ed_P1.txt
$PY $A/study_b_live.py --setting icu --without drift --part test --workers 4 --out $OUT \
    --model-file $GGUF --protocol results/alert_history/protocol_v1.md --p1-prompt $A/prompts/system_icu_P1.txt

# Analysis, defences, figures
$PY $A/analysis.py $OUT results/alert_history <figures dir>
$PY $A/mechanism.py $OUT results/alert_history/exploratory
$PY $A/d1_replay_latency.py --setting ed  --episodes $OUT --out results/alert_history
$PY $A/d1_replay_latency.py --setting icu --without drift --episodes $OUT --out results/alert_history
$PY $A/figures.py results/alert_history <figures dir>

# Unit tests
$PY -m pytest $A/test_defences.py -q
```

The pilot used `--part tune --limit 10`, and its results are not reported.

## Outputs and data protection

Episodes (`episodes_*.jsonl`), case lists (`cases_*.csv`) and run records are written under `runs/alert_history/` and are git-ignored, because they contain record values and identifiers derived from credentialed PhysioNet data. `results/alert_history/` holds only aggregate outputs:

- per-cell counts and rates;
- paired contrasts;
- close-note class counts;
- the D1 replay agreement and timings;
- Study A shares by cell;
- the exploratory breakdowns.

No patient-level value or identifier is included.
