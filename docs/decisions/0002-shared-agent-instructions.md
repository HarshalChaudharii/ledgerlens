# ADR-0002: AGENTS.md as canonical agent instructions; repo-based handoff

- Status: Accepted
- Date: 2026-12-12

## Context

Both Codex and Claude Code are used on this repository. Codex reads `AGENTS.md`. Claude Code 2.1.277+ can read `AGENTS.md` natively, but only when no `CLAUDE.md` exists, and some session types and older versions cannot. Its documented portable approach is a `CLAUDE.md` that imports `@AGENTS.md`. The agents do not share conversation history. The official `codex-plugin-cc` plugin lets Claude Code request Codex reviews, delegate tasks and transfer a session to Codex. No reverse (Codex → Claude) session import exists.

## Decision

- Root `AGENTS.md` is the single source of repository-wide instructions, kept short.
- Root `CLAUDE.md` contains `@AGENTS.md` plus a few Claude-only notes. `frontend/CLAUDE.md` imports `frontend/AGENTS.md` (Next.js-generated) the same way.
- Persistent cross-session context lives in Git: `docs/STATUS.md` (current state and handoff log) plus the other `docs/` files. Agents update `STATUS.md` at the end of substantial tasks.
- Claude → Codex collaboration uses the official plugin. Codex → Claude uses the structured handoff in `docs/AGENT-WORKFLOW.md`.
- Session transcripts are never committed.

## Consequences

- One edit updates both agents. `CLAUDE.md` must never duplicate `AGENTS.md` content.
- `STATUS.md` must stay current, or handoffs degrade. It is pruned periodically: older entries are summarised and the details stay in Git history.
