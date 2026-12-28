/*
 * XIAO ESP32S3 Plus + OV5640（直接配線）用トレイルカメラ。
 * 撮影・SD保存はユーザー環境で動作確認済み。SFTP通信は別途実機確認する。
 *
 * 1. PICからの給電で起動し、SDとカメラを初期化する。
 * 2. 撮影照明を設定し、4枚撮影する。最初の1枚を破棄し、最大3枚を保存する。
 * 3. 撮影後にWi-Fiへ接続し、mDNSでKD_pi_serverのIPを取得する。
 * 4. 今回の撮影を先に送り、残りの枠で巡回再送する。合計最大3サイクル、予算60秒。
 * 5. Piの保存完了通知を照合して送信済みと記録する。推論完了は待たない。
 * 6. ログ保存とSD終了処理後、DONEをHIGHにしてPICによる電源遮断を待つ。
 *
 * 転送方式はtransfer_config.hで選択（既定FTP、SFTP/HTTPも実装）。
 * SFTPの鍵・ホスト鍵指紋はtransfer_secrets.hとSDカードに設定する。
 * 画像が3枚未満でも、1枚以上とログがあれば転送対象になる。
 * SD空き容量不足時は送信済みの過去サイクルのみ削除し、未送信分を保持する。
 * ログ時刻は起動後の経過時間。同一起動中のPi時刻から撮影UTCを推定する。
 * オフラインだった過去サイクルの撮影UTCは後の起動では補完しない。
 * ESP32自身はスリープしない。撮影後の待機時間と強制電源遮断はPICが管理する。
 * Arduino IDEでのビルド・書き込み準備はKD_edge_cam/BUILD.mdを参照。
 */

// =======================================================
// Includes
// =======================================================
#include "esp_bt.h"      // Bluetooth APIヘッダー（本スケッチでは停止APIを呼ばない）
#include "esp_camera.h"
#include "freertos/FreeRTOS.h" // For tasks
#include "freertos/task.h"     // For Task Handles
#include "mbedtls/sha256.h"    // For SHA256 hashing
#include <Arduino.h>
#include <ArduinoJson.h> // 転送マニフェスト生成、Piの状態・受領通知の解析
#include <ESPmDNS.h>     // For mDNS hostname resolution
#include <HTTPClient.h>
#include <SD.h>
#include <SPI.h>
#include <WiFi.h>
#include <algorithm> // 標準アルゴリズム
#include <cstdarg>   // For variadic functions (LOG_PRINTF)
#include <esp_mac.h> // For MAC address
#include <esp_system.h>
#include <nvs.h>
#include <dirent.h>
#include <sys/stat.h>
#include <unistd.h>
#include <cerrno>
#include <climits>
#include <string> // C++ STL string for sorting
#include <sys/time.h>
#include <time.h> // For timestamping logs
#include <vector>
#include "transfer_config.h"
#if CAMERA_TRANSFER_MODE == CAMERA_TRANSPORT_SFTP
#include "sftp_transport.h"
// SSH key exchange needs more stack than the default Arduino loop task.
SET_LOOP_TASK_STACK_SIZE(64 * 1024);
#define FILE_TRANSFER_TAG "[SFTP]"
#else
#include "ftp_transport.h"
#define FILE_TRANSFER_TAG "[FTP]"
#endif

// =======================================================
// Hardware Pin Definitions
// =======================================================
#define CAMERA_MODEL_XIAO_ESP32S3
#include "camera_pins.h" // 既存OV5640直接配線のピン定義。PlusのB2B接続を意味しない

// Forward declarations
static String deviceIdHex();
static bool saveCurrentLogChunkToSD(const char *label);

namespace hw {
constexpr uint8_t SD_CS = 21;      // SD Card Chip Select
constexpr uint8_t SD_MOSI = 9;     // SD Card MOSI
constexpr uint8_t SD_MISO = 8;     // SD Card MISO
constexpr uint8_t SD_SCK = 7;      // SD Card Clock
constexpr uint8_t PIN_SD_PWR = 44; // SD Card Power Control

constexpr uint8_t PIN_DONE = 3;      // PIC microcontroller DONE signal (HIGH = shutdown)
constexpr uint8_t PIN_CDS = 2;       // CDS Light Sensor Input (Analog)
constexpr uint8_t PIN_BATT_SENSE = 4;// 外部電池監視回路用の定義のみ。読み取り処理は未実装
constexpr uint8_t PIN_PIC_IN = 5;    // PIC信号入力用の定義のみ。読み取り処理は未実装

constexpr uint8_t PIN_FLASH = 6;     // Flash LED (5VA DCDC) Control Output

} // namespace hw

// =======================================================
// Network Configuration
// =======================================================
namespace net {
constexpr char WIFI_SSID[] = "SLAB_KD01";
constexpr char WIFI_PASS[] = CAMERA_WIFI_PASSWORD;
constexpr uint32_t WIFI_TIMEOUT =
    30000; // Wi-Fi connection attempt timeout (ms)
constexpr char PI_MDNS_HOST[] =
    "kd01-rp4"; // テスト・本番共通のmDNS名（.localを除く）

// These will be populated after mDNS resolution
IPAddress PI_IP;
String PI_HOST;       // HTTP用ベースURL（http://<PiのIP>:8000）
String PI_UPLOAD_URL; // Full URL for image uploads
String PI_HEALTHZ;    // Full URL for Pi server health check
String PI_ESPLOG_URL; // Full URL for ESP log chunk uploads

constexpr char HDR_HASH[] =
    "X-Content-SHA256"; // Custom HTTP header for SHA256 content verification
constexpr char API_TOKEN[] = "wild-animals-token-2026"; // Edge Server API Token
} // namespace net

// =======================================================
// Behaviour Parameters
// =======================================================
namespace param {
constexpr uint8_t NUM_SHOTS_TOTAL =
    4; // Total shots to take (1 discard + 3 save)
constexpr uint8_t NUM_SHOTS_SAVE = 3;      // Number of shots to actually save
constexpr uint32_t SHOT_INTERVAL_MS = 500; // Interval between shots (ms)
constexpr int MAX_ARCHIVE_CYCLES =
    100; // 旧設定。現在は件数ではなく空き容量で削除を判断するため未使用
constexpr uint32_t UPLOAD_BUDGET_MS = 60000; // 転送開始からの予算。撮影・Wi-Fi接続は含まない
constexpr uint32_t MIN_FREE_SPACE_MB = 30; // 空き容量の下限（MiB）
} // namespace param

// =======================================================
// Global Variables
// =======================================================
static HTTPClient g_http; // Reusable HTTP client instance
String g_cycleId = "";    // ID for the current operation cycle (MAC-Sequence)
uint32_t g_tWake = 0;     // Millis() timestamp when woken up
uint32_t g_tCapStart = 0, g_tCapEnd = 0;       // Capture timings
uint32_t g_tWifiStart = 0, g_tWifiEnd = 0;     // WiFi connection timings
uint32_t g_tUploadStart = 0, g_tUploadEnd = 0; // Upload timings
int32_t g_rssi = 0;                            // SIGNAL STRENGTH (dBm)
uint32_t g_tBegin = 0; // Millis() timestamp when capture/processing started
bool g_uploadBudgetActive = false;
String g_syslogBuf;    // In-memory buffer for logs generated during this cycle
size_t g_syslogStartOff =
    0; // Starting position in syslogBuf for the current cycle's chunk
bool g_sdReady = false; // Flag indicating if SD card is mounted successfully
bool g_piHostResolved =
    false; // Flag indicating if Pi server IP was found via mDNS

constexpr char HISTORY[] = "/sd/logs/uploaded_cids.txt";
constexpr char BACKUP[] = "/sd/logs/uploaded_cids.bak";
constexpr char TEMP_HISTORY[] = "/sd/logs/uploaded_cids.tmp";
constexpr int MAX_UPLOADS_LIMIT = 3;


// =======================================================
// Utility Functions
// =======================================================

/**
 * @brief Calculates SHA256 hash of data.
 * @param data Pointer to the data buffer.
 * @param len Length of the data in bytes.
 * @return SHA256 hash as a 64-character lowercase hex String.
 */
static String sha256Hex(const uint8_t *data, size_t len) {
  unsigned char mac[32]; // SHA256 output is 32 bytes
  mbedtls_sha256_context ctx;
  mbedtls_sha256_init(&ctx);
  mbedtls_sha256_starts(&ctx, 0); // 0 indicates SHA256 mode
  mbedtls_sha256_update(&ctx, data, len);
  mbedtls_sha256_finish(&ctx, mac);
  mbedtls_sha256_free(&ctx);
  char hex[65]; // Buffer for 64 hex characters + null terminator
  for (int i = 0; i < 32; i++) {
    sprintf(hex + 2 * i, "%02x",
            mac[i]); // Format each byte as 2 lowercase hex chars
  }
  hex[64] = '\0'; // Null-terminate the string
  return String(hex);
}

/**
 * @brief Gets the current timestamp as a String.
 * @return Timestamp string in "YYYYMMDD_HHMMSS" format.
 */
static String nowTimestamp() {
  time_t now = time(nullptr); // Get current time
  struct tm tm_info;
  localtime_r(&now, &tm_info); // Convert to local time structure
  char buf[20];
  strftime(buf, sizeof(buf), "%Y%m%d_%H%M%S", &tm_info); // Format the time
  return String(buf);
}

// =======================================================
// Logging Functions (Serial + SD Card + Memory Buffer)
// =======================================================
static File g_logFile;           // /logs/serial.logの追記ハンドル
static String g_curLogName = ""; // 開いているログのパス（日付別ではない）

/**
 * @brief /logs/serial.logを開く。既存サイズが512KiB以上なら.1へ退避する。
 * 関数名は旧実装由来。日付ではなく、起動時のファイルサイズでローテーションする。
 */
static void openNewDailyLogFile() {
  time_t now = time(nullptr);
  struct tm tm_info;
  localtime_r(&now, &tm_info);
  char name[32];
  snprintf(name, sizeof(name), "/logs/serial.log");
  String newLogName = name; // Use String for comparison
  if (g_curLogName != newLogName) {
    if (g_logFile) {
      g_logFile.close(); // 開いているログを閉じてから切り替える
    }
    g_curLogName = newLogName;
    File existing = SD.open(g_curLogName, FILE_READ);
    size_t logSize = existing ? existing.size() : 0;
    existing.close();
    if (logSize >= 512 * 1024) {
      SD.remove("/logs/serial.log.1");
      SD.rename(g_curLogName, "/logs/serial.log.1");
    }
    g_logFile = SD.open(g_curLogName, FILE_APPEND); // Open for appending
    if (!g_logFile) {
      // Log error only to Serial as SD write failed
      Serial.printf("[ERR] Failed to open daily log: %s\n",
                    g_curLogName.c_str());
    }
  }
}

/**
 * @brief Logs raw string to Serial, SD card (if open), and memory buffer.
 * @param s The C-style string to log.
 */
static void LOG_RAW(const char *s) {
  Serial.print(s);
  if (g_logFile) {
    g_logFile.print(s);
    // Consider adding g_logFile.flush(); if immediate SD write is critical
  }
  g_syslogBuf += s; // Append to the in-memory buffer for the current cycle
}

/**
 * @brief Logs a formatted string (like printf) to all destinations.
 * @param fmt Format string.
 * @param ... Variable arguments for the format string.
 * @return Number of characters written (excluding null terminator).
 */
static int LOG_PRINTF(const char *fmt, ...) {
  char tmp[256]; // スタック上の固定長整形バッファ
  va_list args;
  va_start(args, fmt);
  // Use vsnprintf for safe formatted output into the buffer
  int n = vsnprintf(tmp, sizeof(tmp), fmt, args);
  va_end(args);

  // Check for encoding errors or truncation
  if (n < 0) {
    Serial.println("[ERR] vsnprintf encoding error in LOG_PRINTF");
    tmp[0] = '\0'; // Make it an empty string
    n = 0;
  } else if (n >= sizeof(tmp)) {
    // Output was truncated, but tmp is still null-terminated safely by
    // vsnprintf
    Serial.println("[WARN] Log message truncated in LOG_PRINTF");
    n = sizeof(tmp) - 1; // n reflects the truncated length
  }
  // tmp is guaranteed to be null-terminated at this point (up to size-1)
  char prefix[32];
  snprintf(prefix, sizeof(prefix), "[uptime=%lu ms] ", (unsigned long)millis());
  LOG_RAW(prefix);
  LOG_RAW(tmp); // Log the formatted string
  return n;
}

/**
 * @brief Macro for logging a string followed by a newline.
 */
#define LOG_PRINTLN(s) LOG_PRINTF("%s\n", (s))

/**
 * @brief Namespace for SD card log file management (rotation).
 */
namespace elog {
const char *DIR = "/logs";         // Directory for logs on SD card
const char *ESP = "/logs/esp.log"; // Path to the main persistent ESP log file
constexpr size_t MAX_LINES =
    2000; // Rotate file when this many lines are exceeded

/** @brief Ensures the log directory exists. */
static void ensure() {
  if (!SD.exists(DIR)) {
    if (!SD.mkdir(DIR)) {
      LOG_PRINTLN("[ERR] Failed to create /logs directory!");
    }
  }
}
/** @brief Counts the number of lines (newlines) in a file. */
static size_t countLines(const char *path) {
  File f = SD.open(path, FILE_READ);
  if (!f)
    return 0;
  size_t lines = 0;
  while (f.available()) {
    if (f.read() == '\n')
      lines++;
  }
  f.close();
  return lines;
}

/** @brief 既存の退避ファイルを削除し、ログを<path>.1へ移動する。 */
static void rotate(const char *path) {
  String newPath = String(path) + ".1"; // Bounded retention, independent of wall clock
  LOG_PRINTF("[LOG] Rotating %s -> %s\n", path, newPath.c_str());
  SD.remove(newPath); // 退避先は1世代のみ保持する
  if (!SD.rename(path, newPath)) {
    LOG_PRINTF("[ERR] Failed to rotate log file %s\n", path);
  }
}

/** @brief Appends a string to a log file, performing rotation if necessary. */
static bool appendWithRotate(const char *path, const String &s,
                             size_t max_lines = MAX_LINES) {
  ensure(); // Ensure directory exists

  // Check size and rotate if needed
  if (SD.exists(path)) {
    if (countLines(path) >= max_lines) {
      rotate(path);
    }
  }

  File f = SD.open(path, FILE_APPEND);
  if (f) {
    size_t written = f.print(s);
    f.flush();
    f.close();
    return written == s.length();
  } else {
    // Fallback: try to write to Serial if SD fails
    Serial.printf("[ERR] Failed to append to log %s\n", path);
    return false;
  }
}
} // namespace elog

// =======================================================
// Wi-Fi Connection
// =======================================================
/**
 * @brief Connects the ESP32 to the configured Wi-Fi network (STA mode).
 * 接続待ち上限はWIFI_TIMEOUT。成功時にIP・RSSI・接続時間を記録する。
 */
static void initWiFi() {
  if (!net::WIFI_PASS[0]) {
    LOG_PRINTLN("[WIFI] CAMERA_WIFI_PASSWORD missing in transfer_secrets.h; skipping Wi-Fi.");
    return;
  }
  g_tWifiStart = millis(); // Record start of WiFi connection
  LOG_PRINTF("[WIFI] t=%lu ms Connecting to %s (timeout=%lu ms)\n",
             (unsigned long)g_tWifiStart, net::WIFI_SSID,
             (unsigned long)net::WIFI_TIMEOUT);
  WiFi.mode(WIFI_STA);     // Set Wi-Fi mode to Station (client)
  WiFi.begin(net::WIFI_SSID, net::WIFI_PASS); // Start connection attempt

  uint32_t t0 = millis();
  // Wait for connection or timeout
  while (WiFi.status() != WL_CONNECTED) {
    if (millis() - t0 > net::WIFI_TIMEOUT) {
      g_tWifiEnd = millis();
      LOG_PRINTF("[WIFI] Connection timeout: status=%d elapsed=%lu ms\n",
                 (int)WiFi.status(),
                 (unsigned long)(g_tWifiEnd - g_tWifiStart));
      return; // Exit if connection timed out
    }
    Serial.print("."); // Visual progress on Serial
    // 接続状態を500ms間隔で確認する。状態表示用LEDタスクはない。
    vTaskDelay(pdMS_TO_TICKS(500));
  }

  // Connected successfully
  LOG_PRINTLN("\n[WIFI] Connected Successfully.");
  LOG_PRINTF("[WIFI] IP Address: %s\n", WiFi.localIP().toString().c_str());
  g_rssi = WiFi.RSSI();
  LOG_PRINTF("[WIFI] Signal Strength (RSSI): %d dBm\n", g_rssi);
  g_tWifiEnd = millis(); // Record end of WiFi connection
  LOG_PRINTF("[WIFI] Connected: BSSID=%s channel=%d elapsed=%lu ms\n",
             WiFi.BSSIDstr().c_str(), WiFi.channel(),
             (unsigned long)(g_tWifiEnd - g_tWifiStart));
}

// =======================================================
// Camera Functions
// =======================================================
/**
 * @brief Initializes the camera sensor with specified settings.
 * @return True if initialization is successful, False otherwise.
 */
static bool initCamera() {
  camera_config_t config;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sscb_sda = SIOD_GPIO_NUM;
  config.pin_sscb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;
  config.xclk_freq_hz = 10000000;       // Camera clock frequency
  config.frame_size = FRAMESIZE_UXGA;   // Resolution (1600x1200)
  config.pixel_format = PIXFORMAT_JPEG; // Output format
  config.jpeg_quality = 12; // JPEG quality (0-63, lower is higher quality but
                            // larger size) - 12 is reasonable
  config.fb_count = 2; // Number of frame buffers (Increased to 2 for stability)
  config.fb_location = CAMERA_FB_IN_PSRAM; // Use PSRAM for frame buffer
  config.grab_mode =
      CAMERA_GRAB_LATEST; // Grab the latest frame, discard older ones

  // Initialize the camera
  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    LOG_PRINTF("[ERR] Camera initialization failed with error 0x%x\n", err);
    return false;
  }

  // 装着方向に合わせ、ドライバー初期化時の向きから180度回転して撮影する。
  sensor_t *sensor = esp_camera_sensor_get();
  if (!sensor || sensor->set_hmirror(sensor, !sensor->status.hmirror) != 0 ||
      sensor->set_vflip(sensor, !sensor->status.vflip) != 0) {
    LOG_PRINTLN("[ERR] Cannot set camera orientation.");
    esp_camera_deinit();
    return false;
  }

  return true; // Success
}

/**
 * @brief 撮影終了後、Wi-Fi・転送中のカメラ端子をプルダウンする。
 * 呼び出し前にesp_camera_deinit()でカメラドライバーを終了する。
 */
static void powerDownCameraPins() {
  LOG_PRINTLN("[PWR ] Powering down camera pins...");

// 1. If PWDN pin is available, assert it (High usually powers down)
#if defined(PWDN_GPIO_NUM) && PWDN_GPIO_NUM != -1
  pinMode(PWDN_GPIO_NUM, OUTPUT);
  digitalWrite(PWDN_GPIO_NUM, HIGH);
#endif

  // 2. Set data and control pins to INPUT_PULLDOWN to prevent floating/leakage
  // Array of pins to disable
  int camPins[] = {Y2_GPIO_NUM,   Y3_GPIO_NUM,   Y4_GPIO_NUM,    Y5_GPIO_NUM,
                   Y6_GPIO_NUM,   Y7_GPIO_NUM,   Y8_GPIO_NUM,    Y9_GPIO_NUM,
                   XCLK_GPIO_NUM, PCLK_GPIO_NUM, VSYNC_GPIO_NUM, HREF_GPIO_NUM,
                   SIOD_GPIO_NUM, SIOC_GPIO_NUM};

  for (int pin : camPins) {
    if (pin != -1) {
      pinMode(pin, INPUT_PULLDOWN);
    }
  }

// RESETが定義されている場合も入力プルダウンにする。
#if defined(RESET_GPIO_NUM) && RESET_GPIO_NUM != -1
  pinMode(RESET_GPIO_NUM, INPUT_PULLDOWN);
#endif

  LOG_PRINTLN("[PWR ] Camera pins powered down.");
}

/**
 * @brief Powers down SD card pins to reduce leakage.
 */
static void powerDownSdCardPins() {
  LOG_PRINTLN("[PWR ] Powering down SD card pins...");
  if (g_sdReady) {
    saveCurrentLogChunkToSD("shutdown");
    if (g_logFile) {
      g_logFile.flush();
      g_logFile.close();
    }
    SD.end();
    g_sdReady = false;
  }
  pinMode(hw::PIN_SD_PWR, OUTPUT);
  digitalWrite(hw::PIN_SD_PWR, LOW);
  // SD電源停止後、CSを入力プルアップ、その他のSPI端子を入力プルダウンにする。
  pinMode(hw::SD_CS, INPUT_PULLUP);
  int otherSdPins[] = {hw::SD_MOSI, hw::SD_MISO, hw::SD_SCK};
  for (int pin : otherSdPins) {
    pinMode(pin, INPUT_PULLDOWN);
  }
  LOG_PRINTLN("[PWR ] SD card pins powered down.");
}

/**
 * @brief Captures an image, discards if it's the first, saves otherwise.
 * @param captureIndex The index of this capture in the sequence (1-based).
 * @param saveIndex The index to use for saving the file (1-based, 0 if
 * discard).
 * @param night True if it is night mode, False for day.
 * @return True if capture and save (or discard) were successful, False on
 * error.
 */
static bool shootAndSave(uint8_t captureIndex, uint8_t saveIndex, bool night) {
  camera_fb_t *fb = esp_camera_fb_get(); // Get frame buffer

  // Check if frame buffer acquisition failed
  if (!fb) {
    LOG_PRINTF("[ERR] Camera capture failed for shot #%u\n", captureIndex);
    return false;
  }
  // Check if the format is JPEG (should be, based on config)
  if (fb->format != PIXFORMAT_JPEG) {
    LOG_PRINTLN("[ERR] Captured frame is not in JPEG format!");
    esp_camera_fb_return(fb); // Return buffer even on error
    return false;
  }

  // --- Discard Logic ---
  if (captureIndex == 1) {
    LOG_PRINTF("[CAM] Discarding stabilization shot #%u\n", captureIndex);
    esp_camera_fb_return(fb); // Return the buffer without saving
    return true;              // Indicate success for the sequence step
  }

  // --- Save Logic ---
  String cycleDir = "/archive/" + g_cycleId; // Path to cycle directory

  char path[128]; // Buffer for file path
  char suffix = night ? 'n' : 'd';
  // New naming: {CycleID}-{Index}{n/d}.jpg
  sprintf(path, "%s/%s-%u%c.jpg", cycleDir.c_str(), g_cycleId.c_str(),
          saveIndex, suffix);

  File file = SD.open(path, FILE_WRITE); // Open file for writing
  bool success = false;
  if (file) {
    size_t written = file.write(fb->buf, fb->len); // Write frame buffer content
    file.close();                                  // Close file immediately
    if (written == fb->len) {
      LOG_PRINTF("[SAVE] %s (%u bytes, Cap #%u)\n", path, fb->len,
                 captureIndex);
      success = true;
    } else {
      // Write failed or incomplete
      LOG_PRINTF("[ERR] Failed to write complete file %s (%u/%u bytes)\n", path,
                 written, fb->len);
      SD.remove(path); // Delete incomplete file
    }
  } else {
    LOG_PRINTF("[ERR] Failed to open file for writing: %s\n", path);
  }

  esp_camera_fb_return(fb); // IMPORTANT: Always return the frame buffer
  return success;
}

// =======================================================
// Pi Server Interaction (Upload Logic)
// =======================================================

static bool recoverHistory() {
  if (!SD.exists("/logs/uploaded_cids.bak")) return true;
  if (SD.exists("/logs/uploaded_cids.txt")) return remove(BACKUP) == 0;
  return rename(BACKUP, HISTORY) == 0;
}

static bool markAsUploaded(const String &cid) {
  FILE *file = fopen(HISTORY, "a+");
  if (!file) return false;
  // A torn previous record must never become a valid receipt on the next append.
  bool ok = fseek(file, 0, SEEK_END) == 0;
  long length = ok ? ftell(file) : -1;
  ok = length >= 0;
  if (ok && length > 0) {
    ok = fseek(file, -1, SEEK_END) == 0;
    int last = ok ? fgetc(file) : EOF;
    ok = last != EOF && fseek(file, 0, SEEK_END) == 0;
    if (ok && last != '\n') ok = fputs("#\n", file) >= 0;
  }
  if (ok) ok = fprintf(file, "%s\n", cid.c_str()) == int(cid.length() + 1);
  return fclose(file) == 0 && ok;
}

// Read only complete records. Never interpret part of an overlong line as a CID.
static bool nextHistoryId(FILE *file, char (&id)[258]) {
  while (fgets(id, sizeof(id), file)) {
    size_t n = strlen(id);
    if (n && id[n-1] == '\n') {
      id[--n] = 0;
      if (n && id[n-1] == '\r') id[--n] = 0;
      if (n) return true;
    } else {
      int c;
      do { c = fgetc(file); } while (c != EOF && c != '\n');
    }
  }
  return false;
}

/**
 * @brief Resolves the Pi server's IP address using mDNS.
 * Updates global network strings if successful.
 * @return True if resolution is successful, False otherwise.
 */
static bool resolvePiHost() {
  const uint32_t started = millis();
  if (WiFi.status() != WL_CONNECTED) {
    LOG_PRINTLN("[mDNS] Wi-Fi not connected, cannot resolve host.");
    return false;
  }
  LOG_PRINTF("[mDNS] t=%lu ms Resolving host: %s.local (timeout=5000 ms)\n",
             (unsigned long)started, net::PI_MDNS_HOST);

  // Start mDNS (use a unique hostname for the ESP itself if needed)
  String myHostname = "esp32-cam-" + deviceIdHex();
  if (!MDNS.begin(myHostname.c_str())) { // Hostname for this ESP device
    LOG_PRINTLN("[ERR] Failed to start mDNS responder.");
    return false;
  }
  LOG_PRINTF("[mDNS] My hostname: %s.local\n", myHostname.c_str());

  // Query for the Pi server's hostname with a timeout
  IPAddress piIP = MDNS.queryHost(net::PI_MDNS_HOST, 5000); // 5-second timeout

  MDNS.end(); // Stop mDNS service after query

  // Check if a valid IP address was returned
  if (piIP == IPAddress(255, 255, 255, 255) || piIP[0] == 0) {
    LOG_PRINTF("[mDNS] Host not found: elapsed=%lu ms wifi_status=%d\n",
               (unsigned long)(millis() - started), (int)WiFi.status());
    g_piHostResolved = false;
    return false;
  }

  // Success! Store the resolved IP and construct full URLs
  LOG_PRINTF("[mDNS] Host found: IP=%s elapsed=%lu ms\n",
             piIP.toString().c_str(), (unsigned long)(millis() - started));
  String hostBase = "http://" + piIP.toString() +
                    ":8000"; // Assuming Pi server runs on port 8000
  net::PI_IP = piIP;
  net::PI_HOST = hostBase;
  net::PI_UPLOAD_URL = hostBase + "/upload";
  net::PI_HEALTHZ = hostBase + "/healthz";
  net::PI_ESPLOG_URL = hostBase + "/esp_log";
  g_piHostResolved = true;
  return true;
}

#if CAMERA_TRANSFER_MODE == CAMERA_TRANSPORT_SFTP
static CameraSftpClient g_fileTransfer;
#else
static CameraFtpClient g_fileTransfer;
#endif

// PiのUTCで時刻を合わせ、今回の撮影時刻を起動後の経過時間から推定してSDへ保存する。
static void syncCaptureClock(time_t epoch) {
  if (epoch <= 1700000000) return;
  timeval tv = {epoch, 0};
  settimeofday(&tv, nullptr);
  if (g_cycleId.length()) {
    File stamp = SD.open("/archive/" + g_cycleId + "/captured_at.txt", FILE_WRITE);
    if (stamp) {
      stamp.printf("%lld\n", (long long)(epoch-(millis()-g_tCapStart)/1000));
      stamp.close();
    }
  }
  LOG_PRINTF("[TIME] Edge UTC=%lld; capture UTC estimated from uptime.\n", (long long)epoch);
}

// 選択したSFTP/FTP接続を再利用する。SFTPではPiホスト鍵の照合と公開鍵認証を行う。
static bool connectFileTransfer() {
  if (g_fileTransfer.connected()) return true;
#if CAMERA_TRANSFER_MODE == CAMERA_TRANSPORT_SFTP
  bool ok = g_fileTransfer.begin(net::PI_IP, CAMERA_SFTP_PORT, CAMERA_SFTP_USER,
                        CAMERA_SFTP_HOST_FINGERPRINT, CAMERA_SFTP_KEY_PATH,
                        CAMERA_SFTP_KEY_PASSPHRASE, CAMERA_SFTP_REMOTE_ROOT,
                        g_tUploadStart, param::UPLOAD_BUDGET_MS);
  LOG_PRINTF("[SFTP] Connection/auth %s (port=%u free_heap=%u detail=%s)\n",
             ok ? "OK" : "FAILED", CAMERA_SFTP_PORT, ESP.getFreeHeap(), g_fileTransfer.error());
#else
  bool ok = g_fileTransfer.begin(net::PI_IP, CAMERA_FTP_PORT, CAMERA_FTP_USER,
                        CAMERA_FTP_PASSWORD, g_tUploadStart, param::UPLOAD_BUDGET_MS);
  LOG_PRINTF("[FTP] Connection/login %s (port=%u)\n", ok ? "OK" : "FAILED", CAMERA_FTP_PORT);
#endif
  return ok;
}

/**
 * @brief SFTP/FTPでファイルとJSONマニフェストを送り、Piの保存完了通知を待つ。
 * .partで転送し、データ確定後にマニフェストを.readyへ変更して受信処理に公開する。
 * 成功条件はstatus、SHA-256、receipt_idの一致。転送完了だけでは成功としない。
 * imgIdxは画像1〜3、ログ0。受領通知を確認できなければSD上のデータを再送対象に残す。
 */
static bool uploadTransferFile(const String &path, const String &cycleId, int imgIdx) {
  if (!connectFileTransfer()) return false;
  const uint32_t started = millis();
  File file = SD.open(path, FILE_READ);
  if (!file || !file.size()) { file.close(); return false; }
  size_t size = file.size(), hashed = 0;
  // Uploads run serially on the loop task. Reuse this storage for hashing
  // and transmission so neither buffer consumes the task's stack.
  static uint8_t buffer[2048];
  uint8_t hash[32];
  mbedtls_sha256_context ctx;
  mbedtls_sha256_init(&ctx);
  mbedtls_sha256_starts(&ctx, 0);
  while (hashed < size && millis()-g_tUploadStart < param::UPLOAD_BUDGET_MS) {
    int count = file.read(buffer, sizeof(buffer));
    if (count <= 0) break;
    mbedtls_sha256_update(&ctx, buffer, count);
    hashed += count;
  }
  mbedtls_sha256_finish(&ctx, hash);
  mbedtls_sha256_free(&ctx);
  if (hashed != size || !file.seek(0)) { file.close(); return false; }
  char hex[65], token[33];
  for (int i = 0; i < 32; i++) sprintf(hex+2*i, "%02x", hash[i]);
  hex[64] = '\0';
  snprintf(token, sizeof(token), "%08lx%08lx%08lx%08lx",
           (unsigned long)esp_random(), (unsigned long)esp_random(),
           (unsigned long)esp_random(), (unsigned long)esp_random());
  String base = String("incoming/") + token;
  JsonDocument manifest;
  manifest["version"] = 1;
  manifest["kind"] = imgIdx > 0 ? "image" : "log";
  manifest["filename"] = path.substring(path.lastIndexOf('/')+1);
  manifest["cycle_id"] = cycleId;
  manifest["image_index"] = imgIdx;
  manifest["size"] = size;
  manifest["sha256"] = hex;
  File captured = SD.open("/archive/" + cycleId + "/captured_at.txt", FILE_READ);
  if (captured) {
    String epoch = captured.readStringUntil('\n');
    epoch.trim();
    if (epoch.length()) manifest["captured_at"] = epoch;
    captured.close();
  }
  String body;
  serializeJson(manifest, body);
  LOG_PRINTF(FILE_TRANSFER_TAG " Sending cid=%s image=%d bytes=%lu stack_min=%lu\n",
             cycleId.c_str(), imgIdx, (unsigned long)size,
             (unsigned long)uxTaskGetStackHighWaterMark(nullptr));
  bool sent = g_fileTransfer.putFile(base+".data.part", file, buffer);
  file.close();
  sent = sent && g_fileTransfer.renameFile(base+".data.part", base+".data") &&
         g_fileTransfer.putText(base+".json.part", body) && g_fileTransfer.renameFile(base+".json.part", base+".ready");
  if (!sent) { g_fileTransfer.close(); LOG_PRINTLN(FILE_TRANSFER_TAG " Transfer failed; retained on SD."); return false; }
  uint32_t pollStart = millis();
  while (g_fileTransfer.connected() && millis()-pollStart < 15000) {
    String response;
    if (g_fileTransfer.getText(String("receipts/")+token+".json", response)) {
      JsonDocument receipt;
      bool ok = !deserializeJson(receipt, response) && String(receipt["status"] | "") == "ok" &&
                String(receipt["sha256"] | "") == hex;
      String expected = imgIdx > 0 ? cycleId+":"+String(imgIdx) : String("log:")+hex;
      ok = ok && String(receipt["receipt_id"] | "") == expected;
      LOG_PRINTF(FILE_TRANSFER_TAG " Receipt %s cid=%s image=%d elapsed=%lu ms\n", ok ? "OK" : "REJECTED",
                 cycleId.c_str(), imgIdx, (unsigned long)(millis()-started));
      return ok;
    }
    delay(250);
  }
  LOG_PRINTLN(FILE_TRANSFER_TAG " Application receipt timed out; retained on SD.");
  return false;
}

/**
 * @brief Uploads a single file using the configured SFTP, FTP or HTTP transport.
 * @param url HTTPモードで使うPiのAPI URL。SFTP/FTPでは参照しない。
 * @param path The path to the file on the ESP32's SD card.
 * @param ctype HTTPモードのContent-Type（例：image/jpeg）。
 * @param cycleId The cycle ID associated with this file.
 * @param imgIdx The image index (1, 2, or 3) if applicable, 0 otherwise (for
 * log file).
 * @return True only after receiving a matching application receipt.
 */
static bool uploadFile(const String &url, const String &path, const char *ctype,
                       const String &cycleId, int imgIdx) {
  if (CAMERA_TRANSFER_MODE != CAMERA_TRANSPORT_HTTP) return uploadTransferFile(path, cycleId, imgIdx);
  if (g_uploadBudgetActive && millis() - g_tUploadStart >= param::UPLOAD_BUDGET_MS) {
    LOG_PRINTLN("[UPLOAD] Wake-cycle transfer budget exhausted.");
    return false;
  }
  File file = SD.open(path, FILE_READ);

  // Check if file opened successfully
  if (!file) {
    LOG_PRINTF("[ERR] Upload: File not found %s\n", path.c_str());
    return false;
  }
  // Check if file is empty
  size_t fileSize = file.size();
  if (fileSize == 0) {
    LOG_PRINTF("[WARN] Upload: Skipping empty file %s\n", path.c_str());
    file.close();
    return false; // Empty files are not durable image receipts.
  }

  bool success = false;
  HTTPClient httpClient; // Use local instance for thread safety if tasks change

  // Use WiFiClientSecure for HTTPS if needed in the future
  if (httpClient.begin(url)) { // Use String URL object
    // Set headers
    httpClient.addHeader("Content-Type", ctype);
    httpClient.addHeader("X-Cycle-Id", cycleId);
    if (imgIdx > 0) {
      httpClient.addHeader("X-Img-Index", String(imgIdx));
    }
    // Extract filename from path for X-File-Name header
    int lastSlash = path.lastIndexOf('/');
    String fname = (lastSlash != -1) ? path.substring(lastSlash + 1) : path;
    httpClient.addHeader("X-File-Name", fname);

    // Calculate SHA256 Hash for content verification
    mbedtls_sha256_context ctx;
    mbedtls_sha256_init(&ctx);
    mbedtls_sha256_starts(&ctx, 0);
    uint8_t buf[2048]; // Buffer for reading file chunks
    int bytesRead;
    while ((bytesRead = file.read(buf, sizeof(buf))) > 0) {
      mbedtls_sha256_update(&ctx, buf, bytesRead);
    }
    unsigned char hashResult[32];
    mbedtls_sha256_finish(&ctx, hashResult);
    mbedtls_sha256_free(&ctx);
    char hexHash[65];
    for (int i = 0; i < 32; i++)
      sprintf(hexHash + 2 * i, "%02x", hashResult[i]);
    hexHash[64] = '\0';

    if (!file.seek(0)) {
      file.close();
      httpClient.end();
      return false;
    }
    File captured = SD.open("/archive/" + cycleId + "/captured_at.txt", FILE_READ);
    if (captured) {
      String epoch = captured.readStringUntil('\n');
      epoch.trim();
      if (epoch.length() > 0) httpClient.addHeader("X-Captured-At", epoch);
      captured.close();
    }
    httpClient.addHeader(net::HDR_HASH, String(hexHash)); // Add hash header
    httpClient.addHeader("X-API-KEY", net::API_TOKEN);    // Add API Auth Header
    uint32_t elapsed = millis() - g_tUploadStart;
    if (g_uploadBudgetActive && elapsed >= param::UPLOAD_BUDGET_MS) {
      file.close();
      httpClient.end();
      return false;
    }
    uint32_t remaining = g_uploadBudgetActive ? param::UPLOAD_BUDGET_MS - elapsed : 15000;
    uint32_t timeout = remaining < 15000 ? remaining : 15000;
    httpClient.setTimeout(timeout);
    httpClient.setConnectTimeout(timeout < 5000 ? timeout : 5000);

    // Send the POST request with the file stream and size
    const uint32_t started = millis();
    LOG_PRINTF("[HTTP] t=%lu ms POST %s cid=%s image=%d bytes=%lu\n",
               (unsigned long)started, url.c_str(), cycleId.c_str(), imgIdx,
               (unsigned long)fileSize);
    int httpCode = httpClient.sendRequest("POST", &file, fileSize);
    LOG_PRINTF("[HTTP] POST result=%d elapsed=%lu ms wifi_status=%d rssi=%d dBm\n",
               httpCode, (unsigned long)(millis() - started),
               (int)WiFi.status(), (int)WiFi.RSSI());

    // Check response code
    if (httpCode == HTTP_CODE_OK) {
      JsonDocument receipt;
      DeserializationError error = deserializeJson(receipt, httpClient.getString());
      success = !error && String(receipt["status"] | "") == "ok" &&
                String(receipt["sha256"] | "") == hexHash;
      if (imgIdx > 0) {
        success = success && String(receipt["receipt_id"] | "") == cycleId + ":" + String(imgIdx);
      }
      LOG_PRINTF("[UPLOAD] Receipt %s: %s -> %d\n",
                 success ? "confirmed" : "INVALID", path.c_str(), httpCode);
    } else {
      // Log error with HTTP code and potentially response body
      LOG_PRINTF("[ERR] Upload Failed: %s -> %d (%s)\n", path.c_str(), httpCode,
                 httpClient.errorToString(httpCode).c_str());
      // String responseBody = httpClient.getString(); // Uncomment to see
      // server response LOG_PRINTF("Response: %s\n", responseBody.c_str());
    }
    httpClient.end(); // End the connection
  } else {
    LOG_PRINTF("[ERR] HTTPClient begin failed for URL: %s\n", url.c_str());
  }

  file.close(); // Ensure file is closed
  return success;
}

/**
 * @brief Extracts the sequence number from a cycle ID string (e.g.,
 * "MAC-00000005" -> 5).
 * @param cid The cycle ID String.
 * @return The sequence number as a long, or -1 if parsing fails.
 */
long getSeqNumFromCid(const String &cid) {
  const char *dash = strrchr(cid.c_str(), '-');
  if (!dash || !dash[1]) return -1;
  long value = 0;
  for (const char *p = dash + 1; *p; ++p) {
    if (*p < '0' || *p > '9') return -1;
    int digit = *p - '0';
    if (value > (LONG_MAX - digit) / 10) return -1;
    value = value * 10 + digit;
  }
  return value;
}

static bool beforeCid(const String &a, const String &b) {
  long left = getSeqNumFromCid(a), right = getSeqNumFromCid(b);
  return left == right ? a < b : left < right;
}

// The current capture starts in NEXT and gets the first transfer slot.
constexpr char READY[] = "/sd/logs/pending_ready";
constexpr char NEXT[] = "/sd/logs/pending_next";
constexpr char PARTIAL[] = "/sd/logs/partial";
constexpr char QUEUE_INITIALIZED[] = "/sd/logs/pending_v1";

static bool ensureQueueDir(const char *path) {
  if (mkdir(path, 0777) == 0) return true;
  struct stat info;
  return errno == EEXIST && stat(path, &info) == 0 && S_ISDIR(info.st_mode);
}

static String queuePath(const char *dir, const String &cid) {
  return String(dir) + "/" + cid;
}

// An empty file is the entire record, so importing the same ID is idempotent.
static bool createMarker(const char *path) {
  FILE *file = fopen(path, "a");
  return file && fclose(file) == 0;
}

// Match a fixed-size batch against the existing SD history with buffered reads.
static bool matchHistory(const String batch[], bool uploaded[], int count) {
  FILE *history = fopen(HISTORY, "r");
  if (!history) return errno == ENOENT;
  char id[258];
  while (nextHistoryId(history, id)) {
    auto it = std::lower_bound(batch, batch + count, id,
        [](const String &cid, const char *key) { return strcmp(cid.c_str(), key) < 0; });
    if (it != batch + count && *it == id) uploaded[it - batch] = true;
  }
  bool ok = !ferror(history);
  fclose(history);
  return ok;
}

// SD.begin() mounts at /sd. readdir enumerates names without opening each
// subdirectory. Retain only three sorted candidates across all batches.
static bool scanArchive(bool importing, const String &cursor, String selected[], int &count) {
  count = 0;
  DIR *dir = opendir("/sd/archive");
  if (!dir) return importing && errno == ENOENT;
  bool ok = true, end = false;
  while (ok && !end) {
    String batch[48];
    bool uploaded[48] = {};
    int n = 0;
    while (n < 48) {
      errno = 0;
      dirent *entry = readdir(dir);
      if (!entry) { end = true; ok = errno == 0; break; }
      if (entry->d_type != DT_DIR) continue;
      String cid(entry->d_name);
      if (getSeqNumFromCid(cid) < 0 || (!importing && cid == g_cycleId)) continue;
      batch[n++] = cid;
    }
    if (!ok || !n) continue;
    std::sort(batch, batch + n);
    ok = matchHistory(batch, uploaded, n);
    if (!ok) break;
    for (int i = 0; i < n; ++i) {
      if (importing) {
        if (uploaded[i]) continue;
        struct stat info;
        if (stat(queuePath(PARTIAL, batch[i]).c_str(), &info) == 0) continue;
        if (errno != ENOENT) { ok = false; break; }
        const char *bucket = cursor.length() && !beforeCid(cursor, batch[i]) ? NEXT : READY;
        ok = createMarker(queuePath(bucket, batch[i]).c_str());
        if (!ok) break;
        ++count;
        continue;
      }
      if (!uploaded[i]) continue;
      // A reset after recording receipts can leave the cycle queued for replay.
      struct stat info;
      if (stat(queuePath(READY, batch[i]).c_str(), &info) == 0 || errno != ENOENT) continue;
      if (stat(queuePath(NEXT, batch[i]).c_str(), &info) == 0 || errno != ENOENT) continue;
      int pos = 0;
      while (pos < count && !beforeCid(batch[i], selected[pos])) ++pos;
      if (pos == MAX_UPLOADS_LIMIT) continue;
      if (count < MAX_UPLOADS_LIMIT) ++count;
      for (int j = count - 1; j > pos; --j) selected[j] = selected[j-1];
      selected[pos] = batch[i];
    }
  }
  closedir(dir);
  return ok;
}

static bool prepareQueue() {
  if (!ensureQueueDir(READY) || !ensureQueueDir(NEXT) || !ensureQueueDir(PARTIAL)) return false;
  struct stat info;
  if (stat(QUEUE_INITIALIZED, &info) == 0) return S_ISREG(info.st_mode);
  if (errno != ENOENT) return false;
  String cursor;
  File oldCursor = SD.open("/logs/retry_cursor.txt", FILE_READ);
  if (oldCursor) { cursor = oldCursor.readStringUntil('\n'); cursor.trim(); oldCursor.close(); }
  int imported = 0;
  if (!scanArchive(true, cursor, nullptr, imported)) return false;
  LOG_PRINTF("[UPLOAD] Imported %d pending archives.\n", imported);
  return createMarker(QUEUE_INITIALIZED);
}

static bool peekReady(String ids[], int &count) {
  DIR *dir = opendir(READY);
  if (!dir) return false;
  bool ok = true;
  while (count < MAX_UPLOADS_LIMIT) {
    errno = 0;
    dirent *entry = readdir(dir);
    if (!entry) { ok = errno == 0; break; }
    if (entry->d_type == DT_REG && g_cycleId != entry->d_name)
      ids[count++] = entry->d_name;
  }
  closedir(dir);
  return ok;
}

static bool queueCandidates(String ids[], int &count, bool &currentInReady) {
  ids[0] = g_cycleId;
  count = 1;
  currentInReady = false;
  if (!peekReady(ids, count)) return false;
  if (count > 1) return true;
  // Power loss between these operations is safe: prepareQueue recreates
  // missing directories. Pending entries always remain in READY or NEXT.
  if (rmdir(READY) || rename(NEXT, READY) || !ensureQueueDir(NEXT)) return false;
  currentInReady = true;
  return peekReady(ids, count);
}

static void uploadPendingData() {
  String cycleDirs[MAX_UPLOADS_LIMIT];
  int count = 0;
  uint32_t scanStart = millis();
  bool currentInReady;
  if (!queueCandidates(cycleDirs, count, currentInReady)) {
    LOG_PRINTLN("[ERR] Cannot read pending queue.");
    return;
  }
  LOG_PRINTF("[UPLOAD] Queue: %d candidate(s), %lu ms, free_heap=%u\n",
             count, (unsigned long)(millis() - scanStart), ESP.getFreeHeap());
  g_tUploadStart = millis(); // Record start of upload
  if (!g_piHostResolved) {
    LOG_PRINTLN("[UPLOAD] Pi host not resolved, skip.");
    return;
  }

  bool piOk = false;
  if (CAMERA_TRANSFER_MODE != CAMERA_TRANSPORT_HTTP) {
    piOk = connectFileTransfer();
    if (piOk) {
      String response;
      if (g_fileTransfer.getText("status.json", response)) {
        JsonDocument status;
        if (!deserializeJson(status, response)) {
          piOk = String(status["status"] | "") == "ok";
          if (piOk) syncCaptureClock(status["utc_epoch"] | 0L);
        }
      }
      // If status.json is not published yet, each file still requires a durable receipt.
    }
  } else {
    HTTPClient health;
    health.setTimeout(3000);
    health.setConnectTimeout(3000);
    if (health.begin(net::PI_HEALTHZ)) {
      int code = health.GET();
      LOG_PRINTF("[HTTP] Health result=%d\n", code);
      if (code == HTTP_CODE_OK) {
        JsonDocument status;
        if (!deserializeJson(status, health.getString()) && String(status["status"] | "") == "ok") {
          piOk = true;
          syncCaptureClock(status["utc_epoch"] | 0L);
        }
      }
      health.end();
    }
  }
  if (!piOk) { g_fileTransfer.close(); return; }
  g_uploadBudgetActive = true;

  LOG_PRINTLN("[UPLOAD] Pi server OK. Processing selected archives.");
  int uploadCount = 0;
  for (int i = 0; i < count; ++i) {
    if (millis()-g_tUploadStart >= param::UPLOAD_BUDGET_MS) break;
    const String &cid = cycleDirs[i];
    long cycleSeq = getSeqNumFromCid(cid);
    // Move before sending. A timeout, reset or missing log leaves the entry
    // available next round without blocking the remaining READY entries.
    String pending = queuePath(NEXT, cid);
    if ((i != 0 || currentInReady) && rename(queuePath(READY, cid).c_str(), pending.c_str())) {
      LOG_PRINTLN("[ERR] Cannot rotate pending cycle.");
      break;
    }
    // Capture may have lost power after enqueue and before creating its folder.
    struct stat archiveInfo;
    if (stat(("/sd/archive/" + cid).c_str(), &archiveInfo) != 0) {
      if (errno == ENOENT && remove(pending.c_str()) != 0)
        LOG_PRINTLN("[ERR] Cannot retire empty capture.");
      continue;
    }

    // C. ファイルが揃っているかチェック
    // Naming: {CID}-{1~3}{n|d}.jpg
    // We check for both 'n' and 'd' variants.
    String p1 = "", p2 = "", p3 = "";

    String p1n = "/archive/" + cid + "/" + cid + "-1n.jpg";
    String p1d = "/archive/" + cid + "/" + cid + "-1d.jpg";
    if (SD.exists(p1n))
      p1 = p1n;
    else if (SD.exists(p1d))
      p1 = p1d;

    String p2n = "/archive/" + cid + "/" + cid + "-2n.jpg";
    String p2d = "/archive/" + cid + "/" + cid + "-2d.jpg";
    if (SD.exists(p2n))
      p2 = p2n;
    else if (SD.exists(p2d))
      p2 = p2d;

    String p3n = "/archive/" + cid + "/" + cid + "-3n.jpg";
    String p3d = "/archive/" + cid + "/" + cid + "-3d.jpg";
    if (SD.exists(p3n))
      p3 = p3n;
    else if (SD.exists(p3d))
      p3 = p3d;

    String pLog = "/archive/" + cid + "/esp_chunk.log";

    int images = int(p1.length() > 0) + int(p2.length() > 0) + int(p3.length() > 0);
    if (!images || !SD.exists(pLog)) {
      LOG_PRINTF("[UPLOAD] No sendable images/log in cycle: %s\n", cid.c_str());
      continue;
    }
    // --- アップロード実行 ---
    LOG_PRINTF("[UPLOAD] Uploading %s (seq %ld)...\n", cid.c_str(), cycleSeq);

    bool ok1 = p1 == "" || uploadFile(net::PI_UPLOAD_URL, p1, "image/jpeg", cid, 1);
    bool ok2 = p2 == "" || uploadFile(net::PI_UPLOAD_URL, p2, "image/jpeg", cid, 2);
    bool ok3 = p3 == "" || uploadFile(net::PI_UPLOAD_URL, p3, "image/jpeg", cid, 3);
    // Include Wi-Fi, mDNS, health check and image transfer results in the
    // current cycle's uploaded log. Close the writer before hashing/sending.
    // The log upload's own result is saved locally by the final checkpoint.
    bool logReady = cid != g_cycleId || saveCurrentLogChunkToSD("before_log_upload");
    bool okLog = logReady && uploadFile(net::PI_ESPLOG_URL, pLog, "text/plain", cid, 0);

    if (ok1 && ok2 && ok3 && okLog) {
      if (images != param::NUM_SHOTS_SAVE) {
        LOG_PRINTF("[UPLOAD] PARTIAL cid=%s images=%d/3 log=ok; retained on SD.\n",
                   cid.c_str(), images);
        if (rename(pending.c_str(), queuePath(PARTIAL, cid).c_str()))
          LOG_PRINTLN("[ERR] Cannot park partial cycle; retry pending.");
        continue;
      }
      if (!markAsUploaded(cid)) { LOG_PRINTLN("[ERR] Cannot persist upload receipt."); continue; }
      if (remove(pending.c_str())) { LOG_PRINTLN("[ERR] Cannot retire pending cycle."); continue; }
      uploadCount++; // カウントアップ
      LOG_PRINTF("[UPLOAD] Success! (%d/%d)\n", uploadCount, MAX_UPLOADS_LIMIT);
    } else {
      LOG_PRINTLN("[UPLOAD] Failed to upload all parts.");
    }
  }

  g_fileTransfer.close();
  g_uploadBudgetActive = false;
  g_tUploadEnd = millis(); // Record end of upload
}

/***********************************************************
 * サイクルごとのログ保存
 ***********************************************************/
/**
 * @brief Extracts the log messages generated during the current cycle from the
 * memory buffer.
 * @return String containing the log chunk for the current cycle, or empty
 * String if none.
 */
static String makeEspLogChunkForCurrentCycle() {
  String slice = "";
  if (g_syslogBuf.length() > g_syslogStartOff) {
    slice = g_syslogBuf.substring(g_syslogStartOff);
  }
  if (slice.length() == 0)
    return ""; // No new logs

  // Add header and ensure trailing newline
  String header = "[CYCLE] cid=" + g_cycleId + "\n";
  if (!slice.endsWith("\n"))
    slice += "\n";
  return header + slice;
}
/**
 * @brief Appends a chunk of log data to the main persistent log file
 * (/logs/esp.log) with rotation.
 * @param chunk The log chunk String to append.
 */
static bool updateEspLogAppendRotate(const String &chunk) {
  if (chunk.length() == 0) return true;
  return elog::appendWithRotate(elog::ESP, chunk, elog::MAX_LINES);
}

/**
 * @brief 未保存ログをSDへ追記する。保存成功時のみ保存済み部分をメモリから除く。
 * @param label A label indicating when the log was saved (e.g., "early", "final").
 */
static bool saveCurrentLogChunkToSD(const char* label) {
  if (!g_sdReady) return false;
  size_t checkpoint = g_syslogBuf.length();
  String chunk = makeEspLogChunkForCurrentCycle();
  if (!chunk.length()) return true;
  bool saved = updateEspLogAppendRotate(chunk);
  if (g_cycleId.length()) {
    File file = SD.open("/archive/" + g_cycleId + "/esp_chunk.log", FILE_APPEND);
    if (file) {
      size_t written = file.print(chunk);
      file.flush();
      file.close();
      saved = saved && written == chunk.length();
    } else {
      saved = false;
    }
  }
  if (saved) {
    // Preserve messages emitted by the logging/rotation code after the snapshot.
    g_syslogBuf.remove(0, checkpoint);
    g_syslogStartOff = 0;
  }
  LOG_PRINTF("[SAVE] Log checkpoint %s: %s\n", label, saved ? "saved" : "FAILED, retaining buffer");
  return saved;
}

/***********************************************************
 * 昼夜判定（CDS）と撮影用照明制御
 ***********************************************************/
namespace lux {
constexpr int THRESH = 2800;
} // namespace lux

// 画像名の d/n は撮影モードを示す。固定時も配線確認用にCdS値を残す。
static bool configureCaptureFlash() {
  const int v = analogRead(hw::PIN_CDS);
  const bool automatic = CAMERA_FLASH_ENABLED == 1;
  const bool night = automatic ? (v < lux::THRESH) : (CAMERA_FLASH_ENABLED == 2);
  digitalWrite(hw::PIN_FLASH, night ? HIGH : LOW);
  if (automatic) {
    LOG_PRINTF("[LUX ] CDS Pin=%u, Value=%d, Threshold=%d -> %s\n", hw::PIN_CDS,
               v, lux::THRESH, night ? "NIGHT" : "DAY");
  } else {
    LOG_PRINTF("[LUX ] CDS Pin=%u, Value=%d (ignored)\n", hw::PIN_CDS, v);
  }
  LOG_PRINTF("[LED ] Flash %s (%s)\n", night ? "ON" : "OFF",
             automatic ? "auto" : "forced");
  return night;
}

/** @brief Recursively removes a directory and all its contents. Use with
 * caution! */
static bool removeDirRecursive(const String &path) {
  File dir = SD.open(path);
  if (!dir) {
    LOG_PRINTF("[ERR] GC: Cannot open directory to remove: %s\n", path.c_str());
    return false;
  }
  if (!dir.isDirectory()) { // If it's a file, just remove it
    dir.close();
    return SD.remove(path);
  }

  File file;
  bool success = true;
  // Iterate through directory contents
  while (file = dir.openNextFile()) {
    String name = file.name();
    int slash = name.lastIndexOf('/');
    if (slash >= 0) name = name.substring(slash + 1);
    String filePath = path + "/" + name;
    bool isDirectory = file.isDirectory();
    file.close();
    if (isDirectory) {
      success &= removeDirRecursive(filePath); // Recurse into subdirectory
    } else {
      // It's a file, remove it
      if (!SD.remove(filePath)) {
        LOG_PRINTF("[ERR] GC: Failed to remove file: %s\n", filePath.c_str());
        success = false; // Mark failure but continue trying others
      }
    }
    file.close(); // Close item handle
  }
  dir.close(); // Close directory handle

  // If all contents were removed successfully, remove the now-empty directory
  if (success) {
    if (!SD.rmdir(path)) {
      LOG_PRINTF("[ERR] GC: Failed to remove directory itself: %s\n",
                 path.c_str());
      success = false;
    }
  }
  return success;
}
// Preserve the old history until a complete replacement is closed on SD.
static bool forgetRemoved(const String removed[], int count) {
  FILE *src = fopen(HISTORY, "r");
  if (!src) return false;
  FILE *dst = fopen(TEMP_HISTORY, "w");
  if (!dst) { fclose(src); return false; }
  char id[258];
  bool ok = true;
  while (ok && nextHistoryId(src, id)) {
    bool keep = true;
    for (int i = 0; i < count; ++i)
      if (removed[i] == id) keep = false;
    if (keep) ok = fprintf(dst, "%s\n", id) > 0;
  }
  ok = !ferror(src) && ok;
  fclose(src);
  if (fclose(dst) || !ok || rename(HISTORY, BACKUP)) return false;
  if (rename(TEMP_HISTORY, HISTORY)) { recoverHistory(); return false; }
  return remove(BACKUP) == 0;
}

/** @brief 空き容量が30MiB未満なら、送信済みの古いサイクルから削除する。
 * 現在のサイクルと未送信サイクルは削除対象から除外する。 */
static void cleanupOldArchives() {
  LOG_PRINTLN("[GC] Checking free space...");

  // 1. しきい値をバイト単位に変換
  const uint64_t MIN_FREE_BYTES =
      (uint64_t)param::MIN_FREE_SPACE_MB * 1024 * 1024;

  // 2. SDカードの現在の空き容量を計算
  // (SD.totalBytes() や SD.usedBytes() は時間がかかる場合があります)
  uint64_t totalBytes = SD.totalBytes();
  uint64_t usedBytes = SD.usedBytes();

  // オーバーフロー防止 (あり得ないが念のため)
  if (usedBytes > totalBytes) {
    usedBytes = totalBytes;
  }

  uint64_t freeBytes = totalBytes - usedBytes;
  uint64_t freeMB = freeBytes / (1024 * 1024);

  // 3. 空き容量がしきい値を上回っているかチェック
  if (freeBytes >= MIN_FREE_BYTES) {
    LOG_PRINTF("[GC] Free space OK (%llu MB free, Threshold: %u MB). No "
               "cleanup needed.\n",
               freeMB, param::MIN_FREE_SPACE_MB);
    return; // 十分な空きがあるので何もしない
  }

  // 4. 空き容量が不足しているため、クリーンアップを開始
  LOG_PRINTF("[GC] Free space LOW (%llu MB free, Threshold: %u MB). Starting "
             "cleanup...\n",
             freeMB, param::MIN_FREE_SPACE_MB);

  while (freeBytes < MIN_FREE_BYTES) {
    String oldest[MAX_UPLOADS_LIMIT];
    int count;
    if (!scanArchive(false, "", oldest, count) || !count) break;
    int removed = 0;
    while (removed < count && freeBytes < MIN_FREE_BYTES) {
      if (!removeDirRecursive("/archive/" + oldest[removed])) break;
      ++removed;
      uint64_t total = SD.totalBytes(), used = SD.usedBytes();
      freeBytes = total >= used ? total - used : 0;
    }
    if (removed && !forgetRemoved(oldest, removed)) {
      LOG_PRINTLN("[ERR] Cannot compact upload history.");
      break;
    }
    if (removed < count) break;
  }
}

/** @brief SDを終了し、DONEをHIGHにしてPICの電源遮断を待ち続ける。
 * 通常の撮影後インターバルとタイムアウトはPIC側で制御する。 */
static void requestShutdownAndWait() {
  LOG_PRINTLN("[SHUTDOWN] Task completed. Requesting PIC to cut power...");
  
  powerDownSdCardPins();
  
  // USB給電中やPICの遮断待ちでも撮影用照明を消灯する。
  pinMode(hw::PIN_FLASH, OUTPUT);
  digitalWrite(hw::PIN_FLASH, LOW);
  
  digitalWrite(hw::PIN_DONE, HIGH);
  LOG_PRINTLN("[SHUTDOWN] Waiting for power off...");
  while (1) {
    delay(1000);
  }
}

/***********************************************************
 * サイクルIDの生成と撮影シーケンス
 ***********************************************************/
/** @brief Gets the device's unique MAC address as a hex String. */
static String deviceIdHex() {
  uint8_t mac[6];
  if (esp_read_mac(mac, ESP_MAC_WIFI_STA) != ESP_OK) return "";
  char buf[13];
  for (int i = 0; i < 6; i++)
    sprintf(buf + 2 * i, "%02X", mac[i]);
  buf[12] = '\0';
  return String(buf);
}
// Keep two independent decimal records. Never truncate the newest valid copy
// until its replacement has been closed and read back successfully.
static bool readSequence(const char *path, long &value) {
  value = 0;
  FILE *file = fopen(path, "r");
  if (!file) return errno == ENOENT;
  int ch;
  while ((ch = fgetc(file)) >= '0' && ch <= '9') {
    int digit = ch - '0';
    if (value > (LONG_MAX - digit) / 10) { value = 0; break; }
    value = value * 10 + digit;
  }
  if (ch == '\r') ch = fgetc(file);
  if (ch != '\n' || fgetc(file) != EOF) value = 0;
  bool ok = !ferror(file);
  return fclose(file) == 0 && ok;
}

static bool writeSequence(const char *path, long value) {
  FILE *file = fopen(path, "w");
  if (!file) return false;
  bool ok = fprintf(file, "%ld\n", value) > 0 && fflush(file) == 0;
  long check;
  return fclose(file) == 0 && ok && readSequence(path, check) && check == value;
}

// Only scan the archive on initial setup or recovery, never on a normal boot.
static bool recoverSequence(const String &prefix, long &last) {
  DIR *dir = opendir("/sd/archive");
  if (!dir) return false;
  bool ok;
  for (;;) {
    errno = 0;
    dirent *entry = readdir(dir);
    if (!entry) { ok = errno == 0; break; }
    String cid(entry->d_name);
    if (cid.startsWith(prefix)) last = std::max(last, getSeqNumFromCid(cid));
  }
  closedir(dir);
  if (!ok) return false;
  FILE *history = fopen(HISTORY, "r");
  if (!history) return errno == ENOENT;
  char id[258];
  while (nextHistoryId(history, id)) {
    String cid(id);
    if (cid.startsWith(prefix)) last = std::max(last, getSeqNumFromCid(cid));
  }
  ok = !ferror(history);
  fclose(history);
  return ok;
}

// Reserve before touching the SD counters. A power cut can leave a gap but
// replacing the card cannot roll back a committed reservation on this ESP.
static long reserveCycleNumber(const String &prefix, long sdLast, bool needsRecovery) {
  nvs_handle_t handle;
  esp_err_t err = nvs_open("camera-cycle", NVS_READWRITE, &handle);
  if (err != ESP_OK) {
    LOG_PRINTF("[SEQ] Cannot open NVS: %s\n", esp_err_to_name(err));
    return 0;
  }
  uint32_t stored = 0;
  err = nvs_get_u32(handle, "last", &stored);
  const bool first = err == ESP_ERR_NVS_NOT_FOUND;
  if (!first && (err != ESP_OK || !stored || stored > LONG_MAX)) {
    LOG_PRINTF("[SEQ] Invalid NVS counter: %s\n", esp_err_to_name(err));
    nvs_close(handle);
    return 0;
  }
  if ((first || needsRecovery) && !recoverSequence(prefix, sdLast)) {
    nvs_close(handle);
    return 0;
  }
  // Legacy cards may already have restarted at 1. Start a new range once
  // on migration. Randomization only mitigates loss of BOTH persistent stores.
  const long floor = first ? 10000000L + long(esp_random() % 40000000UL) : long(stored);
  const long last = std::max(sdLast, floor);
  if (last >= LONG_MAX) {
    nvs_close(handle);
    return 0;
  }
  const uint32_t next = uint32_t(last + 1);
  err = nvs_set_u32(handle, "last", next);
  if (err == ESP_OK) err = nvs_commit(handle);
  uint32_t check = 0;
  if (err == ESP_OK) err = nvs_get_u32(handle, "last", &check);
  nvs_close(handle);
  if (err != ESP_OK || check != next) {
    LOG_PRINTF("[SEQ] Cannot verify NVS reservation: %s\n", esp_err_to_name(err));
    return 0;
  }
  LOG_PRINTF("[SEQ] nvs=%lu sd=%ld reserved=%08lu initial=%d\n",
             (unsigned long)stored, sdLast, (unsigned long)next, int(first));
  return long(next);
}

static String makeCycleIdNoTime() {
  const char *primary = "/sd/seq.txt", *mirror = "/sd/seq.bak";
  long a, b, legacy;
  String prefix = deviceIdHex() + "-";
  if (prefix.length() != 13 || !ensureQueueDir("/sd/archive") ||
      !readSequence(primary, a) || !readSequence(mirror, b) ||
      !readSequence("/sd/seq.tmp", legacy)) return "";
  const long next = reserveCycleNumber(prefix, std::max(std::max(a, b), legacy),
                                       !a || a != b || legacy > a);
  if (!next) return "";
  char cid[32];
  snprintf(cid, sizeof(cid), "%s%08ld", prefix.c_str(), next);
  if (b > a) std::swap(primary, mirror);
  if (!writeSequence(mirror, next) || !writeSequence(primary, next)) return "";
  // Exclusive mkdir also protects an existing archive if both counters are stale.
  if (mkdir((String("/sd/archive/") + cid).c_str(), 0777) != 0) return "";
  return String(cid);
}

/**
 * @brief Main function for the capture sequence. Called once per wake cycle.
 * 昼夜の照明制御後に4枚撮影し、初回を破棄して最大3枚保存する。
 */
static void beginCapture() {
  LOG_PRINTLN("[STEP] Cycle Start: Capture Sequence");
  g_tCapStart = millis();          // Record start of capture
  g_cycleId = makeCycleIdNoTime(); // Generate the unique ID for this cycle
  if (!g_cycleId.length()) {
    LOG_PRINTLN("[ERR] Cannot reserve unique cycle ID; capture cancelled.");
    requestShutdownAndWait();
  }
  // Persist the ID before the first image write, including offline captures.
  if (!createMarker(queuePath(NEXT, g_cycleId).c_str())) {
    LOG_PRINTLN("[ERR] Cannot enqueue capture on SD.");
    requestShutdownAndWait();
  }
  g_tBegin = millis();             // Record start time
  g_syslogStartOff = 0; // Include boot/storage diagnostics in the first checkpoint

  const bool night = configureCaptureFlash();

  // --- Capture Loop ---
  // Takes NUM_SHOTS_TOTAL (4), saves NUM_SHOTS_SAVE (3)
  uint8_t savedCount = 0;
  bool captureOk = true;
  for (uint8_t i = 1; i <= param::NUM_SHOTS_TOTAL; ++i) {
    // Determine save index (0 for discard, 1, 2, 3 for saving)
    uint8_t saveIdx = (i == 1) ? 0 : savedCount + 1;
    bool success = shootAndSave(i, saveIdx, night); // Attempt capture/save

    // Track success only for shots meant to be saved
    if (i > 1) { // If it wasn't the discarded shot
      if (success) {
        savedCount++;
      } else {
        captureOk = false; // Mark the sequence as potentially incomplete
        LOG_PRINTF("[WARN] Failed to save shot for index %u\n", saveIdx);
        // Continue trying remaining shots
      }
    }

    // Delay between shots (except after the last one)
    if (i < param::NUM_SHOTS_TOTAL) {
      delay(param::SHOT_INTERVAL_MS);
    }
  }

  // --- Cleanup after capture ---
  digitalWrite(hw::PIN_FLASH, LOW); // Turn off flash LED

  // Explicitly power down camera interface to save power during WiFi/Upload
  esp_camera_deinit();
  powerDownCameraPins();

  // Log final status of the capture sequence
  if (captureOk && savedCount == param::NUM_SHOTS_SAVE) {
    LOG_PRINTLN("[STEP] Capture sequence completed successfully.");
  } else {
    LOG_PRINTF("[WARN] Capture sequence incomplete or failed. Saved %d out of "
               "%d required shots.\n",
               savedCount, param::NUM_SHOTS_SAVE);
    // 保存が一部成功していれば、残った画像とログを後段の転送対象にする。
  }
  g_tCapEnd = millis(); // Record end of capture
  File metadata = SD.open("/archive/" + g_cycleId + "/capture_meta.json", FILE_WRITE);
  if (metadata) {
    metadata.printf("{\"capture_uptime_ms\":%lu,\"capture_duration_ms\":%lu,\"utc_known_at_capture\":false}\n",
                    (unsigned long)g_tCapStart, (unsigned long)(g_tCapEnd-g_tCapStart));
    metadata.close();
  }
}

/***********************************************************
 * 起動処理と終了待ち
 ***********************************************************/
/**
 * @brief PICからの給電によるコールドブート後、1回の撮影・転送処理を実行する。
 * 通常は最後のrequestShutdownAndWait()から戻らず、loop()には到達しない。
 */
void setup() {
  Serial.begin(115200);
  delay(500); // Allow Serial Monitor time to connect

  // 起動ログ。Piとの同期前なのでUTCは未確定として扱う。
  LOG_PRINTLN("\n=== ESP-CAM Boot: UTC unknown until edge synchronization ===");
  g_tWake = millis();
  uint8_t mac[6];
  if (esp_read_mac(mac, ESP_MAC_WIFI_STA) == ESP_OK) {
    LOG_PRINTF("[BOOT] MAC Address: %02X:%02X:%02X:%02X:%02X:%02X\n",
               mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
  } else {
    LOG_PRINTLN("[BOOT] Wi-Fi STA MAC unavailable");
  }
  // 起動後の時刻を記録する。ESP32側ではPIR・タイマーの起動原因を判別しない。

  // --- Initialize Hardware ---
  // Pin Modes

  pinMode(hw::PIN_DONE, OUTPUT);
  digitalWrite(hw::PIN_DONE, LOW);
  // DONEは処理中LOW、照明は昼夜判定後に制御する。
  pinMode(hw::PIN_FLASH, OUTPUT); // Flash LED
  digitalWrite(hw::PIN_FLASH, LOW);
  // CDSのアナログ入力を初期化する。
  pinMode(hw::PIN_CDS, INPUT);
  analogSetAttenuation(
      ADC_11db); // CDS入力のADC減衰量を設定する。

  // SD Card Initialization
  // Power on SD module
  pinMode(hw::PIN_SD_PWR, OUTPUT);
  digitalWrite(hw::PIN_SD_PWR, HIGH);
  delay(100);

  SPI.begin(hw::SD_SCK, hw::SD_MISO, hw::SD_MOSI, hw::SD_CS);
  g_sdReady = SD.begin(hw::SD_CS); // Attempt to mount SD card
  if (!g_sdReady) {
    LOG_PRINTLN("[FAIL] SD Card Mount Failed! -> Sleeping");
    delay(3000);
    // SD初期化失敗時もPICに終了通知を出して電源遮断を待つ。
    requestShutdownAndWait();
  }
  elog::ensure();
  // Ensure /logs directory exists
  openNewDailyLogFile(); // Prepare the bounded serial log
  if (!recoverHistory()) { LOG_PRINTLN("[ERR] Cannot recover upload history."); requestShutdownAndWait(); }
  if (!prepareQueue()) { LOG_PRINTLN("[ERR] Cannot initialize pending queue."); requestShutdownAndWait(); }
  cleanupOldArchives();

  // --- Main Operations ---
  // 1. Initialize Camera
  if (!initCamera()) {
    LOG_PRINTLN("[FAIL] Camera Initialization Failed! -> Sleeping");
    delay(3000);
    requestShutdownAndWait();
  }

  // 2. ネットワーク接続より先に撮影し、最大3枚をSDへ保存する。
  beginCapture(); // 保存先：/archive/<CID>/<CID>-<番号><n|d>.jpg

  // 通信に失敗しても撮影時の診断情報が残るよう、先にログをSDへ保存する。
  saveCurrentLogChunkToSD("early");

  // 3. Wi-Fi接続後、Piを探索して未送信分を巡回再送する。
  initWiFi();
  if (WiFi.status() == WL_CONNECTED) {
    if (resolvePiHost()) { // mDNSでPiのIPアドレスを取得する。
      uploadPendingData();
    } else {
      LOG_PRINTLN("[ERR] Failed to resolve Pi host via mDNS.");
    }
  } else {
    LOG_PRINTLN("[WIFI] Not connected, skipping mDNS and uploads.");
  }

  // 4. 通信結果を保存し、SD整理後にPICへ終了通知する。
  LOG_PRINTLN("[STEP] All tasks complete. Saving logs before PIC shutdown.");
  // Save remaining logs generated during Wi-Fi and Upload phases
  saveCurrentLogChunkToSD("final");
  cleanupOldArchives();
  requestShutdownAndWait(); // 最終ログ保存・SD停止・DONE通知後、電源遮断まで待機する。
}

void loop() {
  // 想定外にsetup()から戻った場合も、ログを出してPICへ終了通知する。
  LOG_PRINTLN("[FATAL] Execution reached main loop! This should not happen. "
              "Forcing sleep.");
  delay(2000); // 診断ログ出力後の待機（点滅処理はない）。
  requestShutdownAndWait();
}
