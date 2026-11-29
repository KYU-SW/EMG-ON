// =========================================================
// EMG:ON — 운동 / 실시간 측정 / 운동 결과 화면 (피드백 + 영상 추천 담당 부분)
// 측정 시작 → 서버(센서 대신 공개 실측 데이터 재생)에서 0.1초마다 값을 받아 실시간 화면을 그리고,
// 끝나면 서버가 계산한 결과로 피드백·영상 추천을 보여준다. 결과는 서버 DB 에 저장된다.
// 주소 뒤에 ?dev 를 붙이면(http://localhost:5173/?dev) 개발용 "테스트 값 바꾸기"가 나온다.
// =========================================================
import { useEffect, useRef, useState } from "react";
import { SERVER, useLiveSession } from "./useLiveSession";
// 로그인 · 기록 · 내 정보 화면 (김지연 담당, features 폴더)
import { useAuth } from "./features/auth/AuthContext";
import LoginPage from "./features/auth/LoginPage";
import RecordsPage from "./features/records/RecordsPage";
import ProfilePage from "./features/profile/ProfilePage";
import "./features/features.css";
import type { SignalState } from "./useLiveSession";
import "./App.css";
import {
  liveFeedback,
  sessionFeedback,
  nextSession,
  recommendVideos,
  preExerciseVideos,
  completionRate,
  MIN_REST_SEC,
  GENERAL_STEPS,
  GENERAL_NAME,
  generalNext,
  generalVideo,
} from "./recommend";
import type { Plan, SessionResult, FeedbackItem, VideoCard, Tone, GeneralKind } from "./recommend";

type View = "before" | "live" | "result" | "records" | "profile";

// 개발용 화면은 주소에 ?dev 가 있을 때만
const DEV = (() => {
  try { return new URLSearchParams(window.location.search).has("dev"); } catch { return false; }
})();

// 공개 실측 데이터 무게 (센서 대신 재생할 측정)
const LOADS: { g: number; label: string }[] = [
  { g: 0, label: "없음" },
  { g: 1360, label: "1.36 kg (3 lb)" },
  { g: 2270, label: "2.27 kg (5 lb)" },
];
const SIGNAL_WORD: Record<SignalState, string> = {
  ok: "",
  flat: "신호가 들어오지 않아요. 센서가 떨어지지 않았는지 확인하세요.",
  saturated: "신호가 너무 커요. 센서 위치나 연결을 확인하세요.",
  broken: "신호에 깨진 값이 섞여 있어요. 연결을 확인하세요.",
};

const SCENARIO_LIST: { id: string; label: string }[] = [
  { id: "normal", label: "목표대로 수행" },
  { id: "short_rest", label: "이완 시간이 짧음" },
  { id: "few_reps", label: "목표 횟수의 절반도 못 함" },
  { id: "fatigue", label: "후반에 힘이 줄어듦" },
  { id: "weak", label: "힘이 안 들어간 반복이 섞임" },
  { id: "mixed", label: "횟수 부족 + 이완 짧음 + 후반 감소" },
];

// 사용자 종류: 재활(팔) 또는 일반(유산소/근력)  ※ 다리는 팀 결정으로 제외
type Mode = "arm" | "cardio" | "strength";
const isGeneral = (m: Mode): m is GeneralKind => m === "cardio" || m === "strength";

// 재활 운동 정보
const REHAB: Record<"arm", { exercise: string; name: string; muscle: string }> = {
  arm: { exercise: "biceps_curl", name: "팔꿈치 굽히기", muscle: "상완이두근" },
};

export default function App() {
  const auth = useAuth();
  const [view, setView] = useState<View>("before");
  const [mode, setModeRaw] = useState<Mode>("arm");

  // ----- 일반 사용자: 고른 시간, 실제로 한 시간, 다음에 고른 시간 -----
  const [chosenMin, setChosenMin] = useState(20);
  const [minutesDone, setMinutesDone] = useState(20);
  const [nextPick, setNextPick] = useState<number | null>(null);

  const setMode = (m: Mode) => {
    setModeRaw(m);
    setNextPick(null);
  };

  // ----- 운동 계획 (사용자가 전문가 지시대로 입력하는 값) -----
  const [targetReps, setTargetReps] = useState(10);
  const [targetHold, setTargetHold] = useState(2);

  // ----- 측정 결과 (나중에 백엔드에서 받을 값) -----
  const [validReps, setValidReps] = useState(8);
  const [avgHold, setAvgHold] = useState(1.4);
  const [avgRest, setAvgRest] = useState(0.8);
  const [earlyActivation, setEarlyActivation] = useState(70);
  const [lateActivation, setLateActivation] = useState(45);

  // ----- 시뮬레이터 서버 (센서 대신) -----
  const [source, setSource] = useState<"real" | "synthetic">("real");
  const [subject, setSubject] = useState(1);
  const [load, setLoad] = useState(0);
  const [scenarioId, setScenarioId] = useState("normal");
  const [seed, setSeed] = useState(1);
  const [simHolds, setSimHolds] = useState<number[] | null>(null);
  const [simMsg, setSimMsg] = useState("");

  // 서버(시뮬레이터)에서 한 세션을 받아와 아래 측정 결과 칸을 채운다.
  // 서버에서 받는 값의 키 이름은 recommend.ts 의 SessionResult 와 같다.
  // 서버 결과를 화면 값에 넣는다 (실시간 측정이 끝났을 때, 개발용 한 번에 실행할 때 같이 씀)
  function applyResult(r: SessionResult) {
    setValidReps(r.validReps);
    setAvgHold(r.avgHold);
    setAvgRest(r.avgRest);
    setEarlyActivation(r.earlyActivation);
    setLateActivation(r.lateActivation);
    setSimHolds(r.holds);
  }

  // ----- 실시간 측정 (센서 → 서버 → 화면) -----
  const session = useLiveSession();
  const [speed, setSpeed] = useState(1);
  const [startError, setStartError] = useState("");
  const measuring = ["connecting", "calibrating", "measuring", "finishing"].includes(session.status);

  async function startMeasure() {
    setStartError("");
    try {
      if (!auth.user) throw new Error("로그인이 필요해요.");
      const userId = auth.user.id;                 // 로그인한 사람 이름으로 기록이 저장됨
      session.start(
        source === "real"
          ? { userId, source, subject, load, targetReps, targetHold, speed }
          : { userId, source, scenario: scenarioId, seed, targetReps, targetHold, speed },
      );
      setView("live");
    } catch {
      setStartError("서버에 연결하지 못했어요. 서버를 켰는지 확인하세요.");
    }
  }

  // 로그인·로그아웃하면 운동 화면부터 다시 시작
  const userId = auth.user?.id ?? null;
  useEffect(() => { setView("before"); }, [userId]);

  // 서버가 최종 결과를 보내면 결과 화면으로
  useEffect(() => {
    if (session.status === "done" && session.result) {
      applyResult(session.result);
      setView("result");
    }
  }, [session.status, session.result]);

  async function runSimulation() {
    setSimMsg("가져오는 중...");
    try {
      const res = await fetch(`${SERVER}/api/simulate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          source === "real"
            ? { source, subject, load, user_id: auth.user?.id }
            : { source, exercise: "biceps_curl", scenario: scenarioId, seed },
        ),
      });
      if (!res.ok) throw new Error(`서버 응답 ${res.status}`);
      const data = await res.json();
      applyResult(data.result);
      setSimMsg(
        data.source === "real"
          ? `공개 데이터 ${subject}번 사람, ${load}g: 실제 ${data.check.angle_reps}회 중 ${data.check.matched}회 검출`
          : `합성 신호: ${data.check.attempts}회 시도 → ${data.result.validReps}회 검출`,
      );
      setView("result");
    } catch {
      setSimMsg("서버에 연결하지 못했어요. 서버를 켰는지 확인하세요. (uvicorn server:app --port 8000)");
    }
  }

  // ----- 일반 사용자: 운동한 시간 재기 -----
  // 영상이 재생되는 동안만 시간이 흐른다. (영상을 멈추면 시간도 멈춤)
  // 앱 안 영상이 안 나와 유튜브에서 따로 볼 때는 '직접 시작/일시정지' 버튼으로 잰다.
  const [genActive, setGenActive] = useState(false);     // 운동 화면에 들어와 있는지
  const [genPlaying, setGenPlaying] = useState(false);   // 지금 시간이 흐르는 중인지
  const [genElapsed, setGenElapsed] = useState(0);       // 초
  useEffect(() => {
    if (!genActive || !genPlaying) return;
    let last = Date.now();
    const id = window.setInterval(() => {                 // 탭이 느려져도 실제 흐른 시간만큼 더함
      const t = Date.now();
      const add = Math.floor((t - last) / 1000);
      if (add > 0) { last += add * 1000; setGenElapsed((e) => e + add); }
    }, 250);
    return () => window.clearInterval(id);
  }, [genActive, genPlaying]);
  const startGeneral = () => { setGenActive(true); setGenPlaying(false); setGenElapsed(0); setView("live"); };
  const endGeneral = () => {
    setMinutesDone(Math.floor(genElapsed / 60));
    setNextPick(null);
    setGenPlaying(false);
    setGenActive(false);
    setView("result");
  };

  const rehab = REHAB.arm;
  const plan: Plan = {
    exercise: rehab.exercise,
    exerciseName: rehab.name,
    muscleName: rehab.muscle,
    targetReps, targetHold,
  };
  const result: SessionResult = {
    validReps,
    holds: simHolds && simHolds.length === validReps ? simHolds : makeHolds(validReps, avgHold),
    avgHold, avgRest, earlyActivation, lateActivation,
  };

  // ----- 내가 만든 함수로 계산 -----
  const items = sessionFeedback(result, plan);
  const next = nextSession(result, plan);
  const videos = recommendVideos(items, plan.exercise);
  const beforeVideos = preExerciseVideos(plan.exercise);
  const rate = completionRate(result, plan);
  const now = session.now;
  const live = liveFeedback({ reps: now.reps, contraction: now.contraction, holdSec: now.holdSec, restSec: now.restSec }, plan);
  const change = earlyActivation > 0 ? Math.round(((lateActivation - earlyActivation) / earlyActivation) * 100) : 0;

  // ----- 일반 사용자 계산 -----
  const kind: GeneralKind = mode === "strength" ? "strength" : "cardio";
  const steps = GENERAL_STEPS[kind];
  const chosen = steps.includes(chosenMin) ? chosenMin : steps[0]; // 근력으로 바꿨는데 40분이면 10분으로
  const gNext = generalNext(kind, chosen, { minutesDone });
  const nextMin = nextPick !== null && steps.includes(nextPick) ? nextPick : gNext.suggested;
  const pickChosen = (m: number) => { setChosenMin(m); setNextPick(null); };
  const pickDone = (m: number) => { setMinutesDone(m); setNextPick(null); };

  return (
    <div className="app">
      {/* ===== 상단 바 (데모와 같은 구조) ===== */}
      <header className="appbar">
        <p className="logo">EMG<span>:ON</span></p>
        <nav className="tabs" aria-label="메뉴">
          <button className="tab" aria-current={["before", "result"].includes(view) ? "page" : undefined}
            disabled={measuring || !auth.user} onClick={() => setView("before")}>운동</button>
          <button className="tab" aria-current={view === "live" ? "page" : undefined}
            disabled={!measuring && !(isGeneral(mode) && genActive)}
            title="측정을 시작하면 열려요" onClick={() => setView("live")}>실시간 측정</button>
          <button className="tab" aria-current={view === "records" ? "page" : undefined}
            disabled={measuring || !auth.user} onClick={() => setView("records")}>기록</button>
          <button className="tab" aria-current={view === "profile" ? "page" : undefined}
            disabled={measuring || !auth.user} onClick={() => setView("profile")}>내 정보</button>
        </nav>
      </header>

      <main className="page">
        {/* =================== 로그인 (김지연) =================== */}
        {auth.loading && <p className="card-text">불러오는 중…</p>}
        {!auth.loading && !auth.user && <LoginPage />}

        {!auth.loading && auth.user && <>
        {/* =================== 기록 · 내 정보 (김지연) =================== */}
        {view === "records" && <RecordsPage />}
        {view === "profile" && <ProfilePage />}

        {/* =================== 운동 (시작 전): 사용자 종류 고르기 =================== */}
        {view === "before" && (
          <section className="card">
            <h2 className="card-title">어떤 운동을 할까요?</h2>
            <ModePicker mode={mode} onChange={setMode} />
          </section>
        )}

        {/* =================== 일반 사용자: 운동 준비 =================== */}
        {view === "before" && isGeneral(mode) && (
          <>
            <PageTitle title={`${GENERAL_NAME[kind]} 홈트`} sub="원하는 시간을 고르면 그 시간에 맞는 영상을 보여드려요." />
            <section className="card">
              <h2 className="card-title">운동 시간</h2>
              <p className="card-text">
                10분 단위로 고를 수 있어요. {GENERAL_NAME[kind]}은 최대 {steps[steps.length - 1]}분까지예요.
              </p>
              <MinutePicker steps={steps} value={chosen} onChange={pickChosen} />
              <VideoSet cards={generalVideo(kind, chosen, `${chosen}분 ${GENERAL_NAME[kind]} 영상`)} />
              <button className="btn" onClick={startGeneral}>운동 시작</button>
            </section>
          </>
        )}

        {/* =================== 일반 사용자: 운동 중 =================== */}
        {view === "live" && isGeneral(mode) && (
          <>
            <PageTitle title={`${GENERAL_NAME[kind]} 운동 중`} sub="영상을 재생하면 운동 시간이 흐르고, 멈추면 같이 멈춰요." />
            <section className="card live">
              <p className="live-count">
                <b>{clock(genElapsed)}</b>
                <span>/ {chosen}:00</span>
              </p>
              <h2 className="live-headline">
                {genElapsed >= chosen * 60
                  ? "오늘 운동 시간을 채웠어요"
                  : !genPlaying
                    ? genElapsed === 0 ? "영상을 재생하면 시작해요" : "일시정지 중이에요"
                    : `${Math.ceil((chosen * 60 - genElapsed) / 60)}분 남았어요`}
              </h2>
              <div className="holdbar" aria-label="운동 진행">
                <div className="holdbar-fill" style={{ width: `${Math.min(100, (genElapsed / (chosen * 60)) * 100)}%` }} data-active />
              </div>
              <VideoSet cards={generalVideo(kind, chosen, `${chosen}분 ${GENERAL_NAME[kind]} 영상`)} onPlayingChange={setGenPlaying} />
              <div className="gen-actions">
                <button className="btn btn-sub" onClick={() => setGenPlaying((p) => !p)}>
                  {genPlaying ? "일시정지" : genElapsed === 0 ? "직접 시작" : "다시 시작"}
                </button>
                <button className="btn" onClick={endGeneral}>운동 끝내고 결과 보기</button>
              </div>
              <p className="g-caption">유튜브에서 따로 볼 때는 '직접 시작'을 눌러 시간을 재세요.</p>
            </section>
          </>
        )}

        {/* =================== 일반 사용자: 결과 =================== */}
        {view === "result" && isGeneral(mode) && (
          <>
            <PageTitle title="운동 결과" sub={`${GENERAL_NAME[kind]} 홈트 결과입니다.`} />
            <div className="metrics">
              <Metric label="고른 시간" value={`${chosen}분`} />
              <Metric label="운동한 시간" value={`${gNext.done}분`} />
              <Metric label="완료율" value={`${gNext.rate}%`} />
            </div>

            <section className="card">
              <h2 className="card-title">다음 운동 추천</h2>
              <p className="card-text">{gNext.message} 시간은 직접 고를 수 있어요.</p>
              <StepLadder steps={steps} today={chosen} suggested={gNext.suggested} />
              <MinutePicker steps={steps} value={nextMin} suggested={gNext.suggested} onChange={setNextPick} />
              <VideoSet
                cards={generalVideo(
                  kind,
                  nextMin,
                  nextMin === gNext.suggested ? "오늘 결과로 추천한 시간" : "직접 고른 시간",
                )}
              />
              <button className="btn" disabled title="기록 화면은 다른 팀원 담당">저장된 기록 확인</button>
            </section>
          </>
        )}

        {/* =================== 재활: 운동 준비 =================== */}
        {view === "before" && !isGeneral(mode) && (
          <>
            <PageTitle title="운동 준비" sub={`${plan.exerciseName}, ${plan.muscleName}`} />

            <div className="metrics">
              <Metric label="목표 반복" value={`${targetReps}회`} />
              <Metric label="목표 수축시간" value={`${targetHold}초`} />
            </div>

            <section className="card">
              <h2 className="card-title">시작 전 영상</h2>
              <p className="card-text">측정 전에 몸을 풀고, 센서를 붙이는 위치를 확인하세요.</p>
              <VideoSet cards={beforeVideos} />
            </section>

            <section className="card">
              <h2 className="card-title">측정 장치</h2>
              <p className="card-text">
                지금은 센서 대신 <b>시뮬레이터</b>가 공개 실측 데이터(건강한 성인 10명의 상완이두근 근전도)를
                센서처럼 0.1초마다 보내 줍니다. 센서를 연결하면 이 부분만 바뀌어요.
              </p>
              <div className="device">
                <label>
                  측정 대상
                  <select value={subject} onChange={(e) => setSubject(Number(e.target.value))} disabled={source !== "real"}>
                    {Array.from({ length: 10 }, (_, i) => i + 1).map((n) => (
                      <option key={n} value={n}>{n}번 참가자</option>
                    ))}
                  </select>
                </label>
                <label>
                  덤벨 무게
                  <select value={load} onChange={(e) => setLoad(Number(e.target.value))} disabled={source !== "real"}>
                    {LOADS.map((l) => <option key={l.g} value={l.g}>{l.label}</option>)}
                  </select>
                </label>
              </div>
              {startError && <p className="warn" role="alert">{startError}</p>}
              <button className="btn" onClick={startMeasure}>측정 시작</button>
            </section>
          </>
        )}

        {/* =================== 재활: 실시간 측정 =================== */}
        {view === "live" && !isGeneral(mode) && (
          <>
            <PageTitle title="실시간 측정" sub="근수축이 감지될 때마다 횟수가 올라갑니다." />

            {session.status === "error" ? (
              <section className="card">
                <h2 className="card-title">측정을 이어갈 수 없어요</h2>
                <p className="card-text">{session.error}</p>
                <button className="btn" onClick={() => { session.reset(); setView("before"); }}>처음으로</button>
              </section>
            ) : session.status === "connecting" ? (
              <section className="card live">
                <h2 className="live-headline">센서에 연결하는 중...</h2>
              </section>
            ) : session.status === "calibrating" ? (
              <section className="card live">
                <p className="live-step">개인 기준값 측정</p>
                <h2 className="live-headline">{session.phase}</h2>
                <p className="live-sub">사람마다 근전도 크기가 달라서, 먼저 내 기준을 잽니다.</p>
              </section>
            ) : (
              <section className="card live">
                <p className="live-count">
                  <b>{Math.min(now.reps, targetReps)}</b>
                  <span>/ {targetReps}회</span>
                </p>
                <h2 className="live-headline">{session.status === "finishing" ? "결과를 계산하고 있어요" : live.headline}</h2>
                <p className="live-sub">{live.sub}</p>

                <div className="holdbar" aria-label="이번 수축 유지 시간">
                  <div
                    className="holdbar-fill"
                    style={{ width: `${Math.min(100, (now.holdSec / targetHold) * 100)}%` }}
                    data-active={now.contraction}
                  />
                </div>
                <p className="holdbar-label">
                  {now.contraction
                    ? now.holdSec >= targetHold
                      ? "목표 수축시간 도달"
                      : `목표까지 ${Math.round((targetHold - now.holdSec) * 10) / 10}초`
                    : `이완 중 ${now.restSec.toFixed(1)}초`}
                </p>

                <LiveChart values={session.history} threshold={session.thrPct} />
                {now.signal !== "ok" && <p className="warn" role="alert">{SIGNAL_WORD[now.signal]}</p>}

                <button className="btn" onClick={session.stop} disabled={session.status === "finishing"}>
                  측정 끝내고 결과 보기
                </button>
              </section>
            )}
          </>
        )}

        {/* =================== 재활: 운동 결과 =================== */}
        {view === "result" && !isGeneral(mode) && (
          <>
            <PageTitle title="운동 결과" sub="이번 세션에서 측정된 수행 지표입니다." />

            {/* ----- 데모에 있던 지표 3개 + 추가 지표 2개 ----- */}
            <div className="metrics">
              <Metric label="운동 수행률" value={`${rate}%`} />
              <Metric label="유효 반복" value={`${validReps}회`} note={`목표 ${targetReps}회`} />
              <Metric label="평균 수축시간" value={`${avgHold.toFixed(1)}초`} note={`목표 ${targetHold}초`} />
              <Metric label="평균 이완시간" value={`${avgRest.toFixed(1)}초`} note={`권장 ${MIN_REST_SEC}초 이상`} />
              <Metric label="후반 활성도 변화" value={`${change > 0 ? "+" : ""}${change}%`} note="초반 대비" />
            </div>

            {/* ----- 반복별 수축시간 ----- */}
            <section className="card">
              <h2 className="card-title">반복별 수축시간</h2>
              <p className="card-text">막대 하나가 수축 한 번입니다. 점선이 목표 수축시간입니다.</p>
              <RepStrip holds={result.holds} targetReps={targetReps} targetHold={targetHold} />
            </section>

            {/* ----- 항목별 피드백 ----- */}
            <h2 className="section-title">항목별 피드백</h2>
            <ul className="fbs">
              {items.map((it) => (
                <FeedbackCard key={it.id} item={it} result={result} plan={plan} />
              ))}
            </ul>

            {/* ----- 다음 운동 추천 (데모의 카드 + 목표 + 영상) ----- */}
            <section className="card">
              <h2 className="card-title">다음 운동 추천</h2>
              <p className="card-text">{next.message}</p>

              <VideoSet cards={videos} />

              {session.sessionId !== null && (
                <p className="saved">이번 측정은 기록 {session.sessionId}번으로 저장됐어요.</p>
              )}
              <div className="gen-actions">
                <button className="btn" onClick={() => { session.reset(); setView("before"); }}>다시 측정하기</button>
                {session.sessionId !== null && (
                  <button className="btn btn-sub" onClick={() => setView("records")}>기록에서 보기</button>
                )}
              </div>
            </section>
          </>
        )}

        <p className="disclaimer">
          이 화면은 근전도로 측정한 운동 수행 정보입니다. 의학적 진단이 아니며, 운동 계획 변경은 담당 전문가와 상의하세요.
        </p>

        {/* ===== 개발용 입력: 주소에 ?dev 가 있을 때만 보임 ===== */}
        {DEV && <details className="dev">
          <summary>테스트 값 바꾸기 (개발용)</summary>

          <fieldset>
            <legend>사용자 종류</legend>
            <ModePicker mode={mode} onChange={setMode} />
          </fieldset>

          <fieldset>
            <legend>일반 사용자</legend>
            <NumberInput label="고른 시간(분)" value={chosenMin} onChange={pickChosen} step={10} />
            <NumberInput label="실제로 한 시간(분)" value={minutesDone} onChange={pickDone} />
            <p>실제 화면에서는 운동 시작~끝 시간을 재서 넣어요. 발표 때 결과를 바로 보려면 여기서 바꾸세요.</p>
          </fieldset>

          <fieldset>
            <legend>시뮬레이터 서버 (센서 대신)</legend>
            <p>여기서 고른 데이터로 '측정 시작'도 진행돼요. 합성 신호는 피드백 경우별로 보여줄 때 씁니다.</p>
            <NumberInput label="재생 속도(배)" value={speed} onChange={(v) => setSpeed(Math.min(50, Math.max(1, v)))} />
            <label>
              데이터{" "}
              <select value={source} onChange={(e) => setSource(e.target.value as "real" | "synthetic")}>
                <option value="real">공개 실측 데이터 (건강한 성인 10명)</option>
                <option value="synthetic">합성 신호 (피드백 경우별 시나리오)</option>
              </select>
            </label>
            {source === "real" ? (
              <>
                <NumberInput label="사람 번호(1~10)" value={subject} onChange={(v) => setSubject(Math.min(10, Math.max(1, Math.round(v))))} />
                <label>
                  무게{" "}
                  <select value={load} onChange={(e) => setLoad(Number(e.target.value))}>
                    <option value={0}>없음</option>
                    <option value={1360}>1360 g (3 lb)</option>
                    <option value={2270}>2270 g (5 lb)</option>
                  </select>
                </label>
              </>
            ) : (
              <>
                <label>
                  시나리오{" "}
                  <select value={scenarioId} onChange={(e) => setScenarioId(e.target.value)}>
                    {SCENARIO_LIST.map((sc) => (
                      <option key={sc.id} value={sc.id}>{sc.label}</option>
                    ))}
                  </select>
                </label>
                <NumberInput label="사람 번호(seed)" value={seed} onChange={setSeed} />
              </>
            )}
            <button type="button" onClick={runSimulation}>실시간 없이 결과만 바로 보기</button>
            {simMsg && <p>{simMsg}</p>}
          </fieldset>

          <fieldset>
            <legend>운동 계획</legend>
            <NumberInput label="목표 횟수" value={targetReps} onChange={setTargetReps} />
            <NumberInput label="목표 유지시간(초)" value={targetHold} onChange={setTargetHold} step={0.1} />
          </fieldset>

          <fieldset>
            <legend>측정 결과</legend>
            <NumberInput label="유효 횟수" value={validReps} onChange={setValidReps} />
            <NumberInput label="평균 유지시간(초)" value={avgHold} onChange={setAvgHold} step={0.1} />
            <NumberInput label="평균 이완시간(초)" value={avgRest} onChange={setAvgRest} step={0.1} />
            <NumberInput label="초반 활성도" value={earlyActivation} onChange={setEarlyActivation} />
            <NumberInput label="후반 활성도" value={lateActivation} onChange={setLateActivation} />
          </fieldset>

        </details>}
        </>}
      </main>
    </div>
  );
}

// =========================================================
// 화면 조각들
// =========================================================

// ----- 사용자 종류 고르기 -----
function ModePicker(props: { mode: Mode; onChange: (m: Mode) => void }) {
  const groups: { label: string; items: { m: Mode; text: string }[] }[] = [
    { label: "재활", items: [{ m: "arm", text: "팔" }] },
    { label: "일반 사용자", items: [{ m: "cardio", text: "유산소" }, { m: "strength", text: "근력" }] },
  ];
  return (
    <div className="modes">
      {groups.map((g) => (
        <div key={g.label} className="mode-group">
          <span className="mode-label">{g.label}</span>
          <div className="chips">
            {g.items.map((it) => (
              <button
                key={it.m}
                className="chip"
                aria-pressed={props.mode === it.m}
                onClick={() => props.onChange(it.m)}
              >
                {it.text}
              </button>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

// ----- 10분 단위 시간 고르기 -----
function MinutePicker(props: { steps: number[]; value: number; suggested?: number; onChange: (m: number) => void }) {
  return (
    <div className="chips minutes" role="group" aria-label="운동 시간">
      {props.steps.map((m) => (
        <button key={m} className="chip" aria-pressed={props.value === m} onClick={() => props.onChange(m)}>
          {m}분
          {props.suggested === m && <small>추천</small>}
        </button>
      ))}
    </div>
  );
}

// ----- 단계 사다리: 오늘 한 단계와 추천 단계 -----
function StepLadder(props: { steps: number[]; today: number; suggested: number }) {
  const max = props.steps[props.steps.length - 1];
  return (
    <div className="ladder" aria-hidden="true">
      {props.steps.map((m) => (
        <div
          key={m}
          className="ladder-step"
          data-today={m === props.today}
          data-next={m === props.suggested}
          data-past={m < props.today}
          style={{ height: `${(m / max) * 100}%` }}
        >
          <span>{m}</span>
        </div>
      ))}
      <p className="ladder-key">
        <i className="k-today" /> 오늘 <i className="k-next" /> 다음 추천
      </p>
    </div>
  );
}

function PageTitle(props: { title: string; sub: string }) {
  return (
    <div className="page-head">
      <h1>{props.title}</h1>
      <p>{props.sub}</p>
    </div>
  );
}

// ----- 지표 카드 (데모의 "운동 수행률 10%" 같은 카드) -----
function Metric(props: { label: string; value: string; note?: string }) {
  return (
    <div className="card metric">
      <p className="metric-label">{props.label}</p>
      <p className="metric-value">{props.value}</p>
      {props.note && <p className="metric-note">{props.note}</p>}
    </div>
  );
}

// ----- 반복마다 버틴 시간 막대 -----
function RepStrip(props: { holds: number[]; targetReps: number; targetHold: number }) {
  const slots = Math.max(props.targetReps, props.holds.length);
  const top = Math.max(props.targetHold * 1.6, ...props.holds, 0.1);
  const targetPos = (props.targetHold / top) * 100;

  return (
    <figure className="strip">
      <div className="strip-plot">
        <div className="strip-target" style={{ bottom: `${targetPos}%` }}>
          <span>목표 {props.targetHold}초</span>
        </div>
        {Array.from({ length: slots }, (_, i) => {
          const h = props.holds[i];
          return (
            <div key={i} className="strip-slot">
              {h !== undefined ? (
                <div
                  className="strip-bar"
                  data-short={h < props.targetHold}
                  style={{ height: `${(h / top) * 100}%` }}
                  title={`${i + 1}회째 ${h}초`}
                />
              ) : (
                <div className="strip-empty" title={`${i + 1}회째 기록 없음`} />
              )}
            </div>
          );
        })}
      </div>
      <div className="strip-axis">
        {Array.from({ length: slots }, (_, i) => <span key={i}>{i + 1}</span>)}
      </div>
    </figure>
  );
}

// ----- 피드백 카드: 작은 그래프 + 한 줄 요약 + 설명 -----
const STATE_WORD: Record<Tone, string> = { done: "목표 도달", check: "확인 필요", info: "참고" };

function FeedbackCard(props: { item: FeedbackItem; result: SessionResult; plan: Plan }) {
  const { item, result, plan } = props;
  return (
    <li className="card fbp" data-tone={item.tone}>
      <p className="fbp-head">
        <span>{item.topic}</span>
        <span className="fbp-state">{STATE_WORD[item.tone]}</span>
      </p>

      {item.id === "reps" && <RepsDots done={result.validReps} target={plan.targetReps} />}
      {item.id === "rest" && <RhythmLine hold={result.avgHold} rest={result.avgRest} />}
      {item.id === "flow" && <FlowBars early={result.earlyActivation} late={result.lateActivation} tone={item.tone} />}

      <h3 className="fbp-title">{item.title}</h3>
      <p className="fbp-detail">{item.detail}</p>
    </li>
  );
}

// 반복: 목표 횟수만큼 칸, 기록된 만큼 채움
function RepsDots(props: { done: number; target: number }) {
  const slots = Math.min(Math.max(props.target, props.done), 30);
  return (
    <div className="g-reps">
      <div className="g-reps-row" aria-label={`목표 ${props.target}회 중 ${props.done}회 기록`}>
        {Array.from({ length: slots }, (_, i) => (
          <span key={i} className="g-rep" data-on={i < props.done} />
        ))}
      </div>
      <p className="g-caption"><b>{props.done}회</b> 기록 / 목표 {props.target}회</p>
    </div>
  );
}

// 이완: 힘주기 블록과 쉬는 구간을 근전도 신호처럼
function RhythmLine(props: { hold: number; rest: number }) {
  const cycles = 4;
  const goodRest = Math.max(MIN_REST_SEC, props.rest);
  const rows = [
    { name: "오늘", rest: props.rest, mine: true },
    ...(props.rest < MIN_REST_SEC ? [{ name: `${MIN_REST_SEC}초 쉬면`, rest: goodRest, mine: false }] : []),
  ];
  const total = cycles * (props.hold + goodRest);
  return (
    <div className="g-rhythm">
      {rows.map((r) => (
        <div key={r.name} className="g-rhythm-row" data-mine={r.mine}>
          <span className="g-rhythm-name">{r.name}</span>
          <div className="g-rhythm-line">
            {Array.from({ length: cycles }, (_, i) => (
              <div key={i} className="g-cycle">
                <span className="g-on" style={{ width: `${(props.hold / total) * 100}%` }} />
                <span className="g-off" style={{ width: `${(r.rest / total) * 100}%` }} />
              </div>
            ))}
          </div>
        </div>
      ))}
      <p className="g-caption">
        <span className="g-key g-key-on" /> 힘주기 {props.hold}초
        <span className="g-key g-key-off" /> 쉬기 {props.rest}초
      </p>
    </div>
  );
}

// 세션 흐름: 초반 / 후반 막대
function FlowBars(props: { early: number; late: number; tone: Tone }) {
  const max = Math.max(props.early, props.late, 1);
  const change = props.early > 0 ? Math.round(((props.late - props.early) / props.early) * 100) : 0;
  return (
    <div className="g-flow">
      <div className="g-flow-row">
        <span>초반</span>
        <div className="g-flow-bar"><i style={{ width: `${(props.early / max) * 100}%` }} /></div>
        <b>{props.early}</b>
      </div>
      <div className="g-flow-row" data-tone={props.tone}>
        <span>후반</span>
        <div className="g-flow-bar"><i style={{ width: `${(props.late / max) * 100}%` }} /></div>
        <b>{props.late}</b>
      </div>
      <p className="g-caption">초반 대비 <b>{change > 0 ? "+" : ""}{change}%</b></p>
    </div>
  );
}

// ----- 영상 묶음: 선택한 영상은 크게 재생, 나머지는 목록 -----
function VideoSet({ cards, onPlayingChange }: { cards: VideoCard[]; onPlayingChange?: (playing: boolean) => void }) {
  const [current, setCurrent] = useState(0);
  if (cards.length === 0) return null;
  const idx = Math.min(current, cards.length - 1);
  const main = cards[idx];

  return (
    <div className="vset">
      <Player url={main.video.url} title={main.video.title} onPlayingChange={onPlayingChange} />
      <div className="vmain">
        <p className="vmain-title">{main.video.title}</p>
        <p className="vmeta">
          {[main.video.channel, main.video.minutes > 0 ? `${main.video.minutes}분` : ""].filter(Boolean).join(", ")}
        </p>
        <p className="vreason">{main.reason}</p>
        {/* 영상이 앱 안에서 안 나올 때(재생 금지 설정 등) 유튜브로 바로 가는 링크 */}
        <a className="vopen" href={main.video.url} target="_blank" rel="noreferrer">유튜브에서 보기</a>
        {main.level && <p className="vlevel"><b>{main.level}</b> {main.why}</p>}
      </div>

      {cards.length > 1 && (
        <ul className="vlist">
          {cards.map((c, i) => (
            <li key={c.video.url}>
              <button className="vitem" aria-current={i === idx} onClick={() => setCurrent(i)}>
                <Thumb url={c.video.url} />
                <span className="vitem-text">
                  <span className="vitem-title">{c.video.title}</span>
                  <span className="vitem-reason">{c.reason}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// 유튜브 영상을 화면 안에서 바로 재생
// onPlayingChange 를 주면 유튜브 플레이어가 보내는 '재생/일시정지/끝' 신호를 받아 알려준다.
// (YouTube iframe 이 postMessage 로 보내는 상태값: 1 재생, 2 일시정지, 0 끝, 3 불러오는 중)
function Player(props: { url: string; title: string; onPlayingChange?: (playing: boolean) => void }) {
  const id = youtubeId(props.url);
  const frame = useRef<HTMLIFrameElement>(null);
  const cb = props.onPlayingChange;

  useEffect(() => {
    if (!cb) return;
    const onMessage = (e: MessageEvent) => {
      if (!frame.current || e.source !== frame.current.contentWindow) return;   // 이 영상이 보낸 것만
      if (!/^https:\/\/(www\.)?youtube(-nocookie)?\.com$/.test(e.origin)) return;
      let d: { event?: string; info?: unknown } | null = null;
      try { d = typeof e.data === "string" ? JSON.parse(e.data) : e.data; } catch { return; }
      if (!d) return;
      const state =
        d.event === "onStateChange" ? d.info
        : d.event === "infoDelivery" && d.info && typeof d.info === "object" ? (d.info as { playerState?: number }).playerState
        : undefined;
      if (state === 1) cb(true);
      else if (state === 0 || state === 2) cb(false);
    };
    window.addEventListener("message", onMessage);
    return () => {
      window.removeEventListener("message", onMessage);
      cb(false);                                        // 다른 영상으로 바꾸거나 화면을 떠나면 멈춤
    };
  }, [cb, id]);

  // 플레이어에게 '상태를 알려 달라'고 요청
  const listen = () => {
    const w = frame.current?.contentWindow;
    if (!w) return;
    w.postMessage(JSON.stringify({ event: "listening", id: 1, channel: "widget" }), "*");
    w.postMessage(JSON.stringify({ event: "command", func: "addEventListener", args: ["onStateChange"], id: 1, channel: "widget" }), "*");
  };

  if (!id) {
    return (
      <div className="player player-empty">
        <span className="player-play" aria-hidden="true" />
        <p>{props.title}</p>
        <small>링크를 아직 넣지 않았어요</small>
      </div>
    );
  }
  return (
    <div className="player">
      <iframe
        ref={frame}
        onLoad={cb ? listen : undefined}
        src={`https://www.youtube-nocookie.com/embed/${id}${cb ? `?enablejsapi=1&origin=${encodeURIComponent(window.location.origin)}` : ""}`}
        title={props.title}
        allow="accelerometer; encrypted-media; gyroscope; picture-in-picture"
        allowFullScreen
      />
    </div>
  );
}

function Thumb({ url }: { url: string }) {
  const id = youtubeId(url);
  const [failed, setFailed] = useState(false);
  return id && !failed ? (
    <img className="thumb" src={`https://img.youtube.com/vi/${id}/mqdefault.jpg`} alt="" onError={() => setFailed(true)} />
  ) : (
    <span className="thumb thumb-empty" aria-hidden="true" />
  );
}

// ----- 숫자 입력칸 하나 -----
function NumberInput(props: {
  label: string;
  value: number;
  onChange: (n: number) => void;
  step?: number;
}) {
  // 칸에 보이는 글자는 따로 저장 (다 지워도 0으로 안 바뀌게)
  const [text, setText] = useState(String(props.value));
  return (
    <label className="field">
      <span>{props.label}</span>
      <input
        type="number"
        value={text}
        step={props.step ?? 1}
        onFocus={(e) => e.target.select()}
        onChange={(e) => {
          setText(e.target.value);
          if (e.target.value !== "") props.onChange(Number(e.target.value));
        }}
      />
    </label>
  );
}

// ----- 체크박스 하나 -----
// ----- 실시간 근활성 그래프 (최근 10초) -----
// 세로: 개인 기준 수축 대비 근활성 %, 가로: 시간. 점선은 수축으로 세는 기준
function LiveChart({ values, threshold }: { values: number[]; threshold: number }) {
  const W = 300, H = 90, N = 1000, TOP = 120;
  const y = (v: number) => H - (Math.min(Math.max(v, 0), TOP) / TOP) * H;
  const pts = values.map((v, i) => `${((N - values.length + i) / (N - 1)) * W},${y(v).toFixed(1)}`).join(" ");
  return (
    <figure className="livechart">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label="최근 10초 근활성 그래프">
        <line x1="0" x2={W} y1={y(threshold)} y2={y(threshold)} className="livechart-thr" />
        {values.length > 1 && <polyline points={pts} className="livechart-line" />}
      </svg>
      <figcaption className="g-caption">최근 10초 근활성 (개인 기준 수축 대비 %). 점선 위로 올라가면 수축으로 셉니다.</figcaption>
    </figure>
  );
}

// 초 → "분:초"
function clock(sec: number): string {
  const m = Math.floor(sec / 60), s = sec % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

// =========================================================
// 도우미 함수
// =========================================================

// 테스트용: 평균 유지시간으로 반복마다 버틴 시간을 그럴듯하게 만들어 줌
// (실제로는 분석 담당이 반복마다 측정값을 보내준다)
function makeHolds(count: number, avg: number): number[] {
  const wiggle = [0.3, -0.2, 0.1, -0.4, 0.2, 0, -0.1, 0.3, -0.3, 0.1];
  const n = Math.max(0, Math.floor(count));
  const raw = Array.from({ length: n }, (_, i) => wiggle[i % wiggle.length]);
  const mean = n ? raw.reduce((a, b) => a + b, 0) / n : 0;
  return raw.map((w) => Math.max(0.1, Math.round((avg + w - mean) * 10) / 10));
}

function youtubeId(url: string): string | null {
  const m = url.match(/(?:v=|youtu\.be\/|shorts\/|embed\/)([\w-]{11})/);
  return m ? m[1] : null;
}
