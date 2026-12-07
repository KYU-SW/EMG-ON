"""서버 + DB 와 로그인별 기록 접근 제어를 확인합니다.
실행: python test_backend.py
"""
import os
import tempfile

os.environ["EMG_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")

from fastapi.testclient import TestClient

import server

c = TestClient(server.app)


def signup(login_id: str, name: str):
    response = c.post(
        "/api/auth/signup",
        json={"login_id": login_id, "password": "test-password", "name": name},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    return data["user"], {"Authorization": f"Bearer {data['token']}"}


alice, alice_auth = signup("alice_test", "앨리스")
bob, bob_auth = signup("bobby_test", "밥")
print("1. 계정 생성 및 로그인 토큰 발급")

assert c.get(f"/api/sessions?user_id={alice['id']}").status_code == 401
assert c.get("/api/sessions").status_code == 401
print("2. 로그인하지 않은 기록 목록 요청 거부")

alice_result = c.post(
    "/api/simulate",
    headers=alice_auth,
    json={"source": "real", "subject": 3, "load": 1360, "user_id": alice["id"]},
)
assert alice_result.status_code == 200, alice_result.text
alice_session_id = alice_result.json()["session_id"]
print("3. 로그인한 사용자 기록 저장:", alice_result.json()["result"]["validReps"], "회")

wrong_owner_save = c.post(
    "/api/simulate",
    headers=alice_auth,
    json={"source": "synthetic", "scenario": "normal", "user_id": bob["id"]},
)
assert wrong_owner_save.status_code == 403
assert c.post(
    "/api/simulate",
    json={"source": "synthetic", "scenario": "normal", "user_id": alice["id"]},
).status_code == 401
print("4. 토큰 없는 저장 및 다른 사용자 ID로 저장 거부")

bob_result = c.post(
    "/api/simulate",
    headers=bob_auth,
    json={"source": "real", "subject": 8, "load": 2270, "user_id": bob["id"]},
)
assert bob_result.status_code == 200, bob_result.text
bob_session_id = bob_result.json()["session_id"]

alice_rows = c.get(f"/api/sessions?user_id={bob['id']}", headers=alice_auth).json()
bob_rows = c.get(f"/api/sessions?user_id={alice['id']}", headers=bob_auth).json()
assert [row["id"] for row in alice_rows] == [alice_session_id]
assert [row["id"] for row in bob_rows] == [bob_session_id]
assert c.get(f"/api/sessions/{alice_session_id}").status_code == 401
assert c.get(f"/api/sessions/{alice_session_id}", headers=bob_auth).status_code == 404
assert c.get(f"/api/sessions/{alice_session_id}", headers=alice_auth).status_code == 200
print("5. 목록의 user_id 조작 및 다른 사용자 기록 상세 조회 차단")

with c.websocket_connect("/ws/session?source=real&subject=8&load=2270&speed=50") as ws:
    ws.send_json({"type": "auth", "token": "invalid-token"})
    assert ws.receive_json()["type"] == "error"
print("6. 잘못된 토큰의 WebSocket 요청 거부")

with c.websocket_connect("/ws/session?source=real&subject=8&load=2270&speed=50") as ws:
    ws.send_json({"type": "auth", "token": alice_auth["Authorization"][7:]})
    frames = 0
    while True:
        message = ws.receive_json()
        if message["type"] == "frame":
            frames += 1
        elif message["type"] == "result":
            break
        elif message["type"] == "error":
            raise AssertionError(message["message"])
assert frames > 0
print("7. 로그인 토큰으로 실시간 측정 및 저장:", frames, "프레임")

alice_rows = c.get("/api/sessions", headers=alice_auth).json()
assert len(alice_rows) == 2
assert c.get("/api/sessions", headers=bob_auth).json()[0]["id"] == bob_session_id
print("8. 운동 기록 목록:", [(row["id"], row["reps"]) for row in alice_rows])
print("모두 통과")
