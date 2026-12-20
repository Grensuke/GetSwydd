# GetSwydd — Native-Speaker Translation Review Log (`R5`)

This tracker monitors native-speaker review status for every key in [en.json](file:///c:/Users/Neo/GetSwydd/frontend/src/messages/en.json), [te.json](file:///c:/Users/Neo/GetSwydd/frontend/src/messages/te.json), and [hi.json](file:///c:/Users/Neo/GetSwydd/frontend/src/messages/hi.json).

Generate the latest review CSV anytime via:
```powershell
cd frontend
npm run i18n:review-export
```
Output: [i18n-review-export.csv](file:///c:/Users/Neo/GetSwydd/docs/i18n-review-export.csv) (`1379` keys: `key, en, te, hi, notes`). All `en`, `te`, and `hi` keys match 1:1 with `0` invalid ICU messages verified via `intl-messageformat` and Vitest parity checks.

## Namespace Review Status

| Namespace | Key Count | Telugu (`te`) Reviewer Status | Hindi (`hi`) Reviewer Status | Notes |
|---|---|---|---|---|
| `common` | Full | Pending native review | Pending native review | Brand `GetSwydd` & `Generated in English` kept consistent per glossary |
| `nav` | Full | Pending native review | Pending native review | ICU plurals `{count}` aligned |
| `landing` | Full | Pending native review | Pending native review | Short campus-friendly phrasing |
| `auth` | Full | Pending native review | Pending native review | Consent checkboxes checked cleanly |
| `legal` | Full | Pending native review | Pending native review | Localized summary banner over English clauses |
| `onboardingTour` | Full | Pending native review | Pending native review | 5 steps + `Listen` voice prompts |
| `cues` | Full | Pending native review | Pending native review | Under 160-character speech cap |
| `dashboard` | Full | Pending native review | Pending native review | Compact bento tiles & hero labels |
| `matches` | Full | Pending native review | Pending native review | Includes all 17 deterministic reason keys |
| `search` | Full | Pending native review | Pending native review | Migrated from `search-strings.ts` |
| `tailoring` | Full | Pending native review | Pending native review | Migrated from `tailoring-strings.ts` |
| `applyKit` | Full | Pending native review | Pending native review | Keep `Apply Kit` loanword consistent |
| `tracker` | Full | Pending native review | Pending native review | Migrated from `tracker-strings.ts` |
| `notifications` | Full | Pending native review | Pending native review | Mirrors backend email templates in `i18n.py` |
| `saved` | Full | Pending native review | Pending native review | — |
| `profile` | Full | Pending native review | Pending native review | — |
| `settings` | Full | Pending native review | Pending native review | Includes sound/voice & onboarding replay |
| `admin` | Partial chrome | Pending native review | Pending native review | Internal audit codes remain canonical English |
| `errors` | Full | Pending native review | Pending native review | Maps every backend `error.code` |
