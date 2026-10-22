# Friendly Neighbour API

FastAPI-powered backend service for the **Friendly Neighbour Sports Community Platform**.

## Tech Stack
* **Framework:** FastAPI 0.115+
* **ORM:** SQLAlchemy 2.0 (Async) + `asyncpg`
* **Migrations:** Alembic
* **Validation:** Pydantic v2 + `pydantic-settings`
* **Authentication:** JWT (PyJWT) + bcrypt password hashing + RBAC
* **Testing:** Pytest + `pytest-asyncio` + `httpx`

---

## Getting Started

### 1. Prerequisites
* Python 3.11+
* Docker & Docker Compose (for local PostgreSQL & Redis)

### 2. Environment Setup
```bash
# Clone and enter directory
cd Friendly_Neigbour_API

# Create virtual environment
python -m venv .venv

# Activate virtual environment
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux/macOS:
source .venv/bin/activate

# Install dependencies (runtime + local SQLite + test tools)
pip install -r requirements-dev.txt

# Local settings (ENVIRONMENT=development, SQLite database)
cp .env.example .env
```

### 3. Start Database (optional)
The default `.env` uses a local SQLite file, so this step is only needed for PostgreSQL:
```bash
docker-compose up -d
```

### 4. Run Migrations
```bash
alembic upgrade head
```

### 5. Start Development Server
```bash
uvicorn app.main:app --reload --port 8000
```
* **Interactive OpenAPI Docs (Swagger UI):** [http://localhost:8000/docs](http://localhost:8000/docs)
* **ReDoc:** [http://localhost:8000/redoc](http://localhost:8000/redoc)
* **Health Check:** [http://localhost:8000/api/v1/health](http://localhost:8000/api/v1/health)

---

## Running Tests
```bash
pytest -v
```

---

## Deploying

The API needs a long-running server (live scores use WebSockets) and PostgreSQL, so it
cannot run on Vercel or Netlify functions. Host the API on Render and the UI on Vercel or Netlify.

### 1. API + database on Render
1. Push this folder to its own GitHub repository.
2. Render dashboard → **New → Blueprint** → choose the repository. `render.yaml` creates the
   web service and a PostgreSQL database, sets `ENVIRONMENT=production` and generates `SECRET_KEY`.
3. When asked for `BACKEND_CORS_ORIGINS`, enter the UI address(es), comma-separated, e.g.
   `https://friendly-neighbour.vercel.app`. You can fill this in after step 2 below and redeploy.
4. Check `https://<service>.onrender.com/health` returns `{"status": "ok"}`.
   Tables are created on first start.

The API refuses to start in production with a default/short `SECRET_KEY` or a SQLite
`DATABASE_URL`; the error in the Render logs says which. See `.env.production.example` for
every setting when using another host.

### 2. UI on Vercel or Netlify
Set `NEXT_PUBLIC_API_URL=https://<service>.onrender.com/api/v1` (see the UI's
`.env.production.example`) and deploy. Use one UI host if you can: each extra origin has to be
added to `BACKEND_CORS_ORIGINS`.

### 3. First admin
Sign-up only creates players. Register your account in the deployed app, then promote it from
your machine using Render's **External Database URL**:
```bash
DATABASE_URL="postgres://..." ENVIRONMENT=production SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')" \
  python -m scripts.make_admin you@example.com
```
(`SECRET_KEY` only has to satisfy the startup check here; the script does not sign tokens.)

### Free-tier caveats
- Free web services sleep after ~15 minutes idle; the first request then takes up to a minute
  and open live-score connections drop.
- Free PostgreSQL databases expire after a limited period; check Render's current limits and
  upgrade before test data matters.
- Do not run `seed_test_users.py` against production: its demo accounts share a published password.

---

## API Summary (Phase 1)
| Method | Endpoint | Description | Auth Required |
|---|---|---|---|
| `GET` | `/api/v1/health` | Service and database health check | No |
| `POST` | `/api/v1/auth/register` | Register new user (PLAYER or CAPTAIN) | No |
| `POST` | `/api/v1/auth/login` | Login with email and password | No |
| `POST` | `/api/v1/auth/refresh` | Refresh JWT access token | No |
| `GET` | `/api/v1/users/me` | Fetch authenticated user details | Yes |
| `PUT` | `/api/v1/users/me` | Update name and phone number | Yes |
| `GET` | `/api/v1/users/me/profile` | Fetch player profile & sport preferences | Yes |
| `PUT` | `/api/v1/users/me/profile` | Update profile bio, city, preferred side & sports | Yes |
| `GET` | `/api/v1/sports` | List all sports (Cricket, Football) | No |
