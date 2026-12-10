# Graph-Based Agentic Data Knowledge Base

Ask natural-language questions about your data - from uploaded CSVs **or a live
database** (SQLite, PostgreSQL, MySQL, Trino, ClickHouse) - and get accurate,
grounded answers. The system discovers table relationships, represents each
datasource's schema as a **Neo4j graph**, and uses an **agentic workflow** that
navigates that graph to select only the tables it needs, generate safe SQL, run
it against the datasource, and explain the result.

The agent behaves like an intelligent data analyst - not a blind text-to-SQL box.

It is a **multi-user** app: users sign in (JWT), each role (admin / analyst /
viewer) has different permissions, and every conversation is saved as a
**memory-aware chat** so the agent can resolve follow-up questions in context.

## What's inside

- **Pluggable datasources** - one connector per backend (`backend/app/datasources/`):
  CSV (the original pipeline), external SQLite, PostgreSQL, MySQL, Trino, ClickHouse.
- **Auth & RBAC** - seeded `admin` / `analyst` / `viewer` accounts, JWT login,
  role-gated API routes.
- **Chat history & per-chat memory** - chats and messages persist in a separate
  SQLite app DB; prior turns are fed back to the agent as memory.
- **Premium UI** - redesigned React app with **light & dark mode**, a chat sidebar,
  welcome cards, and a datasource manager.

---

## Architecture

```
          ┌─────────────┐     ┌──────────────┐     ┌───────────────────┐
 CSV  ──▶ │  Ingestion  │ ──▶ │ Relationship │ ──▶ │ SQLite (FK-enforced│
 files    │  + schema   │     │  detection   │     │  circular refs OK) │
          │ inspection  │     │ (evidence)   │     └───────────────────┘
          └─────────────┘     └──────┬───────┘
                                     │
                         ┌───────────▼────────────┐
                         │   Neo4j schema graph    │  Table/Column nodes,
                         │ (HAS_COLUMN/FOREIGN_KEY) │  FOREIGN_KEY edges,
                         └───────────┬────────────┘  connected components
                                     │
   User question ──▶  ┌──────────────▼───────────────────────────────────┐
                      │                 Agent (Groq)                      │
                      │ 1 analyze + semantic table selection (summaries)  │
                      │ 2 graph traversal → minimal schema context        │
                      │ 3 SQL generation                                  │
                      │ 4 static validation (read-only, 1 stmt, LIMIT)    │
                      │ 5 execute (read-only conn, timeout, row cap)      │
                      │ 6 natural-language answer (grounded in results)   │
                      └───────────────────────────────────────────────────┘
```

**Why a graph?** The agent never receives the full schema. It first sees only
short table summaries to decide *where to start*, then traverses `FOREIGN_KEY`
edges to pull in just the related tables, columns and join paths - keeping the
LLM context minimal and preventing joins across unrelated business domains.

---

## Project layout

```
.
├── docker-compose.yml          # local Neo4j instance
├── .env / .env.example         # GROQ + Neo4j config (never committed)
├── data_csv/                   # generated / uploaded CSV tables
├── storage/                    # SQLite db + metadata cache (rebuildable)
├── backend/
│   ├── requirements.txt
│   └── app/
│       ├── config.py           # settings from .env
│       ├── main.py             # FastAPI app (init DB + seed users on startup)
│       ├── service.py          # per-datasource orchestration + state
│       ├── data/               # reproducible synthetic data generator
│       ├── ingestion/          # schema inspection, FK detection, SQLite build
│       ├── datasources/        # pluggable connectors (csv/sqlite/postgres/mysql/trino/clickhouse)
│       ├── db/                 # SQLAlchemy app-state DB (users, chats, datasources)
│       ├── auth/               # JWT security, role deps, seeded users
│       ├── graph/              # Neo4j client + datasource-scoped schema graph (Cypher)
│       ├── metadata/           # semantic metadata (deterministic + LLM, cached)
│       ├── agent/              # LLM providers (factory + tool calling), validator, chart tools/picker, workflow
│       └── api/                # FastAPI routes (data, auth, datasources, chats)
│   └── tests/                  # unit + integration tests
└── frontend/                   # React (Vite) chat UI (auth, theming, chat history)
```

---

## Prerequisites

- **Docker Desktop** (for Neo4j)
- **Python 3.11+**
- **Node.js 18+**
- A **Groq API key** → https://console.groq.com

---

## Setup (Windows PowerShell)

### 1. Start Neo4j (Docker)

```powershell
docker compose up -d
```

Neo4j Browser: http://localhost:7474  (user `neo4j`, password `sicpassword`).

### 2. Configure environment

Copy `.env.example` to `.env` and fill in your Groq key:

```powershell
Copy-Item .env.example .env
# then edit .env and set GROQ_API_KEY=gsk_...
```

The default model is `openai/gpt-oss-120b` (available on Groq). Override with
`GROQ_MODEL` if you have access to another.

#### Switching LLM backend

The LLM is pluggable via a small factory (`backend/app/agent/llm_provider.py`).
Set `LLM_PROVIDER` in `.env`:

- `groq` (default) - Groq cloud API; needs `GROQ_API_KEY` / `GROQ_MODEL`.
- `http` - a self-hosted endpoint exposing `POST {LLM_API_URL}/ask` that returns
  `{"answer": ...}` (e.g. a local Qwen server); needs `LLM_API_URL` (and
  optionally `LLM_API_KEY`, `LLM_HTTP_MODEL`, `LLM_HTTP_TIMEOUT`).

Both backends implement the same `BaseLLM` interface, so the agent, metadata
generation and the top-level `main.py` smoke test work unchanged with either.
Run `python main.py` to sanity-check whichever backend is configured.

### 3. Backend (Python venv)

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
```

### 4. Generate the synthetic datasets (optional - the UI can also do this)

```powershell
python -m backend.app.data.generate_data
```

### 5. Run the backend

```powershell
uvicorn backend.app.main:app --reload --port 8000
```

- API docs: http://localhost:8000/docs
- On startup the backend auto-ingests any CSVs already in `data_csv/`.

### 6. Run the frontend

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173, **sign in** with a seeded account, then go to
**Datasources → Load demo data** (or upload your own CSVs / add a database
connection) and start asking questions.

---

## Users & roles (RBAC)

On first startup three accounts are seeded automatically. Passwords come from the
`SEED_*` env vars (defaults shown below):

| Email | Role | Password (default) | Can |
|-------|------|--------------------|-----|
| `admin@local` | admin | `admin123` | everything, incl. all datasources |
| `analyst@local` | analyst | `analyst123` | create/ingest datasources, query, own chats |
| `viewer@local` | viewer | `viewer123` | query existing datasources, own chats |

Login returns a JWT (`POST /api/auth/login`, OAuth2 form). The frontend stores it
and sends it as a `Bearer` token; write/ingest routes require `analyst`+.

## Datasources

The agent can target more than CSVs. In the **Datasources** panel (admin/analyst)
you can add a database connection and **Ingest** it - the connector introspects
the live schema (declared primary/foreign keys where available), builds a
datasource-scoped Neo4j graph, and the agent generates dialect-aware SQL for it.

| Kind | Notes |
|------|-------|
| `csv` | The bundled demo / uploaded CSV files (default datasource). |
| `sqlite` | An existing `.sqlite`/`.db` file (`path`). |
| `postgres` | `host, port, database, user, password, schema?` - read-only transaction. |
| `mysql` | `host, port, database, user, password`. |
| `trino` | `host, port, user, catalog, schema, password?, http_scheme`. |
| `clickhouse` | `host, port, database, user, password, secure?`. |

> Connection credentials are stored (currently in plaintext) in the app DB
> (`storage/app.db`), which is git-ignored. Encrypting them at rest is a planned
> follow-up; prefer dedicated read-only DB users for external engines.

## Chats & memory

Each conversation is a **chat** bound to a datasource. Sending a message persists
the user turn, runs the agent **with the chat's recent turns as memory**
(`CHAT_MEMORY_TURNS`), then persists the answer. This lets follow-ups like
*"now only the top 5"* resolve against the previous question. Chats are listed in
the sidebar and survive refreshes/restarts.

## Theming

Light and dark mode are driven by CSS tokens and a theme toggle in the sidebar
(persisted to `localStorage`); charts re-render to match the active theme.

---

## Using the app

1. **Load demo data** rebuilds the synthetic CSVs, ingests them, infers
   relationships, builds the Neo4j graph, and generates semantic metadata.
2. **Upload CSVs** replaces the dataset with your own files (one table per file).
3. Ask questions in the chat. Each answer can reveal the **generated SQL** and
   the agent's **reasoning** (selected tables + graph traversal).

### Auto-charting (charts as tools)

When a result is numeric, the agent also picks the most suitable chart for the
result's **shape** (column types, cardinality, row count) and the frontend
renders it with **amCharts 5**.

Each chart type is exposed to the agent as a **tool**. Given the result shape we
offer only the tools that genuinely *fit* and ask the agent to **call exactly
one** - the most suitable chart (native Groq function calling, with a portable
JSON fallback for other providers). Every tool call is validated against the real
columns, and if the agent is unavailable or returns something unusable a
deterministic shape-based fallback is used instead:

| Chart | Chosen when |
|-------|-------------|
| Bar (horizontal, ranked) | a numeric value compared across categories (incl. many or long labels) |
| Pie | one value across a few (≤8) categories |
| Donut (radial gradient) | parts of a whole, alternative to pie |
| Pie of a pie | many small categories grouped into an "Others" slice, broken out into a linked second pie |
| Solid gauge | a single KPI / value (one row, one number) |
| Radar | one category compared across ≥3 numeric metrics |
| Line | a value over an ordered / time dimension |

(There is deliberately no vertical *column* chart - a categorical comparison is
always a horizontal bar.)

The agent's choice is shown first; the other charts that also fit the result are
kept as **alternative views** (a chart-type switcher appears when more than one
fits). Every answer with rows gets a **Chart / Table** toggle; non-chartable
results (e.g. no numeric column) fall back to the table only. The chart tool
registry lives in `backend/app/agent/chart_tools.py`, selection in
`backend/app/agent/chart_recommender.py`, and rendering in
`frontend/src/components/Chart.jsx`.

### Example questions (the 8 PoC scenarios)

| # | Question | Behaviour |
|---|----------|-----------|
| 1 | *Show me all employees earning more than 20,000.* | single-table |
| 2 | *Show the names of employees and their department names.* | two-table join |
| 3 | *Which employees are working on each project, and what is their role?* | multi-table join |
| 4 | *What is the total budget allocated to each department?* | aggregation |
| 5 | *What are the top-selling products based on total sales?* | independent domain (no HR tables) |
| 6 | *Compare employee salaries with product sales.* | cross-domain, separate aggregations, no invented join |
| 7 | *Show me the performance rating of every employee.* | missing info - explained, not hallucinated |
| 8 | *Show me the top employees.* | ambiguous - asks for clarification |

---

## Safety & reliability

- The full schema is **never** sent to the LLM - only table summaries, then a
  graph-pruned subschema.
- SQL is **statically validated** (single read-only `SELECT`, no DML/DDL/PRAGMA,
  LIMIT injected) and executed over a **read-only** SQLite connection with a
  **time limit** and **row cap**.
- Foreign keys are **evidence-based** (value overlap + uniqueness + naming), not
  assumed from similar names; ambiguous links are flagged.
- Bounded LLM usage: each agent loop (schema retrieval and SQL repair) runs at
  most `MAX_TRIALS` tries.
- The Groq key stays server-side; the frontend only talks to the FastAPI proxy.

---

## Tests

```powershell
.\venv\Scripts\Activate.ps1
python -m pytest
```

Unit tests (data generation, inspection, FK detection, SQLite build, SQL
validation/execution) always run. The Neo4j and Groq **integration tests skip
automatically** if those services aren't available.

---

## Configuration reference (`.env`)

| Variable | Default | Meaning |
|----------|---------|---------|
| `LLM_PROVIDER` | `groq` | LLM backend: `groq` (cloud) or `http` (self-hosted) |
| `GROQ_API_KEY` | (none) | Groq API key (required when provider is `groq`) |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Groq chat model |
| `LLM_API_URL` | (none) | Self-hosted LLM base URL (required when provider is `http`) |
| `LLM_API_KEY` | (none) | Optional bearer token for the self-hosted endpoint |
| `LLM_HTTP_MODEL` | `qwen` | Display name for the self-hosted model |
| `LLM_HTTP_TIMEOUT` | `300` | Request timeout (s) for the self-hosted endpoint |
| `NEO4J_URI` | `bolt://localhost:7687` | Neo4j bolt endpoint |
| `NEO4J_USER` / `NEO4J_PASSWORD` | `neo4j` / `sicpassword` | Neo4j credentials (match `docker-compose.yml`) |
| `MAX_RESULT_ROWS` | `500` | Row cap per query |
| `QUERY_TIMEOUT_SECONDS` | `10` | Execution time limit |
| `MAX_TRIALS` | `2` | Max tries per agent loop (schema retrieval + SQL repair) |
| `APP_DB_PATH` | `storage/app.db` | SQLite app-state DB (users, chats, datasources) |
| `JWT_SECRET` | `change-me-…` | **Set a long random value in production** |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm |
| `JWT_EXPIRE_MINUTES` | `720` | Access-token lifetime |
| `SEED_ADMIN_PASSWORD` | `admin123` | Password for seeded `admin@local` |
| `SEED_ANALYST_PASSWORD` | `analyst123` | Password for seeded `analyst@local` |
| `SEED_VIEWER_PASSWORD` | `viewer123` | Password for seeded `viewer@local` |
| `CHAT_MEMORY_TURNS` | `6` | Prior turns fed to the agent as memory |
| `DATASOURCE_DIR` | `storage/datasources` | Per-datasource SQLite builds + metadata |
#   R a b t a h 0  
 