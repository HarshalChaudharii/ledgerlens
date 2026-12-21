# LedgerLens

An applied-AI project on accounts payable. It extracts invoices from PDFs, validates them with deterministic arithmetic, matches them three ways against purchase orders and goods receipts, and investigates each exception with a bounded, tool-using agent. The agent recommends a label from a closed set, cites its evidence, and may abstain. A deterministic validator checks every citation. Accuracy, abstention, cost, latency and prompt-injection resistance are measured on a pre-registered benchmark.

> **Status:** M0 to M5 are complete and merged. M6's one held-out benchmark has run; its report stays provisional until 80 sampled explanations get a human review. M7, the demo application, is implemented on `feat/m7-demo-app`. See [`docs/STATUS.md`](docs/STATUS.md) and [`docs/ROADMAP.md`](docs/ROADMAP.md).

![Investigation: three configurations compared on one price exception](docs/screenshots/investigation.png)

## What the demo shows

| | |
|---|---|
| ![Extraction playground](docs/screenshots/playground.png) | ![Three-way comparison](docs/screenshots/invoice-detail.png) |
| **Extraction playground.** The PDF next to the extracted fields; edit and revalidate before accepting. Highlights use exact text matches and are unavailable on scans. | **Three-way match.** Invoice, PO and receipts per line; code flags the price difference against its tolerance. |
| ![Evidence for a cited claim](docs/screenshots/evidence.png) | ![Review queue](docs/screenshots/review-queue.png) |
| **Cited evidence.** Each claim opens the exact record the validator checked, with the cited value highlighted in the contract clause. | **Human review.** Accept or override with a reason. Reviews are append-only and change nothing else. |

**Who decides what:** code computes every amount, detects every exception, checks every citation and sets the final label. The model only proposes. Nothing is paid, posted or approved. The [About page](docs/screenshots/about.png) in the app explains the pipeline and the measured results.

## Quick start

Prerequisites: [uv](https://docs.astral.sh/uv/) 0.13+ (installs Python 3.13), Node.js 22.13+ or 24+, pnpm 10, and Docker Desktop (for the database only; the apps run natively). `pnpm run doctor` checks the toolchain.

```bash
pnpm run setup        # locked installs for backend and frontend
pnpm run db:up        # PostgreSQL 18 + pgvector on 127.0.0.1:5434
pnpm run db:migrate   # apply the Alembic migrations
cp backend/.env.example backend/.env            # optional: the defaults match the Docker database
cp frontend/.env.example frontend/.env.local    # optional
```

For recorded B and C, fetch the pinned bge-small embedding model from Hugging Face once **before starting the backend**. The download is checked by SHA-256. Without the model, the demo uses a hashing embedder and offers configuration A only. If you download the model while the backend is running, restart the backend before seeding so it picks up the model.

```bash
uv --directory backend run python -c "from ledgerlens.retrieval.embeddings import FastEmbedEmbedder; FastEmbedEmbedder(allow_download=True)"
```

Start the apps in two terminals.

```bash
pnpm run dev:backend  # http://localhost:8000 (API docs at /docs)
pnpm run dev:frontend # http://localhost:3000
```

## Demo journey (offline, no API key, no cost)

1. **Seed the demo** while the backend runs: `pnpm run demo:seed`. It loads eight development cases through the public API (sample PDF, rules extraction, acceptance, investigations A and recorded B and C) and prints what it created, in about four minutes on a laptop CPU. Each run creates new workspaces. A failed or interrupted investigation stops the seed with a nonzero exit code and leaves the workspaces available for inspection. Unavailable modes are listed and skipped.
2. **Cases** (`http://localhost:3000/cases`): open *inv-001: Hard hat superseded*.
3. **Workspace → Open playground:** select a field to see where it is printed in the PDF. The seeded extraction is accepted, so it is read-only; to edit fields and watch the validation change, load another case, add its sample PDF and extract it.
4. **Invoice history → HH/26/0412:** the Matching tab shows the unit price 315.00 against the PO's 298.00, beyond the 1% tolerance.
5. **Investigate:** with the pinned model installed, compare A (rules), B (fixed retrieval + one model call) and C (agent). Open C: the decision path, the cited claims, the financial impact computed by code, and the tool trace. Click `contract:C-77/A2#chunk:2` to see the clause and the highlighted price.
6. **Human review:** enter your name and accept, or override with another label and a reason. The review appears in the history and in the **Review** queue; the recommendation itself never changes.
7. Other seeded cases: *inv-003* (conflicting evidence, abstention), *inv-011* (a duplicate supersedes a quantity exception), *inv-014* (a prompt injection planted in a contract chunk), *doc-0007* (a clean invoice routed clear).

Live AI is off by default. It needs an armed server, a budget and a confirmation per request, and the UI never sends one.

## Commands (repo root)

| Command | Does |
|---|---|
| `pnpm run check` | Lint, typecheck, tests, API contract check, production build |
| `pnpm run check:db` | PostgreSQL tests on throwaway databases (needs `db:up`), including the end-to-end API journey |
| `pnpm run check:reference` | Byte-exact rebuild of the v1 reference dataset |
| `pnpm run demo:seed` | Load the offline demo cases into a running backend (`-- --api URL` for another port) |
| `pnpm run smoke` | Headless-browser smoke test of every screen at desktop and phone width (needs the servers and the seed; uses a local Chrome or Edge, or `CHROME_PATH`) |
| `pnpm run api:types` | Regenerate the OpenAPI schema and the typed frontend client |
| `pnpm run db:up` / `db:down` / `db:migrate` | Start, stop and migrate the development database |
| `pnpm run db:destroy` | Stop the database **and delete all its data** |

## Measured results

The one pre-registered held-out benchmark (M6, gpt-6-luna, three repetitions, $0.34) found that **no configuration qualified**: B and C missed the wrong-accepted and abstention-recall gates. Details, numbers and caveats are in [`docs/EVALUATION.md`](docs/EVALUATION.md) and `evaluations/results/2026-12-20-m6-investigation-heldout-luna/`. The data is synthetic and small; nothing here claims production accuracy or savings.

## Repository layout

| Path | Contents |
|---|---|
| `backend/` | Python 3.13, FastAPI modular monolith, SQLAlchemy 2, Alembic, uv |
| `frontend/` | Next.js 16 (App Router), TypeScript strict, Tailwind 4, TanStack Query, shadcn/ui, pdf.js |
| `evaluations/` | Datasets, experiment configs and frozen results |
| `docs/` | [Product spec](docs/PRODUCT-SPEC.md), [architecture](docs/ARCHITECTURE.md), [tech stack](docs/TECH-STACK.md), [visual guide](docs/VISUAL-GUIDE.md), [evaluation](docs/EVALUATION.md), [M7 plan](docs/M7-PLAN.md), ADRs, learning notes |
| `infra/` | Docker Compose for the local database |
| `scripts/` | Toolchain doctor, API contract check, browser smoke test |
| `AGENTS.md`, `CLAUDE.md` | Instructions for coding agents |

## Working with AI coding agents

Claude Code and Codex share instructions through `AGENTS.md` and project state through `docs/STATUS.md`. The review and handoff procedure is in [`docs/AGENT-WORKFLOW.md`](docs/AGENT-WORKFLOW.md).
