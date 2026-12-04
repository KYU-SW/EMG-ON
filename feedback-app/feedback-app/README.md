# feedback-app (운동 · 실시간 측정 · 결과 · 피드백/영상 추천 화면)

서버와 화면은 각각 별도 터미널에서 실행합니다. 아래 경로는 모두 저장소 루트에서 시작합니다.

서버:

    cd emg-sim/emg-sim
    pip install -r requirements.txt
    python -m uvicorn server:app --port 8000

화면:

    cd feedback-app/feedback-app
    npm install        # 처음 한 번
    npm run dev

크롬에서 http://localhost:5173 접속 후 회원가입합니다. 개발용 테스트 패널은 http://localhost:5173/?dev 입니다.
