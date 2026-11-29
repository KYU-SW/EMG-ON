"""서버 + DB 가 제대로 도는지 한 번에 확인 (서버를 따로 켤 필요 없음)
실행: python test_backend.py"""
import os, tempfile
os.environ["EMG_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")   # 진짜 DB 는 건드리지 않음
from fastapi.testclient import TestClient
import server

c = TestClient(server.app)
u = c.post("/api/users", json={"name": "테스트"}).json()
print("1. 사용자 만들기:", u)

r = c.post("/api/simulate", json={"source": "real", "subject": 3, "load": 1360, "user_id": u["id"]}).json()
print("2. 공개 데이터 분석 + 저장:", r["result"]["validReps"], "회 /", r["check"], "/ 기록 번호", r["session_id"])

with c.websocket_connect(f"/ws/session?user_id={u['id']}&source=real&subject=8&load=2270&speed=50") as ws:
    n = 0
    while True:
        m = ws.receive_json()
        if m["type"] == "frame":
            n += 1
        elif m["type"] in ("result", "error"):
            print("3. 실시간 측정(WebSocket):", m["type"], "/ 프레임", n, "/ 결과", m.get("result"))
            break

rows = c.get(f"/api/sessions?user_id={u['id']}").json()
print("4. 운동 기록 목록:", [(x["id"], x["reps"], x["completionRate"]) for x in rows])
print("5. 기록 1개 자세히:", c.get(f"/api/sessions/{rows[0]['id']}").json()["holds"])
print("모두 통과" if len(rows) == 2 else "확인 필요")
