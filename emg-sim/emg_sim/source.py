"""
센서 수신 (신호를 어디서 받아오는지)
=========================================================
서버는 "신호를 0.1초(100샘플)씩 주는 것" 이면 무엇이든 받는다.
  SerialSource     진짜 Arduino (USB Serial, emg_reader.ino)
  RealDataSource   공개 실측 데이터를 센서처럼 재생 (지금 기본값)
  SyntheticSource  합성 신호
센서가 생기면 서버에서 source=serial 로만 바꾸면 된다.
"""
from __future__ import annotations

from typing import Iterator, Optional, Tuple

import numpy as np

CHUNK = 100   # 1 kHz 에서 0.1초


class Source:
    fs: int = 1000
    units: str = "counts"            # 분석기에 알려줄 단위: counts(0~1023) / uv
    preset_calibration: Optional[Tuple[float, float]] = None   # (안정, 기준 수축) 미리 정해진 기준값

    def chunks(self, phase: str = "exercise") -> Iterator[np.ndarray]:
        """phase: rest(안정) / ref(기준 수축) / exercise(운동)"""
        raise NotImplementedError

    def close(self):
        pass


class RealDataSource(Source):
    units = "uv"

    def __init__(self, store, subject: int, load: int):
        self.trial = store.trial(subject, load, "test")
        self.preset_calibration = store.cal[subject]   # 같은 사람의 다른 측정(train)에서 구한 기준값

    def chunks(self, phase="exercise"):
        if phase != "exercise":
            return iter(())              # 데이터에 안정/기준 수축 구간이 없음 → preset 사용
        x = self.trial.emg
        return (x[i:i + CHUNK] for i in range(0, len(x), CHUNK))


class SyntheticSource(Source):
    units = "counts"

    def __init__(self, scenario: str, seed: int):
        from .simulator import build_session
        self.s = build_session(scenario, seed)

    def chunks(self, phase="exercise"):
        a, b = {"rest": self.s.cal_rest, "ref": self.s.cal_ref,
                "exercise": (self.s.cal_ref[1], len(self.s.adc))}[phase]
        return (self.s.adc[i:min(i + CHUNK, b)] for i in range(a, b, CHUNK))


class SerialSource(Source):
    """진짜 Arduino. port 예: Windows 'COM3', Mac '/dev/tty.usbmodem1101'"""
    units = "counts"

    def __init__(self, port: str, baud: int = 115200, seconds: dict | None = None):
        import serial  # pyserial
        try:
            self.ser = serial.Serial(port, baud, timeout=1)
        except serial.SerialException as e:
            raise ValueError(f"포트 {port} 를 열 수 없습니다. Arduino 연결과 포트 이름을 확인하세요. ({e})")
        self.ser.reset_input_buffer()
        # 단계별 측정 시간(초). 운동은 사용자가 멈출 때까지 → 기본 60초 상한
        self.seconds = seconds or {"rest": 3, "ref": 3, "exercise": 60}

    def _read(self, n: int) -> np.ndarray:
        out = []
        while len(out) < n:
            line = self.ser.readline().strip()
            if not line:
                break                     # 1초 동안 아무것도 안 오면 끊긴 것
            try:
                out.append(int(line))
            except ValueError:
                continue                  # 깨진 줄은 버림
        return np.array(out, dtype=np.int16)

    def chunks(self, phase="exercise"):
        total = int(self.seconds[phase] * self.fs)
        def gen():
            got = 0
            while got < total:
                c = self._read(CHUNK)
                if len(c) == 0:
                    if phase == "exercise" and got > 0:
                        return            # 운동 중 신호가 끊기면 거기까지를 한 세션으로 마무리
                    raise ConnectionError("Arduino 에서 신호가 오지 않습니다. 포트와 연결을 확인하세요.")
                got += len(c)
                yield c
        return gen()

    def close(self):
        self.ser.close()
