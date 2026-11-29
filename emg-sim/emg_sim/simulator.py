"""
가상 EMG 센서(시뮬레이터)
=========================================================
센서가 없으므로 "센서 + Arduino가 보냈을 법한 값"을 만들어 준다.
출력은 Arduino analogRead() 와 같은 모양(0~1023 정수, 1 kHz)이라서
나중에 진짜 센서로 바꿀 때 이 파일만 Serial 읽기로 교체하면 된다.

신호 모델 (근거는 docs/근거정리.md 참고)
  1) 표면 EMG는 20~450 Hz 대역에 에너지가 있는 확률적 신호다.
     → 백색 잡음을 20~450 Hz 대역통과시켜 만든다.
  2) 수축할 때 진폭이 커지고 이완하면 기저 잡음 수준으로 돌아간다.
     → 반복마다 진폭 포락선(envelope)을 곱한다.
  3) 진폭은 사람마다 다르다 (그래서 개인별 기준값이 필요하다).
     → 사람(seed)마다 최대수축 진폭을 다르게 뽑는다.
  4) 실제 측정에는 기저 잡음, 전원 잡음(60 Hz), 움직임 잡음(저주파)이 섞인다.
  5) Arduino ADC(10 bit, 0~5 V)로 읽으면 중간값(512) 근처에서 정수로 양자화된다.

주의: 아래 숫자(최대수축 진폭, 잡음 크기, 센서 이득)는 "대표적인 가정값"이다.
      실제 센서를 쓰게 되면 그 센서의 값으로 바꿔야 한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import List, Optional

import numpy as np
from scipy.signal import butter, sosfilt

# ---------------------------------------------------------
# 하드웨어 가정값
# ---------------------------------------------------------
FS = 1000            # 샘플링 주파수 (Hz). 근거: 논문들의 표준 1 kHz
ADC_BITS = 10        # Arduino Uno/Nano ADC
ADC_VREF = 5.0       # V
SENSOR_GAIN = 700    # 센서 모듈 증폭 배율 (가정). 최대수축에서도 ADC가 넘치지 않게 잡음
ADC_MID = 512        # 신호가 없을 때 읽히는 값 (중간 전압 기준)

BAND_LOW, BAND_HIGH = 20, 450   # Hz, 표면 EMG 유효 대역


@dataclass
class Scenario:
    """운동 한 세션이 어떻게 진행되는지 정하는 값 (정답표의 기준)"""
    name: str
    label: str
    n_attempts: int = 10          # 사용자가 시도한 반복 수
    hold_mean: float = 2.0        # 수축 유지시간 평균 (초)
    hold_sd: float = 0.15
    rest_mean: float = 2.0        # 이완시간 평균 (초)
    rest_sd: float = 0.2
    amp_start: float = 0.60       # 초반 수축 세기 (기준 수축 대비 0~1)
    amp_end: float = 0.60         # 후반 수축 세기
    weak_reps: List[int] = field(default_factory=list)  # 힘이 거의 안 들어간 반복 번호(0부터)
    amp_sd: float = 0.04          # 반복마다 세기 흔들림


SCENARIOS = {
    "normal": Scenario("normal", "목표대로 수행", ),
    "short_rest": Scenario("short_rest", "이완 시간이 짧음", rest_mean=0.6, rest_sd=0.08),
    "few_reps": Scenario("few_reps", "목표 횟수의 절반도 못 함", n_attempts=4),
    "fatigue": Scenario("fatigue", "후반에 힘이 줄어듦", amp_start=0.65, amp_end=0.40),
    "weak": Scenario("weak", "중간에 힘이 안 들어간 반복이 섞임", weak_reps=[2, 5, 7]),
    "mixed": Scenario("mixed", "횟수 부족 + 이완 짧음 + 후반 감소",
                      n_attempts=7, rest_mean=0.5, rest_sd=0.08, amp_start=0.65, amp_end=0.40),
}

# 운동별 정보. 다리는 팀 결정으로 제외 → 팔만 사용
EXERCISES = {
    "biceps_curl": {"name": "팔꿈치 굽히기", "muscle": "상완이두근", "mvc_uv_range": (400.0, 900.0)},
}


# ---------------------------------------------------------
# 포락선(수축 세기 곡선) 만들기
# ---------------------------------------------------------
def _ramp(n: int, up: bool) -> np.ndarray:
    """부드럽게 올라가거나 내려가는 곡선 (raised-cosine)"""
    x = 0.5 * (1 - np.cos(np.pi * np.linspace(0, 1, max(n, 2))))
    return x if up else x[::-1]


def contraction_shape(hold_sec: float, ramp_sec: float = 0.4) -> np.ndarray:
    """수축 1회의 0~1 모양: 올라가기 → 유지 → 내려가기"""
    r = int(ramp_sec * FS)
    h = max(int(hold_sec * FS), 1)
    return np.concatenate([_ramp(r, True), np.ones(h), _ramp(r, False)])


def threshold_edges(shape: np.ndarray, amp: float, thr_on: float, thr_off: float):
    """깨끗한 곡선에서 '수축 시작(thr_on 처음 넘음)'과 '수축 끝(thr_off 마지막으로 넘음)' 위치.
    분석 쪽과 같은 기준(30% / 20%)으로 정답을 정의해야 공정하게 비교할 수 있다."""
    y = amp * shape
    on = np.flatnonzero(y >= thr_on)
    off = np.flatnonzero(y >= thr_off)
    if len(on) == 0:
        return None
    return int(on[0]), int(off[-1])


# ---------------------------------------------------------
# 한 세션 생성
# ---------------------------------------------------------
@dataclass
class Session:
    scenario: Scenario
    seed: int
    mvc_uv: float
    adc: np.ndarray                 # Arduino가 보냈을 값 (int16)
    clean_env_frac: np.ndarray      # 정답 포락선 (기준 수축 대비 0~1)
    cal_rest: tuple                 # 기준값용 안정 구간 (시작, 끝) 샘플 번호
    cal_ref: tuple                  # 기준값용 기준 수축 구간
    exercise_start: int
    truth_reps: list                # 정답: 반복마다 {start,end,amp,hold,valid}
    truth_rests: list

    @property
    def duration(self) -> float:
        return len(self.adc) / FS


def _bandlimited_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    sos = butter(4, [BAND_LOW, BAND_HIGH], btype="bandpass", fs=FS, output="sos")
    x = sosfilt(sos, rng.standard_normal(n + 2000))[2000:]   # 앞부분 과도응답 버림
    return x / np.sqrt(np.mean(x ** 2))                      # 실효값 1로 맞춤


def build_session(scenario: str | Scenario = "normal", seed: int = 0,
                  exercise: str = "biceps_curl", valid_amp_thr: Optional[float] = None) -> Session:
    if exercise not in EXERCISES:
        raise ValueError(f"지원하지 않는 운동: {exercise} (지원: {list(EXERCISES)})")
    from .analysis import ON_FRAC, OFF_FRAC          # 정답도 분석과 같은 기준으로 정의
    if valid_amp_thr is None:
        valid_amp_thr = ON_FRAC
    sc = SCENARIOS[scenario] if isinstance(scenario, str) else scenario
    rng = np.random.default_rng(seed)
    lo, hi = EXERCISES[exercise]["mvc_uv_range"]
    mvc_uv = float(rng.uniform(lo, hi))            # 이 사람의 기준 수축 진폭(µV, 실효값)

    # ---- 시간표 만들기: 안정 3초 → 기준 수축 3초 → 안정 3초 → 운동 ----
    env = []                                        # 기준 수축 대비 0~1
    def add_rest(sec): env.append(np.zeros(int(sec * FS)))
    pos = lambda: sum(len(e) for e in env)

    add_rest(3.0)
    cal_rest = (0, pos())
    ref_start = pos()
    # 기준 수축: 세게 3초 (올라가기 0.4 + 유지 2.2 + 내려가기 0.4)
    env.append(contraction_shape(2.2) * 1.0)
    cal_ref = (ref_start, pos())
    add_rest(3.0)
    exercise_start = pos()

    truth_reps, truth_rests = [], []
    prev_end = None
    for i in range(sc.n_attempts):
        frac = i / max(sc.n_attempts - 1, 1)
        amp = sc.amp_start + (sc.amp_end - sc.amp_start) * frac
        amp = float(np.clip(amp + rng.normal(0, sc.amp_sd), 0.05, 1.0))
        if i in sc.weak_reps:
            amp = float(rng.uniform(0.04, 0.09))    # 힘이 거의 안 들어감 (수축 시작 기준 15%보다 작음)
        hold = max(0.8, float(rng.normal(sc.hold_mean, sc.hold_sd)))
        rest = max(0.3, float(rng.normal(sc.rest_mean, sc.rest_sd)))

        if i > 0:
            add_rest(rest)
        shape = contraction_shape(hold)
        start = pos()
        env.append(shape * amp)
        end = pos()
        edges = threshold_edges(shape, amp, valid_amp_thr, OFF_FRAC)
        valid = edges is not None
        t_start = start + edges[0] if valid else None      # 정답: 기준을 넘은 시작/끝 (샘플 번호)
        t_end = start + edges[1] if valid else None
        truth_reps.append({
            "index": i, "start": start, "end": end, "amp": amp, "valid": bool(valid),
            "t_start": t_start, "t_end": t_end,
            "hold": (t_end - t_start) / FS if valid else 0.0,
        })
        if valid:
            if prev_end is not None:
                truth_rests.append({"before": i, "sec": (t_start - prev_end) / FS})
            prev_end = t_end
    add_rest(3.0)

    frac_env = np.concatenate(env)
    n = len(frac_env)

    # ---- 전압 신호(µV)로 변환 ----
    emg = _bandlimited_noise(n, rng) * (frac_env * mvc_uv)                 # 수축 신호
    noise_floor = _bandlimited_noise(n, rng) * rng.uniform(3.0, 8.0)       # 기저 잡음(µV)
    t = np.arange(n) / FS
    mains = 3.0 * np.sin(2 * np.pi * 60 * t + rng.uniform(0, 6.28))        # 60 Hz 전원 잡음
    drift = 40.0 * np.sin(2 * np.pi * 0.3 * t + rng.uniform(0, 6.28))      # 움직임 잡음(저주파)
    uv = emg + noise_floor + mains + drift

    # ---- Arduino ADC 값으로 ----
    volts = uv * 1e-6 * SENSOR_GAIN
    counts = ADC_MID + volts / ADC_VREF * (2 ** ADC_BITS - 1)
    adc = np.clip(np.round(counts), 0, 2 ** ADC_BITS - 1).astype(np.int16)

    return Session(sc, seed, mvc_uv, adc, frac_env, cal_rest, cal_ref,
                   exercise_start, truth_reps, truth_rests)


def counts_to_uv(counts: np.ndarray) -> np.ndarray:
    """ADC 값 → µV (분석 쪽에서 사용)"""
    volts = (counts.astype(float) - ADC_MID) / (2 ** ADC_BITS - 1) * ADC_VREF
    return volts / SENSOR_GAIN * 1e6


def scenario_info() -> list:
    return [{"id": k, **{kk: vv for kk, vv in asdict(v).items() if kk != "name"}} for k, v in SCENARIOS.items()]
