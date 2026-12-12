@AGENTS.md

## Claude Code specifics

- Independent review from Codex uses the official plugin (`/codex:review`, `/codex:adversarial-review`). See `docs/AGENT-WORKFLOW.md` for when and how.
- Do not enable the Codex review gate (`/codex:setup --enable-review-gate`) unless the user asks; it can loop and drain usage limits.
