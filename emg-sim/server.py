"""
EMG:ON 서버 (FastAPI) — 센서 수신 + 분석 + DB
=========================================================
신호 출처(source)
  real       공개 실측 데이터(Zenodo EMG elbow dataset, 건강한 성인 10명)를 센서처럼 재생  ← 기본
  synthetic  합성 신호 (피드백 경우별 시나리오)
  serial     진짜 Arduino (arduino/emg_reader.ino 업로드 후, port 지정)

API
  GET  /api/health
  POST /api/auth/signup          {login_id, password, name}  회원가입 → 바로 로그인
  POST /api/auth/login           {login_id, password}        로그인 → token
  GET  /api/auth/me              (Authorization: Bearer token) 지금 로그인한 사람
  POST /api/auth/logout
  GET  /api/real/trials                                 공개 데이터 목록
  GET  /api/scenarios                                   합성 시나리오 목록
  POST /api/simulate             {...}                  세션 하나를 한 번에 분석 (user_id 포함 저장 시 Bearer token 필요)
  WS   /ws/session?source=real&subject=3&load=1360&speed=1
                                                        실시간 측정 → 끝나면 DB 저장
  GET  /api/sessions (Bearer token)                     내 운동 기록 목록
  GET  /api/sessions/{id}                               운동 기록 1개 (반복별 포함)

실행:  python -m uvicorn server:app --port 8000
"""
from __future__ import annotations

import asyncio
import os
from typing import Literal, Optional

import numpy as np
from fastapi import FastAPI, Header, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from emg_sim import db
from emg_sim.analysis import EmgAnalyzer
from emg_sim.real_data import LOADS, RealStore, angle_reps, match_reps
from emg_sim.simulator import EXERCISES, SCENARIOS, scenario_info
from emg_sim.source import CHUNK, RealDataSource, SerialSource, Source, SyntheticSource

# 실시간 측정(WebSocket)에는 websockets 라이브러리가 꼭 필요하다. 없으면 켤 때 알려 준다.
try:
    import websockets  # noqa: F401
    HAS_WS = True
except ImportError:
    HAS_WS = False
    print("\n[경고] websockets 가 설치되어 있지 않아 실시간 측정이 연결되지 않습니다.\n"
          "       서버를 끄고(Ctrl+C)  pip install websockets  후 다시 켜세요.\n")

app = FastAPI(title="EMG:ON server")
app.add_middleware(
    CORSMiddleware,
    # 내 컴퓨터(localhost)에서 여는 화면이면 포트 번호와 상관없이 허용
    # (5173 이 이미 쓰이고 있으면 Vite 가 5174, 5175 … 로 열리기 때문)
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_methods=["*"], allow_headers=["*"],
)

NPZ = os.path.join(os.path.dirname(__file__), "data", "elbow_biceps.npz")
REAL = RealStore(NPZ) if os.path.exists(NPZ) else None
CON = db.connect()
DATA_CREDIT = ("Toro-Ossaba & Tejada (2023), EMG elbow dataset, Zenodo, "
               "https://zenodo.org/records/7946782, CC BY 4.0")


# ---------------------------------------------------------
# 공통: 신호 출처 만들기
# ---------------------------------------------------------
def make_source(source: str, subject: int = 1, load: int = 0, scenario: str = "normal",
                seed: int = 0, port: Optional[str] = None) -> Source:
    if source == "real":
        if REAL is None:
            raise ValueError("data/elbow_biceps.npz 가 없습니다. prepare_real.py 를 먼저 실행하세요.")
        if subject not in range(1, 11) or load not in LOADS:
            raise ValueError(f"사람 번호는 1~10, 무게는 {LOADS} 중 하나여야 합니다.")
        return RealDataSource(REAL, subject, load)
    if source == "synthetic":
        if scenario not in SCENARIOS:
            raise ValueError("없는 시나리오입니다.")
        return SyntheticSource(scenario, seed)
    if source == "serial":
        if not port:
            raise ValueError("serial 은 port 가 필요합니다. (예: COM3)")
        return SerialSource(port)
    raise ValueError("source 는 real / synthetic / serial 중 하나입니다.")


def calibrate(an: EmgAnalyzer, src: Source):
    """개인별 기준값: 미리 정해진 값이 있으면 그것, 없으면 안정 → 기준 수축 측정"""
    if src.preset_calibration:
        return an.set_calibration(*src.preset_calibration)
    for phase in ("rest", "ref"):
        for c in src.chunks(phase):
            an.feed_calibration(c, phase)
    return an.finish_calibration()


# ---------------------------------------------------------
# 로그인
# ---------------------------------------------------------
class SignupBody(BaseModel):
    login_id: str
    password: str
    name: str


class LoginBody(BaseModel):
    login_id: str
    password: str


def _token(authorization: Optional[str]) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "로그인이 필요합니다.")
    return authorization[len("Bearer "):]


def _require_user(authorization: Optional[str]) -> dict:
    user = db.user_by_token(CON, _token(authorization))
    if not user:
        raise HTTPException(401, "로그인이 만료되었습니다. 다시 로그인하세요.")
    return user


@app.post("/api/auth/signup")
def signup(b: SignupBody):
    try:
        db.signup(CON, b.login_id, b.password, b.name)
        token, user = db.login(CON, b.login_id, b.password)
    except db.AuthError as e:
        raise HTTPException(400, str(e))
    return {"token": token, "user": user}


@app.post("/api/auth/login")
def login(b: LoginBody):
    try:
        token, user = db.login(CON, b.login_id, b.password)
    except db.AuthError as e:
        raise HTTPException(401, str(e))
    return {"token": token, "user": user}


@app.get("/api/auth/me")
def me(authorization: Optional[str] = Header(None)):
    return _require_user(authorization)


@app.post("/api/auth/logout")
def logout(authorization: Optional[str] = Header(None)):
    db.logout(CON, _token(authorization))
    return {"ok": True}


@app.get("/api/health")
def health():
    return {"ok": True, "realtime_ws": HAS_WS, "real_data": REAL is not None, "db": db.DB_PATH,
            "exercises": list(EXERCISES)}


@app.get("/api/sessions")
def sessions(authorization: Optional[str] = Header(None)):
    user = _require_user(authorization)
    return db.list_sessions(CON, user["id"])


@app.get("/api/sessions/{session_id}")
def session(session_id: int, authorization: Optional[str] = Header(None)):
    user = _require_user(authorization)
    s = db.get_session(CON, session_id, user["id"])
    if not s:
        raise HTTPException(404, "기록이 없습니다.")
    return s


@app.get("/api/real/trials")
def real_trials():
    if REAL is None:
        raise HTTPException(500, "공개 데이터 파일이 없습니다.")
    return {"credit": DATA_CREDIT, "trials": REAL.list("test")}


@app.get("/api/scenarios")
def scenarios():
    return scenario_info()


# ---------------------------------------------------------
# 한 번에 분석 (화면 테스트용). user_id 를 주면 DB 에 저장
# ---------------------------------------------------------
class SimRequest(BaseModel):
    source: Literal["real", "synthetic"] = "real"
    subject: int = 1
    load: int = 0
    scenario: str = "normal"
    seed: int = 0
    user_id: Optional[int] = None
    target_reps: int = Field(10, ge=1, le=100)       # 목표 횟수 1~100
    target_hold: float = Field(2.0, gt=0, le=30)     # 목표 수축시간(초)


@app.post("/api/simulate")
def simulate(req: SimRequest, authorization: Optional[str] = Header(None)):
    user = None
    if req.user_id is not None:
        user = _require_user(authorization)
        if req.user_id != user["id"]:
            raise HTTPException(403, "다른 사용자의 계정으로 기록을 저장할 수 없습니다.")
    try:
        src = make_source(req.source, req.subject, req.load, req.scenario, req.seed)
    except ValueError as e:
        raise HTTPException(400, str(e))
    an = EmgAnalyzer(input_units=src.units)
    try:
        calibrate(an, src)
    except ValueError as e:                                   # 기준 수축이 너무 약함 등
        raise HTTPException(400, str(e))
    for c in src.chunks("exercise"):
        an.feed(c)
    res = an.session_result()
    out = {"source": req.source, "result": res}
    if req.source == "real":
        truth = angle_reps(src.trial.angle)
        tp, fp, fn = match_reps(an.final_reps(), truth)
        out["check"] = {"angle_reps": len(truth), "matched": tp, "extra": fp, "missed": fn}
        out["credit"] = DATA_CREDIT
    else:
        out["check"] = {"attempts": len(src.s.truth_reps)}
    if user is not None:
        sid = db.start_session(CON, user["id"], "biceps_curl", req.source, req.target_reps, req.target_hold)
        db.finish_session(CON, sid, res, an.final_reps(), req.target_reps)
        out["session_id"] = sid
    return out


# ---------------------------------------------------------
# 실시간 측정 (WebSocket) → 끝나면 DB 저장
# ---------------------------------------------------------
@app.websocket("/ws/session")
async def ws_session(ws: WebSocket, source: str = "real", subject: int = 1, load: int = 0,
                     scenario: str = "normal", seed: int = 0, port: Optional[str] = None,
                     target_reps: int = 10, target_hold: float = 2.0, speed: float = 1.0):
    """
    보내는 메시지
      {"type":"calibration","phase":"rest"|"ref"|"done", ...}
      {"type":"frame","t":초,"env":[근활성 %...],"live":{reps,contraction,holdSec,restSec}}
      {"type":"result","session_id":..,"result":{SessionResult}}
      {"type":"error","message":...}
    받는 메시지
      {"type":"stop"}   → 운동 끝내고 저장
    """
    await ws.accept()
    try:
        auth_message = await asyncio.wait_for(ws.receive_json(), timeout=10)
    except (WebSocketDisconnect, asyncio.TimeoutError):
        await ws.close(code=4401)
        return
    token = auth_message.get("token") if isinstance(auth_message, dict) and auth_message.get("type") == "auth" else None
    user = db.user_by_token(CON, token) if isinstance(token, str) else None
    if not user:
        await ws.send_json({"type": "error", "message": "로그인이 필요하거나 로그인이 만료되었습니다."})
        await ws.close(code=4401)
        return
    user_id = user["id"]
    if not (1 <= target_reps <= 100) or not (0 < target_hold <= 30):
        await ws.send_json({"type": "error", "message": "목표 횟수는 1~100, 목표 수축시간은 0~30초여야 합니다."})
        await ws.close(); return
    try:
        src = make_source(source, subject, load, scenario, seed, port)
    except Exception as e:                                   # 포트 없음 등
        await ws.send_json({"type": "error", "message": str(e)}); await ws.close(); return

    stop = asyncio.Event()

    async def listen():
        try:
            while True:
                m = await ws.receive_json()
                if m.get("type") == "stop":
                    stop.set()
        except Exception:
            stop.set()
    listener = asyncio.create_task(listen())

    # 파일 재생은 실제 시간에 맞춰 천천히, 진짜 센서는 들어오는 속도 그대로
    delay = 0.0 if source == "serial" else CHUNK / 1000 / max(0.1, min(speed, 50.0))
    an = EmgAnalyzer(input_units=src.units)
    sid = None
    saved = False
    try:
        # 1) 개인별 기준값
        if src.preset_calibration:
            cal = an.set_calibration(*src.preset_calibration)
        else:
            for phase in ("rest", "ref"):
                await ws.send_json({"type": "calibration", "phase": phase,
                                    "message": "힘을 빼고 가만히 있으세요" if phase == "rest" else "최대한 힘을 주고 버티세요"})
                it = src.chunks(phase)
                while True:
                    c = await asyncio.to_thread(next, it, None)
                    if c is None:
                        break
                    an.feed_calibration(c, phase)
                    await asyncio.sleep(delay)
            cal = an.finish_calibration()
        db.save_calibration(CON, user_id, cal.base_uv, cal.ref_uv, source)
        # 화면 그래프의 '수축 기준선' 위치 (기준 수축 대비 %)
        await ws.send_json({"type": "calibration", "phase": "done",
                            "thr_pct": round(cal.thr_on / cal.ref_uv * 100, 1)})

        # 2) 운동
        sid = db.start_session(CON, user_id, "biceps_curl", source, target_reps, target_hold)
        it = src.chunks("exercise")
        while not stop.is_set():
            c = await asyncio.to_thread(next, it, None)
            if c is None:
                break
            live = an.feed(c)
            await ws.send_json({"type": "frame", "t": live["t"],
                                "env": np.round(an.last_env[::10] / an.cal.ref_uv * 100, 1).tolist(),
                                "live": live})
            await asyncio.sleep(delay)

        # 3) 결과 저장
        res = an.session_result()
        db.finish_session(CON, sid, res, an.final_reps(), target_reps)
        saved = True
        await ws.send_json({"type": "result", "session_id": sid, "result": res})
        await ws.close()
    except WebSocketDisconnect:
        pass
    except Exception as e:
        try:
            await ws.send_json({"type": "error", "message": str(e)}); await ws.close()
        except Exception:
            pass
    finally:
        # 화면이 끊기거나 오류가 나도: 운동을 시작했으면 지금까지 한 것을 저장, 시작 전이면 기록을 남기지 않음
        if sid is not None and not saved:
            try:
                if an.final_reps():
                    db.finish_session(CON, sid, an.session_result(), an.final_reps(), target_reps)
                else:
                    db.discard_session(CON, sid)
            except Exception:
                db.discard_session(CON, sid)
        listener.cancel()
        src.close()
