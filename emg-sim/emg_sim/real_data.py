"""
공개 실측 데이터 (Zenodo "EMG elbow dataset", CC BY 4.0) 읽기 + 정답 만들기
=========================================================
https://zenodo.org/records/7946782  (Toro-Ossaba & Tejada, 2023)
건강한 성인 10명, Shimmer3, 팔꿈치 굽힘·폄 (무게 0 g / 1360 g(3 lb) / 2270 g(5 lb))

파일 한 줄 = 5개 값 (데이터셋 설명 + 직접 확인한 결과)
  0: 채널1 원신호   1: 채널2 원신호   2: 채널1 필터 신호   3: 채널2 필터 신호   4: 팔꿈치 각도(도)
  - 원신호와 필터 신호의 짝: 0→2, 1→3 (상관계수로 확인: 0.68 / 0.91, 반대 짝은 0.01 이하)
  - 채널1 = 상완이두근: 무게가 0→1360→2270 g 로 늘 때 10명 모두에서 채널1 크기가 커짐
  - 샘플링 주파수: 파일에 없음. 설명에 적힌 필터(4차 Chebyshev, 10~500 Hz, 리플 5%)의
    주파수 응답을 원신호→필터 신호에서 역산하면 약 1000 Hz 로 맞는다 → 1000 Hz 로 가정.

정답(반복 횟수)은 EMG가 아니라 "팔꿈치 각도"에서 만든다. (EMG 분석과 독립된 기준)
"""
from __future__ import annotations

import glob
import os
from dataclasses import dataclass

import numpy as np
from scipy.signal import find_peaks

FS_REAL = 1000
LOADS = (0, 1360, 2270)


@dataclass
class Trial:
    subject: int
    load: int
    part: str                 # "train" / "test"
    emg: np.ndarray           # 상완이두근 필터 신호 (데이터셋 단위)
    angle: np.ndarray         # 팔꿈치 각도 (도)

    @property
    def duration(self) -> float:
        return len(self.emg) / FS_REAL


def load_trial(root: str, subject: int, load: int, part: str) -> Trial:
    path = os.path.join(root, f"subject {subject}", f"{subject}_flex_{part}_{load}.txt")
    d = np.loadtxt(path)
    return Trial(subject, load, part, d[:, 2], d[:, 4])


def all_trials(root: str):
    for s in range(1, 11):
        for load in LOADS:
            for part in ("train", "test"):
                yield load_trial(root, s, load, part)


def angle_reps(angle: np.ndarray, fs: int = FS_REAL):
    """팔꿈치 각도에서 반복(굽혔다 펴기)을 찾는다.
    각도 범위의 50% 이상 올라갔다 내려온 봉우리 = 1회."""
    rng = np.percentile(angle, 98) - np.percentile(angle, 2)
    peaks, _ = find_peaks(angle, prominence=0.5 * rng, distance=int(0.8 * fs))
    # 각 반복의 구간: 앞뒤 골짜기
    troughs = []
    for i, p in enumerate(peaks):
        lo = peaks[i - 1] if i > 0 else 0
        troughs.append(lo + int(np.argmin(angle[lo:p + 1])))
    bounds = []
    for i, p in enumerate(peaks):
        start = troughs[i]
        end = troughs[i + 1] if i + 1 < len(peaks) else len(angle) - 1
        if i + 1 == len(peaks):
            end = p + int(np.argmin(angle[p:])) if p < len(angle) - 1 else p
        bounds.append((start, p, end))
    return bounds   # [(시작, 꼭대기, 끝)] 샘플 번호


def match_reps(detected, truth_bounds, fs: int = FS_REAL):
    """EMG로 찾은 반복과 각도 정답을 짝짓는다.
    EMG 반복의 시작~끝 중 가장 많이 겹치는 각도 반복에 배정.
    → 맞음(TP) / 놓침(FN, 정답인데 검출 없음) / 과검출(FP, 남거나 한 번을 둘로 쪼갬)"""
    assigned = {i: 0 for i in range(len(truth_bounds))}
    fp = 0
    for r in detected:
        a, b = r.start * fs, r.end * fs
        best, best_ov = None, 0.0
        for i, (s, _, e) in enumerate(truth_bounds):
            ov = max(0.0, min(b, e) - max(a, s))
            if ov > best_ov:
                best, best_ov = i, ov
        if best is None or best_ov < 0.2 * fs:
            fp += 1
        else:
            if assigned[best] >= 1:
                fp += 1          # 같은 반복을 두 번 셈
            assigned[best] += 1
    tp = sum(1 for v in assigned.values() if v >= 1)
    fn = len(truth_bounds) - tp
    return tp, fp, fn


# ---------------------------------------------------------
# 압축 파일(npz): 서버에서 바로 쓰는 형태
#   원본 zip(305 MB)에서 이두근 필터 신호 + 각도만 뽑아 float32 로 저장
# ---------------------------------------------------------
def envelope_of(emg: np.ndarray) -> np.ndarray:
    from .analysis import EmgAnalyzer
    an = EmgAnalyzer(fs=FS_REAL, input_units="uv")
    return np.concatenate([an._envelope(emg[i:i + 1000]) for i in range(0, len(emg), 1000)])


def subject_calibration(train_envs: dict) -> tuple:
    """개인별 기준값: 안정 = train 포락선 하위 5%, 기준 수축 = 2270 g train 포락선 상위 95%"""
    w = int(0.2 * FS_REAL)
    base = float(np.percentile(np.concatenate([e[w:] for e in train_envs.values()]), 5))
    ref = float(np.percentile(train_envs[2270][w:], 95))
    return base, ref


def build_npz(root: str, out_path: str):
    arrays, cal = {}, {}
    for s in range(1, 11):
        envs = {}
        for load in LOADS:
            for part in ("train", "test"):
                t = load_trial(root, s, load, part)
                arrays[f"s{s}_{load}_{part}_emg"] = t.emg.astype(np.float32)
                arrays[f"s{s}_{load}_{part}_angle"] = t.angle.astype(np.float32)
                if part == "train":
                    envs[load] = envelope_of(t.emg)
        cal[s] = subject_calibration(envs)
    arrays["calibration"] = np.array([[s, *cal[s]] for s in range(1, 11)], dtype=np.float64)
    np.savez_compressed(out_path, **arrays)


class RealStore:
    """npz 를 읽어서 trial 과 개인별 기준값을 꺼내 준다"""
    def __init__(self, npz_path: str):
        self.z = np.load(npz_path)
        self.cal = {int(r[0]): (float(r[1]), float(r[2])) for r in self.z["calibration"]}

    def trial(self, subject: int, load: int, part: str = "test") -> Trial:
        k = f"s{subject}_{load}_{part}"
        return Trial(subject, load, part, self.z[k + "_emg"].astype(float), self.z[k + "_angle"].astype(float))

    def list(self, part: str = "test"):
        return [{"subject": s, "load": L, "part": part,
                 "duration_sec": round(len(self.z[f"s{s}_{L}_{part}_emg"]) / FS_REAL, 1)}
                for s in range(1, 11) for L in LOADS]
