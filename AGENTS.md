# Invoice Manager (minimal)

A purchase-invoice tool for one Vietnamese store and one owner. It has a single flow: sign in, upload a photo of one invoice, let DeepSeek extract its values into a draft, have the owner confirm and commit, then view and filter committed lines and export them.

- [docs/SPEC_REWRITE_MINIMAL.md](docs/SPEC_REWRITE_MINIMAL.md) is the owner-approved plan (2026-12-10) and the source of truth for scope, data model, routes and tests. Implementing it is approved.
- [GLOSSARY.md](GLOSSARY.md) defines the domain terms. Use them in code, UI and docs. Decisions live in [docs/adr/](docs/adr/).
- Current state: `backend/`, `frontend/`, `infrastructure/`, `scripts/`, `compose.yaml` and `Makefile` still hold the old four-service implementation. Read it for prior art as the spec lists, then replace it with the new single-container app. Git history keeps the old design.
- Do not reintroduce chat, SSE, job queues or workers, audit history, AI budgets, unit conversions, multi-page invoices, automatic commit, user accounts or Postgres unless the owner asks for them.

## Technical rules

- One container runs FastAPI with server-rendered Jinja templates, plain CSS and small vanilla JS, plus SQLite. All data lives in `./data`.
- Money is an integer number of đồng. Quantities are exact decimals handled with Python `Decimal` and stored as text. Never use floats for money.
- Treat uploads and AI output as untrusted. Validate AI JSON with Pydantic and store original bytes unchanged.
- Use Vietnamese for UI text, messages and end-user docs. Use English for code, identifiers and comments.
- Layouts must work on desktop, tablet and phone.
- Dev runs on a Mac and the build runs on the owner's server, both with `docker compose up --build`. The app binds a local port that is reached through the owner's Cloudflare Tunnel.
- Pin dependencies and verify APIs against the installed versions.
- Tests run in Docker, use a temporary data directory and a fake extractor, and never call DeepSeek. Run them, fix any failures, and report limitations before calling work done.
- Escalate new business, privacy or financial policy questions to the owner instead of guessing.

## Skill Usage

- Discover and use relevant skills from `.agents/skills/`.
- Select skills based on the current task.
- For UI implementation, prefer `frontend-design`.
- For design systems, prefer `ui-ux-pro-max`.
- For UI quality review, prefer `web-design-guidelines`.
- Avoid loading unrelated skills.
