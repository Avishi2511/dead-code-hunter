<div align="center">

# 🪦 Dead Code Hunter

### Finds the code your Python project no longer runs, and shows you the evidence before you delete a line

[![Live](https://img.shields.io/badge/live-dead--code--hunter.vercel.app-black?logo=vercel&logoColor=white)](https://dead-code-hunter.vercel.app)
[![Backend](https://img.shields.io/badge/backend-FastAPI-009688?logo=fastapi&logoColor=white)](backend)
[![Frontend](https://img.shields.io/badge/frontend-React%2019%20%2B%20TypeScript-61DAFB?logo=react&logoColor=white)](frontend)
[![Python](https://img.shields.io/badge/python-3.12+-3776AB?logo=python&logoColor=white)](backend)
[![Tests](https://img.shields.io/badge/tests-108%20passing-brightgreen)](backend/tests)

**[Try it](https://dead-code-hunter.vercel.app) · [What it finds](#-what-it-finds) · [Why this is hard](#-why-this-is-a-hard-problem) · [Architecture](#-architecture) · [How it decides](#-how-it-decides-what-is-dead) · [Running it](#-running-it)**

</div>

---

Every long-lived codebase collects dead code: the endpoint nobody calls since
the v2 rewrite, the helper that outlived its only caller, the dependency still
pinned in `requirements.txt` three refactors later. Nobody deletes it, because
nobody is sure. Python makes that hard: names get resolved at runtime,
frameworks call your functions through decorators, and plugins arrive as
strings in config files.

**Dead Code Hunter gives you a reason to be sure.** Paste a GitHub repository
and it builds a graph of the whole project, works out what production code can
actually reach, and reports everything it can't. For each finding you get a
confidence level and the evidence behind it, both for and against. When you
pick what to remove, it hands you a validated `git apply` patch. It never
imports, installs or runs the code it analyzes, and it never touches your
repository.

## 🔦 Demo

Scanning [`fixtures/haunted-fastapi`](fixtures/haunted-fastapi), a demo app
seeded with dead code and with traps that look dead but aren't:

```text
$ uv run dch scan ../fixtures/haunted-fastapi
local/haunted-fastapi: 23 Python files, 23 modules, 60 symbols
25 findings, ~79 lines of potential cleanup
   98% high   unreachable_code  app/utils.py:30  parse
   95% high   unused_import     app/routers/users.py:1  json
   95% high   unused_route      app/routers/users.py:22  GET /api/users/{user_id}
   93% high   unused_function   app/services/users.py:20  _hash_password
   92% high   unused_dependency pyproject.toml:15  requests
   90% high   unused_route      app/routers/legacy.py:9  GET /legacy/lookup
   90% high   unused_function   app/services/legacy.py:1  legacy_lookup
   …
   70% medium unused_function   app/dispatch.py:4  handle_created
   55% low    unused_module     app/plugins/audit.py:1  app/plugins/audit.py
```

Every finding says *why*. Two of the traps:

```text
handle_created            70% medium
  + No references to `handle_created` anywhere in the project
  + Not referenced by any test
  − Module uses dynamic attribute access (getattr/importlib/globals)
      ↳ dispatch() calls getattr(sys.modules[__name__], f"handle_{name}"), so it may be live

app/plugins/audit.py      55% low
  + No imports to `app/plugins/audit.py` anywhere in the project
  − Module path `app.plugins.audit` appears in a string at app/config.py:5
  − The project imports modules dynamically (importlib / __import__)
```

The tool doesn't hide what it's unsure about. It lowers the confidence and
tells you why, so `--min-level high` only removes what it can defend.

## 🧾 What it finds

| Finding | Example |
|---|---|
| `unused_function` / `unused_class` / `unused_method` | A helper whose last caller was deleted, or a Pydantic schema no route uses any more |
| `unused_variable` | A module-level `LEGACY_FLAG = True` nobody reads |
| `unused_import` | `import json` in a file that never uses it |
| `unused_module` | A whole file nothing imports, directly or through `__init__` re-exports |
| `unused_route` | A FastAPI endpoint on a router that is never mounted, or shadowed by an earlier route with the same path |
| `unused_dependency` | A package in `pyproject.toml` / `requirements.txt` that no code, CLI command or tool config uses |
| `unreachable_code` | Statements after a `return`, `raise`, `break` or `continue`, or behind `if False:` |

Findings reached only from tests come back as *test-only*, at lower
confidence, rather than as dead.

## 🧩 Why this is a hard problem

| Naive approach | What breaks | What Dead Code Hunter does instead |
|---|---|---|
| "No other file mentions the name" (grep, most unused-name linters) | Two dead functions that call each other look used. A name used *only* by other dead code is never reported | **Reachability from real entry points**: `uvicorn` / `gunicorn` / Celery commands in Dockerfiles, Procfiles, CI, compose files and README code blocks, `[project.scripts]`, `__main__` blocks, migrations. Whatever they can't reach is dead, including dead clusters |
| Treat framework code like plain Python | FastAPI handlers, `Depends(...)` targets, Pydantic validators, SQLAlchemy hooks and Celery tasks have no callers in your code, so they all get flagged | Framework models: a route is live only if its router is mounted on a live app, a dependency only if a live route uses it, and validators, hooks and tasks count as roots |
| Trust the static view completely | `getattr(module, f"handle_{x}")`, plugin paths in config strings and untyped objects (`request.app.state.service.run()`) defeat static analysis | Dynamic access, string mentions and unknown decorators **lower confidence**. A call on an object of unknown type keeps every same-named method on a live class alive. Doubt also flows down: code reachable only through a doubtful caller can't score *high* |
| Delete what the tool says | One wrong finding removes a function that is still called, and the app breaks in production | Optional type-checker verification (basedpyright or Jedi) per candidate. Cleanups come out as a **patch you apply yourself**, checked with `compileall`, ruff (F401/F811/F821) and basedpyright against the original tree |

## 🏗 Architecture

```mermaid
flowchart LR
    subgraph Browser["Browser: React + TypeScript"]
        UI["Dashboard · findings & evidence<br/>code graph · cleanup planner<br/>diff viewer · patch download"]
    end

    UI <-->|"REST: start, then poll<br/>/api/scans · /api/cleanups"| API

    subgraph Backend["FastAPI service (dch_api)"]
        API["routes/ + jobs/<br/>inline or background runner"]
        DB[("Postgres / SQLite<br/>scans · findings · cleanups")]
        API --> DB
    end

    API -->|"scan / cleanup job"| Source

    subgraph Analyzer["Analyzer (dch): never runs your code"]
        Source["source/<br/>GitHub tarball or local dir<br/>safe extraction · limits"]
        Graph["python/ + graph/<br/>libcst parse · imports · types<br/>reference edges"]
        Frameworks["frameworks/ + deps/<br/>entry points · FastAPI routes<br/>Celery · Pydantic · manifests"]
        Engine["engine/<br/>reachability · detectors<br/>confidence + evidence"]
        Verify["verify/<br/>basedpyright or Jedi<br/>double-check candidates"]
        Cleanup["cleanup/ + validate/<br/>transforms · patch · report<br/>compileall · ruff · pyright"]

        Source --> Graph --> Frameworks --> Engine
        Engine <--> Verify
        Engine --> Cleanup
    end

    style Engine fill:#b8394a,color:#fff,stroke:#8a2a37
    style Cleanup fill:#f8f9fa,color:#000,stroke:#adb5bd
```

## 🎯 How it decides what is dead

### 1. Build the graph

Every module, class, function, method, variable, import, route and declared
dependency becomes a node. Edges record how they use each other: `calls`,
`references`, `imports`, `inherits`, `overrides`, `includes_router`,
`depends_on`, and so on. Names are resolved through imports, re-exports,
`self.x` attributes, return annotations and typed locals. When a call can't be
resolved, such as `.handle_chat` on an object whose type is unknown, a
conditional `maybe_calls` edge links it to every method with that name. The
edge only counts once that method's class is reachable.

### 2. Walk from the entry points

```mermaid
flowchart TD
    R["Roots<br/>uvicorn app.main:app · celery -A · __main__<br/>project scripts · migrations · framework hooks"] --> A["app = FastAPI()"]
    A -->|includes_router| U["users.router"]
    U -->|handles| H["GET /api/users/{id}"]
    H -->|calls| S["services.get_user"]
    S -->|calls| Q["repo.UserRepo.find"]

    L["legacy.router<br/>(never mounted)"] -->|handles| LH["GET /legacy/lookup"]
    LH -->|calls| LL["legacy_lookup"]

    style R fill:#2f9e44,color:#fff,stroke:#2b8a3e
    style L fill:#b8394a,color:#fff,stroke:#8a2a37
    style LH fill:#b8394a,color:#fff,stroke:#8a2a37
    style LL fill:#b8394a,color:#fff,stroke:#8a2a37
```

Anything production roots can reach is **live**. Anything only tests reach is
**test-only**. Everything else is **dead**, and that includes code that is
"used", but only by other dead code.

### 3. Score the evidence

Each candidate starts from a base score for its type. Evidence then moves it
up or down:

| Supports (+) | Weakens (−) |
|---|---|
| No references anywhere | The name appears in a string literal or config file |
| Only referenced by other dead code | The module uses `getattr`, `importlib` or `globals()` |
| Not referenced by any test | An unknown decorator may register or wrap it |
| A type checker found no references | Its class inherits from an external base, so it may be an override |
| Not exported in `__all__` | `.name` is accessed on an object of unknown type |
| | It is only reached through a dead caller that may itself be live |

**High** is 85 or above, **medium** 65 or above, **low** below 65. Cleanups
default to high-confidence findings. Anything else you select explicitly. If a
finding is wrong, mark it alive and the tool writes an `[[ignore]]` rule to
`.deadcodehunter.toml`, so the next scan respects it.

### Measured, not hoped

[`fixtures/haunted-fastapi`](fixtures/haunted-fastapi) holds **22 planted
dead items** and **40 traps that must never be flagged**: a `getattr`
dispatcher, plugins loaded from config strings, `Depends` targets, validators,
Celery tasks, re-exports and more. The golden tests in
[`backend/tests/golden`](backend/tests/golden) require **≥ 95% precision at
high confidence** and **≥ 80% recall**. They also apply the generated patch
with `git apply` and rescan to check that the cleanup is complete.

## 🛠 Tech stack

| Layer | Technology |
|---|---|
| Analyzer | Python 3.12, [libcst](https://github.com/Instagram/LibCST) (parsing + scope metadata), own graph and reachability engine |
| Verification | basedpyright over LSP, with a pure-Python Jedi fallback |
| Validation | `compileall`, ruff (F401/F811/F821), basedpyright, each diffed against the original tree |
| API | FastAPI, Pydantic v2, SQLAlchemy 2, Alembic |
| Storage | Postgres in production (e.g. Neon), SQLite locally |
| Frontend | React 19, TypeScript, Vite, Tailwind, TanStack Query, React Flow (code graph), react-diff-view |
| Hosting | Vercel: static frontend + one Python function, plus a daily cleanup cron |
| Testing | pytest (unit, golden and API tests), Vitest |

## 📁 Project structure

```text
backend/
  src/dch/              the analyzer (also usable as a CLI: `dch scan`, `dch cleanup`)
    source/             GitHub tarball + local directory providers, safe extraction, size limits
    python/             libcst collection, import/expression resolution, references, unreachable code
    graph/              node/edge model and conditional reachability
    frameworks/         entry points, FastAPI routes/includes/mounts, Pydantic/SQLAlchemy/Celery hooks
    deps/               manifest parsing, import-name map, implicit-usage rules (data/*.toml)
    engine/             liveness, detectors, confidence scoring + evidence
    verify/             basedpyright (LSP) and Jedi reference verification
    cleanup/            AST transforms, overlap/cascade handling, diff, patch + Markdown report
    validate/           compileall / ruff / type-check validation against a baseline
  src/dch_api/          FastAPI service: routes, services, job runner, SQLAlchemy models
  migrations/           Alembic
  tests/                unit, golden (haunted-fastapi) and API tests
frontend/
  src/pages/            Home, Dashboard, Findings, FindingPage, GraphPage, CleanupPage
  src/api/              typed client generated from the backend's OpenAPI schema
fixtures/haunted-fastapi/   seeded demo app + expected.json (dead items, traps, targets)
api/index.py, vercel.json   the only Vercel-specific files
```

## 🚀 Running it

You need Python 3.12 with [uv](https://docs.astral.sh/uv/) and Node 18+. No
Docker, no external database: local runs use SQLite.

### Web app

```bash
# API on :8000
cd backend
uv sync --extra basedpyright --extra api
uv run uvicorn dch_api.main:app_factory --factory --reload   # docs at http://127.0.0.1:8000/docs

# UI on :5173 (proxies /api to :8000)
cd frontend
npm install
npm run dev
```

### CLI only

```bash
cd backend
uv run dch scan ../fixtures/haunted-fastapi -o scan.json          # or --github owner/repo [--ref main] [--subdir backend]
uv run dch cleanup <dir> --min-level high --out-dir out/          # writes a patch + CLEANUP_REPORT.md; your repo is untouched
git apply out/dead-code-cleanup.patch                             # run in the target repository, then run its tests
uv run dch cleanup <dir> --select <finding-id>:mark_alive         # record an ignore rule instead
```

### Tuning a scan (`.deadcodehunter.toml` in the scanned repo)

```toml
[roots]
modules = ["app/worker.py"]          # extra entry points the scanner can't discover

[[ignore]]
target = "app/plugins/*"             # glob over file paths or file#qualname
reason = "loaded by name from settings.PLUGINS"
```

### Tests

```bash
cd backend && uv run pytest && uv run ruff check src tests
cd frontend && npm test && npm run build
sh scripts/gen-api-types.sh --check   # fails if frontend/src/api/schema.d.ts is out of date
```

### Environment variables

All of them are optional locally. See [`.env.example`](.env.example).

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Postgres connection string. Defaults to `sqlite:///./dch_dev.db` |
| `GITHUB_TOKEN` | Raises the GitHub API rate limit for repository downloads |
| `JOB_RUNNER` | `inline` (run inside the request, for serverless) or `background` (worker thread) |
| `VERIFIER` | `auto` · `basedpyright` · `jedi` · `none` |
| `SCAN_TIME_BUDGET_S` | Optional stages (verification, static checks) are skipped with a warning past this budget |
| `MAX_PY_FILES`, `MAX_TARBALL_MB` | Size limits for scanned repositories |
| `MAINTENANCE_TOKEN`, `CRON_SECRET` | Bearer token for `/api/maintenance/purge`. Set both to the same value on Vercel |
| `SERVE_STATIC` | Serve `frontend/dist` from the API process (non-Vercel hosts) |

### Deploying

**Vercel**: `vercel.json` builds the Vite app and serves `api/index.py`. Set
`DATABASE_URL` (Neon or any Postgres, and run `alembic upgrade head` once),
`JOB_RUNNER=inline`, plus `MAINTENANCE_TOKEN` and `CRON_SECRET` set to the
same value. `scripts/export-requirements.sh` regenerates the root
`requirements.txt` from `uv.lock`.

**Anywhere else**: run `npm run build`, then
`uvicorn dch_api.main:app_factory --factory` with `JOB_RUNNER=background` and
`SERVE_STATIC=true`.

---

<div align="center">

Built by [Avishi Mittal](https://github.com/Avishi2511)

</div>
