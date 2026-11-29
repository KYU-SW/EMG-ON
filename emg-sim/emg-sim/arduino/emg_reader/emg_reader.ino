// =========================================================
// EMG:ON - Arduino EMG 수집 (센서가 생기면 업로드)
// 센서 신호선 → A0, 1초에 1000번 읽어서 USB Serial 로 한 줄씩 보낸다.
// 보내는 형식: 숫자 하나 + 줄바꿈  (예: 512\n)
// 서버의 SerialSource 가 이 형식을 읽는다.
// =========================================================
const int EMG_PIN = A0;
const unsigned long PERIOD_US = 1000;   // 1000 us = 1 kHz
unsigned long nextTime;

void setup() {
  Serial.begin(115200);                 // 1000줄/초 x 약 5바이트 = 초당 약 5000바이트 (115200 baud 로 충분)
  nextTime = micros();
}

void loop() {
  if ((long)(micros() - nextTime) >= 0) {
    nextTime += PERIOD_US;
    int v = analogRead(EMG_PIN);        // 0~1023
    Serial.println(v);
  }
}
