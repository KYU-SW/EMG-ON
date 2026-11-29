# EMG:ON 백엔드 (센서 수신 · 서버 · DB)

센서가 없으므로 "센서 + Arduino + 분석 서버" 역할을 대신한다.
**공개 실측 데이터**(Zenodo EMG elbow dataset, 건강한 성인 10명의 상완이두근, 팔꿈치 굽히기)를 센서처럼 흘려보내고,
분석 결과를 프론트(recommend.ts)가 받는 모양 그대로 돌려준다.

진짜 센서가 생기면 데이터 입력 부분만 Serial 읽기로 바꾸면 되고, 분석(`emg_sim/analysis.py`), 서버(`server.py`), 프론트는 그대로 쓴다.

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

센서가 생기면: emg_reader.ino 업로드 → WebSocket 주소에 `source=serial&port=COM3` (포트 이름은 Arduino IDE 에서 확인)

## 분석 흐름
신호(1 kHz) → 20~450 Hz 필터 → 200 ms RMS 포락선 → 개인별 기준값
→ 근활성 구간 검출(기준 수축의 15% 넘으면 시작, 10% 밑이면 끝, 0.5초 이상만 인정) → 반복 검출
→ SessionResult { validReps, holds, avgHold, avgRest, earlyActivation, lateActivation }

## 실행 (Windows, cmd)
    cd emg-sim
    pip install -r requirements.txt
    python -m uvicorn server:app --port 8000

프론트: `frontend/App.tsx` 를 feedback-app 의 `src/App.tsx` 에 덮어쓰고 평소처럼 `npm run dev`.
화면 맨 아래 "테스트 값 바꾸기 → 시뮬레이터 서버" 에서 데이터(공개 실측 / 합성), 사람 번호, 무게를 고르고 "시뮬레이션 실행".

## 검증 (공개 데이터)
    python eval_real.py "압축 푼 EMG elbow dataset 폴더"
정답은 EMG가 아니라 팔꿈치 각도로 센 반복 횟수. 설정값은 train 측정으로만 고르고, 결과는 test 측정(30개)으로 보고.
결과: docs/real_eval.txt, 그림: docs/real_data_detection.png

## 합성 신호 (보조)
공개 데이터에 없는 경우(후반 힘 빠짐 등)를 보여주기 위한 시나리오.
normal / short_rest / few_reps / fatigue / weak / mixed. 확인: `python run_check.py`

## API
| 요청 | 하는 일 |
|---|---|
| POST /api/users {name} / GET /api/users | 사용자 만들기 / 목록 |
| WS /ws/session?user_id=1&source=real&subject=3&load=1360 | 실시간 측정 (끝나면 DB 저장). 화면에서 {"type":"stop"} 보내면 종료 |
| POST /api/simulate | 한 세션을 한 번에 분석 (user_id 주면 저장) |
| GET /api/sessions?user_id=1 | 운동 기록 목록 (기록 화면 SessionRecord 키 포함) |
| GET /api/sessions/{id} | 기록 1개 + 반복별 수축시간 |
| GET /api/real/trials, GET /api/scenarios | 공개 데이터 / 합성 시나리오 목록 |

## 확인
    python test_backend.py   # 사용자 → 분석 → 실시간 → DB 저장 → 기록 조회까지 한 번에
