#pragma once

// One passive FTP control session per event. Keep the receiver IP fixed.
class ImageFTP {
  WiFiClient control;
  uint32_t start, budget;
  String reply;

  uint32_t remaining() {
    uint32_t elapsed = millis() - start;
    return elapsed < budget ? budget - elapsed : 0;
  }

  int response() {
    reply = "";
    while (remaining() && reply.length() < 512) {
      if (!control.available()) {
        if (!control.connected()) break;
        delay(1);
        continue;
      }
      int c = control.read();
      if (c == '\n') {
        if (reply.length() < 4 || reply[3] != ' ') return -1;
        return reply.substring(0, 3).toInt();
      }
      if (c >= 0 && c != '\r') reply += (char)c;
    }
    return -1;
  }

  int command(const String &line) {
    if (!remaining() || line.indexOf('\r') >= 0 || line.indexOf('\n') >= 0) return -1;
    if (control.println(line) != line.length() + 2) return -1;
    return response();
  }

 public:
  bool upload(const String &id, const String &secret, uint32_t limit, uint32_t started) {
    start = started;
    budget = limit;
    if (!control.connect(receiver, 2121, 10000) || response() != 220 ||
        command("USER field") != 331 || command("PASS " + secret) != 230 ||
        command("TYPE I") != 200) return false;
    for (int i = 0; i < 3; ++i) {
      JsonObject meta = manifest["images"][i];
      File file = SD.open(paths[i], FILE_READ);
      size_t bytes = meta["bytes"].as<size_t>();
      if (!file || !bytes || file.size() != bytes || meta["index"] != i+1) return false;
      String name = device + "." + id + "." + String(i+1) + "." + String(bytes) +
                    "." + meta["sha256"].as<String>() + ".jpg";
      if (command("EPSV") != 229) return false;
      int pos = reply.indexOf("(|||");
      if (pos < 0) return false;
      long port = reply.substring(pos+4).toInt();
      WiFiClient data;
      if (port < 1 || port > 65535 || !remaining() ||
          !data.connect(receiver, port, min(remaining(), (uint32_t)10000))) return false;
      int code = command("STOR " + name);
      if (code != 125 && code != 150) return false;
      while (bytes) {
        if (!remaining()) return false;
        size_t count = file.read(payload, min(bytes, sizeof(payload)));
        if (!count || count > sizeof(payload) || data.write(payload, count) != count) return false;
        bytes -= count;
      }
      file.close();
      data.stop();
      if (response() != 226 || command("SIZE " + name) != 213 ||
          reply.substring(4).toInt() != meta["bytes"].as<int>()) return false;
    }
    control.stop();
    return millis() - start <= budget;
  }
};
