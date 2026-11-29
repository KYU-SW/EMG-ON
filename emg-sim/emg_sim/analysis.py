"""
EMG 분석 (센서 값 → 운동 수행 정보)
=========================================================
README의 서버 분석 흐름을 그대로 구현한다.
  신호 수신 → 개인별 기준값 → 근활성 구간 검출 → 반복 검출 → 수행 지표 계산

실시간(조각 단위)으로 처리하도록 만들었다. 진짜 센서도 같은 방식으로 들어온다.
출력(SessionResult)은 프론트 recommend.ts 의 SessionResult 와 키 이름이 같다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
from scipy.signal import butter, sosfilt, sosfilt_zi

from .simulator import FS, counts_to_uv, BAND_LOW, BAND_HIGH

# ---------------------------------------------------------
# 분석 설정값 (시험하면서 조정)
# ---------------------------------------------------------
ENV_WINDOW_SEC = 0.2     # 포락선 RMS 창 (논문들이 쓰는 200 ms)
ON_FRAC = 0.15           # 기준 수축의 15% 를 넘으면 "수축 시작"  (공개 실측 데이터 train 으로 고른 값)
OFF_FRAC = 0.10          # 10% 밑으로 내려가면 "수축 끝" (떨림 방지: 히스테리시스)
MIN_ACTIVE_SEC = 0.5     # 이보다 짧은 활성은 반복으로 세지 않음 (순간 잡음 제외)
MIN_REST_FOR_SPLIT = 0.15  # 이보다 짧게 끊기면 같은 수축으로 이어 붙임
NOISE_SIGMA_K = 6.0      # 기준 임계값이 기저 잡음보다 최소 이만큼은 높아야 함


@dataclass
class Rep:
    start: float          # 수축 시작 (초)
    end: float            # 수축 끝 (초)
    hold: float           # 수축 유지시간 = end - start
    level: float          # 이 반복의 평균 활성도 (기준 수축 대비 %)
    valid: bool


@dataclass
class Calibration:
    base_uv: float        # 안정 상태 포락선
    ref_uv: float         # 기준 수축 포락선
    thr_on: float
    thr_off: float
    noise_sd: float


@dataclass
class Params:
    """검출 설정값. 실제 데이터(train)로 고른 값을 기본값으로 쓴다."""
    on_frac: float = ON_FRAC
    off_frac: float = OFF_FRAC
    min_active_sec: float = MIN_ACTIVE_SEC
    merge_gap_sec: float = MIN_REST_FOR_SPLIT


class EmgAnalyzer:
    def __init__(self, fs: int = FS, input_units: str = "counts", params: Optional[Params] = None):
        """input_units: 'counts'(Arduino 0~1023) 또는 'uv'(이미 µV 등 전압 단위인 신호)"""
        self.fs = fs
        self.input_units = input_units
        self.p = params or Params()
        self.sos = butter(4, [BAND_LOW, BAND_HIGH], btype="bandpass", fs=fs, output="sos")
        self._zi = None
        self.win = int(ENV_WINDOW_SEC * fs)
        self._sq_buf = np.zeros(self.win)       # 제곱값 원형 버퍼
        self._sq_sum = 0.0
        self._pos = 0
        self.n = 0                              # 처리한 샘플 수

        self.cal: Optional[Calibration] = None
        self._cal_rest: List[float] = []
        self._cal_ref: List[float] = []
        self._settle_left = self.win        # 필터/창이 안정될 때까지 앞 200 ms 는 기준값에서 제외

        # 상태기계
        self.active = False
        self._cand_start = None                 # 활성 후보 시작 샘플
        self._last_off = None
        self._cur_levels: List[float] = []
        self.reps: List[Rep] = []
        self.rest_gaps: List[float] = []

    # ---------- 1. 신호 → 포락선 ----------
    def _envelope(self, counts: np.ndarray) -> np.ndarray:
        x = counts_to_uv(counts) if self.input_units == "counts" else np.asarray(counts, float)
        if self._zi is None:
            self._zi = sosfilt_zi(self.sos) * x[0] * 0.0
        y, self._zi = sosfilt(self.sos, x, zi=self._zi)       # 20~450 Hz 대역통과 (실시간용 인과 필터)
        sq = y * y
        out = np.empty_like(sq)
        for i, v in enumerate(sq):                            # 200 ms 이동 RMS
            self._sq_sum += v - self._sq_buf[self._pos]
            self._sq_buf[self._pos] = v
            self._pos = (self._pos + 1) % self.win
            out[i] = np.sqrt(max(self._sq_sum, 0.0) / self.win)
        return out

    # ---------- 2. 개인별 기준값 ----------
    def feed_calibration(self, counts: np.ndarray, phase: str) -> np.ndarray:
        """phase: 'rest'(안정) 또는 'ref'(기준 수축). 포락선을 돌려준다."""
        env = self._envelope(counts)
        if self._settle_left > 0:
            cut = min(self._settle_left, len(env))
            self._settle_left -= cut
            use = env[cut:]
        else:
            use = env
        (self._cal_rest if phase == "rest" else self._cal_ref).extend(use)
        self.n += len(counts)
        return env

    def finish_calibration(self) -> Calibration:
        rest = np.array(self._cal_rest)
        ref = np.array(self._cal_ref)
        base = float(np.median(rest))
        noise_sd = float(np.std(rest))
        # 기준 수축: 가운데 구간(올라가기/내려가기 제외)의 평균
        a, b = int(len(ref) * 0.25), int(len(ref) * 0.85)
        ref_level = float(np.mean(ref[a:b]))
        span = ref_level - base
        if span <= 0:
            raise ValueError("기준 수축이 안정 상태보다 크지 않습니다. 센서 부착을 확인하세요.")
        return self.set_calibration(base, ref_level, noise_sd)

    def set_calibration(self, base: float, ref_level: float, noise_sd: float = 0.0) -> Calibration:
        """기준값을 직접 넣는다 (다른 측정에서 미리 구한 개인 기준값을 쓸 때)"""
        span = ref_level - base
        thr_on = max(base + self.p.on_frac * span, base + NOISE_SIGMA_K * noise_sd)
        thr_off = max(base + self.p.off_frac * span, base + 0.5 * NOISE_SIGMA_K * noise_sd)
        self.cal = Calibration(base, ref_level, thr_on, thr_off, noise_sd)
        return self.cal

    # ---------- 3. 운동 중 실시간 처리 ----------
    def feed(self, counts: np.ndarray) -> dict:
        assert self.cal is not None, "기준값 설정(finish_calibration)을 먼저 하세요"
        env = self._envelope(counts)
        self.last_env = env                      # 화면 그래프용
        c = self.cal
        for e in env:
            self._step(e, c)
            self.n += 1
        return self.live_state(env)

    def _step(self, e: float, c: Calibration):
        t = self.n / self.fs
        if not self.active:
            if e >= c.thr_on:
                if self._cand_start is None:
                    self._cand_start = self.n
                    self._cur_levels = []
                self._cur_levels.append(e)
                # 후보가 충분히 이어지면 수축 시작으로 확정
                if (self.n - self._cand_start) / self.fs >= 0.05:
                    self.active = True
            else:
                self._cand_start = None
        else:
            self._cur_levels.append(e)
            if e < c.thr_off:
                self._close_rep(self.n)

    def _close_rep(self, end_n: int):
        c = self.cal
        start_n = self._cand_start
        self.active = False
        self._cand_start = None
        dur = (end_n - start_n) / self.fs
        span = c.ref_uv - c.base_uv
        level = float(np.median(self._cur_levels)) if self._cur_levels else 0.0   # 중앙값: 올라가기/내려가기 구간 영향 줄임
        level_pct = max((level - c.base_uv) / span * 100.0, 0.0)
        valid = dur >= self.p.min_active_sec
        # 바로 앞 수축과 너무 짧게 끊겼으면 같은 수축으로 합친다 (신호 떨림 보정)
        if valid and self.reps and self.reps[-1].valid and \
           (start_n / self.fs - self.reps[-1].end) < self.p.merge_gap_sec:
            prev = self.reps[-1]
            prev.end = end_n / self.fs
            prev.hold = prev.end - prev.start
            return
        rep = Rep(start_n / self.fs, end_n / self.fs, dur, level_pct, valid)
        if valid and self.reps:
            last_valid = [r for r in self.reps if r.valid]
            if last_valid:
                self.rest_gaps.append(rep.start - last_valid[-1].end)
        self.reps.append(rep)

    # ---------- 4. 지금 상태 (실시간 안내용) ----------
    def live_state(self, env: Optional[np.ndarray] = None) -> dict:
        t = self.n / self.fs
        valid = [r for r in self.reps if r.valid]
        hold_sec = (self.n - self._cand_start) / self.fs if self.active and self._cand_start is not None else 0.0
        rest_sec = (t - valid[-1].end) if (valid and not self.active) else 0.0
        return {
            "reps": len(valid),
            "contraction": bool(self.active),
            "holdSec": round(hold_sec, 2),
            "restSec": round(rest_sec, 2),
            "t": round(t, 2),
        }

    # ---------- 5. 세션 결과 (recommend.ts 의 SessionResult 와 같은 키) ----------
    def session_result(self) -> dict:
        if self.active:                                        # 끝났는데 수축 중이면 마무리
            self._close_rep(self.n)
        valid = [r for r in self.reps if r.valid]
        n = len(valid)
        holds = [round(r.hold, 2) for r in valid]
        avg_hold = round(float(np.mean(holds)), 2) if holds else 0.0
        avg_rest = round(float(np.mean(self.rest_gaps)), 2) if self.rest_gaps else 0.0
        if n >= 2:
            k = max(1, min(3, n // 2))
            early = float(np.mean([r.level for r in valid[:k]]))
            late = float(np.mean([r.level for r in valid[-k:]]))
        elif n == 1:
            early = late = valid[0].level
        else:
            early = late = 0.0
        return {
            "validReps": n,
            "holds": holds,
            "avgHold": avg_hold,
            "avgRest": avg_rest,
            "earlyActivation": int(round(early)),
            "lateActivation": int(round(late)),
        }


# ---------------------------------------------------------
# 시뮬레이션 세션 전체를 한 번에 분석 (서버/시험용)
# ---------------------------------------------------------
def analyze_session(sess, chunk: int = 100):
    """sess: simulator.Session. 조각(100샘플=0.1초)씩 넣어 실시간처럼 처리"""
    an = EmgAnalyzer()
    a, b = sess.cal_rest
    for i in range(a, b, chunk):
        an.feed_calibration(sess.adc[i:min(i + chunk, b)], "rest")
    a, b = sess.cal_ref
    for i in range(a, b, chunk):
        an.feed_calibration(sess.adc[i:min(i + chunk, b)], "ref")
    an.finish_calibration()
    # 기준 수축과 운동 사이 안정 구간도 흘려보내야 시간이 맞는다
    pos = sess.cal_ref[1]
    for i in range(pos, len(sess.adc), chunk):
        an.feed(sess.adc[i:min(i + chunk, len(sess.adc))])
    return an
