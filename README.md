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

# Install dependencies
pip install -r requirements.txt
```

### 3. Start Database (Docker)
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
