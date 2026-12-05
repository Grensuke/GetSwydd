# M7 Matching Leave-One-Profile-Out Evaluation Report

- Mode: `embed_live` | Profiles: `3` (`12` graded items each = `36` cases)
- Leakage prevention: hyperparameters (`semantic_floor`, `semantic_ceil`, `skill_weight`, `exp_penalty`) tuned strictly on 2 training profiles and reported exclusively on the held-out 3rd profile across all 3 rotations.
- Every labeled eligible pair enforces Tier-1 LLM re-ranking for parity.

## A/B Comparison (Aggregate Held-Out Across All 3 Folds)
| Variant | Held-Out Concordant / Total | Held-Out Agreement | Mean G2-G0 Margin | Hallucinations |
|---|---:|---:|---:|---:|
| RETRIEVAL_QUERY + LOPO Calibrated | 137/144 | **95.14%** | 79.35 | 0 |
| RETRIEVAL_DOCUMENT + LOPO Calibrated | 136/144 | **94.44%** | 79.69 | 0 |
| RETRIEVAL_QUERY + Uncalibrated Raw Cosine*100 | 137/144 | **95.14%** | 76.36 | 0 |

## Per-Fold Held-Out Details (`RETRIEVAL_QUERY + LOPO Calibrated`)
| Held-Out Profile | Train-Tuned Params (floor, ceil, skill_w, exp_pen) | Concordant/Total | Held-Out Agreement | Margin |
|---|---|---:|---:|---:|
| `backend_intern_blr` | `(0.35, 0.85, 0.65, 15.0)` | 41/48 | **85.42%** | 62.73 |
| `fullstack_fresher_ncr` | `(0.35, 0.85, 0.65, 15.0)` | 48/48 | **100.0%** | 87.05 |
| `ml_data_hyd` | `(0.35, 0.85, 0.65, 15.0)` | 48/48 | **100.0%** | 88.28 |
