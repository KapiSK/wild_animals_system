
#include <Arduino.h>
#include <SD.h>
#include <SPI.h>
#include <esp_camera.h>
#include <esp_err.h>
#include <esp_arduino_version.h>

constexpr int SD_CS   = 21;
constexpr int SD_SCK  = 7;
constexpr int SD_MISO = 8;
constexpr int SD_MOSI = 9;

constexpr int CAPTURE_COUNT = 3;

// ========================================
// SDカード初期化
// ========================================
bool initSD() {
  Serial.println("[SD] Initializing...");

  SPI.begin(SD_SCK, SD_MISO, SD_MOSI, SD_CS);

  if (!SD.begin(SD_CS, SPI, 4000000)) {
    Serial.println("[SD] Mount FAIL");
    return false;
  }

  if (SD.cardType() == CARD_NONE) {
    Serial.println("[SD] No card");
    SD.end();
    return false;
  }

  Serial.println("[SD] Mount OK");

  Serial.printf("[SD] Card size: %llu MB\n",
                SD.cardSize() / (1024ULL * 1024));

  Serial.printf("[SD] Total: %llu MB\n",
                SD.totalBytes() / (1024ULL * 1024));

  Serial.printf("[SD] Used: %llu MB\n",
                SD.usedBytes() / (1024ULL * 1024));

  return true;
}

// ========================================
// カメラ初期化
// ========================================
bool initCamera() {
  Serial.println("[CAM] Initializing...");

  camera_config_t config = {};

  config.pin_pwdn = -1;
  config.pin_reset = -1;
  config.pin_xclk = 10;

  config.pin_sccb_sda = 40;
  config.pin_sccb_scl = 39;

  config.pin_d0 = 15;
  config.pin_d1 = 17;
  config.pin_d2 = 18;
  config.pin_d3 = 16;
  config.pin_d4 = 14;
  config.pin_d5 = 12;
  config.pin_d6 = 11;
  config.pin_d7 = 48;

  config.pin_vsync = 38;
  config.pin_href = 47;
  config.pin_pclk = 13;

  config.ledc_timer = LEDC_TIMER_0;
  config.ledc_channel = LEDC_CHANNEL_0;

  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;

  config.frame_size = FRAMESIZE_QVGA;
  config.jpeg_quality = 12;
  config.fb_count = 1;
  config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  config.fb_location = CAMERA_FB_IN_DRAM;

  esp_err_t err = esp_camera_init(&config);

  if (err != ESP_OK) {
    Serial.printf("[CAM] Init FAIL: %s (0x%x)\n",
                  esp_err_to_name(err),
                  (unsigned)err);
    return false;
  }

  Serial.println("[CAM] Init OK");

  sensor_t *sensor = esp_camera_sensor_get();

  if (sensor) {
    Serial.printf("[CAM] Sensor PID: 0x%04X\n",
                  sensor->id.PID);

    switch (sensor->id.PID) {
      case 0x26:
        Serial.println("[CAM] Sensor: OV2640");
        break;

      case 0x3660:
        Serial.println("[CAM] Sensor: OV3660");
        break;

      case 0x5640:
        Serial.println("[CAM] Sensor: OV5640");
        break;

      default:
        Serial.println("[CAM] Sensor: Other");
        break;
    }
  }

  delay(500);
  return true;
}

// ========================================
// JPEGの妥当性確認
// ========================================
bool isValidJPEG(camera_fb_t *fb) {
  return fb &&
         fb->buf &&
         fb->len >= 4 &&
         fb->format == PIXFORMAT_JPEG &&
         fb->buf[0] == 0xFF &&
         fb->buf[1] == 0xD8 &&
         fb->buf[fb->len - 2] == 0xFF &&
         fb->buf[fb->len - 1] == 0xD9;
}

// ========================================
// SDへの保存と読み出し検証
// ========================================
bool saveAndVerify(const char *path, camera_fb_t *fb) {

  if (SD.exists(path) && !SD.remove(path)) {
    Serial.println("[SD] Remove existing file FAIL");
    return false;
  }

  File file = SD.open(path, FILE_WRITE);

  if (!file) {
    Serial.println("[SD] File open FAIL");
    return false;
  }

  size_t written = file.write(fb->buf, fb->len);
  file.close();

  if (written != fb->len) {
    Serial.println("[SD] Write FAIL");
    return false;
  }

  Serial.printf("[SD] Write OK: %s (%u bytes)\n",
                path, (unsigned)written);

  file = SD.open(path, FILE_READ);

  if (!file) {
    Serial.println("[SD] Read open FAIL");
    return false;
  }

  bool verified = file.size() == fb->len;

  uint8_t buffer[512];
  size_t offset = 0;

  while (verified && offset < fb->len) {
    size_t remain = fb->len - offset;
    size_t count = remain < sizeof(buffer)
                   ? remain : sizeof(buffer);

    if (file.read(buffer, count) != count ||
        memcmp(buffer, fb->buf + offset, count) != 0) {
      verified = false;
      break;
    }

    offset += count;
  }

  file.close();

  Serial.printf("[SD] Verify %s\n",
                verified ? "OK" : "FAIL");

  return verified;
}

// ========================================
// 撮影テスト
// ========================================
bool captureTest(int index) {
  Serial.printf("\n[CAM] Capture %d start\n", index);

  uint32_t start = millis();

  camera_fb_t *fb = esp_camera_fb_get();

  uint32_t elapsed = millis() - start;

  if (!isValidJPEG(fb)) {
    Serial.println("[CAM] Capture FAIL");

    if (fb) {
      esp_camera_fb_return(fb);
    }

    return false;
  }

  Serial.printf("[CAM] Capture OK: %ux%u\n",
                (unsigned)fb->width,
                (unsigned)fb->height);

  Serial.printf("[CAM] JPEG: %u bytes\n",
                (unsigned)fb->len);

  Serial.printf("[CAM] Time: %lu ms\n",
                (unsigned long)elapsed);

  char path[32];
  snprintf(path, sizeof(path),
           "/test_%03d.jpg", index);

  bool saved = saveAndVerify(path, fb);

  esp_camera_fb_return(fb);

  return saved;
}

// ========================================
// メイン処理
// ========================================
void setup() {
  Serial.begin(115200);
  delay(2000);

  Serial.println("\n================================");
  Serial.println("XIAO ESP32S3 Sense Hardware Test");
  Serial.println("================================");

  Serial.printf("[SYS] Arduino ESP32: %s\n",
                ESP_ARDUINO_VERSION_STR);

  Serial.printf("[SYS] ESP-IDF: %s\n",
                ESP.getSdkVersion());

  Serial.printf("[SYS] Flash: %u MB\n",
                ESP.getFlashChipSize() / 1048576);

  Serial.printf("[SYS] PSRAM: %u MB\n",
                ESP.getPsramSize() / 1048576);

  Serial.printf("[SYS] Free heap: %u bytes\n",
                ESP.getFreeHeap());

  bool sdOk = initSD();
  bool camOk = initCamera();

  int success = 0;
  bool deinitOk = false;

  if (sdOk && camOk) {

    for (int i = 1; i <= CAPTURE_COUNT; i++) {
      if (captureTest(i)) {
        success++;
      }

      delay(500);
    }

  }

  if (camOk) {
    Serial.println("\n[CAM] Deinit START");
    Serial.flush();

    esp_err_t err = esp_camera_deinit();

    deinitOk = err == ESP_OK;

    Serial.printf("[CAM] Deinit END: %s (0x%x)\n",
                  esp_err_to_name(err),
                  (unsigned)err);
  }

  if (sdOk) {
    Serial.println("[SD] Unmount START");
    SD.end();
    Serial.println("[SD] Unmount END");
  }

  SPI.end();

  Serial.println("\n========== RESULT ==========");

  Serial.printf("SD mount   : %s\n",
                sdOk ? "PASS" : "FAIL");

  Serial.printf("Camera init: %s\n",
                camOk ? "PASS" : "FAIL");

  Serial.printf("JPEG + SD  : %d/%d\n",
                success, CAPTURE_COUNT);

  Serial.printf("CAM deinit : %s\n",
                camOk ? (deinitOk ? "PASS" : "FAIL")
                      : "SKIP");

  Serial.printf("TOTAL      : %s\n",
                sdOk && camOk && deinitOk &&
                success == CAPTURE_COUNT
                ? "PASS" : "FAIL");

  Serial.println("============================");
}

void loop() {
  delay(1000);
}
