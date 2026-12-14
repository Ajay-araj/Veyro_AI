# Veyro AI

**Live site: [veyroai.vercel.app](https://veyroai.vercel.app)** (sign in with Google)

> The backend runs on a free plan that sleeps when nobody is using it, so the
> first request after a quiet spell can take about a minute.

A job-search assistant for students and early-career job seekers in India. You
chat with Veyro in English, Hindi, Tamil, Malayalam or another Indian language,
typed or spoken. It finds live jobs, scores each one against your resume, writes
your application letter and sends the application by email with your resume
attached.

## What it does

- **Chat in any language.** Live dictation shows your words as you speak (Sarvam
  AI), in each language's own script. Replies come back in the language you used.
- **Live job search.** Veyro turns what you ask for into job titles and searches
  JSearch (Google for Jobs: LinkedIn, Naukri, Indeed and company sites),
  Jobspipe, Adzuna, Careerjet, Jooble and Remotive. It skips internships unless
  you ask for them.
- **Every kind of work.** Not only tech: hotels, shipping, nursing, teaching,
  driving, sales and more. Each listing is checked against what you asked for,
  and if nothing matches, Veyro says so instead of showing unrelated jobs.
- **Scored results.** Each job gets a 1–5 fit score with short reasons (role,
  skills, experience, salary). You see up to 10 jobs at a time; "show me more"
  brings new ones, never repeats.
- **Apply in one click.** Veyro writes a short application letter you can edit,
  then sends it with your resume PDF from Veyro's Gmail. The company's reply goes
  to your own email, and you get a copy. Users who allow Gmail access get a draft
  in their own Gmail instead.
- **Company email suggestions.** Veyro looks for the company's address in the
  listing, then on its official website, and fills it in for you to check or
  change. Unconfirmed addresses are only offered as suggestions. Many companies
  publish no address; apply on the job page for those.
- **Applications and Messages.** Track every application (Applied and Saved for
  later). Company replies, interview invites and support messages land in
  Messages.
- **Demo mode.** 28 sample jobs (marked DEMO, amber) for presenting the app, shown
  only when they match the search.
  Apply to one and the "company" replies about 30 seconds later, by email and in
  Messages, with an interview date, time and place when you're selected.
- **Accounts.** Google sign-in (Supabase). Each person's resumes, chats and
  applications are private to their account.

## Tech

- `backend/`: FastAPI, SQLAlchemy and Alembic. SQLite locally, Postgres
  (Supabase) with pgvector when hosted. AI: Groq (`openai/gpt-oss-120b`) with
  Gemini as backup; Gemini embeddings for resume search.
- `frontend/`: React, Vite and Tailwind CSS v4. Dark theme, Geist font.
- Hosting: Vercel (frontend), Render (backend) and Supabase (database, sign-in).

## Setup

You need Python 3.14 and Node.js.

### Backend

```powershell
cd backend
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```

Open `backend/.env` and add at least:

- `GROQ_API_KEY` (console.groq.com) and `GEMINI_API_KEY` (aistudio.google.com).
  Gemini is also used for resume search, so set it even if Groq is your main
  model.
- At least one job feed key (see the table below). Without one, only Remotive
  (remote jobs) is searched.

Start the API on http://127.0.0.1:8000:

```powershell
venv\Scripts\python -m uvicorn app.main:app --reload
```

Run a single worker: the rate limit and the demo-reply timer live in the process.

### Frontend

```powershell
cd frontend
npm install
copy .env.example .env
npm run dev
```

Then open http://localhost:5173.

`frontend/.env` holds `VITE_API_BASE_URL` (default `http://127.0.0.1:8000`) and
the Supabase settings for sign-in. Anything in a `VITE_` variable is sent to the
browser: only the Supabase **publishable** key belongs there, never a secret key.
Leave the Supabase settings empty to run without sign-in as a single local user.

## Settings (`backend/.env`)

**AI**

| Setting | Default | What it does |
|---|---|---|
| `GROQ_API_KEY`, `GEMINI_API_KEY` | none | AI provider keys |
| `AI_PRIMARY_PROVIDER`, `AI_FALLBACK_PROVIDER` | `groq`, `gemini` | Which provider is tried first. Transient errors are retried once before switching. |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Check Groq's deprecations page if Groq calls start failing. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | |
| `AI_TIMEOUT_SECONDS` | `30` | Timeout for one AI call |
| `AGENT_TIME_BUDGET_SECONDS` | `90` | The assistant stops and summarises after this long |

**Job feeds** (each is optional; more keys mean more jobs)

| Setting | Default | What it does |
|---|---|---|
| `JSEARCH_API_KEY` | off | JSearch (OpenWeb Ninja or RapidAPI key): LinkedIn, Naukri, Indeed and company sites |
| `JSEARCH_PAGES` | `2` | Pages of 10 jobs per search; each page may use one request of your quota |
| `JOBSPIPE_API_KEY` | off | Jobspipe (jobspipe.dev): LinkedIn and Indeed postings. One credit per job returned. |
| `JOBSPIPE_PAGE_SIZE` | `20` | Jobs per job-title search |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `ADZUNA_COUNTRY` | off, off, `in` | Adzuna |
| `CAREERJET_API_KEY`, `CAREERJET_LOCALE` | off, `en_IN` | Careerjet. Your server's public IP must be added in the Careerjet publisher account, or every search is refused. |
| `JOOBLE_API_KEY` | off | Jooble. Its links open Jooble's page, so its jobs only fill gaps. |
| `JOB_MAX_AGE_DAYS` | `30` | Older listings are hidden and deleted |

**Voice, email and sign-in**

| Setting | Default | What it does |
|---|---|---|
| `SARVAM_API_KEY` | off | Live dictation, language detection and translation (Sarvam AI) |
| `SMTP_USER`, `SMTP_PASSWORD` | off | The Gmail account that sends applications, demo replies and support emails. `SMTP_PASSWORD` is a Google **app password** (needs 2-Step Verification on that account). |
| `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN` | off | Sends the same emails through the Gmail API instead, for hosts that block SMTP (see Deployment). Tried first; SMTP is the backup. Keep `SMTP_USER` set: it is the From address. |
| `SUPPORT_EMAIL`, `DEMO_COMPANY_EMAIL` | `SMTP_USER` | Where support requests go, and the demo companies' inbox |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` | off | Turns on Google sign-in |
| `OWNER_EMAIL` | none | The first time this person signs in, they take over the data created before sign-in existed |

**Storage and search**

| Setting | Default | What it does |
|---|---|---|
| `DATABASE_URL` | local SQLite | Postgres connection string (e.g. Supabase transaction pooler, port 6543). Empty means `backend/veyro_memory.db`. |
| `EMBEDDING_MODEL` | `gemini-embedding-001` | Embeds resume chunks (768 dimensions). Changing it means re-indexing. |
| `RAG_CHUNK_SIZE`, `RAG_CHUNK_OVERLAP` | `600`, `150` | Characters per indexed chunk |
| `RAG_TOP_K`, `RAG_MIN_RELEVANCE` | `5`, model's own (`0.6` for Gemini) | Chunks a search returns, and the lowest score kept |
| `RAG_SYNC_ON_STARTUP` | `true` | Repair the index on startup |
| `RATE_LIMIT_PER_MINUTE` | `20` | AI requests per IP per minute; `0` turns it off |
| `MAX_RESUME_MB`, `MAX_RESUME_PAGES` | `5`, `10` | Upload limits |

`backend/.env` is git-ignored. Never commit it.

## Google sign-in and Gmail

1. In Google Cloud, create an OAuth client (Web) and add Supabase's callback URL.
   In Supabase, turn on the Google provider with that client's ID and secret.
2. Set `SUPABASE_URL` and the publishable key in `backend/.env`, and the same two
   values (`VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`) in
   `frontend/.env`.

Sign-in asks only for name and email, so every Google account can use Veyro.

Sending an application doesn't need any Gmail permission: Veyro sends it from
its own Gmail (`GMAIL_*` or `SMTP_*`). Creating drafts in a user's **own** Gmail is optional
and needs:

- the Gmail API enabled in the same Google Cloud project;
- the `gmail.compose` scope added under Google Auth Platform → Data access;
- each user listed under **Test users**, up to 100, while the app is in testing.

Opening that to everyone requires Google's verification, which for Gmail scopes
includes a paid security assessment.

## Deployment

Both hosts redeploy by themselves after every push to `main`.

**Backend (Render).** Create a Blueprint from `render.yaml`, or a Python web
service with root directory `backend` and start command
`uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Add the settings above under
Environment, plus `FRONTEND_ORIGINS` (the site's address, with no `/` at the end).
Choose the region closest to your database.

**Frontend (Vercel).** Set the root directory to `frontend` and add
`VITE_API_BASE_URL` (the Render address), `VITE_SUPABASE_URL` and
`VITE_SUPABASE_PUBLISHABLE_KEY`. Redeploy after changing any of them. In Supabase,
add the site's address under Authentication → URL Configuration.

**Email.** Render's free plan blocks SMTP, so use the Gmail API there:

1. In Google Cloud, enable the Gmail API and create an OAuth client of type
   **Desktop app**.
2. Put its ID and secret in `backend/.env`, then run this from `backend/` and sign
   in with the Gmail account that sends Veyro's emails:

   ```powershell
   venv\Scripts\python scripts\gmail_token.py
   ```

3. Add all three `GMAIL_*` values to `backend/.env` and to Render.

While the Google app is in Testing mode, the refresh token expires after 7 days:
run the script again, or publish the app.

## Moving to Supabase

1. Copy the Postgres connection string from your project's **Connect** dialog into
   `DATABASE_URL`.
2. Copy your local data across (it refuses if the target already has data):

```powershell
venv\Scripts\python scripts\copy_sqlite_to_postgres.py
```

Starting the backend with `DATABASE_URL` set creates the tables and turns on
pgvector.

## Database migrations

The schema is managed with Alembic (`backend/migrations/`) and upgraded on
startup. On SQLite, a copy of the database is saved first as
`veyro_memory.db.bak-<timestamp>`.

After changing `app/models.py`, create and review a migration from `backend/`:

```powershell
venv\Scripts\python -m alembic revision --autogenerate -m "describe the change"
```

SQLite can't change a column's type in place. See `0002_datetime_columns.py` for
the safe pattern (new column, copy, drop, rename).

## Tests

```powershell
cd backend
venv\Scripts\python -m unittest discover -s tests -t .
```

The tests use mocked AI providers, job feeds and email, and temporary
databases, so they need no keys and never send real email. Some need
`backend/sample_resume.pdf`, which is git-ignored because it holds a real
person's details; use a made-up resume when sharing the repository.

The frontend has no test suite; check it with `npx oxlint src` and
`npm run build` in `frontend/`.

## Before real users

- **Data use:** check the data-use terms of the Groq and Gemini free tiers. Free
  tiers may let the provider use prompts, which here include resumes.
- **Personal data:** resumes are personal data, and India's DPDP Act applies once
  real users sign up. Users can delete a resume (file, text and index entries)
  in Settings → Resumes.
- **Email sending:** applications go out from one Gmail account. Normal Gmail
  allows about 500 emails a day; use a proper sending service for more.
- **Job feeds:** each feed has its own terms. Careerjet, for example, forbids
  building a separate job database from its data; check them before going public.
- **Licence:** PyMuPDF is AGPL. That's fine for a college project. A hosted
  product must release its source or buy a commercial licence.
