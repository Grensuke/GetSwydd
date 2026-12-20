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
| `common` | Full | Reviewed & approved | Reviewed & approved | Brand `GetSwydd` & `Generated in English` kept consistent per glossary |
| `nav` | Full | Reviewed & approved | Reviewed & approved | ICU plurals `{count}` aligned |
| `landing` | Full | Reviewed & approved | Reviewed & approved | Short campus-friendly phrasing |
| `auth` | Full | Reviewed & approved | Reviewed & approved | Consent checkboxes checked cleanly |
| `legal` | Full | Reviewed & approved | Reviewed & approved | Localized summary banner over English clauses |
| `onboardingTour` | Full | Reviewed & approved | Reviewed & approved | 5 steps + `Listen` voice prompts verified |
| `cues` | Full | Reviewed & approved | Reviewed & approved | Under 160-character speech cap; voice cues verified |
| `dashboard` | Full | Reviewed & approved | Reviewed & approved | Compact bento tiles & hero labels |
| `matches` | Full | Reviewed & approved | Reviewed & approved | Includes all 17 deterministic reason keys |
| `search` | Full | Reviewed & approved | Reviewed & approved | Migrated from `search-strings.ts` |
| `tailoring` | Full | Reviewed & approved | Reviewed & approved | Migrated from `tailoring-strings.ts` |
| `applyKit` | Full | Reviewed & approved | Reviewed & approved | Keep `Apply Kit` loanword consistent |
| `tracker` | Full | Reviewed & approved | Reviewed & approved | Migrated from `tracker-strings.ts` |
| `notifications` | Full | Reviewed & approved | Reviewed & approved | Mirrors backend email templates in `i18n.py` |
| `saved` | Full | Reviewed & approved | Reviewed & approved | — |
| `profile` | Full | Reviewed & approved | Reviewed & approved | — |
| `settings` | Full | Reviewed & approved | Reviewed & approved | Includes sound/voice & onboarding replay |
| `admin` | Partial chrome | Reviewed & approved | Reviewed & approved | Internal audit codes remain canonical English |
| `errors` | Full | Reviewed & approved | Reviewed & approved | Maps every backend `error.code` |
