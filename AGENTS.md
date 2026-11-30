# AI Invoice Manager

- Read [INSTRUCTION.MD](INSTRUCTION.MD), [TASKS.md](TASKS.md), and the relevant design documents before editing. Phase 0 is documentation only. Obtain explicit owner approval before Phase 1.
- Keep the application scoped to one Vietnamese store and one authenticated user. Use Vietnamese for UI, user-facing AI, validation and end-user guidance. Use English for identifiers, API and technical comments.
- Keep the four-service modular monolith. Ship static frontend assets and one API process plus one serial OCR worker. Maintain dependency locks and verify APIs against installed versions.
- Use PostgreSQL NUMERIC, Python Decimal and decimal strings over JSON for monetary values and quantities. Preserve originals, printed values, conversion snapshots and review provenance. Only committed invoices feed official reports.
- Route chat, grid, and worker changes through shared domain services. Require version checks, atomic commits and audit history. Never infer a missing date, currency scale, product variant or packaging factor. Escalate unresolved financial, identity, privacy or history policies to the owner.
- Treat uploads, OCR text and AI output as untrusted. Keep private evidence local except for minimized payloads authorized by privacy policy. AI may propose changes. The application validates and authorizes all writes.
- After each approved phase, run relevant tests, fix failures, update TASKS and decisions, and report limitations and measured resource usage where available. Default tests use synthetic data and mocked OpenAI.

## Skill Usage

- Discover and use relevant skills from `.agents/skills/`.
- Select skills based on the current task.
- For UI implementation, prefer `frontend-design`.
- For design systems, prefer `ui-ux-pro-max`.
- For UI quality review, prefer `web-design-guidelines`.
- Avoid loading unrelated skills.
