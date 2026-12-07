"""
DB (SQLite) - 사용자, 개인 기준값, 운동 세션, 반복별 기록
=========================================================
파일 하나(emg_on.db)로 저장된다. 설치할 것 없음 (파이썬 기본 sqlite3).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
from datetime import datetime
from functools import wraps
from typing import Optional

DB_PATH = os.environ.get("EMG_DB", os.path.join(os.path.dirname(os.path.dirname(__file__)), "emg_on.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT NOT NULL,
  created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS calibrations (           -- 개인별 기준값
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id     INTEGER NOT NULL REFERENCES users(id),
  base        REAL NOT NULL,                         -- 안정 상태 포락선
  ref         REAL NOT NULL,                         -- 기준 수축 포락선
  source      TEXT NOT NULL,                         -- serial / real / synthetic
  created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (               -- 운동 1회
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id          INTEGER NOT NULL REFERENCES users(id),
  exercise         TEXT NOT NULL,
  source           TEXT NOT NULL,
  target_reps      INTEGER NOT NULL,
  target_hold      REAL NOT NULL,
  started_at       TEXT NOT NULL,
  ended_at         TEXT,
  valid_reps       INTEGER,
  avg_hold         REAL,
  avg_rest         REAL,
  early_activation INTEGER,
  late_activation  INTEGER,
  completion_rate  INTEGER
);
CREATE TABLE IF NOT EXISTS tokens (                 -- 로그인 상태 (로그인할 때마다 새 토큰)
  token       TEXT PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES users(id),
  created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reps (                   -- 반복 1회
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id  INTEGER NOT NULL REFERENCES sessions(id),
  idx         INTEGER NOT NULL,
  start_sec   REAL NOT NULL,
  end_sec     REAL NOT NULL,
  hold_sec    REAL NOT NULL,
  level_pct   REAL NOT NULL
);
"""


# 연결 하나를 여러 요청이 같이 쓰므로, 한 번에 하나씩만 DB 를 만지게 잠근다.
# (잠그지 않으면 동시에 저장할 때 'FOREIGN KEY constraint failed' 같은 오류가 났음)
_LOCK = threading.RLock()


def locked(fn):
    @wraps(fn)
    def wrapper(*a, **k):
        with _LOCK:
            return fn(*a, **k)
    return wrapper


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect(path: Optional[str] = None) -> sqlite3.Connection:
    con = sqlite3.connect(path or DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    # 예전 DB 파일에는 로그인 칸이 없으므로 추가 (있으면 그대로)
    cols = {r["name"] for r in con.execute("PRAGMA table_info(users)")}
    for col in ("login_id", "password_hash", "salt"):
        if col not in cols:
            con.execute(f"ALTER TABLE users ADD COLUMN {col} TEXT")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_login ON users(login_id) WHERE login_id IS NOT NULL")
    con.commit()
    return con


# ---------- 사용자 ----------
@locked
def add_user(con, name: str) -> dict:
    cur = con.execute("INSERT INTO users(name, created_at) VALUES (?, ?)", (name, now()))
    con.commit()
    return get_user(con, cur.lastrowid)


PUBLIC_USER = "id, name, login_id, created_at"       # 비밀번호 관련 칸은 밖으로 내보내지 않음


@locked
def get_user(con, user_id: int) -> Optional[dict]:
    r = con.execute(f"SELECT {PUBLIC_USER} FROM users WHERE id=?", (user_id,)).fetchone()
    return dict(r) if r else None


@locked
def list_users(con) -> list:
    return [dict(r) for r in con.execute(f"SELECT {PUBLIC_USER} FROM users ORDER BY id")]


# ---------- 로그인 ----------
# 비밀번호는 그대로 저장하지 않고 PBKDF2-SHA256(무작위 salt, 20만 번 반복)으로 바꿔서 저장
ITERATIONS = 200_000
LOGIN_ID_RE = re.compile(r"^[A-Za-z0-9_]{4,20}$")


def _hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()


class AuthError(Exception):
    pass


@locked
def signup(con, login_id: str, password: str, name: str) -> dict:
    login_id = login_id.strip()
    if not LOGIN_ID_RE.match(login_id):
        raise AuthError("아이디는 영문, 숫자, _ 로 4~20자여야 합니다.")
    if len(password) < 6:
        raise AuthError("비밀번호는 6자 이상이어야 합니다.")
    if not name.strip():
        raise AuthError("이름을 입력하세요.")
    if con.execute("SELECT 1 FROM users WHERE login_id=?", (login_id,)).fetchone():
        raise AuthError("이미 있는 아이디입니다.")
    salt = secrets.token_hex(16)
    cur = con.execute("INSERT INTO users(name, created_at, login_id, password_hash, salt) VALUES (?,?,?,?,?)",
                      (name.strip(), now(), login_id, _hash(password, salt), salt))
    con.commit()
    return get_user(con, cur.lastrowid)


@locked
def login(con, login_id: str, password: str) -> tuple:
    r = con.execute("SELECT * FROM users WHERE login_id=?", (login_id.strip(),)).fetchone()
    # 아이디가 없을 때와 비밀번호가 틀릴 때 같은 문구 (어느 쪽이 틀렸는지 알려주지 않음)
    if not r or not r["salt"] or not hmac.compare_digest(_hash(password, r["salt"]), r["password_hash"]):
        raise AuthError("아이디 또는 비밀번호가 맞지 않습니다.")
    token = secrets.token_urlsafe(32)
    con.execute("INSERT INTO tokens(token, user_id, created_at) VALUES (?,?,?)", (token, r["id"], now()))
    con.commit()
    return token, get_user(con, r["id"])


@locked
def user_by_token(con, token: str) -> Optional[dict]:
    r = con.execute("SELECT user_id FROM tokens WHERE token=?", (token,)).fetchone()
    return get_user(con, r["user_id"]) if r else None


@locked
def logout(con, token: str):
    con.execute("DELETE FROM tokens WHERE token=?", (token,))
    con.commit()


# ---------- 개인별 기준값 ----------
@locked
def save_calibration(con, user_id: int, base: float, ref: float, source: str) -> dict:
    cur = con.execute("INSERT INTO calibrations(user_id, base, ref, source, created_at) VALUES (?,?,?,?,?)",
                      (user_id, base, ref, source, now()))
    con.commit()
    return dict(con.execute("SELECT * FROM calibrations WHERE id=?", (cur.lastrowid,)).fetchone())


@locked
def latest_calibration(con, user_id: int, source: str) -> Optional[dict]:
    r = con.execute("SELECT * FROM calibrations WHERE user_id=? AND source=? ORDER BY id DESC LIMIT 1",
                    (user_id, source)).fetchone()
    return dict(r) if r else None


# ---------- 세션 ----------
@locked
def start_session(con, user_id: int, exercise: str, source: str, target_reps: int, target_hold: float) -> int:
    cur = con.execute("""INSERT INTO sessions(user_id, exercise, source, target_reps, target_hold, started_at)
                         VALUES (?,?,?,?,?,?)""", (user_id, exercise, source, target_reps, target_hold, now()))
    con.commit()
    return cur.lastrowid


@locked
def discard_session(con, session_id: int):
    """시작만 하고 끝나지 않은 세션 지우기 (기준값 단계에서 끊긴 경우 등)"""
    con.execute("DELETE FROM reps WHERE session_id=?", (session_id,))
    con.execute("DELETE FROM sessions WHERE id=? AND ended_at IS NULL", (session_id,))
    con.commit()


@locked
def finish_session(con, session_id: int, result: dict, reps: list, target_reps: int):
    rate = min(100, round(result["validReps"] / target_reps * 100)) if target_reps else 0
    con.execute("""UPDATE sessions SET ended_at=?, valid_reps=?, avg_hold=?, avg_rest=?,
                   early_activation=?, late_activation=?, completion_rate=? WHERE id=?""",
                (now(), result["validReps"], result["avgHold"], result["avgRest"],
                 result["earlyActivation"], result["lateActivation"], rate, session_id))
    con.executemany("INSERT INTO reps(session_id, idx, start_sec, end_sec, hold_sec, level_pct) VALUES (?,?,?,?,?,?)",
                    [(session_id, i + 1, r.start, r.end, r.hold, r.level) for i, r in enumerate(reps)])
    con.commit()


def _row_to_result(r) -> dict:
    """프론트 두 곳이 같은 기록을 읽을 수 있게 키를 맞춤
    - recommend.ts SessionResult: validReps, holds, avgHold, avgRest, earlyActivation, lateActivation
    - 기록 화면 SessionRecord:   id, date, exercise, reps, targetReps, avgContraction, completionRate"""
    return {
        "id": r["id"], "userId": r["user_id"], "date": r["started_at"], "exercise": r["exercise"],
        "source": r["source"], "targetReps": r["target_reps"], "targetHold": r["target_hold"],
        "reps": r["valid_reps"], "validReps": r["valid_reps"],
        "avgContraction": r["avg_hold"], "avgHold": r["avg_hold"], "avgRest": r["avg_rest"],
        "earlyActivation": r["early_activation"], "lateActivation": r["late_activation"],
        "completionRate": r["completion_rate"],
    }


@locked
def list_sessions(con, user_id: int) -> list:
    rows = con.execute("SELECT * FROM sessions WHERE user_id=? AND ended_at IS NOT NULL ORDER BY id DESC",
                       (user_id,)).fetchall()
    return [_row_to_result(r) for r in rows]


@locked
def get_session(con, session_id: int, user_id: int) -> Optional[dict]:
    r = con.execute("SELECT * FROM sessions WHERE id=? AND user_id=?", (session_id, user_id)).fetchone()
    if not r:
        return None
    out = _row_to_result(r)
    reps = con.execute("SELECT * FROM reps WHERE session_id=? ORDER BY idx", (session_id,)).fetchall()
    out["holds"] = [round(x["hold_sec"], 2) for x in reps]
    out["repDetails"] = [dict(x) for x in reps]
    return out
