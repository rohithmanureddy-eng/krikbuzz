# Krikbuzz Live — Real-Time Cricket Match Centre with AI

A full-stack, real-time cricket platform built with **FastAPI**, **SQLAlchemy 2.0**, **Alembic**, **PostgreSQL**, **Redis**, **WebSockets**, **React 19 + Vite + Tailwind CSS v4**, and **Google Gemini AI** (with deterministic safe fallbacks).

---

## Key Features

- **Authoritative Live Cricket Engine:** Every delivery is persisted with unique `(match_id, seq)` constraints; handles legal deliveries, wides, no-balls, byes, leg-byes, wickets, overs, run rate, batting/bowling stats, and automatic innings rollover.
- **Always-Live `demo` Simulator:** Managed background worker generating deliveries every 3 seconds with admin-only `start` / `pause` / `resume` / `stop` / `step` controls.
- **Race-Safe WebSockets & Replay:** `/ws?matchId={id}&since={seq}` subscribes in buffering mode before DB replay so reconnecting clients receive exact missing balls in order with zero duplicates, plus optional Redis Pub/Sub fan-out.
- **Authentication & RBAC:** Argon2id password hashing, signed JWT Bearer tokens, `fan` and `admin` roles enforced strictly on the backend.
- **Over Predictions & Leaderboard:** Server-locked bucket predictions (`0-5`, `6-10`, `11+`), atomic idempotent over-completion scoring (`10` exact / `3` adjacent / `0` other), and single-query match-scoped leaderboard.
- **Fan Chat & AI Moderation:** Authenticated chat persisted with cursor pagination, HTML escaping, sliding-window rate limiting (**5 msgs / 10s per user**), and pre-persistence AI moderation (`HTTP 422` when blocked).
- **Non-Blocking AI Commentary & Ask the Match:** Asynchronous commentary stored once per ball without delaying live scores, plus DB-grounded Q&A that refuses out-of-scope questions.
- **Admin Console & Innings Summaries:** Protected `/admin` route for match control and persisted grounded summaries generated once per completed innings.

---

## Technology Stack

- **Frontend:** React 19, Vite 6, Tailwind CSS v4, React Router v7, Axios, Lucide React, Recharts, Native WebSocket API.
- **Backend:** Python 3.12+ (tested on 3.14.5), FastAPI, SQLAlchemy 2.0, Pydantic v2, Alembic, PyJWT, Argon2 (`argon2-cffi`), httpx.
- **Data & Messaging:** PostgreSQL 16, Redis 7 Pub/Sub (optional local fallback), SQLite supported for isolated test runs.
- **AI:** Google Gemini API (`gemini-2.0-flash`, configurable via env) with safe deterministic fallbacks.
- **Testing & DevOps:** Pytest, `pytest-asyncio`, FastAPI `TestClient`, 50-client `websockets` load test, Docker & Docker Compose, Nginx reverse proxy.

---

## Project Structure

```text
Krikbuzz-Live/
├── backend/
│   ├── alembic/versions/        # Migrations 0001 -> 0004
│   ├── app/
│   │   ├── models/              # User, Match, Innings, Ball, Prediction, ChatMessage, BallCommentary, InningsSummary
│   │   ├── routes/              # auth, matches, predictions, chat, ask, admin, ws
│   │   ├── schemas/             # Pydantic v2 request/response contracts
│   │   ├── security/            # Argon2id hashing, JWT, RBAC dependencies
│   │   ├── services/            # scoring, simulator, predictions, rate_limiter, moderation, ai_service, innings_summary, websocket_manager, readiness
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── db_init.py
│   │   └── main.py
│   ├── tests/                   # 51 automated tests + load_test_ws.py
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/          # Scoreboard, BallFeed, PredictionCard, Leaderboard, FanChat, AskTheMatch, Navbar, Sidebar, etc.
│   │   ├── context/             # AuthContext
│   │   ├── pages/               # Home, Match, Admin, Login, Signup
│   │   └── services/            # api.js, websocket.js
│   ├── Dockerfile
│   ├── nginx.conf
│   └── package.json
├── docs/
│   ├── architecture.md          # Mermaid architecture & sequence diagrams
│   ├── deployment.md            # Production Docker/Nginx/HTTPS guide
│   ├── project-demo.md          # Demo walkthrough script
│   └── testing.md               # Verified test & load-test report
├── docker-compose.yml           # Local full-stack Compose
├── docker-compose.prod.yml      # Production Compose (internal DB/Redis)
└── .env.example
```

---

## Quick Start

### Option 1: Docker Compose (Recommended)

```bash
cp .env.example .env
# Edit .env and replace placeholder secrets before production use
docker compose up --build
```

- Frontend: `http://localhost:3000`
- Backend API: `http://localhost:8000`
- Health / Readiness: `GET /api/health` and `GET /api/ready`

### Option 2: Local Development

**Backend:**
```bash
cd backend
python -m pip install -r requirements.txt
python -m alembic upgrade head
python -m app.db_init
python -m uvicorn app.main:app --reload --port 8000
```

**Frontend:**
```bash
cd frontend
npm install
npm run dev
```

---

## API Reference

| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Public | Liveness check (`{"status": "ok"}`) |
| `GET` | `/api/ready` | Public | Readiness check (DB connection, schema, migration head) |
| `POST` | `/api/auth/signup` | Public | Create fan account (`role` always forced to `fan`) |
| `POST` | `/api/auth/login` | Public | Authenticate and receive JWT token |
| `GET` | `/api/auth/me` | Bearer | Current authenticated user profile |
| `GET` | `/api/matches` | Public | List matches with authoritative live summary |
| `GET` | `/api/matches/{id}` | Public | Full scoreboard, batting/bowling stats, recent overs |
| `GET` | `/api/matches/{id}/balls?since=0` | Public | Ordered delivery replay (`{"balls": [...]}`) |
| `POST` | `/api/matches/{id}/simulate` | Admin | Manual `step` / `start` / `stop` simulation control |
| `POST` | `/api/matches/{id}/predictions` | Bearer | Submit prediction (`0-5`, `6-10`, `11+`) before over starts |
| `GET` | `/api/matches/{id}/predictions/me` | Bearer | Current user's predictions for the match |
| `GET` | `/api/matches/{id}/leaderboard` | Public | Persisted match-scoped leaderboard |
| `GET` | `/api/matches/{id}/chat?limit=50&before=` | Public | Chronological chat history with cursor pagination |
| `POST` | `/api/matches/{id}/chat` | Bearer | Rate-limited (5/10s), AI-moderated chat message |
| `GET` | `/api/matches/{id}/commentary?since=0` | Public | Incremental persisted ball commentary |
| `POST` | `/api/matches/{id}/ask` | Optional | Grounded AI match Q&A (10/30s rate limit) |
| `GET` | `/api/matches/{id}/innings/{n}/summary` | Public | Persisted completed innings summary |
| `GET` | `/api/admin/matches/{id}/status` | Admin | Simulator state, score, and sequence cursor |
| `POST` | `/api/admin/matches/{id}/start` | Admin | Start simulator (idempotent) |
| `POST` | `/api/admin/matches/{id}/pause` | Admin | Pause simulator safely |
| `POST` | `/api/admin/matches/{id}/resume` | Admin | Resume simulator safely |
| `POST` | `/api/admin/matches/{id}/stop` | Admin | Stop simulator safely |

### WebSocket Stream

Connect to: `/ws?matchId=demo&since=0`

Broadcast event types: `ball`, `prediction_locked`, `over_completed`, `prediction_scored`, `leaderboard_updated`, `chat`, `commentary`, `innings_summary`, `pong`, `error`.

---

## Documentation Links

- [System Architecture Diagram](docs/architecture.md)
- [Testing & 50-Client Load Test Report](docs/testing.md)
- [Production Deployment Guide](docs/deployment.md)
- [Project Demonstration Script](docs/project-demo.md)

## Testing Commands

```bash
cd backend && python -m pytest -v
cd backend && python tests/load_test_ws.py --base-url http://127.0.0.1:8001 --ws-url ws://127.0.0.1:8001
npm --prefix frontend run build
```

Verified locally: **51/51 backend tests passed**, **50/50 concurrent WebSocket load test passed (47.5 ms p50, 72.0 ms max, 0 duplicates)**, and **clean Vite production build succeeded**. See [docs/testing.md](docs/testing.md) for full details and local environment limitations.
