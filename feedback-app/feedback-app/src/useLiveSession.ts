// =========================================================
// 실시간 측정 연결 (서버 WebSocket /ws/session)
// ---------------------------------------------------------
// 센서가 있다고 가정하고, 서버가 0.1초마다 보내는 값을 받는다.
//   서버 쪽 신호 출처: 지금은 공개 실측 데이터 재생(시뮬레이터),
//   센서가 생기면 source=serial 로만 바꾸면 화면은 그대로 쓸 수 있다.
//
// 받는 메시지
//   calibration : 개인 기준값 단계 (rest 안정 / ref 기준 수축 / done)
//   frame       : 근활성(% , 0.01초 간격 10개) + 지금 상태 {reps, contraction, holdSec, restSec, signal}
//   result      : 최종 결과 (recommend.ts 의 SessionResult 와 같은 모양) + session_id
//   error       : 한국어 안내 문구
// =========================================================
import { useCallback, useEffect, useRef, useState } from "react";
import type { SessionResult } from "./recommend";

export const SERVER = "http://localhost:8000";
const WS_SERVER = SERVER.replace(/^http/, "ws");

export type LiveStatus = "idle" | "connecting" | "calibrating" | "measuring" | "finishing" | "done" | "error";
export type SignalState = "ok" | "flat" | "saturated" | "broken";

export type LiveNow = {
  reps: number;
  contraction: boolean;
  holdSec: number;
  restSec: number;
  t: number;
  signal: SignalState;
};

export type StartOptions = {
  userId: number;
  source: "real" | "synthetic";
  subject?: number;      // real: 공개 데이터 사람 번호 1~10
  load?: number;         // real: 0 / 1360 / 2270 g
  scenario?: string;     // synthetic
  seed?: number;
  targetReps: number;
  targetHold: number;
  speed?: number;        // 1 = 실제 시간
};

const EMPTY: LiveNow = { reps: 0, contraction: false, holdSec: 0, restSec: 0, t: 0, signal: "ok" };
const HISTORY = 1000;    // 그래프에 남길 점 개수 (0.01초 간격 → 10초)

// ---------------------------------------------------------
// 사용자 번호: 로그인 화면(지연)이 붙기 전까지는 '체험 사용자'를 하나 만들어 쓴다.
// 로그인이 붙으면 로그인한 사람의 user.id 를 넘기면 된다.
// ---------------------------------------------------------
const USER_KEY = "emgon_user_id";

export async function ensureUser(): Promise<number> {
  let saved: number | null = null;
  try {
    const v = localStorage.getItem(USER_KEY);
    saved = v ? Number(v) : null;
  } catch { /* 저장소를 못 쓰는 환경이면 매번 새로 만든다 */ }
  if (saved) {
    const r = await fetch(`${SERVER}/api/sessions?user_id=${saved}`);
    if (r.ok) return saved;                        // 서버에 아직 있는 사용자
  }
  const r = await fetch(`${SERVER}/api/users`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "체험 사용자" }),
  });
  if (!r.ok) throw new Error("사용자를 만들지 못했어요.");
  const u = await r.json();
  try { localStorage.setItem(USER_KEY, String(u.id)); } catch { /* 무시 */ }
  return u.id;
}

export function useLiveSession() {
  const [status, setStatus] = useState<LiveStatus>("idle");
  const [phase, setPhase] = useState("");                 // 기준값 단계 안내 문구
  const [now, setNow] = useState<LiveNow>(EMPTY);
  const [history, setHistory] = useState<number[]>([]);    // 근활성 % (최근 10초)
  const [result, setResult] = useState<SessionResult | null>(null);
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [thrPct, setThrPct] = useState(15);                // 그래프 기준선 (서버가 알려 줌)
  const [error, setError] = useState("");
  const wsRef = useRef<WebSocket | null>(null);

  const close = () => {
    const ws = wsRef.current;
    wsRef.current = null;
    if (ws && ws.readyState <= WebSocket.OPEN) ws.close();
  };

  // 화면을 떠나면 연결을 닫는다
  useEffect(() => close, []);

  const start = useCallback((o: StartOptions) => {
    close();
    setStatus("connecting");
    setPhase("");
    setNow(EMPTY);
    setHistory([]);
    setResult(null);
    setSessionId(null);
    setError("");

    const q = new URLSearchParams({
      user_id: String(o.userId),
      source: o.source,
      target_reps: String(o.targetReps),
      target_hold: String(o.targetHold),
      speed: String(o.speed ?? 1),
    });
    if (o.source === "real") {
      q.set("subject", String(o.subject ?? 1));
      q.set("load", String(o.load ?? 0));
    } else {
      q.set("scenario", o.scenario ?? "normal");
      q.set("seed", String(o.seed ?? 1));
    }

    const ws = new WebSocket(`${WS_SERVER}/ws/session?${q}`);
    wsRef.current = ws;
    let finished = false;
    let gotMessage = false;

    ws.onmessage = (ev) => {
      if (wsRef.current !== ws) return;                     // 예전 연결에서 온 메시지는 무시
      gotMessage = true;
      const m = JSON.parse(ev.data);
      if (m.type === "calibration") {
        if (m.phase === "done") {
          if (typeof m.thr_pct === "number") setThrPct(m.thr_pct);
          setStatus("measuring");
          setPhase("");
        } else {
          setStatus("calibrating");
          setPhase(m.message ?? "");
        }
      } else if (m.type === "frame") {
        if (m.live) setNow(m.live);
        if (Array.isArray(m.env)) {
          setHistory((h) => {
            const next = h.concat(m.env as number[]);
            return next.length > HISTORY ? next.slice(next.length - HISTORY) : next;
          });
        }
      } else if (m.type === "result") {
        finished = true;
        setResult(m.result);
        setSessionId(m.session_id ?? null);
        setStatus("done");
      } else if (m.type === "error") {
        finished = true;
        setError(m.message ?? "측정 중 문제가 생겼어요.");
        setStatus("error");
      }
    };
    // 연결 실패나 끊김은 항상 onclose 로 끝나므로 여기서 한 번만 안내한다
    ws.onclose = () => {
      if (wsRef.current !== ws || finished) return;
      setError(
        gotMessage
          ? "연결이 끊겼어요. 지금까지 측정한 내용은 저장됐을 수 있어요."
          : "실시간 연결을 열지 못했어요. 서버 터미널에 'websockets' 경고가 있으면 " +
            "Ctrl+C 로 서버를 끄고 pip install websockets 후 다시 켜세요.",
      );
      setStatus("error");
    };
  }, []);

  // '측정 끝내기': 서버에 멈추라고 알리고, 서버가 결과를 보내 주면 끝
  const stop = useCallback(() => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "stop" }));
      setStatus("finishing");
    }
  }, []);

  const reset = useCallback(() => {
    close();
    setStatus("idle");
    setNow(EMPTY);
    setHistory([]);
    setError("");
  }, []);

  return { status, phase, now, history, thrPct, result, sessionId, error, start, stop, reset };
}
