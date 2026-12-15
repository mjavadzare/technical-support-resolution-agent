# Resolve: continuity instructions

Read [docs/agent-handoff.md](docs/agent-handoff.md) before changing code. This is an existing project, not a request to regenerate it. Communicate with the maintainer in Persian; keep code and technical repository documentation in English.

- Goal: a credible Applied AI Engineer / AI Software Engineer portfolio, with production engineering evidence and a bounded synthetic clinical referral workflow.
- Preserve the Python/Django backend and strict TypeScript interface. Add technology only for a measured workflow need.
- Development and testing must incur no model API or hosting spend. Gemini as the development assistant does not authorize adding Gemini or any paid provider to the application. The clinical runtime uses a local baseline; the OpenAI adapter is mocked.
- Use synthetic administrative data only. No diagnosis, urgency, treatment, patient eligibility or care-denial decisions. Clinical routes stay disabled in ordinary/production profiles.
- Preserve organization scoping, immutable source/revision history, exact-context approval, separate coordinator/clinician reviews, idempotency and independent export verification. An agent never approves or exports by itself.
- Keep all six languages: en, fa, nl, de, ja, ar. Preserve Persian/Arabic RTL and Unicode code-point citation offsets.
- Do not tune on the support holdout, rewrite C4 gold to improve scores, overwrite historical evidence or label automated roles as human reviewers.
- Do not casually edit the legacy hash-bound files listed in the handoff. Version changes explicitly and preserve existing approvals.
- Inspect git status first; preserve unrelated changes. Make small commits and push verified work to the existing private remote, following the maintainer's established preference. Use codex/ for any new branch. Avoid concurrent writers on the same checkout.
- Run relevant tests; run npm test before Python tests for API/TypeScript checks. Never claim skipped/unavailable checks passed. Update the handoff after each completed milestone.
- Never include .env, credentials, local databases or real participant feedback in an external handoff. Recreate synthetic browser state using the documented seed command.

Start with the handoff's reading order and verification commands. C4 qualified review, C5 human language review and C6–C7 remain open; passing authored regression examples is not clinical readiness.
