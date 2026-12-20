# GetSwydd — Telugu & Hindi i18n Terminology Glossary (`R5`)

This glossary defines consistent translation choices across [en.json](file:///c:/Users/Neo/GetSwydd/frontend/src/messages/en.json), [te.json](file:///c:/Users/Neo/GetSwydd/frontend/src/messages/te.json), and [hi.json](file:///c:/Users/Neo/GetSwydd/frontend/src/messages/hi.json) for Indian B.Tech / early-career students.

## Guiding Principles
1. **Natural campus speech over literal dictionary Sanskrit/Tatsama:** Students understand common technical loanwords (`Resume`, `ATS`, `PDF`, `DOCX`, `CGPA`, `Apply Kit`) written clearly in Telugu/Hindi script or English script when idiomatic.
2. **Digits & money:** Always keep Latin numerals (`0-9`, `-u-nu-latn`), `₹` INR formatting via `Intl.NumberFormat('{locale}-IN', ...)`, and `IST` timestamps.
3. **English spans inside `te`/`hi`:** Wrap proper nouns (company names, job titles, skill tokens like `Python`, `React`, brand `GetSwydd`) cleanly with `lang="en"` where helpful so screen readers switch pronunciation cleanly.

## Canonical Term Decisions

| English Term | Strategy | Telugu (`te`) | Hindi (`hi`) | Notes |
|---|---|---|---|---|
| **GetSwydd** | Keep brand name as-is | GetSwydd | GetSwydd | Never translate product brand |
| **Resume** | Loanword in native script | రెజ్యూమ్ | रिज़्यूमे | Standard campus usage (never "జీవనవృత్తాంతం" / "जीवनवृत्त") |
| **Internship** | Loanword in native script | ఇంటర్న్‌షిప్ | इंटर्नशिप | Clearer than formal equivalents |
| **Entry role / Job** | Translate naturally | ఎంట్రీ ఉద్యోగం / ఉద్యోగం | शुरुआती नौकरी / नौकरी | Distinguish from `Internship` cleanly |
| **Stipend** | Loanword + clarity | స్టైపెండ్ | स्टाइपेंड | Pairs cleanly with ₹/month |
| **Salary / CTC** | Translate naturally | జీతం | वेतन | Use INR locale formatting |
| **Deadline** | Native + clear urgency | చివరి తేదీ | अंतिम तिथि | Keep "గడువు" for short badge space if needed |
| **Match (job fit)** | Contextual noun/verb | మ్యాచ్ / సరిపోలిన ఉద్యోగం | मैच / उपयुक्त अवसर | Use `సరిపోలిక` / `मिलान` when referring to score breakdown |
| **Fit score** | Translate + score % | ఫిట్ స్కోర్ | फिट स्कोर | Concise in telemetry & cards |
| **Pool / Listings** | Contextual natural phrasing | పూల్ జాబితాలు / అవకాశాలు | पूल लिस्टिंग / अवसर | Matches app IA cleanly |
| **Profile** | Loanword in native script | ప్రొఫైల్ | प्रोफ़ाइल | Matches standard app terminology |
| **Preferences** | Translate naturally | ప్రాధాన్యతలు | प्राथमिकताएँ | — |
| **Apply / Apply directly** | Natural action verb | దరఖాస్తు చేయండి / నేరుగా దరఖాస్తు చేయండి | आवेदन करें / सीधे आवेदन करें | Avoid confusing "అమలు" (execute) |
| **Apply Kit** | Keep recognizable term | అప్లై కిట్ | अप्लाई किट | Feature name |
| **ATS (score / keywords)** | Keep acronym `ATS` | ATS | ATS | Keep Latin `ATS` uppercase |
| **Application Tracker** | Loanword + clear noun | అప్లికేషన్ ట్రాకర్ | एप्लिकेशन ट्रैकर | Columns: సేవ్ చేసినవి / దరఖాస్తు చేసినవి / ఇంటర్వ్యూ / ఆఫర్ / తిరస్కరించినవి; सहेजे गए / आवेदन किया / साक्षात्कार / ऑफ़र / अस्वीकृत |
| **Tailor resume** | Natural meaning | రెజ్యూమ్ అనుకూలీకరణ | रिज़्यूमे अनुकूलित करें | Emphasize role-specific adaptation |
| **Interview prep** | Clear phrase | ఇంటర్వ్యూ తయారీ | साक्षात्कार तैयारी | — |
| **Alerts / Notifications** | Natural term | అలర్ట్‌లు / నోటిఫికేషన్‌లు | अलर्ट / सूचनाएँ | Consistent between top/side nav (`Alerts`) and inbox |
| **Verification / Verify email** | Natural action | ఇమెయిల్ ధృవీకరణ | ईमेल सत्यापन | — |
| **Privacy / Consent** | Clear plain language | గోప్యత / సమ్మతి | गोपनीयता / सहमति | — |
