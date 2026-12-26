# Krikbuzz Live — Testing Documentation

All test results below reflect **actually executed commands** in this repository.

## Running Backend Tests

```bash
cd backend
python -m pytest -v
```

### Executed Backend Suite Summary (Phases 1–11)

- **Result:** `51 passed, 1 warning in 26.36s`
- **Database used:** Isolated temporary SQLite databases upgraded through Alembic (`20261221_0001` → `20261221_0004`) with `PRAGMA foreign_keys=ON`.
- **Warning:** Upstream Starlette deprecation notice (`httpx` vs `httpx2` in `TestClient`).

| Test File | Tests | What Is Verified | Status |
| --- | ---: | --- | --- |
| `tests/test_health.py` | 1 | `GET /api/health` returns `200 {"status": "ok"}` | PASS |
| `tests/test_database_phase2.py` | 12 | DB connection, user/match/ball/prediction creation, unique email/seq/prediction constraints, CHECK constraints, FKs, `/api/ready` 200/503, Alembic upgrade/downgrade, idempotent `db_init` | PASS |
| `tests/test_auth_phase3.py` | 7 | Argon2id signup + JWT claims, client-supplied `role="admin"` ignored, duplicate `409` / invalid `422`, login failures, `/api/auth/me` (valid/missing/malformed/expired), inactive user `403`, `require_admin` RBAC | PASS |
| `tests/test_scoring_phase4.py` | 6 | Overs/run-rate math, legal/wide/no-ball/bye/leg-bye/wicket scoring & player stats, `/api/matches` + `/api/matches/{id}/balls?since=`, admin-only `/simulate`, duplicate simulator task prevention, 10-wicket innings transition | PASS |
| `tests/test_websocket_phase5.py` | 5 | Exact replay `[26..30]` for `since=25`, live ball broadcast, unknown match error frame, multi-client fan-out, buffering/order/dedup race protection | PASS |
| `tests/test_predictions_phase7.py` | 7 | Exact/adjacent/other scoring (`10/3/0`), auth/validation/duplicate checks, server lock after ball 1, incomplete over ignored + idempotent re-score, 4-thread race scoring test, empty/tie-break/match-isolated leaderboard, migration `0002` down/up | PASS |
| `tests/test_chat_phase8.py` | 6 | Chat auth & validation, HTML sanitization & anti-impersonation, moderation rejection (`422`, not saved/broadcast), 5/10s per-user rate limit (`429` + `Retry-After`), cursor pagination & match isolation, provider-failure fallback | PASS |
| `tests/test_ai_phase9.py` | 4 | Grounded commentary for all delivery types, idempotent persistence & incremental `/commentary?since=`, Ask-the-Match DB grounding & out-of-scope refusal, rate limit (`429`) & migration `0003` down/up | PASS |
| `tests/test_admin_phase10.py` | 3 | `401`/`403` RBAC on all 5 admin routes, `start`/`pause`/`resume`/`stop` lifecycle, incomplete innings `409` & idempotent completed innings summary + migration `0004` down/up | PASS |

## 50-Client Concurrent WebSocket Load Test

```bash
cd backend
python tests/load_test_ws.py --base-url http://127.0.0.1:8001 --ws-url ws://127.0.0.1:8001
```

Executed against a live `uvicorn` process (`127.0.0.1:8001`, `REDIS_ENABLED=false`):

| Metric | Measured Result |
| --- | --- |
| Concurrent clients | `50` |
| Ordered delivery (`[1..5]`) | `50/50` |
| Total events delivered | `250/250` |
| Duplicate messages | `0` |
| Latency p50 / p95 / max | `47.5 ms` / `70.9 ms` / `72.0 ms` (target `< 1000 ms`) |
| Reconnect replay (`since=5` → `[6..8]`) | `10/10` |
| Status | `PASS` |

## Frontend Production Build

```bash
npm --prefix frontend run build
```

- Verified clean build into temp output dir (`vite build --outDir $env:TEMP\krikbuzz_dist --emptyOutDir`): **succeeded** (`2098 modules transformed`, `7.93s`).

## Not Executed in This Local Environment

- **PostgreSQL 16 & Redis 7 integration tests:** Docker, PostgreSQL, and Redis are not installed on this local Windows machine.
- **Live Gemini LLM API tests:** No `GEMINI_API_KEY` is configured locally; deterministic safe fallbacks were exercised.
- **Playwright / React Testing Library E2E:** Not installed in `frontend/package.json` yet.
