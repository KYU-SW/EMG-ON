import { useEffect, useState } from "react";
import { apiSession, apiSessions } from "../api";
import type { Session } from "../api";
import { useAuth } from "../auth/AuthContext";

// 서버가 보내주는 항목 이름을 화면용 한글로 바꾸는 표입니다.
// 실제 응답의 항목 이름을 확인한 뒤 여기에 추가하거나 수정하세요.
const LABELS: Record<string, string> = {
  date: "측정 시각",
  exercise: "운동",
  source: "측정 방식",
  targetReps: "목표 횟수",
  targetHold: "목표 수축시간(초)",
  validReps: "유효 반복",
  completionRate: "운동 수행률(%)",
  avgHold: "평균 수축시간(초)",
  avgRest: "평균 이완시간(초)",
  earlyActivation: "초반 활성도(%)",
  lateActivation: "후반 활성도(%)",
  holds: "수축 횟수",
};

// 서버 값(영어)을 화면용 한글로 바꾸는 표
const VALUE_LABELS: Record<string, string> = {
  biceps_curl: "팔꿈치 굽히기",
  real: "시뮬레이터(공개 실측 데이터)",
  synthetic: "시뮬레이터(합성 신호)",
  serial: "센서(Arduino)",
};

// 같은 값이 다른 이름으로 한 번 더 오는 항목, 내부용 항목은 숨김
const HIDDEN = new Set(["id", "user_id", "userId", "reps", "avgContraction", "repDetails"]);

function formatValue(v: unknown): string {
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toFixed(2);
  if (typeof v === "boolean") return v ? "예" : "아니오";
  if (Array.isArray(v)) return `${v.length}개`;
  const t = String(v);
  if (/^\d{4}-\d{2}-\d{2}T/.test(t)) return t.replace("T", " ").slice(0, 16);   // 날짜: 2026-11-29 18:00
  return VALUE_LABELS[t] ?? t;
}

function rows(s: Session) {
  return Object.entries(s).filter(
    ([k, v]) => !HIDDEN.has(k) && v !== null && (typeof v !== "object" || Array.isArray(v))
  );
}

function Detail({ session }: { session: Session }) {
  return (
    <dl className="my-dl">
      {rows(session).map(([k, v]) => (
        <div key={k} className="my-dl-row">
          <dt>{LABELS[k] ?? k}</dt>
          <dd>{formatValue(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

export default function RecordsPage() {
  const { user } = useAuth();
  const [items, setItems] = useState<Session[] | null>(null);
  const [error, setError] = useState("");
  const [openId, setOpenId] = useState<number | null>(null);
  const [detail, setDetail] = useState<Session | null>(null);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    apiSessions(user.id)
      .then((d) => !cancelled && setItems(d))
      .catch((e: Error) => !cancelled && setError(e.message));
    return () => {
      cancelled = true;
    };
  }, [user]);

  async function toggle(id: number) {
    if (openId === id) {
      setOpenId(null);
      setDetail(null);
      return;
    }
    setOpenId(id);
    setDetail(null);
    try {
      setDetail(await apiSession(id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "기록을 불러오지 못했어요.");
    }
  }

  return (
    <section className="my-stack">
      <h2 className="my-title">운동 기록</h2>
      {error && <p className="my-error" role="alert">{error}</p>}
      {!items && !error && <p className="my-muted">불러오는 중…</p>}
      {items && items.length === 0 && (
        <p className="my-muted">아직 기록이 없어요. 운동 탭에서 측정을 시작해 보세요.</p>
      )}

      {items?.map((s) => (
        <article key={s.id} className="my-card">
          <button className="my-row-btn" type="button" onClick={() => toggle(s.id)}>
            <span>기록 #{s.id}</span>
            <span className="my-muted">
              {formatValue(s.date ?? s.created_at ?? s.started_at ?? "")}
            </span>
          </button>
          {openId === s.id && (detail ? <Detail session={detail} /> : <p className="my-muted">불러오는 중…</p>)}
        </article>
      ))}
    </section>
  );
}
