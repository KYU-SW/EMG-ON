// 서버(emg-sim)와 통신하는 함수 모음. 팀원 파일은 건드리지 않고 이 파일만 사용합니다.
const BASE = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";
const TOKEN_KEY = "emgon_token";

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body) headers.set("Content-Type", "application/json");
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { ...options, headers });
  } catch {
    throw new ApiError(0, "서버에 연결하지 못했어요. 서버를 켰는지 확인하세요.");
  }

  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = data?.detail;
    throw new ApiError(
      res.status,
      typeof detail === "string" ? detail : "요청을 처리하지 못했어요. 입력한 내용을 확인하세요."
    );
  }
  return data as T;
}

/* ---------- 로그인 / 회원가입 ---------- */

export interface User {
  id: number;
  login_id: string;
  name: string;
  [key: string]: unknown;
}

interface TokenResponse {
  token?: string;
  access_token?: string;
}

function saveToken(r: TokenResponse) {
  const t = r.token ?? r.access_token;
  if (!t) throw new ApiError(0, "서버 응답에 토큰이 없어요. 서버 응답 형식을 확인하세요.");
  tokenStore.set(t);
}

export async function apiLogin(login_id: string, password: string) {
  const r = await request<TokenResponse>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ login_id, password }),
  });
  saveToken(r);
}

export async function apiSignup(login_id: string, password: string, name: string) {
  const r = await request<TokenResponse>("/api/auth/signup", {
    method: "POST",
    body: JSON.stringify({ login_id, password, name }),
  });
  // 회원가입 후 바로 로그인되는 서버라서 토큰이 오면 저장하고, 없으면 로그인 한 번 더
  if (r.token ?? r.access_token) saveToken(r);
  else await apiLogin(login_id, password);
}

export async function apiMe(): Promise<User> {
  const r = await request<Record<string, unknown>>("/api/auth/me");
  return (r.user ?? r) as User;
}

export async function apiLogout() {
  try {
    await request("/api/auth/logout", { method: "POST" });
  } finally {
    tokenStore.clear();
  }
}

/* ---------- 운동 기록 ---------- */

export type Session = Record<string, unknown> & { id: number };

export async function apiSessions(): Promise<Session[]> {
  const r = await request<Session[] | { sessions?: Session[] }>("/api/sessions");
  return Array.isArray(r) ? r : (r.sessions ?? []);
}

export function apiSession(id: number) {
  return request<Session>(`/api/sessions/${id}`);
}

export function apiSimulate<T>(body: Record<string, unknown>): Promise<T> {
  return request<T>("/api/simulate", {
    method: "POST",
    body: JSON.stringify(body),
  });
}
