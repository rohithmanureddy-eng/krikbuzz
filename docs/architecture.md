# Krikbuzz Live — System Architecture

This document illustrates the actual implemented architecture of **Krikbuzz Live**, including the non-blocking asynchronous AI commentary pipeline and race-safe WebSocket replay flow.

## High-Level Architecture

```mermaid
flowchart LR
    subgraph Client["React + Vite Frontend (Tailwind CSS)"]
        UI["Pages: Home / Match / Admin / Login / Signup"]
        AuthCtx["AuthContext (JWT Bearer)"]
        WSClient["MatchWebSocketClient (Auto-Reconnect + Replay)"]
        APIClient["Axios API Service"]
    end

    subgraph Proxy["Nginx Reverse Proxy (Docker / Prod)"]
        NGX["HTTP /api/* & WS /ws Upgrade"]
    end

    subgraph Backend["FastAPI Backend (Python)"]
        Auth["Auth & RBAC (Argon2id + PyJWT)"]
        Routes["REST Routes: auth / matches / predictions / chat / ask / admin"]
        WSRoute["WebSocket Endpoint: /ws?matchId=...&since=..."]
        Scoring["Scoring Engine (services/scoring.py)"]
        Sim["SimulatorManager (services/simulator.py)"]
        Pred["Prediction & Leaderboard Service"]
        RL["SlidingWindowRateLimiter"]
        Mod["AI Moderation (services/moderation.py)"]
        AI["AI Service: Commentary & Ask (services/ai_service.py)"]
        Summary["Innings Summary Service"]
        WSMgr["WebSocketManager (Buffering + Dedup)"]
    end

    subgraph Infra["Data & Messaging"]
        DB[("PostgreSQL 16 (SQLite in local dev tests)")]
        Redis[("Redis 7 Pub/Sub & Rate Limiting (optional fallback)")]
        Gemini["Google Gemini API (optional, safe fallback)"]
    end

    UI --> AuthCtx
    UI --> APIClient
    UI --> WSClient
    APIClient --> NGX
    WSClient --> NGX
    NGX --> Routes
    NGX --> WSRoute

    Routes --> Auth
    Routes --> Scoring
    Routes --> Pred
    Routes --> RL
    Routes --> Mod
    Routes --> AI
    Routes --> Summary
    Routes --> Sim

    Sim --> Scoring
    Scoring --> DB
    Pred --> DB
    Routes --> DB
    Summary --> DB
    AI --> DB

    RL -.->|"when enabled & reachable"| Redis
    WSMgr -.->|"krikbuzz:match:{id}"| Redis
    Mod -.-> Gemini
    AI -.-> Gemini
    Summary -.-> Gemini

    Sim -->|"1. Broadcast ball immediately"| WSMgr
    Sim -.->|"2. asyncio.create_task"| AI
    AI -->|"3. Persist & broadcast commentary"| WSMgr
    Sim -.->|"On innings complete"| Summary
    WSMgr --> WSRoute
    WSRoute --> WSClient
```

## Non-Blocking Live Ball & Async AI Commentary Flow

```mermaid
sequenceDiagram
    participant Sim as SimulatorManager
    participant DB as PostgreSQL / SQLAlchemy
    participant WS as WebSocketManager
    participant Client as Connected Fan Browsers
    participant AI as Background AI Task
    participant LLM as Gemini API (or Fallback)

    Sim->>DB: Persist ball (unique match_id, seq) & update innings score
    DB-->>Sim: Committed Ball (seq=26)
    Sim->>WS: publish ball event (seq=26)
    WS-->>Client: {"type": "ball", "seq": 26, ...} (delivered immediately, ~47ms p50)
    Sim-)AI: asyncio.create_task(generate_and_persist_commentary)
    Note over Sim,Client: Live scoreboard updates NEVER wait for AI
    AI->>LLM: Generate 1-line grounded commentary from ball JSON
    LLM-->>AI: Commentary text (or deterministic fallback on timeout/error)
    AI->>DB: Insert ball_commentaries (unique match_id, seq)
    AI->>WS: publish commentary event (seq=26)
    WS-->>Client: {"type": "commentary", "seq": 26, "text": "..."}
```

## Race-Safe WebSocket Reconnect & Replay

1. Client connects to `/ws?matchId=demo&since=25`.
2. Backend registers the socket in **buffering mode** before querying the database.
3. Backend loads persisted balls where `seq > 25` in ascending order (`26..30`).
4. Backend sends replay balls first, strictly ordered.
5. Backend drains any live events buffered during replay, dropping duplicates where `seq <= last_sent_seq`.
6. Socket transitions to live mode.
