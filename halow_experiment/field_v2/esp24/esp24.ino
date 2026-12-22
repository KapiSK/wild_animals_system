// XIAO ESP32-S3 Sense. Serial commands: bench 1, pilot 10, field 300, edge 250.
#include <WiFi.h>
#include <lwip/sockets.h>
#include <ping/ping_sock.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <SPI.h>
#include <SD.h>

IPAddress receiver;
String ssid, password, device, point;
JsonDocument manifest;
const char *paths[] = {"/day.jpg", "/night.jpg", "/vegetation.jpg"};
uint8_t payload[4096];
bool ready = false;
String ftpPassword;
#include "ftp_upload.h"

bool record(String id, String phase, String status, String value = "") {
  String row = id + "," + phase + "," + status + "," + millis() + ",";
  if (WiFi.status() == WL_CONNECTED) row += String(WiFi.RSSI());
  row += "," + value;
  Serial.println(row);
  File f = SD.open("/esp24.csv", FILE_APPEND);
  if (!f) return false;
  if (!f.size()) f.println("id,phase,status,uptime_ms,esp_rssi_dbm,value");
  bool ok = f.println(row) >= row.length();
  f.close();
  return ok;
}

// Keep SD writes outside the IDF ping task. A fresh session owns its buffers
// until the completion semaphore is returned to the main loop.
struct PingResults {
  SemaphoreHandle_t done;
  uint32_t sent, received, times[30], valid;
};

bool pingTest() {
  static PingResults result;
  result = {};
  result.done = xSemaphoreCreateBinary();
  if (!result.done) return false;
  esp_ping_config_t cfg = ESP_PING_DEFAULT_CONFIG();
  cfg.count = 30;
  cfg.interval_ms = 1000;
  cfg.timeout_ms = 1000;
  cfg.data_size = 56;
  ipaddr_aton(receiver.toString().c_str(), &cfg.target_addr);
  esp_ping_callbacks_t cb = {};
  cb.on_ping_success = [](esp_ping_handle_t h, void *) {
    uint32_t ms;
    if (result.valid < 30 && esp_ping_get_profile(h, ESP_PING_PROF_TIMEGAP, &ms, sizeof(ms)) == ESP_OK)
      result.times[result.valid++] = ms;
  };
  cb.on_ping_end = [](esp_ping_handle_t h, void *) {
    esp_ping_get_profile(h, ESP_PING_PROF_REQUEST, &result.sent, sizeof(result.sent));
    esp_ping_get_profile(h, ESP_PING_PROF_REPLY, &result.received, sizeof(result.received));
    xSemaphoreGive(result.done);
  };
  esp_ping_handle_t session = nullptr;
  bool completed = false;
  if (esp_ping_new_session(&cfg, &cb, &session) == ESP_OK) {
    if (esp_ping_start(session) == ESP_OK) {
      completed = xSemaphoreTake(result.done, pdMS_TO_TICKS(75000)) == pdTRUE;
      if (!completed) {
        esp_ping_stop(session);
        if (xSemaphoreTake(result.done, pdMS_TO_TICKS(5000)) != pdTRUE) {
          ready = false; // Do not reuse callback storage until a manual restart.
          Serial.println("Ping task stalled. Reset ESP.");
          return false;
        }
      }
    }
    esp_ping_delete_session(session);
  }
  vSemaphoreDelete(result.done);
  if (!completed || result.sent == 0 || result.received > result.sent) return false;
  for (uint32_t i=0; i<result.valid; ++i)
    if (!record(point,"ping_ms","reply",String(result.times[i]))) return false;
  return record(point,"ping_sent","ok",String(result.sent)) &&
         record(point,"ping_recv","ok",String(result.received));
}

bool tcpTest(String id) {
  WiFiClient sock;
  if (!sock.connect(receiver, 5202, 10000)) return false;
  sock.println(id);
  sock.setTimeout(5000);
  if (sock.readStringUntil('\n') != "GO") return false;
  uint32_t start = millis();
  while (millis() - start < 60000) {
    if (!sock.write(payload, sizeof(payload))) return false;
  }
  if (shutdown(sock.fd(), SHUT_WR) != 0) return false;
  sock.setTimeout(15000);
  String reply = sock.readStringUntil('\n');
  if (!reply.startsWith("OK ")) return false;
  return record(id, "tcp_Mbps", "ok", reply.substring(3));
}

bool images(String id, uint32_t budget, uint32_t start) {
  if (ftpPassword.length()) {
    ImageFTP ftp;
    return ftp.upload(id, ftpPassword, budget, start);
  }
  WiFiClient sock;
  HTTPClient http;
  http.setReuse(true);
  for (int i = 0; i < 4; i++) {
    uint32_t elapsed = millis() - start;
    if (elapsed >= budget) return false;
    uint32_t left = budget - elapsed;
    String url = "http://" + receiver.toString() + ":8081" + (i == 3 ? "/complete" : "/upload");
    if (!http.begin(sock, url)) return false;
    http.setConnectTimeout(min(left, (uint32_t)10000));
    http.setTimeout(min(left, (uint32_t)60000));
    http.addHeader("X-Device-Id", device);
    http.addHeader("X-Cycle-Id", id);
    int rc;
    if (i < 3) {
      JsonObject meta = manifest["images"][i];
      File file = SD.open(paths[i], FILE_READ);
      if (!file || file.size() != meta["bytes"].as<size_t>()) return false;
      http.addHeader("Content-Type", "image/jpeg");
      http.addHeader("X-Img-Index", String(i+1));
      http.addHeader("X-Content-SHA256", meta["sha256"].as<String>());
      rc = http.sendRequest("POST", &file, file.size());
      file.close();
    } else {
      String body;
      serializeJson(manifest, body);
      http.addHeader("Content-Type", "application/json");
      rc = http.POST(body);
    }
    if (rc != 200) { Serial.printf("HTTP %d\n", rc); return false; }
    JsonDocument ack;
    if (deserializeJson(ack, http.getString()) || ack["device_id"] != device ||
        ack["cycle_id"] != id) return false;
    if (i < 3) {
      JsonObject meta = manifest["images"][i];
      if (ack["index"] != i+1 || ack["bytes"] != meta["bytes"] ||
          ack["sha256"] != meta["sha256"]) return false;
    } else if (ack["complete"] != true || ack["received_indices"].size() != 3) return false;
    http.end();
  }
  return millis() - start <= budget;
}

void measure(String mode, int metres) {
  point = device + "_v2_" + mode + "_" + metres + "m_" + String(esp_random(), HEX);
  if (!record(point, "point", "start", ftpPassword.length() ? "ftp" : "http")) { Serial.println("SD log error"); return; }
  WiFi.disconnect();
  delay(200);
  WiFi.begin(ssid.c_str(), password.c_str());
  uint32_t t = millis();
  while (WiFi.status() != WL_CONNECTED && millis()-t < 20000) delay(100);
  if (WiFi.status() != WL_CONNECTED) { record(point,"point","no_link"); return; }
  Serial.println(WiFi.localIP());
  Serial.println(WiFi.BSSIDstr());
  if (WiFi.channel() > 14) { record(point,"point","wrong_band"); return; }
  for (int n=0; n<10; n++) {
    if (!record(point, "rssi", WiFi.status()==WL_CONNECTED ? "ok" : "lost")) return;
    delay(1000);
  }
  if (mode != "edge" && !pingTest()) {
    if (!record(point,"ping","failed") || !ready) return;
  }
  int tcp = mode=="edge" ? 0 : mode=="bench" ? 1 : 3;
  int events = mode=="bench" || mode=="edge" ? 1 : mode=="pilot" ? 3 : 10;
  for (int n=1; n<=tcp; n++) {
    String id = point + "_t" + n;
    if (!record(id,"tcp_Mbps","start")) return;
    if (!tcpTest(id)) record(id,"tcp_Mbps","failed");
    delay(1000);
  }
  for (int n=1; n<=events; n++) {
    String id = point + "_i" + n;
    if (!record(id,"image_ms","start")) return;
    uint32_t start = millis();
    bool ok = images(id, mode=="edge" ? 180000 : 120000, start);
    uint32_t elapsed = millis()-start;
    if (!record(id,"image_ms",ok ? "ack" : "failed",String(elapsed))) return;
    if (n < events && elapsed < 5000) delay(5000-elapsed);
  }
  record(point,"point","finished");
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  // Existing KD board uses GPIO44 to power the SD slot. Enable only on that board.
#ifdef KD_SD_POWER
  pinMode(44,OUTPUT);
  digitalWrite(44,HIGH);
  delay(200);
#endif
  SPI.begin(7,8,9,21);
  if (!SD.begin(21)) { Serial.println("SD error"); return; }
  File cfg = SD.open("/wifi.json");
  JsonDocument settings;
  if (!cfg || deserializeJson(settings,cfg)) { Serial.println("wifi.json error"); return; }
  ssid = settings["ssid"].as<String>();
  password = settings["password"].as<String>();
  if (!settings["ftp_password"].isNull()) {
    ftpPassword = settings["ftp_password"] | "";
    if (ftpPassword.length() < 12 || ftpPassword.length() > 96) {
      Serial.println("ftp_password error");
      return;
    }
  }
  Serial.println(ftpPassword.length() ? "Images: FTP" : "Images: HTTP");
  if (!settings["ssid"].is<const char*>() || !settings["password"].is<const char*>() ||
      !receiver.fromString(settings["receiver"] | "")) { Serial.println("settings error"); return; }
  File f = SD.open("/images.json");
  if (!f || deserializeJson(manifest,f) || manifest["images"].size()!=3) {
    Serial.println("images.json error"); return;
  }
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  device = "esp24_" + String((uint32_t)ESP.getEfuseMac(), HEX);
  ready = true;
  Serial.println("Ready: bench 1 / pilot 10 / field 300 / edge 250");
}

void loop() {
  if (!ready || !Serial.available()) { delay(50); return; }
  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  char mode[10], extra;
  int metres;
  if (sscanf(cmd.c_str(), "%9s %d %c", mode, &metres, &extra)==2 &&
      metres>=1 && metres<=1000 && (String(mode)=="bench" || String(mode)=="pilot" ||
      String(mode)=="field" || String(mode)=="edge")) measure(mode,metres);
  else Serial.println("Example: field 10");
}
