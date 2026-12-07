# EMG:ON 백엔드 (센서 수신 · 서버 · DB)

실제 센서가 아직 준비되지 않아 "센서 + Arduino + 분석 서버" 입력을 공개 데이터 재생으로 대체한다.
**공개 실측 데이터**(Zenodo EMG elbow dataset, 건강한 성인 10명의 상완이두근, 팔꿈치 굽히기)를 센서처럼 흘려보내고,
분석 결과를 프론트(recommend.ts)가 받는 모양 그대로 돌려준다.

Arduino 스케치와 Serial 입력 경로도 포함하지만, 실제 센서 연결은 아직 검증하지 않았다.

## 데이터 출처
Toro-Ossaba & Tejada (2023), *EMG elbow dataset*, Zenodo, https://zenodo.org/records/7946782 — CC BY 4.0
- `data/elbow_biceps.npz` 는 원본에서 이두근 신호와 팔꿈치 각도만 뽑아 압축한 것 (`prepare_real.py` 로 다시 만들 수 있음)

## 구성
| 부분 | 파일 | 하는 일 |
|---|---|---|
| 센서(Arduino) | arduino/emg_reader/emg_reader.ino | A0 를 1 kHz 로 읽어 USB Serial 로 한 줄씩 전송 |
| 센서 수신 | emg_sim/source.py | Serial(진짜 Arduino) / 공개 데이터 재생 / 합성 신호 중 하나에서 0.1초씩 받음 |
| 분석 | emg_sim/analysis.py | 필터 → 포락선 → 개인 기준값 → 반복 검출 → SessionResult |
| 서버 | server.py | REST + WebSocket |
| DB | emg_sim/db.py → emg_on.db | 사용자, 개인 기준값, 세션, 반복별 기록 (SQLite) |

실물 시험 전 확인 사항: `emg_reader.ino` 는 A0 입력을 전제로 한다. 보드, 센서 출력 범위, 전극 부착 조건에 따라 입력 회로와 안전성을 먼저 확인해야 한다. Serial 포트 예시는 Windows `COM3`, macOS `/dev/tty.usbmodem1101` 이다.

## 분석 흐름
신호(1 kHz) → 20~450 Hz 필터 → 200 ms RMS 포락선 → 개인별 기준값
→ 근활성 구간 검출(기준 수축의 15% 넘으면 시작, 10% 밑이면 끝, 0.5초 이상만 인정) → 반복 검출
→ SessionResult { validReps, holds, avgHold, avgRest, earlyActivation, lateActivation }

## 실행 (Windows, cmd)
저장소 루트에서 실행:
    cd emg-sim
    pip install -r requirements.txt
    python -m uvicorn server:app --port 8000

프론트는 저장소 루트의 별도 터미널에서 실행한다.
    cd feedback-app/feedback-app
    npm install
    npm run dev
브라우저에서 http://localhost:5173/?dev 를 열어 공개 데이터/합성 신호, 사람 번호, 무게를 선택하고 시뮬레이션할 수 있다.

## 검증 (공개 데이터)
저장소 루트에서 실행:
    cd emg-sim
    python eval_real.py "압축 푼 EMG elbow dataset 폴더"
정답은 EMG가 아니라 팔꿈치 각도로 센 반복 횟수. 설정값은 train 측정으로만 고르고, 결과는 test 측정(30개)으로 보고.
결과: `emg-sim/docs/real_eval.txt`, 그림: `emg-sim/docs/real_data_detection.png`
- test 30개(10명 × 3개 부하): F1 0.968, 반복 수 정확히 일치 67%, 평균 절대 오차 0.63회
- test는 train과 같은 참가자의 별도 측정입니다. 처음 보는 사용자에 대한 일반화나 실제 센서 성능을 입증하지 않습니다.

## 합성 신호 (보조)
공개 데이터에 없는 경우(후반 힘 빠짐 등)를 보여주기 위한 시나리오.
normal / short_rest / few_reps / fatigue / weak / mixed. 확인: `python run_check.py`

## API
| 요청 | 하는 일 |
|---|---|
| POST /api/auth/signup {login_id, password, name} | 회원가입 후 로그인 |
| POST /api/auth/login {login_id, password} | 로그인 후 토큰 반환 |
| GET /api/auth/me (Bearer 토큰) | 로그인 사용자 확인 |
| POST /api/auth/logout (Bearer 토큰) | 로그아웃 |
| WS /ws/session?source=real&subject=3&load=1360 | 연결 후 첫 메시지로 `{"type":"auth","token":"로그인 토큰"}` 전송. 로그인 사용자의 기록으로 저장되며, 화면에서 `{"type":"stop"}` 보내면 종료 |
| POST /api/simulate | 한 세션을 분석. `user_id`를 포함해 저장하려면 Bearer 토큰이 필요하며, 토큰 소유자의 ID와 일치해야 함 |
| GET /api/sessions (Bearer 토큰) | 로그인 사용자의 운동 기록 목록 |
| GET /api/sessions/{id} (Bearer 토큰) | 로그인 사용자의 기록 1개 + 반복별 수축시간. 다른 사용자의 기록은 404 |
| GET /api/real/trials, GET /api/scenarios | 공개 데이터 / 합성 시나리오 목록 |

## 확인
저장소 루트에서 실행:
    cd emg-sim
    python test_backend.py   # 로그인, 기록 소유권, REST/WebSocket 저장 권한을 확인
