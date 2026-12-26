const WS_BASE_URL = import.meta.env.VITE_WS_BASE_URL || "";

/**
 * Build WebSocket URL for a match stream.
 * @param {string} matchId
 * @param {number} since
 */
export function buildMatchWsUrl(matchId, since = 0) {
  const safeSince = Number.isFinite(since) && since > 0 ? Math.floor(since) : 0;
  if (WS_BASE_URL) {
    return `${WS_BASE_URL.replace(/\/$/, "")}/ws?matchId=${encodeURIComponent(matchId)}&since=${safeSince}`;
  }
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/ws?matchId=${encodeURIComponent(matchId)}&since=${safeSince}`;
}

/**
 * Resilient WebSocket client with:
 * - Sequence tracking & duplicate prevention
 * - Automatic reconnect with exponential backoff
 * - Duplicate socket prevention
 * - Keepalive ping/pong
 * - Clean unmount teardown
 */
export class MatchWebSocketClient {
  constructor({
    matchId,
    initialSince = 0,
    onEvent,
    onStatusChange,
    onError,
    maxBackoffMs = 8000,
    baseBackoffMs = 500,
    pingIntervalMs = 25000,
  }) {
    this.matchId = matchId;
    this.lastSeq = Number.isFinite(initialSince) && initialSince > 0 ? initialSince : 0;
    this.onEvent = onEvent;
    this.onStatusChange = onStatusChange;
    this.onError = onError;
    this.maxBackoffMs = maxBackoffMs;
    this.baseBackoffMs = baseBackoffMs;
    this.pingIntervalMs = pingIntervalMs;

    this.socket = null;
    this.reconnectTimer = null;
    this.pingTimer = null;
    this.attempt = 0;
    this.closedByClient = false;
    this.status = "disconnected";
  }

  _setStatus(nextStatus) {
    if (this.status !== nextStatus) {
      this.status = nextStatus;
      this.onStatusChange?.(nextStatus);
    }
  }

  _clearTimers() {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.pingTimer) {
      clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }

  setLastSeq(seq) {
    if (Number.isFinite(seq) && seq > this.lastSeq) {
      this.lastSeq = seq;
    }
  }

  connect() {
    if (this.closedByClient) return;
    if (
      this.socket &&
      (this.socket.readyState === WebSocket.OPEN ||
        this.socket.readyState === WebSocket.CONNECTING)
    ) {
      return;
    }

    const url = buildMatchWsUrl(this.matchId, this.lastSeq);
    this._setStatus(this.attempt > 0 ? "reconnecting" : "reconnecting");

    let ws;
    try {
      ws = new WebSocket(url);
    } catch (err) {
      this.onError?.(err);
      this._scheduleReconnect();
      return;
    }

    this.socket = ws;

    ws.onopen = () => {
      if (this.closedByClient || this.socket !== ws) {
        ws.close();
        return;
      }
      this.attempt = 0;
      this._setStatus("live");
      this._startPing();
    };

    ws.onmessage = (messageEvent) => {
      if (this.socket !== ws) return;
      let parsed;
      try {
        parsed = JSON.parse(messageEvent.data);
      } catch {
        return;
      }

      if (!parsed || typeof parsed !== "object") return;
      if (parsed.type === "pong") return;

      if (parsed.type === "error") {
        this.onError?.(new Error(parsed.detail || "WebSocket stream error."));
        return;
      }

      if (parsed.type === "ball") {
        const seq = Number(parsed.seq);
        if (!Number.isFinite(seq) || seq <= this.lastSeq) {
          return;
        }
        this.lastSeq = seq;
      }

      this.onEvent?.(parsed);
    };

    ws.onerror = () => {
      if (this.socket !== ws) return;
      this._setStatus(this.closedByClient ? "disconnected" : "reconnecting");
    };

    ws.onclose = () => {
      if (this.socket !== ws) return;
      this.socket = null;
      this._stopPing();
      if (this.closedByClient) {
        this._setStatus("disconnected");
        return;
      }
      this._scheduleReconnect();
    };
  }

  _startPing() {
    this._stopPing();
    this.pingTimer = setInterval(() => {
      if (this.socket && this.socket.readyState === WebSocket.OPEN) {
        try {
          this.socket.send("ping");
        } catch {
          // Close handler will trigger reconnect
        }
      }
    }, this.pingIntervalMs);
  }

  _stopPing() {
    if (this.pingTimer) {
      clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }

  _scheduleReconnect() {
    if (this.closedByClient || this.reconnectTimer) return;
    this.attempt += 1;
    const expDelay = Math.min(
      this.maxBackoffMs,
      this.baseBackoffMs * 2 ** (this.attempt - 1)
    );
    const jitter = Math.floor(Math.random() * 250);
    this._setStatus("reconnecting");
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this.connect();
    }, expDelay + jitter);
  }

  close() {
    this.closedByClient = true;
    this._clearTimers();
    if (this.socket) {
      const ws = this.socket;
      this.socket = null;
      try {
        ws.close(1000, "client_unmount");
      } catch {
        // ignore close errors
      }
    }
    this._setStatus("disconnected");
  }
}
