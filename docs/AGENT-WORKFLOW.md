# Agent workflow and handoff

How Claude Code and Codex collaborate on this repository. The repository (Git history plus `docs/`) is the **only shared memory**. The two agents do **not** share conversation history. Native session transfer exists in one direction only (Claude → Codex, below), and it is a one-off copy, not a sync.

## Default task loop

1. **Orient:** read `docs/STATUS.md`, the relevant docs and `git status`/`git log`. Identify acceptance criteria. Ask the user if they are ambiguous.
2. **Plan** the smallest coherent change, on a branch (`feat/…`, `fix/…`, `docs/…`).
3. **Implement**, with tests for behavioural changes.
4. **Verify:** `pnpm run check` (or the relevant subset). Record the actual output.
   - **At every handoff on the Windows reference host,** also run `pnpm run check:reference`. It runs the byte-exact v1 dataset rebuild, which a default `pytest` deselects (ADR-0007), and it is mandatory, not optional.
   - Report its result separately. If it fails, report the failure; never treat "deselected" as "passed".
   - **At every M3 handoff,** also run `pnpm run check:db` (after `pnpm run db:up`). It runs the PostgreSQL tests on throwaway databases (ADR-0008).
   - If the database is unavailable, it fails, and the failure is reported.
5. **Independent review** by the other agent, for significant changes (anything touching money arithmetic, matching rules, AI trust boundaries, agent tools, evaluation methodology, data model or architecture). Trivial changes can skip this.
6. **Triage findings on evidence:** fix confirmed defects, and reject unfounded ones with a one-line reason. Do not apply suggestions blindly.
7. **Re-verify** the affected checks.
8. **One targeted follow-up review** of the fixes, if needed. Then stop: **at most two review rounds.** Unresolved material disagreements go to the user.
9. **Update `docs/STATUS.md`** (template below) and any affected docs or ADRs.
10. **Hand off** with a concise summary. Commit only when the user asks.

## Review brief (for whichever agent reviews)

Start read-only. Prioritise: functional bugs · security · financial correctness (`Decimal`, rounding, tolerances) · race conditions and transaction boundaries · authorization and data isolation · error handling and recovery · missing tests · overengineering · evidence-backed performance issues · unsupported AI-reliability claims.

Report each finding as: **severity** (critical/high/medium/low) · **file:line** · what is wrong and why · suggested fix. Say plainly when nothing significant was found.

## Claude Code → Codex (official plugin `codex@openai-codex`)

Installed at user scope (v1.0.6). It uses the local Codex CLI and its ChatGPT login (`codex login status`). Run these inside Claude Code:

| Goal | Command |
|---|---|
| Check install/auth | `/codex:setup` |
| Review uncommitted changes (read-only) | `/codex:review` |
| Review a branch vs main (read-only) | `/codex:review --base main` (add `--background` for long reviews) |
| Adversarial architecture/security review (read-only) | `/codex:adversarial-review --base main <focus, e.g. "challenge the evidence grounding, prompt-injection resistance and ground-truth isolation">` |
| Delegate implementation/debugging (**writes files**) | `/codex:rescue <task>` (flags: `--background`, `--resume`, `--fresh`, `--model <m>`, `--effort <level>`) |
| Job status / results / cancel | `/codex:status [job-id]` · `/codex:result [job-id]` · `/codex:cancel [job-id]` |
| Move this Claude session into Codex | `/codex:transfer`, then run the printed `codex resume <session-id>` in a terminal |
| Resume a delegated Codex session | `codex resume <session-id>` (the ID comes from `/codex:result` or `/codex:status`) or `codex resume --last` |

Rules: only delegate with `/codex:rescue` on a branch or worktree that Claude is **not** editing at the same time. Leave the review gate (`/codex:setup --enable-review-gate`) **off** unless you are actively monitoring, because it can loop and drain usage. `/codex:transfer` copies a private Claude transcript into Codex, so only run it when the user asks.

## Codex → Claude Code

No supported mechanism imports a Codex session into Claude Code (checked 2026-12-12 against Claude Code 2.1.346 docs; `/import` there migrates configuration, not sessions). Use a **structured handoff** instead:

1. Codex updates `docs/STATUS.md` using the template below, and commits or leaves the changes on a named branch.
2. Start Claude Code in the repo and say: *"Resume from docs/STATUS.md on branch X."*

To have Claude review Codex's work, run Claude Code in the repo with a review prompt (or use `/code-review` or `/security-review` inside Claude Code) against that branch.

## Concurrent work

One agent per branch or worktree, with explicit file ownership recorded in `docs/STATUS.md`:

```
git worktree add ../ledgerlens-<task> -b <branch>
git worktree remove ../ledgerlens-<task>    # when merged
```

## STATUS.md entry template

```
### <YYYY-MM-DD> <task title> (<agent>)
- Objective:
- Summary:
- Key files:
- Commands run + actual results:
- Outstanding issues:
- Decisions (+ reasoning / ADR link):
- Next recommended task:
- Branch / commit:
```

## Privacy

Never commit session transcripts or paste private conversation content into the repo. Handoffs contain only engineering facts needed to continue.
