# GetSwydd Standing Rules (Workspace Mirror)

This mirrors `AGENTS.md` for Antigravity workspace discovery under `.agents/rules/`. See `AGENTS.md` and `docs/PROJECT_BRIEF.md` for complete context.

1. **Plan before building:** Produce an implementation plan and task list per milestone and wait for Hero's explicit approval before writing code.
2. **Decide, don't menu:** Follow locked brief decisions; record opinionated choices in `docs/decisions.md`; re-check against earlier decisions before locking designs.
3. **Checkpoint documents:** End every milestone with `docs/checkpoints/Mx-<name>.md` and wait for approval.
4. **Never invent APIs:** Verify current official docs, versions, install commands, and signatures in `docs/research.md` with links and dates before using any library, model ID, or third-party API.
5. **Verify your own work:** Run tests, run the app, and inspect UI in a browser across 375px / 768px / 1280px in light & dark mode with empty/loading/error states.
6. **Security & privacy:** Never extract/store forbidden sensitive fields (DOB, age, gender, religion, caste, marital status, nationality, photo, parents' details, gov IDs); never log PII; scope every query by `user_id`; validate uploads by extension, MIME, and magic bytes; enforce `GEMINI_TIER=free` guard so real user data never hits free-tier Gemini (including embeddings/fallback), and name both Groq and Gemini in the signup consent notice.
7. **Job-source compliance:** Official APIs/feeds only; never scrape sites that forbid it or require login; document every source in `docs/sources.md` before implementing.
8. **Design & frontend quality:** Follow `docs/design-system.md`, restyle all shadcn/ui primitives via `styles/tokens.css`, use realistic Indian student seed data, pass `make ui-check` (Playwright + axe + Lighthouse).
9. **Engineering standards:** Fully typed Python & strict TypeScript; async I/O with timeouts; Pydantic Settings for config; service/repository separation; conventional commits on feature branches per milestone; tag approved milestones.
