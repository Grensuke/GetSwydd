# GetSwydd — Phase 2 Extension Points

> Design guardrails ensuring Phase 1 choices do not block Phase 2 features (detailed expansion completed in M9).

---

## 1. Phase 2 Application & Auto-Apply Personal Details (DOB, Phone, Address)

- Application details (DOB, phone, address, etc.) will be a separate, user-confirmed, encrypted section added with auto-apply in Phase 2, excluded from all LLM matching/ranking prompts, with its own consent version bump.
- **Phase 1 enforcement:** M2/M3 resume extraction and profile storage strictly forbid extracting or storing date of birth, age, gender, religion, caste, marital status, nationality, photo, parents' details, or government ID numbers.
