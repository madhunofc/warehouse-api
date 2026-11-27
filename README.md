# Warehouse API (Django REST Framework)

Backend for the warehouse management take-home. UI repo + overview/design docs: see the UI repository's `README.md`, `DESIGN.md`, `AI_USAGE.md`.

- **Python:** 3.12 (tested 3.12.10). Django 6.1, DRF 3.18.
- **Auth:** DRF token authentication (`Authorization: Token <key>`), roles `admin` / `auditor` / `technician` enforced per endpoint.
- **DB:** SQLite locally (`SQLITE_PATH`), any Postgres in hosting (`DATABASE_URL`).

## Setup

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# demo credentials (placeholders - choose your own; 8-128 chars, no spaces)
export EVAL_ADMIN_PASSWORD=...  EVAL_AUDITOR_PASSWORD=...  EVAL_TECHNICIAN_PASSWORD=...
# optional: EVAL_ADMIN_USERNAME / EVAL_AUDITOR_USERNAME / EVAL_TECHNICIAN_USERNAME
#           (default demo_admin / demo_auditor / demo_technician)
export SQLITE_PATH=./db.sqlite3     # optional, defaults to ./db.sqlite3

python manage.py migrate --noinput
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000 --noreload
```

PowerShell: `$env:EVAL_ADMIN_PASSWORD="..."` instead of `export`.

`seed_demo` is idempotent: it creates/updates the three accounts by username (resetting their role/password/active flag), creates the 25 grid cells and the shuttle if missing, and seeds 8 sample pallets plus history **only when the database has no pallets or movements**. It never deletes data, so re-running does not duplicate accounts or wipe real stock. `evaluation.json` runs it as the setup command and uses `/health/` as the readiness path.

## Environment variables

| Variable | Purpose | Default |
| --- | --- | --- |
| `SQLITE_PATH` | SQLite file | `./db.sqlite3` |
| `DATABASE_URL` | Postgres URL (overrides SQLite) | unset |
| `DJANGO_DEBUG` | `1`/`0` | `1` |
| `DJANGO_SECRET_KEY` | required when `DJANGO_DEBUG=0` | dev key |
| `DJANGO_ALLOWED_HOSTS` | comma list | `127.0.0.1,localhost` |
| `CORS_ALLOWED_ORIGINS` | comma list of UI origins | localhost:5173 |
| `LOGIN_THROTTLE` | login rate limit | `60/min` |
| `EVAL_*_USERNAME/PASSWORD` | demo accounts for `seed_demo` | passwords required |

## Tests

`python manage.py test` - 12 API tests (role matrix, load/unload rules, duplicate handling, user administration, dashboard history). Set `DJANGO_FAST_HASHER=1` to speed them up (never in real use).

## API summary (all under `/api/`, JSON, errors are `{detail, code, errors?}`)

| Route | Roles | Notes |
| --- | --- | --- |
| `GET /health/` (no `/api`) | public | readiness |
| `POST auth/login/`, `POST auth/logout/`, `GET auth/me/` | public / any | login returns `{token, user}` |
| `GET warehouse/map/` | any | 25 cells with embedded pallet details + counts (UI polls this) |
| `POST warehouse/load/` | technician, admin | atomic load to a free storage cell |
| `POST warehouse/locations/<code>/unload/` | technician, admin | pallet leaves stock |
| `GET shuttle/` | any | shuttle row from DB |
| `GET dashboard/` | auditor, admin | counts, 7-day history, pallet list, recent activity |
| `GET/POST users/`, `PATCH/DELETE users/<id>/` | admin | create, change role, reset password, enable/disable, remove |

## Local vs hosted differences

- Local: SQLite file, DEBUG on by default. Hosted: Postgres via `DATABASE_URL`, `DJANGO_DEBUG=0`, a real secret key, `gunicorn config.wsgi` (see UI `README.md` for the deployment recipe).
- Concurrency: on Postgres, `select_for_update` row-locks the target cell; on SQLite writes are serialised and the partial unique constraints are the backstop (a lost race returns HTTP 409).
- Free-tier hosts sleep when idle; the first request after a pause can take 30-60 s.
