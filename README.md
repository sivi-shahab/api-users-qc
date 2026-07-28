# API Users QC

FastAPI service backing the VCTX QC dashboard. It provides NIP/password login with
JWT tokens, read access to call-recording ticket data, and access to QC scorecard
result files (proxied from an n8n webhook).

Runs in production as the `api-users-qc` systemd unit on **port 8008**.

---

## Table of contents

- [Architecture](#architecture)
- [Project layout](#project-layout)
- [Configuration](#configuration)
- [Running locally](#running-locally)
- [Deployment](#deployment)
- [Database](#database)
- [Authentication](#authentication)
- [API reference](#api-reference)
- [Known issues / caveats](#known-issues--caveats)

---

## Architecture

```
Browser (dashboard-vctx)
        │
        │  HTTPS
        ▼
┌───────────────────────┐        ┌──────────────────────────┐
│  api_users_qc         │  SQL   │  PostgreSQL              │
│  FastAPI :8008        │───────▶│   dashboard.users_qc     │
│                       │        │   dashboard.recording_   │
│  - JWT auth           │        │     tms_api              │
│  - ticket queries     │        │   qc_tms.qc_result_log   │
│  - QC file download   │        └──────────────────────────┘
└───────────┬───────────┘
            │ HTTP stream (httpx)
            ▼
   n8n webhook (scorecard .xlsx files)
```

Three concerns live in one app:

1. **Auth** — users are seeded into `dashboard.users_qc` at startup; login returns a
   short-lived HS256 JWT. Logout revokes the token's `jti` in an in-process dict.
2. **Tickets** — raw SQL reads over `dashboard.recording_tms_api`, paginated.
3. **QC results** — lists rows from `qc_tms.qc_result_log` and streams the matching
   `.xlsx` through from n8n so the browser never talks to n8n directly.

## Project layout

| File | Purpose |
|---|---|
| `app/main.py` | All routes, CORS, startup seed hook |
| `app/settings.py` | Pydantic-settings config, loads `.env`, validates `DATABASE_URL` |
| `app/database.py` | SQLAlchemy `engine`, `SessionLocal`, `Base` |
| `app/models.py` | `User` ORM model → `dashboard.users_qc` |
| `app/schemas.py` | Pydantic request/response models |
| `app/security.py` | bcrypt hashing, JWT creation |
| `app/deps.py` | `get_db`, `get_current_user`, in-memory revocation list |
| `app/seed.py` | Hardcoded user list + idempotent upsert |
| `requirements.txt` | Python dependencies |

Everything else at the repo root (`bin/`, `lib/`, `include/`, `share/`,
`conda-meta/`, …) is the conda environment the service runs from — not source code.

## Configuration

All config comes from `.env` in the working directory. Start from `.env.example`:

```bash
cp .env.example .env
```

| Variable | Required | Default | Notes |
|---|---|---|---|
| `JWT_SECRET` | yes | — | HMAC key for signing tokens. `openssl rand -base64 48` |
| `JWT_ALG` | no | `HS256` | |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | no | `60` | Also returned as `expires_in` (seconds) |
| `DATABASE_URL` | yes | — | Must be `postgresql://` or `postgresql+psycopg2://`; a validator rejects anything else, so there is no SQLite fallback |
| `CORS_ORIGINS` | no | `*` | Parsed by `Settings.cors_origins` but **currently unused** — see caveats |

The app fails fast at import time if `JWT_SECRET` or `DATABASE_URL` are missing.

## Running locally

```bash
pip install -r requirements.txt
cp .env.example .env          # then edit it
uvicorn app.main:app --reload --port 8008
```

Interactive docs: <http://localhost:8008/docs> · Health check: `GET /health`

On startup the app runs `Base.metadata.create_all()` and then `ensure_seed()`, which
upserts the users in `app/seed.py`.

## Deployment

Managed by systemd at `/etc/systemd/system/api-users-qc.service`:

```ini
WorkingDirectory=/data/api_users_qc
ExecStart=/data/api_users_qc/bin/uvicorn app.main:app --host 0.0.0.0 --port 8008
Environment="PATH=/data/api_users_qc/bin:/usr/local/bin:/usr/bin:/bin"
Restart=always
```

```bash
sudo systemctl restart api-users-qc
sudo systemctl status  api-users-qc
tail -f /data/api-users-qc.log        # stdout and stderr both append here
```

Note the unit runs as **root** with a single uvicorn worker and no reverse-proxy
config in this repo; TLS and routing are handled upstream by `dashboard-vctx`.

## Database

The service reads three objects and owns only the first:

**`dashboard.users_qc`** — owned by this app (created via `create_all` if absent).

| Column | Type | Notes |
|---|---|---|
| `id` | integer | PK |
| `nip` | varchar(64) | unique, indexed — the login identifier |
| `name` | varchar(128) | |
| `password_hash` | varchar(255) | bcrypt |

The Postgres upsert path in `seed.py` requires a UNIQUE constraint on `nip`.

**`dashboard.recording_tms_api`** — read-only, populated by an external pipeline.
Queried columns include `tiket_id`, `id`, `campaign`, `agent_id`, `status`,
`cust_name`, `a_number`, `context`, `load_date`, `inserted_at`, `processed_at`,
`status_data`, `error_message`.

**`qc_tms.qc_result_log`** — read-only. Columns used: `create_at`, `tanggal_data`,
`nama_file`, `url_file`.

## Authentication

1. `POST /auth/login` with `{nip, password}` → `{access_token, token_type, expires_in}`.
2. Send `Authorization: Bearer <token>` on protected routes.
3. `POST /auth/logout` decodes the token and adds its `jti` to `REVOKED`.

Token payload: `sub` (NIP), `jti`, `iat`, `exp`. `get_current_user` rejects a token
whose `jti` is revoked or whose NIP no longer exists in `users_qc`.

The revocation list is a plain Python dict in `app/deps.py`. It is **per-process and
lost on restart** — with more than one worker a logout only affects the worker that
handled it.

## API reference

Base URL in production: `http://<host>:8008`

### `GET /health`
Liveness probe. → `{"ok": true}`

### `POST /auth/login`
Body `{"nip": "...", "password": "..."}` → `200 {"access_token", "token_type": "bearer", "expires_in"}`, or `401` on bad credentials.

### `POST /auth/logout`
Token from `Authorization: Bearer …`, or from body `{"token": "..."}`. Returns the
revoked `jti`. An already-expired token returns `200` with a "sudah kedaluwarsa"
message; a malformed one returns `400`.

### `GET /me` 🔒
Returns `{"nip", "name"}` for the bearer token holder.

### `GET /tickets-daily`
Paginated ticket rows with optional filters.

| Query | Type | Default | Meaning |
|---|---|---|---|
| `load_date` | date | — | Exact `load_date` (`YYYY-MM-DD`) |
| `tiket_id` | str | — | Substring over `tiket_id` **or** `id`, case-insensitive |
| `campaign` | str | — | Substring over `campaign` |
| `page` | int ≥1 | `1` | |
| `limit` | int 1–100 | `50` | |

With no filters it defaults to **yesterday** in `Asia/Jakarta` and reports
`"mode": "yesterday"`; otherwise `"mode": "filtered"`. Ordered by `inserted_at DESC`.
Response: `{mode, load_date, page, total, total_pages, items[]}` — `inserted_at` and
`processed_at` are epoch integers.

### `GET /tickets-history`
Same row shape, no date defaulting, fixed page size of **50**.
`page` (int ≥1), `q` (substring over `id`). → `{total, total_pages, items[]}`

### `GET /tickets`
`id` (**required** substring), `limit` (1–100, default 10), `offset` (default 0).
Returns the trimmed `Ticket` shape → `{total, items[]}`, ordered by `created_time DESC`.

### `GET /tickets/{tiket_id}`
Exact match on `tiket_id`. → `Ticket`, or `404` if not found.

### `POST /api/refresh`
Expires the SQLAlchemy session cache, commits, pings the DB and returns the current
row count. Always returns `200` — failures come back as `{"status": "error", "error": …}`.

### `GET /qc-result-logs`
`page` (≥1), `limit` (1–200, default 50), `q` (substring over `nama_file`).
→ `{total, total_pages, page, limit, items[]}` with
`{create_at, tanggal_data, nama_file, url_file}`, newest first.

### `GET /qc-result-logs/download`
`nama_file` (required, exact). Verifies the row exists in `qc_tms.qc_result_log`,
then streams the file from the n8n webhook as an `.xlsx` attachment. `404` if the
file is not registered.

### `POST /admin/reseed`
Re-runs `ensure_seed()`. **Unauthenticated** — see caveats.

🔒 = requires a bearer token.

## Known issues / caveats

These are real characteristics of the current code, listed so they aren't
rediscovered the hard way:

- **`POST /admin/reseed` has no auth.** Anyone who can reach port 8008 can reset
  every user's password to the hardcoded seed value. Its own comment says "lindungi
  di prod". Put it behind auth or an IP allowlist.
- **Plaintext passwords are committed in `app/seed.py`** and re-applied on every
  startup, so a user's password reverts to the seed value each restart. Real
  password management needs to move out of source.
- **Ticket endpoints are unauthenticated.** `get_current_user` is commented out on
  `/tickets` and `/tickets/{tiket_id}`, and was never added to `/tickets-daily`,
  `/tickets-history`, or the QC endpoints.
- **CORS origins are hardcoded** in `main.py` rather than read from
  `settings.cors_origins`; two of the three entries have trailing slashes, which do
  not match browser `Origin` headers. `.env`'s `CORS_ORIGINS` has no effect.
- **`_N8N_WEBHOOK_BASE` points at `https://localhost/n8n-webhook/…`** and is fetched
  with `verify=False`, so TLS verification is disabled on that hop.
- **Revocation is in-memory** — it does not survive restarts and does not work across
  workers. A shared store (Redis, or a DB table) is needed for multi-worker use.
- **`@app.on_event("startup")` is deprecated** in current FastAPI; the lifespan
  context manager is the replacement.
- **The conda environment is committed to git** (~11k files under `bin/`, `lib/`,
  `share/`, …), as is `.env`. The new `.gitignore` stops further additions but does
  not untrack what is already in history — see below.

### Untracking the environment and secrets

`.gitignore` only affects untracked files. To stop tracking what's already in the
index (keeping the files on disk):

```bash
git rm -r --cached bin lib include share man etc ssl conda-meta \
                   compiler_compat x86_64-conda-linux-gnu x86_64-conda_cos7-linux-gnu \
                   app/__pycache__
git rm --cached .env 20260405140408_scorecard.xlsx
git commit -m "Stop tracking conda env, bytecode and secrets"
```

The values in `.env` remain in git history after this, so **rotate `JWT_SECRET` and
the database password** as part of the same change.
