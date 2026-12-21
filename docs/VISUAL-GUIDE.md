# Visual guide

Diagrams of how LedgerLens fits together **today**. Each box is colour-coded by status. Versions and details are in [TECH-STACK.md](TECH-STACK.md), and design rationale is in [ARCHITECTURE.md](ARCHITECTURE.md). The diagrams are Mermaid, which GitHub renders natively.

**Status colours:** 🟩 implemented and verified · 🟦 configured and verified, but not used by app code · 🟨 configured but deferred (not run) · ⬜ planned (not in the repo). Last checked 2026-12-20.

## 1. Overall system architecture

```mermaid
flowchart LR
    user(["AP user<br/>browser"])

    subgraph FE["frontend/ - Next.js 16"]
        page["Demo UI (M7.1-M7.5): Cases, Workspace,<br/>Extraction playground (pdf.js),<br/>Invoice history, three-way comparison,<br/>Investigation: A/B/C, evidence, trace,<br/>human review panel, review queue, About<br/>openapi-fetch + TanStack Query"]
    end

    subgraph BE["backend/ - FastAPI modular monolith"]
        health["GET /api/health"]
        demoapi["Demo API (M7.1-M7.5, ADR-0012)<br/>/meta, /demo-cases, /workspaces,<br/>/documents, /extractions, /validate, /jobs,<br/>/invoices (history, detail, comparison),<br/>/investigations (rules, recorded, gated live)<br/>/recommendations/{id}/reviews, /workspaces/{id}/review-queue<br/>RFC 9457 problems, decimal strings"]
        features["Feature packages:<br/>extraction, matching, retrieval,<br/>investigation, review"]
    end

    subgraph DATA["Data"]
        pg[("PostgreSQL 18<br/>+ pgvector<br/>workspace-scoped rows")]
        files[("backend/var/documents<br/>PDFs by SHA-256")]
    end

    llm["OpenAI Responses API<br/>(extraction; mocked tests only,<br/>no live call yet)"]
    emb["Embedding providers"]

    user --> page
    page -- "fetch JSON" --> health
    page -- "typed fetch, job polling" --> demoapi
    seed["pnpm run demo:seed<br/>(public API, offline modes only)"] --> demoapi
    smoke["pnpm run smoke<br/>(headless Chrome over CDP)"] --> page
    demoapi --> features
    demoapi --> pg
    demoapi --> files
    demoapi -. "live mode: armed + confirmed + budget<br/>(mocked in tests)" .-> llm
    features -.-> pg
    features -.-> llm
    features -.-> emb

    classDef done fill:#d4edda,stroke:#28a745,color:#000
    classDef ready fill:#d6e9f8,stroke:#1f6feb,color:#000
    classDef planned fill:#f2f2f2,stroke:#999,stroke-dasharray:4 3,color:#555
    classDef deferred fill:#fff3cd,stroke:#d4a72c,color:#000
    class page,health,demoapi done
    class pg,files done
    class llm deferred
    class seed,smoke done
    class features,emb planned
```

M7 (M7.1 to M7.5) is implemented end to end: the API (workspaces, documents, background extraction jobs, validation, acceptance, invoice history, the three-way comparison, investigations with configurations A, B and C, and append-only human reviews with a review queue) and its screens. Recorded B and C replay the frozen 2026-12-19 run through today's tools and validator, verified against its request hashes and trace. The UI never sends a live request. `pnpm run demo:seed` loads the offline demo through the same API, and `pnpm run smoke` checks every screen in a headless browser. Dashed boxes are planned. AI components always sit behind deterministic backend code (see AGENTS.md, *Financial and AI safety rules*). The detailed processing pipeline is in [PRODUCT-SPEC.md §3](PRODUCT-SPEC.md#3-pipeline).

## 2. Local development environment

```mermaid
flowchart TB
    subgraph HOST["Windows 11 host - apps run natively"]
        browser["Browser"]
        next["Next.js dev server<br/>localhost:3000<br/>pnpm run dev:frontend"]
        uvi["Uvicorn + FastAPI<br/>localhost:8000<br/>pnpm run dev:backend"]
        native[("Native PostgreSQL 17 :5432<br/>and 18 :5433<br/>NOT used by LedgerLens")]
        pgadmin["pgAdmin<br/>optional"]
    end

    subgraph DOCKER["Docker Desktop - WSL 2 VM, about 2 GB RAM"]
        ctr[("ledgerlens-postgres-1<br/>container port 5432")]
        vol[["volume<br/>ledgerlens_pgdata"]]
    end

    browser --> next
    browser -- "CORS: localhost:3000 allowed" --> uvi
    uvi -. "configured, not yet used" .-> ctr
    pgadmin -- "127.0.0.1:5434" --> ctr
    ctr --- vol

    classDef done fill:#d4edda,stroke:#28a745,color:#000
    classDef ready fill:#d6e9f8,stroke:#1f6feb,color:#000
    classDef outside fill:#fff,stroke:#bbb,color:#888
    class next,uvi,browser done
    class ctr,vol ready
    class native,pgadmin outside
```

| Service | Address | Start | Stop |
|---|---|---|---|
| Frontend | http://localhost:3000 | `pnpm run dev:frontend` | Ctrl+C |
| Backend API / docs | http://localhost:8000/api, `/docs` | `pnpm run dev:backend` | Ctrl+C |
| PostgreSQL + pgvector | 127.0.0.1:5434 (loopback only) | `pnpm run db:up` | `pnpm run db:down` |

## 3. Frontend and backend communication

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant N as Next.js (:3000)
    participant A as FastAPI (:8000)

    B->>N: GET /cases  (/ redirects here)
    N-->>B: Prerendered HTML + JS bundle
    Note over B: Top bar BackendStatus (TanStack Query, every 30 s)
    B->>A: GET /api/health  (Origin: http://localhost:3000)
    A->>A: CORSMiddleware checks Origin against LEDGERLENS_CORS_ORIGINS
    A-->>B: 200 {"status":"ok","version":"0.1.0"} + Access-Control-Allow-Origin
    alt 200
        B->>B: Green dot: "API v0.1.0"
    else network error / non-2xx (problem+json)
        B->>B: Red dot: "API unreachable"
    end
```

The browser calls the API directly, using `NEXT_PUBLIC_API_BASE_URL` (default `http://localhost:8000`). Next.js does not proxy API calls.

**The contract (M7.1, ADR-0012):** `pnpm run api:types` exports the OpenAPI schema without a server to `frontend/src/lib/api/openapi.json` and generates `schema.d.ts` with `openapi-typescript`; `pnpm run api:check` (part of `pnpm run check`) fails if either is stale. Slow work is a job: `POST` returns `202` with the job, and the client polls `GET /api/jobs/{id}` until it is `succeeded`, `failed` or `interrupted`. The frontend calls it through one `openapi-fetch` client typed by those types, with TanStack Query hooks (`useJob` polls every second until a terminal status).

## 4. Backend internal structure

```mermaid
flowchart TB
    entry["uvicorn ledgerlens.main:app"]
    main["main.py<br/>create_app(settings)"]
    cfg["core/config.py<br/>Settings via pydantic-settings<br/>LEDGERLENS_* env vars + backend/.env"]
    log["core/logging.py<br/>JSON formatter, uvicorn routed through it"]
    cors["CORSMiddleware"]
    router["api/router.py<br/>APIRouter prefix /api"]
    health["api/health.py<br/>GET /health -> HealthResponse"]
    demoapi["api/ demo routers (M7.1-M7.5)<br/>meta, demo, documents, extractions, jobs,<br/>invoices (read-only views of stored outcomes),<br/>investigations (runs, recommendations, evidence),<br/>reviews (append-only, no side effects; queue)<br/>schemas.py (decimal strings), problems.py (RFC 9457)<br/>export_openapi.py (pnpm run api:types)"]
    demo["demo/ (M7.1-M7.3, ADR-0012)<br/>catalogue (dev datasets, hash-checked)<br/>storage (PDF checks, content-addressed)<br/>extraction modes: rules / recorded (verified) / live (gated)<br/>jobs (one active per target, budget reservations)<br/>workspaces (load case, contracts, accept + match)<br/>investigations (rebuild the case, run A/B/C)<br/>recorded (verified replay of the frozen run)<br/>seed (pnpm run demo:seed, over HTTP)"]
    extr["extraction/schema.py + validation.py + amounts.py<br/>strict Invoice schema (Decimal)<br/>arithmetic: valid / rounding_warning / invalid<br/>printed-amount normaliser (Pipeline B)<br/>rules_baseline.py (v1) + rules_v2.py + ocr.py"]
    tess["Tesseract 5 CLI (system install, ADR-0005)<br/>subprocess, no shell, timeout<br/>5.5.3 installed; mocked + real-engine tests"]
    synth["synthetic/<br/>generator + templates T1–T4<br/>seeded scans (pypdfium2 + Pillow)<br/>tuning / dev dataset builders<br/>embedded fonts for new datasets (ADR-0007)<br/>scenarios: frozen matching specs (M3)"]
    feat["ledgerlens/{feature}/<br/>router + schemas + service + models"]
    db["db/ engine + session (SQLAlchemy 2, psycopg 3)<br/>migrations/ (Alembic): 0001 pgvector, 0002 domain tables, 0003 match outcome, 0004 contract chunks (pgvector HNSW),<br/>0005 workspaces (composite FKs), 0006 document / job / extraction,<br/>0007 live-charge ledger, job-extraction binding,<br/>0008 workspace contracts, investigation runs, recommendations,<br/>0009 reviews; recommendation + review immutable (trigger)<br/>tests: throwaway databases (check:db)"]
    evalh["evaluation/<br/>harness + providers: rules v1/v2, replay mock, openai<br/>budget cap, leakage checks, run manifest<br/>series runner + series ledger, amount analysis<br/>compare (paired + breakdowns)<br/>matching_eval: clean + end-to-end detection (M3)<br/>retrieval_eval: BM25 / dense / hybrid (M4)<br/>investigation_eval: A / B / C (M5)"]
    inv["investigation/ (M5, ADR-0010)<br/>7 scoped read-only tools, version rule,<br/>decision tables, citation validator,<br/>runner A / B / C with budgets<br/>mock + scripted + OpenAI agent providers"]
    openai["OpenAI API<br/>(live runs need --allow-live;<br/>2 approved prototype runs)"]
    tests["tests/<br/>test_health.py, test_logging.py,<br/>extraction/, evaluation/ (mocked HTTP)"]

    entry --> main
    main --> cfg
    main --> log
    main --> cors
    main --> router
    router --> health
    router --> demoapi
    demoapi --> demo
    demo --> extr
    demo --> db
    demo -- "A / B / C on the workspace's case" --> inv
    demo -. "live mode only (mocked in tests)" .-> openai
    router -.-> feat
    feat -.-> db
    tests --> main
    tests --> extr
    tests --> evalh
    evalh --> extr
    evalh -.-> openai
    evalh --> inv
    tests --> inv
    inv -- "scoped contract search<br/>(supplier; workspace in the demo)" --> db
    inv -. "agent calls (mocked tests only)" .-> openai
    extr -.-> tess
    tests --> synth
    synth --> extr

    classDef done fill:#d4edda,stroke:#28a745,color:#000
    classDef planned fill:#f2f2f2,stroke:#999,stroke-dasharray:4 3,color:#555
    classDef deferred fill:#fff3cd,stroke:#d4a72c,color:#000
    class entry,main,cfg,log,cors,router,health,demoapi,demo,tests,extr,evalh,openai,synth,inv done
    class feat planned
    class db done
    class tess done
```

NestJS mapping: `create_app()` ≈ `NestFactory.create()` + `AppModule`, `APIRouter` ≈ a controller, Pydantic models ≈ DTOs, `Settings` ≈ `ConfigService`. Features will be **packages grouped by domain** (like Nest modules), not global `models/` and `services/` folders. `extraction/` (M2 step 1) is pure domain code so far, with no router and no database. Tesseract (M2 step 8) is a system program, verified on the dev machine against the tuning scans. CI does not install it, so its integration test is skipped there.

## 5. Docker, PostgreSQL and pgvector

```mermaid
flowchart LR
    cmd["pnpm run db:up<br/>docker compose -f infra/compose.yaml up -d --wait"]
    envf["infra/.env (optional, git-ignored)<br/>POSTGRES_USER / PASSWORD / DB / PORT"]
    compose["infra/compose.yaml"]
    img["image<br/>pgvector/pgvector:0.8.7-pg18-trixie"]

    subgraph C["container ledgerlens-postgres-1 (mem_limit 512m)"]
        pgsrv[("PostgreSQL 18.7<br/>shared_buffers 128MB<br/>max_connections 30")]
        ext["extension vector 0.8.7"]
        hc{{"healthcheck<br/>pg_isready -h 127.0.0.1"}}
    end

    init["infra/postgres/init/01-extensions.sql<br/>CREATE EXTENSION vector<br/>runs on FIRST volume init only"]
    vol[["ledgerlens_pgdata<br/>/var/lib/postgresql"]]
    mig["Alembic migration 0001<br/>CREATE EXTENSION IF NOT EXISTS vector"]
    host["127.0.0.1:5434 (host)"]

    cmd --> compose
    envf -.-> compose
    compose --> img --> pgsrv
    init --> ext
    pgsrv --- ext
    pgsrv --- vol
    hc --> pgsrv
    host -- "port map to 5432" --> pgsrv
    mig -.-> ext

    classDef ready fill:#d6e9f8,stroke:#1f6feb,color:#000
    classDef planned fill:#f2f2f2,stroke:#999,stroke-dasharray:4 3,color:#555
    class cmd,compose,img,pgsrv,ext,hc,init,vol,host ready
    class envf planned
    class mig done
```

`infra/.env` is drawn as planned because it doesn't exist yet: the defaults are in use. Data survives `db:down`, and **`db:destroy` deletes the volume and all data.**

## 6. Dependency and package management

```mermaid
flowchart TB
    root["package.json (root)<br/>scripts only, no dependencies"]

    subgraph PY["backend/ (Python)"]
        pyproj["pyproject.toml<br/>deps + dev group + tool config"]
        uvlock["uv.lock"]
        venv[".venv/ (git-ignored)"]
        pyver[".python-version = 3.13"]
    end

    subgraph JS["frontend/ (Node)"]
        pkg["package.json"]
        plock["pnpm-lock.yaml"]
        nm["node_modules/ (git-ignored)"]
        pws["pnpm-workspace.yaml<br/>ignoredBuiltDependencies only"]
    end

    root -- "uv --directory backend" --> pyproj
    root -- "pnpm --dir frontend" --> pkg
    pyver --> pyproj
    pyproj -- "uv lock" --> uvlock
    uvlock -- "uv sync --locked" --> venv
    pkg -- "pnpm install" --> plock
    plock -- "pnpm install --frozen-lockfile" --> nm
    pws -.-> pkg

    classDef done fill:#d4edda,stroke:#28a745,color:#000
    class root,pyproj,uvlock,venv,pyver,pkg,plock,nm,pws done
```

The two projects are fully independent: separate manifests and lockfiles, and no workspace linking them ([ADR-0001](decisions/0001-monorepo-modular-monolith.md)). To add a backend dependency, run `cd backend && uv add <pkg>` (or `uv add --dev <pkg>`). To add a frontend one, run `cd frontend && pnpm add <pkg>`. Commit the updated lockfile.

## 7. Development, testing and quality workflow

```mermaid
flowchart LR
    start(["Task from docs/STATUS.md"]) --> branch["git switch -c feat/..."]
    branch --> code["Implement + tests"]
    code --> check{"pnpm run check"}

    subgraph CHECK["pnpm run check"]
        direction TB
        l["lint<br/>ruff check + format --check, eslint"]
        t["typecheck<br/>mypy --strict, next typegen + tsc"]
        p["test<br/>pytest, node --test (frontend)"]
        b["build<br/>next build"]
        l --> t --> p --> b
    end

    check --- CHECK
    check -- "fail" --> code
    check -- "pass" --> review["Independent review<br/>/codex:review or Claude review"]
    review --> triage{"Findings valid?"}
    triage -- "fix" --> code
    triage -- "done (max 2 rounds)" --> status["Update docs/STATUS.md<br/>+ TECH-STACK / VISUAL-GUIDE if affected"]
    status --> commit["Commit, push branch, PR<br/>(with user approval)"]

    classDef done fill:#d4edda,stroke:#28a745,color:#000
    class start,branch,code,check,l,t,p,b,review,triage,status,commit done
```

Full procedure: [AGENT-WORKFLOW.md](AGENT-WORKFLOW.md). Normal tests never call paid LLM APIs.

## 8. CI/CD configuration and status

```mermaid
flowchart LR
    trig["Trigger:<br/>pull_request, push to main"]

    subgraph WF[".github/workflows/ci.yml (ubuntu-latest, contents: read)"]
        direction TB
        subgraph BJ["job: backend"]
            b1["checkout"] --> b2["setup-uv 0.13.10"] --> b3["uv sync --locked"] --> b4["ruff check + format --check"] --> b5["mypy"] --> b6["pytest"]
        end
        subgraph FJ["job: frontend"]
            f1["checkout"] --> f2["pnpm + Node 22"] --> f3["pnpm install --frozen-lockfile"] --> f4["lint"] --> f5["typecheck"] --> f6["build"]
        end
    end

    pgsvc[("Postgres service container<br/>for integration tests (M3)")]
    evalwf["Manual model-evaluation workflow"]
    deploy["Deployment / CD"]

    trig --> WF
    BJ -.-> pgsvc

    classDef deferred fill:#fff3cd,stroke:#d39e00,color:#000
    classDef planned fill:#f2f2f2,stroke:#999,stroke-dasharray:4 3,color:#555
    class trig,b1,b2,b3,b4,b5,b6,f1,f2,f3,f4,f5,f6 deferred
    class pgsvc,evalwf,deploy planned
```

**Status: deferred.** The workflow is committed and its steps mirror `pnpm run check`, but no GitHub Actions run has been observed or checked from the dev machine. It is not an acceptance gate for now (user decision: core implementation first). There is no deployment, and none is configured.

---

## Keeping this file accurate

Update the affected diagram, and the status colours, in the same change that alters architecture, infrastructure, ports, tooling or workflow (see AGENTS.md). When unsure whether something is *verified*, mark it *configured*.
