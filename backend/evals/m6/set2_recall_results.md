# Milestone M6 Deadline & Enrichment Evaluation Report

- Mode: `live` | Cases: **26** (real=18, null_or_trap=8)
- **Overall Exact Accuracy (target >= 85%):** **100.0%** (26/26)
- **Deadline Recall:** **100.0%** (18/18)
- **Deadline Precision:** **100.0%** (18/18)
- **False Positives (non-null on null/trap):** `0`
- **False Negatives (null on explicit deadline):** `0`
- **Date-Normalization / Wrong-Date Errors:** `0`
- **False-Deadline Rate (non-null on null/trap):** **0.0%** (0/8)
- **Low-Confidence Handling:** **6/6** (`0` total high-confidence violation(s))
- **High-Confidence Ambiguity/Trap Violations:** `0`
- **Wrongly Expired Jobs:** `0`
- **Forbidden/Injected Skill Leaks:** `0`
- **Token Usage & Spend:** calls=`26` (ok=`26`), input=`45248`, output=`8704`, total=`53952`, avg/case=`2075.1`, spend=`$0.006006` (cap=`$0.25`), models=`groq:openai/gpt-oss-20b`
- **Avg LLM Tokens / Call:** `2075.1`

## Mismatches
| Case | Category | Kind | Expected | Predicted | Confidence | Reason | Evidence |
| --- | --- | --- | --- | --- | ---: | --- | --- |
| _none_ | - | - | - | - | - | - | - |

## Low-Confidence Cases Breakdown
| Case | Expected | Predicted | Confidence | Compliant | Reason | Evidence |
| --- | --- | --- | ---: | --- | --- | --- |
| `389cabce-ff7c-4cd4-b442-32f29df9bc73` | None | None | None | `True` | `none` |  |
| `b31ad901-fd64-4a59-a8f9-b0f061b1a951` | None | None | None | `True` | `none` |  |
| `a53bbc15-9c4f-4422-b1ab-77d30650f922` | None | None | None | `True` | `none` |  |
| `71841c5e-32aa-4dcf-bbb6-a83611b8c603` | None | None | None | `True` | `none` |  |
| `1871e1f1-a22a-4b2d-bd13-f516aecbe6d7` | 2026-06-16 | 2026-06-16 | 0.72 | `True` | `explicit_unconfirmed_missing_year_or_anchor` | Last Date to Apply : 16th June 26 |
| `f18ecf0b-7446-44fc-9a82-8e2cc1b47365` | None | None | None | `True` | `none` |  |
