"""Standalone 50-client concurrent WebSocket load & reconnect replay test.

Usage:
    python tests/load_test_ws.py --base-url http://127.0.0.1:8001 --ws-url ws://127.0.0.1:8001
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time

import httpx
import websockets

NUM_CLIENTS = 50
LIVE_BALLS = 5
REPLAY_BALLS = 3


async def _connect_and_collect(
    ws_url: str,
    since: int,
    expected_seqs: list[int],
    results: list[dict],
    client_idx: int,
    timestamps: dict[int, float],
) -> None:
    uri = f"{ws_url}/ws?matchId=demo&since={since}"
    received: list[int] = []
    latencies_ms: list[float] = []
    duplicates = 0
    seen: set[int] = set()

    async with websockets.connect(uri, max_queue=256) as ws:
        deadline = time.monotonic() + 10.0
        while len(received) < len(expected_seqs) and time.monotonic() < deadline:
            remaining = max(0.1, deadline - time.monotonic())
            raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
            msg = json.loads(raw)
            if msg.get("type") != "ball":
                continue
            seq = int(msg["seq"])
            if seq in seen:
                duplicates += 1
                continue
            seen.add(seq)
            received.append(seq)
            if seq in timestamps:
                latencies_ms.append((time.perf_counter() - timestamps[seq]) * 1000.0)

    results.append(
        {
            "client": client_idx,
            "received": received,
            "ordered_ok": received == expected_seqs,
            "duplicates": duplicates,
            "latencies_ms": latencies_ms,
        }
    )


async def run_load_test(base_url: str, ws_url: str, admin_email: str, admin_password: str) -> None:
    async with httpx.AsyncClient(base_url=base_url, timeout=15.0) as client:
        login = await client.post(
            "/api/auth/login",
            json={"email": admin_email, "password": admin_password},
        )
        assert login.status_code == 200, f"Admin login failed: {login.text}"
        headers = {"Authorization": f"Bearer {login.json()['token']}"}

        # --- Stage 1: 50 concurrent live clients ---
        live_results: list[dict] = []
        send_times: dict[int, float] = {}
        expected_live = list(range(1, LIVE_BALLS + 1))

        tasks = [
            asyncio.create_task(
                _connect_and_collect(ws_url, 0, expected_live, live_results, i, send_times)
            )
            for i in range(NUM_CLIENTS)
        ]
        # Give all 50 WebSockets a moment to complete handshake.
        await asyncio.sleep(1.0)

        for seq in expected_live:
            send_times[seq] = time.perf_counter()
            resp = await client.post(
                "/api/matches/demo/simulate",
                json={"action": "step"},
                headers=headers,
            )
            assert resp.status_code == 200, f"Simulate step {seq} failed: {resp.text}"
            await asyncio.sleep(0.15)

        await asyncio.gather(*tasks)

        all_latencies = [lat for r in live_results for lat in r["latencies_ms"]]
        ordered_ok = sum(1 for r in live_results if r["ordered_ok"])
        total_dups = sum(r["duplicates"] for r in live_results)
        p50 = statistics.median(all_latencies)
        p95 = sorted(all_latencies)[int(0.95 * len(all_latencies)) - 1]
        max_lat = max(all_latencies)

        print(f"CLIENTS={NUM_CLIENTS}")
        print(f"ORDERED_OK={ordered_ok}/{NUM_CLIENTS}")
        print(f"TOTAL_DUPLICATES={total_dups}")
        print(f"EVENTS_DELIVERED={len(all_latencies)}/{NUM_CLIENTS * LIVE_BALLS}")
        print(f"LATENCY_P50_MS={p50:.1f}")
        print(f"LATENCY_P95_MS={p95:.1f}")
        print(f"LATENCY_MAX_MS={max_lat:.1f}")

        assert ordered_ok == NUM_CLIENTS, f"Only {ordered_ok}/{NUM_CLIENTS} received ordered events"
        assert total_dups == 0, f"Detected {total_dups} duplicate deliveries"
        assert max_lat < 1000.0, f"Max latency {max_lat:.1f}ms exceeded 1000ms target"

        # --- Stage 2: Reconnect replay test (10 clients missed balls 6..8) ---
        replay_expected = list(range(LIVE_BALLS + 1, LIVE_BALLS + REPLAY_BALLS + 1))
        for seq in replay_expected:
            resp = await client.post(
                "/api/matches/demo/simulate",
                json={"action": "step"},
                headers=headers,
            )
            assert resp.status_code == 200

        replay_results: list[dict] = []
        replay_tasks = [
            asyncio.create_task(
                _connect_and_collect(
                    ws_url, LIVE_BALLS, replay_expected, replay_results, i, {}
                )
            )
            for i in range(10)
        ]
        await asyncio.gather(*replay_tasks)
        replay_ok = sum(1 for r in replay_results if r["ordered_ok"] and r["duplicates"] == 0)
        print(f"REPLAY_OK={replay_ok}/10")
        assert replay_ok == 10, f"Replay failed: {replay_ok}/10"
        print("LOAD_TEST_STATUS=PASS")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8001")
    parser.add_argument("--ws-url", default="ws://127.0.0.1:8001")
    parser.add_argument("--admin-email", default="admin@krikbuzz.com")
    parser.add_argument("--admin-password", default="AdminStrongPassword!1")
    args = parser.parse_args()
    asyncio.run(run_load_test(args.base_url, args.ws_url, args.admin_email, args.admin_password))


if __name__ == "__main__":
    main()
