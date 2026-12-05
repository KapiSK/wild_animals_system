/*
 * XIAO ESP32S3 / Plus: PaPIRsとPIC12F629のデジタル信号をUSBで観測。
 * D0/GPIO1=PIR、D1/GPIO2=PIC GP4、D3/GPIO4=PIC GP5。
 * 既定はシリアルプロッタ用。シリアルモニタから t を送ると詳細表示、p で戻る。
 * 全入力は3.3V。INPUTを使用し、PIR出力へ内部プルアップ/ダウンを追加しない。
 * ISRでは状態・時刻を記録するだけで、Serialや動的メモリ確保を使用しない。
 */
#include <Arduino.h>
#include "driver/gpio.h"
#include "esp_timer.h"

constexpr uint8_t PIR_PIN = 1;       // XIAO D0
constexpr uint8_t WINDOW_PIN = 2;    // XIAO D1 <- PIC GP4 (physical pin 3)
constexpr uint8_t RESULT_PIN = 4;    // XIAO D3 <- PIC GP5 (physical pin 2)
constexpr uint32_t PLOT_INTERVAL_MS = 10;
constexpr uint64_t SUMMARY_INTERVAL_US = 3000000;
constexpr uint16_t QUEUE_SIZE = 512; // 1スロットを空けるリングバッファ

// ISRとloopは同じロックで保護する。時刻は64bitの起動後マイクロ秒。
portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;
struct Event {
  uint64_t at, duration, high;
  uint8_t kind, level, complete;
};
Event events[QUEUE_SIZE];
uint16_t head = 0, tail = 0;
uint32_t dropped = 0, rises = 0;
bool textMode = false;
bool pirLevel = false, markerLevel = false, resultLevel = false;
bool pirPulseKnown = false, windowActive = false, pirSeen = false;
uint64_t lastAccount = 0, highTotal = 0, pirEdgeAt = 0;
uint64_t windowStart = 0, windowHighStart = 0;
uint64_t lastWindowDuration = 0, lastWindowHigh = 0;
uint32_t windowCount = 0;

// 呼び出し元がmuxを保持する。時刻間のHIGH時間を積算する。
void ARDUINO_ISR_ATTR account(uint64_t now) {
  if (pirLevel) highTotal += now - lastAccount;
  lastAccount = now;
}

void ARDUINO_ISR_ATTR enqueue(uint8_t kind, uint64_t now, uint64_t duration,
                              uint64_t high, bool level, bool complete) {
  if (!textMode) return;
  uint16_t next = (head + 1) % QUEUE_SIZE;
  if (next == tail) { dropped++; return; }
  events[head] = {now, duration, high, kind, (uint8_t)level, (uint8_t)complete};
  head = next;
}

// 3入力のCHANGE割り込みから共通処理を呼ぶ。
// ほぼ同時の変化は同じ時刻として扱う。電圧波形そのものは測定しない。
void ARDUINO_ISR_ATTR onChange() {
  portENTER_CRITICAL_ISR(&mux);
  uint64_t now = esp_timer_get_time();
  bool pir = gpio_get_level((gpio_num_t)PIR_PIN);
  bool marker = gpio_get_level((gpio_num_t)WINDOW_PIN);
  bool result = gpio_get_level((gpio_num_t)RESULT_PIN);
  account(now);
  if (pir != pirLevel) {
    enqueue(0, now, now - pirEdgeAt, 0, pirLevel, pirPulseKnown);
    pirPulseKnown = true;
    pirEdgeAt = now;
    pirLevel = pir;
    if (pir) { rises++; pirSeen = true; }
  }
  if (marker != markerLevel) {
    if (marker) {
      windowStart = now;
      windowHighStart = highTotal;
      windowActive = true;
      enqueue(1, now, 0, 0, true, true);
    } else if (windowActive) {
      lastWindowDuration = now - windowStart;
      lastWindowHigh = highTotal - windowHighStart;
      windowCount++;
      enqueue(2, now, lastWindowDuration, lastWindowHigh, false, true);
      windowActive = false;
    } else {
      // ESP起動時からGP4がHIGHなら、その途中の窓は割合計算から除外する。
      enqueue(2, now, 0, 0, false, false);
    }
    markerLevel = marker;
  }
  if (result != resultLevel) {
    resultLevel = result;
    enqueue(3, now, 0, 0, result, true);
  }
  portEXIT_CRITICAL_ISR(&mux);
}

bool popEvent(Event &event) {
  portENTER_CRITICAL(&mux);
  bool available = tail != head;
  if (available) {
    event = events[tail];
    tail = (tail + 1) % QUEUE_SIZE;
  }
  portEXIT_CRITICAL(&mux);
  return available;
}

void printEvent(const Event &event) {
  double ms = event.at / 1000.0;
  if (event.kind == 0) {
    Serial.printf("EDGE t_ms=%.3f ended=%s duration_ms=%.3f complete=%u\n",
                  ms, event.level ? "HIGH" : "LOW", event.duration / 1000.0,
                  event.complete);
  } else if (event.kind == 1) {
    Serial.printf("WINDOW_START t_ms=%.3f\n", ms);
  } else if (event.kind == 2) {
    if (event.complete && event.duration) {
      Serial.printf("WINDOW_END t_ms=%.3f window_ms=%.3f high_ms=%.3f high_pct=%.2f\n",
                    ms, event.duration / 1000.0, event.high / 1000.0,
                    100.0 * event.high / event.duration);
    } else {
      Serial.printf("WINDOW_END t_ms=%.3f incomplete_start=1\n", ms);
    }
  } else {
    Serial.printf("RESULT_LED t_ms=%.3f level=%u\n", ms, event.level);
  }
}

uint64_t summaryAt = 0, summaryHigh = 0;
uint32_t summaryRises = 0;
uint32_t plotAt = 0;

void setMode(bool detail) {
  portENTER_CRITICAL(&mux);
  textMode = detail;
  tail = head; // 切替前の詳細ログは破棄。測定の積算は継続する。
  summaryAt = esp_timer_get_time();
  account(summaryAt);
  summaryHigh = highTotal;
  summaryRises = rises;
  portEXIT_CRITICAL(&mux);
  if (detail) {
    Serial.println("# TEXT: EDGE durations, PIC WINDOW ratio, RESULT_LED, ~3s SUMMARY");
    Serial.println("# p=plot, t=text. complete=0: first partial pulse. dropped>0: missing log records.");
  }
}

void setup() {
  pinMode(PIR_PIN, INPUT);
  pinMode(WINDOW_PIN, INPUT);
  pinMode(RESULT_PIN, INPUT);
  Serial.begin(115200);
  // Wi-Fi/BLE/カメラ/SDは初期化しない。USB接続を待たずに測定を開始する。
  portENTER_CRITICAL(&mux);
  lastAccount = pirEdgeAt = summaryAt = esp_timer_get_time();
  pirLevel = digitalRead(PIR_PIN);
  markerLevel = digitalRead(WINDOW_PIN);
  resultLevel = digitalRead(RESULT_PIN);
  pirSeen = pirLevel;
  portEXIT_CRITICAL(&mux);
  attachInterrupt(digitalPinToInterrupt(PIR_PIN), onChange, CHANGE);
  attachInterrupt(digitalPinToInterrupt(WINDOW_PIN), onChange, CHANGE);
  attachInterrupt(digitalPinToInterrupt(RESULT_PIN), onChange, CHANGE);
  onChange(); // 入力取得〜割り込み登録の間の最終状態を反映する。
}

void loop() {
  while (Serial.available()) {
    char command = Serial.read();
    if (command == 't' || command == 'T') setMode(true);
    if (command == 'p' || command == 'P') setMode(false);
  }

  if (!textMode) {
    uint32_t nowMs = millis();
    if ((uint32_t)(nowMs - plotAt) >= PLOT_INTERVAL_MS) {
      plotAt = nowMs;
      portENTER_CRITICAL(&mux);
      bool pir = pirLevel, marker = markerLevel, result = resultLevel;
      bool seen = pirSeen || pir;
      pirSeen = pir; // 次の表示区間の開始時点でHIGHなら、その区間にも記録する。
      portEXIT_CRITICAL(&mux);
      if (Serial) {
        // 10ms表示では短いパルスが見えないことがあるため、区間内HIGHありも表示する。
        Serial.printf("PIR:%u\tWINDOW:%u\tRESULT:%u\tPIR_seen:%u\tZero:0\tTop:7\n",
                      pir ? 1 : 0, marker ? 3 : 2, result ? 5 : 4, seen ? 7 : 6);
      }
    }
  } else {
    // USB停止・大量エッジによるログ落ちはdroppedで報告。ISRの積算は独立して継続。
    Event event;
    for (uint8_t i = 0; i < 32 && Serial && popEvent(event); i++) printEvent(event);
    uint64_t now = esp_timer_get_time();
    if (now - summaryAt >= SUMMARY_INTERVAL_US) {
      portENTER_CRITICAL(&mux);
      now = esp_timer_get_time();
      account(now);
      uint64_t total = highTotal, age = now - pirEdgeAt;
      uint64_t windowUs = lastWindowDuration, highUs = lastWindowHigh;
      uint32_t count = rises, lost = dropped, windows = windowCount;
      bool pir = pirLevel;
      portEXIT_CRITICAL(&mux);
      Serial.printf("SUMMARY span_ms=%.1f high_pct=%.2f rises=%lu state=%s age_ms=%.1f dropped=%lu windows=%lu last_window_pct=%.2f\n",
                    (now - summaryAt) / 1000.0,
                    100.0 * (total - summaryHigh) / (now - summaryAt),
                    (unsigned long)(count - summaryRises), pir ? "HIGH" : "LOW",
                    age / 1000.0, (unsigned long)lost, (unsigned long)windows,
                    windowUs ? 100.0 * highUs / windowUs : -1.0);
      summaryAt = now;
      summaryHigh = total;
      summaryRises = count;
    }
  }
  delay(1);
}
