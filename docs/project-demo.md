# Krikbuzz Live — Project Demonstration Script

A concise 5–8 minute walkthrough for presenting Krikbuzz Live during an internship evaluation.

1. **Match Centre (`/`):** Open the home page to show live match discovery backed by `GET /api/matches` with real scores and status badges.
2. **Fan Account (`/signup` & `/login`):** Register a fan account (`role` is always forced to `fan` server-side). Show password visibility toggle and JWT session persistence across refresh.
3. **Live Match Dashboard (`/match/demo`):** Point out the `LIVE` connection badge, authoritative scoreboard (runs/wickets/overs/CRR), Recharts over-runs chart, batting/bowling tables, and recent overs pills.
4. **Real-Time Ball Feed & Reconnect Replay:** Explain how the simulator persists each ball before broadcasting over `/ws?matchId=demo&since={seq}`. Temporarily interrupt network (DevTools → Offline → Online) to show `RECONNECTING` and exact sequence recovery with zero duplicates.
5. **Over Predictions & Leaderboard:** Select a run bucket (`0-5`, `6-10`, `11+`) for the upcoming over. Submit before ball 1, show it locks server-side once the over starts, wait for the 6th legal ball, and verify points (`10 / 3 / 0`) appear on the leaderboard and survive page refresh.
6. **Fan Chat & AI Moderation:** Send a normal cricket message (appears live for all viewers). Try an abusive message to show `HTTP 422` rejection without saving/broadcasting. Send >5 messages within 10 seconds to show `HTTP 429` rate limiting.
7. **Async AI Commentary & Ask the Match:** Show commentary updating asynchronously beside each ball without delaying the scoreboard. Click quick questions like `"What is the current score?"` and ask an unavailable question like `"What is the stadium weather?"` to show anti-hallucination refusal.
8. **Admin Console (`/admin`):** Log in with the seeded admin account (`INITIAL_ADMIN_EMAIL` / `INITIAL_ADMIN_PASSWORD`). Demonstrate `Pause`, `Resume`, `Stop`, `Start`, `Simulate 1 Ball`, and completed innings summaries.
