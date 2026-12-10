# Shellsort AI Assistant

A chat assistant for the Shellsort Technologies website. A visitor asks in plain language; the assistant answers
**only from an approved knowledge base**, can produce a **sample** cost estimate, and can record a **follow-up
request** or **consultation preference** for the team. It is an *agent*: a language model decides which tools to call
(search the knowledge base, list services, estimate, save a lead, request a consultation) and the system checks
what it did.

> **Status: pilot.** Well tested, but not yet production-ready for public traffic. See
> [Before real customers use it](#before-real-customers-use-it).

## What it does, and what it does not

| Does | Does not |
|---|---|
| Answer questions about Shellsort's services, process, contact details from curated content | Browse the web or ingest arbitrary URLs |
| Give a **sample** estimate from placeholder rates (clearly labelled, never a quotation) | Know Shellsort's real prices |
| Record a lead **only after the visitor says yes** in chat | Notify the team (leads wait in the database; see the admin API) |
| Record a consultation **request** (date and time window) | Confirm a meeting, send messages, or take payments |

## Architecture

```
 Browser (frontend/public, plain ES modules)
        |  POST /api/chat  {session_id, message}
        v
 [ Middleware: request id | security headers | CORS | rate limit | body limit ]
        v
 FastAPI routes (app/api)  ->  ChatService (app/services)
                                   |  loads/saves history (SQLite)
                                   v
                          AgentOrchestrator (app/agent)
                           loop:  LLM  ->  tool calls  ->  results  ->  LLM ...
                           then:  ReplyGuard checks the final reply (one rewrite, else a safe fallback)
                                   |
        +--------------+-----------+------------+----------------+
        v              v                         v                v
  search_knowledge  list_services          estimate_scope    capture_lead /
  (SQLite FTS5 over (the 5 services)       (pure Python,     request_consultation
   data/knowledge)                          data/pricing.yaml) (validated, SQLite)
```

Key design decisions:

- **Curated knowledge base, not a crawler.** The company site is JavaScript-rendered, so scraping gave noisy
  text. Hand-written, sourced Markdown files are more accurate and easy to review. Cost: someone must keep them current.
- **The model never does arithmetic or decides consent.** Estimates come from `estimate_scope`; consent is enforced in
  code and by a database constraint.
- **A deterministic guard** blocks replies that claim a booking is confirmed, promise a callback, say something was
  saved when it was not, or quote an amount that did not come from the estimator.
- **SQLite + one process.** Simple and enough for a pilot. Rate limits are in memory, so run exactly one worker.
- **Framework-free UI** (no build step). Logic is separate from the DOM and unit-tested.

## Repository layout

```
backend/   app/ (agent, api, db, knowledge, security, services, tools)  data/ (knowledge/*.md, pricing.yaml)
           evals/ (live-model behaviour checks)  scripts/ (backup, healthcheck)  tests/
frontend/  public/ (index.html, css, js)  tests/ (unit + browser)
Dockerfile  docker-compose.yml  .github/workflows/ci.yml  docs/DEMO.md
```

## Quick start

### A. Local (Python 3.10+)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                        # then fill in LLM_API_KEY, LLM_BASE_URL, LLM_MODEL
uvicorn app.main:app --reload
```
Open <http://localhost:8000/>. The API docs are at `/docs` while `ENABLE_DOCS=true`.

### B. Docker

```bash
cp backend/.env.example backend/.env      # fill in the three LLM_* values
docker compose up --build
```
Open <http://localhost:8000/>. Data persists in the `shellsort-data` volume. The compose file turns on the **sample**
estimator for demos; the image itself defaults it to **off**.

## Configuration

Everything is an environment variable (or a line in `backend/.env`). `backend/.env.example` documents **all** of them,
and a test fails if a setting is added without documenting it. The ones you will touch most:

| Variable | Meaning |
|---|---|
| `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` | Any OpenAI-compatible provider with tool calling (required) |
| `ESTIMATOR_ENABLED` | Sample estimates on/off. **Off** for anything customer-facing |
| `ADMIN_API_KEY` | Enables `GET /api/admin/leads` (send header `X-Admin-Key`) |
| `RATE_LIMIT_PER_MINUTE`, `DAILY_REQUEST_CAP` | Abuse and cost protection for the chat endpoint |
| `RETENTION_DAYS` | Delete chat transcripts after N days (leads are kept) |
| `TRUSTED_PROXY_COUNT` | Reverse proxies in front (0 = ignore `X-Forwarded-For`) |
| `EMBED_ORIGINS` | Sites allowed to put the chat in an `<iframe>` |

## Tests

| What | Command | Proves |
|---|---|---|
| Backend (unit + integration) | `cd backend && pytest -q` | Logic, safety rules, security middleware, packaging checks |
| Frontend logic | `cd frontend && npm test` (Node 18+) | State, API client, link safety |
| Browser (optional) | `pip install playwright && playwright install chromium && python frontend/tests/e2e/run.py` | The real UI, including hostile replies and phones |
| **Live behaviour** | `cd backend && python -m evals.cli --delay 3` | What your actual model does. Use `--repeat 3` to measure flakiness |

The first three do not call a model. Only the live evals do (they use a throw-away database and your API quota).

## Operating it

**Update the knowledge.** Edit a file in `backend/data/knowledge/` (front-matter: `title`, `category`, `aliases`), then
`pytest` (the retrieval tests fail if an edit hurts search), run the evals, and restart. Only state what the company has
actually published.

**Read leads.** `curl -H "X-Admin-Key: $KEY" http://localhost:8000/api/admin/leads`

**Back up.** Leads live in SQLite. Take a consistent snapshot (safe while running; file is owner-only):
```bash
cd backend && python -m scripts.backup_db ../backups --keep 14
# in Docker:  docker compose exec assistant python -m scripts.backup_db /var/lib/shellsort/backups
```
Schedule it (cron, or Windows Task Scheduler) and copy the result off the machine. A backup on the same disk is not a backup.

**Health.** `/health` = process is up. `/ready` = database reachable and schema current (used by the Docker healthcheck).

**Logs.** One line per request with a request id (`X-Request-ID`), never the query string; tool arguments that contain
personal data are logged as `<redacted>`.

## Security and privacy: what exists

Rate limiting (per IP + daily cap), request-size limit, security headers/CSP, no HTML injection (replies rendered as
text), session ids that the server issues, constant-time admin key check, consent stored with each lead, transcript
retention, non-root container, no secrets in the image.

## Before real customers use it

Code is the smaller part. Still required:

1. **Privacy/legal review** and a published privacy policy; decide how long leads are kept and how deletion requests
   are handled. (Set `privacyUrl` in `frontend/public/js/config.js`.)
2. **A paid LLM plan with data-handling terms.** Free tiers may log or train on prompts; do not send real customer
   details through them.
3. **Real content and a real rate card**, signed off by Shellsort. Until then keep `ESTIMATOR_ENABLED=false`.
4. **A way for the team to learn about new leads** (email/Slack/CRM). Today they must call the admin API.
5. **Hosting with HTTPS** (then set `HSTS_ENABLED=true`, and `TRUSTED_PROXY_COUNT` for your proxy), backups copied
   off-machine, monitoring/alerting, and CI (a workflow is provided; it is untested until it runs on your repo).
6. **Load and security testing**, cross-browser and accessibility checks (only Chromium was tested).
7. If you ever run more than one instance: shared rate-limit storage and a server database (Postgres).

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `503` / "assistant is busy" | Provider rate limit or outage. Check the key, model name and quota |
| `429` | Your own per-IP limit (`RATE_LIMIT_PER_MINUTE`) |
| Startup error about FTS5 | Your Python's SQLite lacks FTS5. Use the Docker image or a standard Python build |
| Startup error naming a knowledge file | Malformed front-matter in that file. The message says what is missing |
| Date is a day off near midnight | Check `APP_TIMEZONE` (default `Asia/Kolkata`). On Windows install `tzdata` |
| Leads vanish after `docker compose down -v` | `-v` deletes the data volume. Back up first |
| Agent promises something odd in a demo | Run `python -m evals.cli --repeat 3`; the `guard` column shows how often it had to step in |