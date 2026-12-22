using System;
using System.Diagnostics;
using System.IO.Ports;
using System.Text.RegularExpressions;
using System.Threading;

class FieldTest
{
    static string Ask(string prompt, string pattern)
    {
        while (true)
        {
            Console.Write(prompt + " > ");
            string value = Console.ReadLine();
            if (value == null) throw new OperationCanceledException();
            value = value.Trim().ToLowerInvariant();
            if (Regex.IsMatch(value, "^(" + pattern + ")$")) return value;
            Console.WriteLine("入力値を確認してください。");
        }
    }

    static void MeasureEsp(string mode, string metres, bool preview)
    {
        Console.WriteLine("接続中のポート  " + String.Join(", ", SerialPort.GetPortNames()));
        string name = Ask("ESPのUSBポート（例 COM6）", "com[1-9][0-9]*").ToUpperInvariant();
        string command = mode + " " + metres;
        Console.WriteLine(name + "  " + command);
        if (preview) return;
        using (var port = new SerialPort(name, 115200))
        {
            port.DtrEnable = true;
            port.ReadTimeout = 1000;
            port.WriteTimeout = 3000;
            port.Open();
            Thread.Sleep(3000);
            port.DiscardInBuffer();
            port.WriteLine(command);
            var clock = Stopwatch.StartNew();
            string point = null;
            int acks = 0;
            while (clock.Elapsed.TotalSeconds < (point == null ? 15 : 3000))
            {
                string line;
                try { line = port.ReadLine().Trim(); }
                catch (TimeoutException) { continue; }
                Console.WriteLine(line);
                var start = Regex.Match(line, @"^(esp24_\w+_v2_" + mode + "_" + metres + @"m_[a-f0-9]+),point,start,");
                if (start.Success)
                {
                    point = start.Groups[1].Value;
                    if (!line.EndsWith(",ftp")) Console.WriteLine("FTP設定を確認してください。この測定はFTP未確認です。");
                }
                if (point == null || !line.StartsWith(point)) continue;
                if (line.Contains(",image_ms,ack,")) acks++;
                if (line.Contains(",point,finished,"))
                {
                    Console.WriteLine("測定終了。画像3枚の完了応答を受けた回数 " + acks);
                    return;
                }
                if (line.Contains(",point,no_link,") || line.Contains(",point,wrong_band,"))
                    throw new Exception("ESPのWi-Fi接続を確認してください。");
            }
            throw new Exception("完了を確認できません。再実行前にESPの動作とSDログを確認してください。");
        }
    }

    static void MeasurePi(string key, string mode, string metres, bool preview)
    {
        string host = key == "s" ? "halow-s" : "ec-test";
        string python = key == "s" ? "python3" : "./field-python";
        string addr = Ask(host + " の管理IP（空欄なら " + host + ".local）", "([a-z0-9][a-z0-9.-]*)?");
        if (addr.Length == 0) addr = host + ".local";
        string command = "test $(hostname -s) = " + host + " && cd ~/halow_experiment && " +
            python + " -u field_v2/field.py --profiles field_v2/profiles.lab.yaml " +
            mode + " " + key + " " + metres + " --ftp";
        Console.WriteLine(addr + "  " + command);
        if (preview) return;
        var info = new ProcessStartInfo("ssh.exe", "-o ConnectTimeout=8 slab@" + addr + " \"" + command + "\"");
        info.UseShellExecute = false;
        using (var ssh = Process.Start(info))
        {
            ssh.WaitForExit();
            if (ssh.ExitCode != 0) throw new Exception("接続または測定に失敗しました。終了コード " + ssh.ExitCode);
        }
    }

    static void Main(string[] args)
    {
        bool preview = args.Length == 1 && args[0] == "--preview";
        if (args.Length > 0 && !preview) return;
        Console.WriteLine(preview ? "操作確認モード" : "現地測定  300 KB × 3枚");
        while (true)
        {
            try
            {
                string key = Ask("s = silex / b = BeatCraft / esp = ESP32 / q = 終了", "s|b|esp|q");
                if (key == "q") return;
                string mode = Ask("bench = 動作確認 / pilot = 予備 / field = 本測定 / edge = 限界", "bench|pilot|field|edge");
                string metres = Ask("距離（1～1000 m）", "[1-9][0-9]{0,2}|1000");
                if (key == "esp") MeasureEsp(mode, metres, preview);
                else MeasurePi(key, mode, metres, preview);
            }
            catch (OperationCanceledException) { return; }
            catch (Exception e) { Console.WriteLine(e.Message); }
        }
    }
}
