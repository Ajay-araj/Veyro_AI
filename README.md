# Veyro AI

An AI career navigator for students and freshers. Upload a PDF resume, then use
chat, the career agent and the tools to analyse it, match it against job
descriptions, find skill gaps, plan a learning roadmap and prepare for
interviews. Job discovery searches Remotive, Arbeitnow and (with keys) Adzuna,
and gives search links for LinkedIn and Naukri.

- `backend/`: FastAPI with SQLite (`veyro_memory.db`) locally or Postgres (Supabase) hosted. Resume search uses Gemini embeddings stored in the same database (pgvector on Postgres).
- `frontend/`: React + Vite

## Setup

You need Python 3.14 and Node.js.

### Backend

```powershell
cd backend
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```

Open `backend/.env` and add at least one AI key:

- `GROQ_API_KEY`, from console.groq.com (primary provider)
- `GEMINI_API_KEY`, from aistudio.google.com (fallback provider)

With only one key the app uses that provider. With both, Gemini answers when
Groq is down, rate-limited or the Groq model has been retired.

`GEMINI_API_KEY` is also used for embeddings (resume search), so set it even
if Groq is your main provider.

Start the API on http://127.0.0.1:8000:

```powershell
venv\Scripts\python -m uvicorn app.main:app --reload
```

Run a single worker. SQLite and the in-memory rate limit are per process.

### Frontend

```powershell
cd frontend
npm install
npm run dev
```

Then open http://localhost:5173. To point it at another API address, set
`VITE_API_BASE_URL` in `frontend/.env`. Anything in a `VITE_` variable is
bundled into the browser, so never put a key there.

## Settings (`backend/.env`)

| Setting | Default | What it does |
|---|---|---|
| `GROQ_API_KEY`, `GEMINI_API_KEY` | none | AI provider keys |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Groq model. Check Groq's deprecations page if Groq calls start failing. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model |
| `AI_PRIMARY_PROVIDER`, `AI_FALLBACK_PROVIDER` | `groq`, `gemini` | Which provider is tried first |
| `AI_TIMEOUT_SECONDS` | `30` | Timeout for one AI call |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `ADZUNA_COUNTRY` | off, off, `in` | Adzuna job feed. It's the only feed with Indian listings, so set it if your users are in India. |
| `RAG_CHUNK_SIZE`, `RAG_CHUNK_OVERLAP` | `600`, `150` | Characters per indexed chunk |
| `DATABASE_URL` | local SQLite | Postgres connection string, e.g. from Supabase. Empty means `backend/veyro_memory.db`. |
| `EMBEDDING_MODEL` | `gemini-embedding-001` | Gemini model used to embed resume chunks (768 dimensions) |
| `RAG_TOP_K`, `RAG_MIN_RELEVANCE` | `5`, model's own (`0.6` for Gemini) | How many chunks a search returns, and the lowest score kept |
| `RAG_SYNC_ON_STARTUP` | `true` | On startup, index rows missing from the index and remove chunks whose row is gone |
| `RATE_LIMIT_PER_MINUTE` | `20` | AI requests allowed per IP per minute; `0` turns it off |
| `AGENT_TIME_BUDGET_SECONDS` | `60` | The agent stops and reports after this long |
| `AGENT_EXPOSE_THOUGHTS` | `true` | Show the agent's reasoning in the UI. Set `false` in production. |
| `MAX_RESUME_MB`, `MAX_RESUME_PAGES` | `5`, `10` | Upload limits |
| `JOB_MAX_AGE_DAYS` | `30` | Older job listings are hidden and deleted |

Changing `EMBEDDING_MODEL` means re-indexing everything (use force, below).

## Moving to Supabase

1. In Supabase, open your project's **Connect** dialog and copy the Postgres
   connection string (the transaction pooler on port 6543 works).
2. Put it in `backend/.env` as `DATABASE_URL=...`.
3. Copy your local data across (it refuses if the target already has data):

```powershell
venv\Scripts\python scripts\copy_sqlite_to_postgres.py
```

Starting the backend with `DATABASE_URL` set creates the tables and enables
pgvector automatically. Every table holding personal data has a `user_id`;
until sign-in is added, everything belongs to the built-in local user (id 1).

## Indexing

New resumes are indexed when you upload them, and new memories when they are
saved. To rebuild the index, for example after changing `RAG_CHUNK_SIZE`, use
**Index resumes** in the Knowledge panel with force, or:

```powershell
curl.exe -X POST "http://127.0.0.1:8000/rag/index/resumes?force=true"
```

## Tests

```powershell
cd backend
venv\Scripts\python -m unittest tests/test_phase1.py tests/test_phase2.py tests/test_phase3.py tests/test_phase4.py tests/test_phase5.py tests/test_audit_fixes.py
```

The tests use mocked AI providers and temporary databases, so they need no keys.
They do need `backend/sample_resume.pdf`, which is git-ignored because it holds
a real person's details. Replace it with a made-up resume before sharing the
repository.

`backend/scripts/` holds manual scripts that call the real providers (for
example `venv\Scripts\python -m scripts.try_extractor` from `backend/`). They
are not part of the test suite.

## Before real users

- **Data use:** check the current data-use terms of the Groq and Gemini free
  tiers. Free tiers may let the provider use prompts, which here include
  resumes, to improve their products.
- **Accounts:** there is no login, and every user shares one database and
  index. Add authentication and per-user data before deploying for more than
  one person.
- **Personal data:** resumes are personal data. India's DPDP Act applies once
  real users sign up. Users can delete a resume (file, text and index entries)
  from the Resume Dashboard.
- **Licence:** PyMuPDF is AGPL. That's fine for a college project. A hosted
  product must either release its source or buy a commercial licence.
## Database migrations

The schema is managed with Alembic (`backend/migrations/`). The server runs
`alembic upgrade head` on startup. Before it changes a database that already
has data, it saves a copy as `veyro_memory.db.bak-<timestamp>`.

After changing `app/models.py`, create and review a migration from `backend/`:

```powershell
venv\Scripts\python -m alembic revision --autogenerate -m "describe the change"
```

Read the generated file before using it. SQLite can't change a column's type in
place: Alembic rebuilds the table and casts the data, which can lose values. See
`0002_datetime_columns.py` for the safe pattern (new column, copy, drop, rename).

Dates are stored as UTC `DateTime` columns. The API still returns them as ISO
8601 strings.
