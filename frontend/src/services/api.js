import axios from "axios";

export const TOKEN_STORAGE_KEY = "krikbuzz_token";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "";

export const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 10000,
  headers: {
    "Content-Type": "application/json",
  },
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_STORAGE_KEY);
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

let unauthorizedHandler = null;

export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler;
}

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error?.response?.status === 401 && unauthorizedHandler) {
      unauthorizedHandler();
    }
    return Promise.reject(error);
  }
);

export function getApiErrorMessage(error, fallback = "Something went wrong. Please try again.") {
  const detail = error?.response?.data?.detail;
  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    return detail.map((item) => item?.msg || "Invalid input").join(", ");
  }
  if (error?.code === "ECONNABORTED") {
    return "Request timed out. Please check your connection.";
  }
  if (error?.message === "Network Error") {
    return "Cannot reach the Krikbuzz Live server.";
  }
  return error?.message || fallback;
}

// --- Health ---
export async function checkHealth() {
  const { data } = await api.get("/api/health");
  return data;
}

export async function checkReady() {
  const { data } = await api.get("/api/ready");
  return data;
}

// --- Auth (Phase 3) ---
export async function signupUser({ name, email, password }) {
  const { data } = await api.post("/api/auth/signup", { name, email, password });
  return data;
}

export async function loginUser({ email, password }) {
  const { data } = await api.post("/api/auth/login", { email, password });
  return data;
}

export async function fetchCurrentUser() {
  const { data } = await api.get("/api/auth/me");
  return data;
}

// --- Matches & Scoring (Phase 4) ---
export async function fetchMatches() {
  const { data } = await api.get("/api/matches");
  return data;
}

export async function fetchMatchScoreboard(matchId) {
  const { data } = await api.get(`/api/matches/${encodeURIComponent(matchId)}`);
  return data;
}

export async function fetchMatchBalls(matchId, since = 0) {
  const { data } = await api.get(
    `/api/matches/${encodeURIComponent(matchId)}/balls`,
    { params: { since } }
  );
  return data;
}

export async function simulateMatch(matchId, action = "step", intervalSeconds = null) {
  const payload = { action };
  if (intervalSeconds !== null) {
    payload.interval_seconds = intervalSeconds;
  }
  const { data } = await api.post(
    `/api/matches/${encodeURIComponent(matchId)}/simulate`,
    payload
  );
  return data;
}

// --- Predictions & Leaderboard (Phase 7) ---
export async function submitPrediction(matchId, { innings, over, bucket }) {
  const { data } = await api.post(
    `/api/matches/${encodeURIComponent(matchId)}/predictions`,
    { innings, over, bucket }
  );
  return data;
}

export async function fetchMyPredictions(matchId) {
  const { data } = await api.get(
    `/api/matches/${encodeURIComponent(matchId)}/predictions/me`
  );
  return data;
}

export async function fetchLeaderboard(matchId) {
  const { data } = await api.get(
    `/api/matches/${encodeURIComponent(matchId)}/leaderboard`
  );
  return data;
}

// --- Fan Chat (Phase 8) ---
export async function fetchChatMessages(matchId, { limit = 50, before = null } = {}) {
  const params = { limit };
  if (before !== null) {
    params.before = before;
  }
  const { data } = await api.get(
    `/api/matches/${encodeURIComponent(matchId)}/chat`,
    { params }
  );
  return data;
}

export async function sendChatMessage(matchId, text) {
  const { data } = await api.post(
    `/api/matches/${encodeURIComponent(matchId)}/chat`,
    { text }
  );
  return data;
}

// --- AI Commentary & Ask the Match (Phase 9) ---
export async function fetchMatchCommentary(matchId, since = 0) {
  const { data } = await api.get(
    `/api/matches/${encodeURIComponent(matchId)}/commentary`,
    { params: { since } }
  );
  return data;
}

export async function askMatchQuestion(matchId, question) {
  const { data } = await api.post(
    `/api/matches/${encodeURIComponent(matchId)}/ask`,
    { question }
  );
  return data;
}

// --- Admin Controls & Innings Summaries (Phase 10) ---
export async function fetchAdminMatchStatus(matchId) {
  const { data } = await api.get(
    `/api/admin/matches/${encodeURIComponent(matchId)}/status`
  );
  return data;
}

export async function adminControlMatch(matchId, action) {
  const { data } = await api.post(
    `/api/admin/matches/${encodeURIComponent(matchId)}/${encodeURIComponent(action)}`
  );
  return data;
}

export async function fetchInningsSummary(matchId, inningsNumber) {
  const { data } = await api.get(
    `/api/matches/${encodeURIComponent(matchId)}/innings/${inningsNumber}/summary`
  );
  return data;
}

// --- Real Cricket Data & Authorized News (Phase 13) ---
export async function fetchCricketProviderStatus() {
  const { data } = await api.get("/api/cricket/status");
  return data;
}

export async function fetchExternalMatches({
  category = "all",
  scope = "all",
  format = "all",
  q = "",
} = {}) {
  const { data } = await api.get("/api/cricket/matches", {
    params: { category, scope, format, q },
  });
  return data;
}

export async function fetchExternalMatchDetail(externalId) {
  const { data } = await api.get(
    `/api/cricket/matches/${encodeURIComponent(externalId)}`
  );
  return data;
}

export async function fetchCricketNews({ q = "cricket", pageSize = 12 } = {}) {
  const { data } = await api.get("/api/cricket/news", {
    params: { q, page_size: pageSize },
  });
  return data;
}

// --- Real Players, Profiles & Squads (Phase 18) ---
export async function fetchExternalMatchSquad(externalId) {
  const { data } = await api.get(
    `/api/cricket/matches/${encodeURIComponent(externalId)}/squad`
  );
  return data;
}

export async function searchCricketPlayers(q) {
  const { data } = await api.get("/api/cricket/players/search", {
    params: { q },
  });
  return data;
}

export async function fetchCricketPlayerProfile(playerId) {
  const { data } = await api.get(
    `/api/cricket/players/${encodeURIComponent(playerId)}`
  );
  return data;
}
