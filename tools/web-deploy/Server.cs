using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

namespace ServerTray
{
    public sealed class Server
    {
        public string Id { get; set; }
        public string Name { get; set; }
        public string Kind { get; set; }
        public string WebRoot { get; set; }
        public string ServerRoot { get; set; }
        public int Port { get; set; }
        public bool AutoStart { get; set; }
        public bool NetworkAccess { get; set; }
        public string Executable { get; set; }
        public string BasePath { get; set; }
        public string Instance { get; set; }
        public string DataRoot { get; set; }
        public static string ManagerPath { get { return typeof(Server).Assembly.Location; } }
        public static string ManagerRoot { get { return Path.GetDirectoryName(ManagerPath); } }
        public const string Python = @"C:\Program Files\Python310\python.exe";

        public bool Healthy()
        {
            try
            {
                var path = Kind == "static" ? "/" : (BasePath ?? "") + "/api/health";
                using (var response = Request(path).GetResponse())
                {
                    if (Kind == "static") return true;
                    using (var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
                    {
                        var data = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(reader.ReadToEnd());
                        var key = Kind == "hanja" ? "classroom" : "instance";
                        object value, ok;
                        return data != null && data.TryGetValue("ok", out ok) && Object.Equals(ok, true)
                            && data.TryGetValue(key, out value) && Object.Equals(value, Instance);
                    }
                }
            }
            catch (Exception error)
            {
                if (error is WebException || error is IOException || error is ArgumentException ||
                    error is InvalidOperationException) return false;
                throw;
            }
        }

        private HttpWebRequest Request(string path)
        {
            var request = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:" + Port + path);
            request.Proxy = null;
            request.AllowAutoRedirect = false;
            request.Timeout = 1500;
            request.ReadWriteTimeout = 1500;
            return request;
        }

        private bool PortInUse()
        {
            try
            {
                using (var client = new TcpClient()) client.Connect(IPAddress.Loopback, Port);
                return true;
            }
            catch (SocketException) { return false; }
        }

        public string Status()
        {
            if (HiddenServer.IsRunning(this)) return Healthy() ? "실행 중" : "응답 확인 필요";
            return PortInUse() ? "포트 사용 중" : "꺼짐";
        }

        public void Start()
        {
            if (HiddenServer.IsRunning(this))
            {
                if (Healthy()) return;
                throw new InvalidOperationException("서버가 응답하지 않습니다. 종료한 뒤 다시 켜 주세요.");
            }
            if (PortInUse()) throw new InvalidOperationException(Port + " 포트가 이미 사용 중입니다.");
            Settings.Validate(this);
            var start = new ProcessStartInfo(ManagerPath, "--serve " + Id)
            {
                WorkingDirectory = ManagerRoot, UseShellExecute = false, CreateNoWindow = true
            };
            using (var worker = Process.Start(start))
            {
                for (int i = 0; i < 60; i++)
                {
                    if (worker.HasExited) break;
                    if (HiddenServer.IsRunning(this) && Healthy()) return;
                    Thread.Sleep(250);
                }
                HiddenServer.RequestStop(this);
            }
            throw new InvalidOperationException("서버를 시작하지 못했습니다. logs 폴더의 로그를 확인해 주세요.");
        }

        public void Stop()
        {
            if (!HiddenServer.IsRunning(this)) return;
            if (Kind == "seupjak")
            {
                try
                {
                    var runtime = Path.Combine(DataRoot, "runtime-" + Instance + ".json");
                    var info = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(runtime));
                    var request = Request((BasePath ?? "") + "/api/_control/stop");
                    request.Method = "POST";
                    request.ContentLength = 0;
                    request.Headers["X-EPUB-Control"] = (string)info["stop_token"];
                    using (request.GetResponse()) { }
                    for (int i = 0; i < 30 && HiddenServer.IsRunning(this); i++) Thread.Sleep(200);
                }
                catch (Exception error)
                {
                    if (!(error is WebException || error is IOException || error is ArgumentException ||
                        error is KeyNotFoundException || error is InvalidOperationException)) throw;
                }
            }
            HiddenServer.RequestStop(this);
            for (int i = 0; i < 60; i++)
            {
                if (!HiddenServer.IsRunning(this) && !PortInUse()) return;
                Thread.Sleep(200);
            }
            throw new InvalidOperationException("서버 종료를 확인하지 못했습니다.");
        }

        // Quote Windows arguments without invoking a shell.
        private static string Quote(string value)
        {
            return "\"" + System.Text.RegularExpressions.Regex.Replace(value, @"(\\*)(""|$)", match =>
                match.Groups[1].Value + match.Groups[1].Value + (match.Groups[2].Length != 0 ? "\\\"" : "")) + "\"";
        }

        public ProcessStartInfo Child()
        {
            string host = NetworkAccess ? "0.0.0.0" : "127.0.0.1";
            var start = new ProcessStartInfo
            {
                FileName = (Kind == "hanja" || Kind == "suno") ? Executable : Python,
                WorkingDirectory = ServerRoot, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true
            };
            if (Kind == "hanja")
            {
                start.Arguments = "--import tsx " + Quote(Path.Combine(ManagerRoot, "HanjaServer.mjs"));
                start.EnvironmentVariables["TRAY_SERVER_ROOT"] = ServerRoot;
                start.EnvironmentVariables["TRAY_WEB_ROOT"] = WebRoot;
                start.EnvironmentVariables["TRAY_HOST"] = host;
                start.EnvironmentVariables["TRAY_PORT"] = Port.ToString();
                start.EnvironmentVariables["HANJA_DATA_DIR"] = DataRoot;
            }
            else if (Kind == "suno")
            {
                start.Arguments = "-X utf8 -u -m webstudio.server";
                start.EnvironmentVariables["TRAY_HOST"] = host;
                start.EnvironmentVariables["TRAY_PORT"] = Port.ToString();
                start.EnvironmentVariables["TRAY_INSTANCE"] = Instance;
                start.EnvironmentVariables["SUNO_DATA_DIR"] = DataRoot;
                start.EnvironmentVariables["SUNO_MODEL_DIR"] = Path.Combine(ServerRoot, "models");
                start.EnvironmentVariables["SUNO_LEGACY_LIBRARY"] = Environment.GetEnvironmentVariable("SUNO_LEGACY_LIBRARY") ?? Path.Combine(ServerRoot, "Library");
            }
            else
            {
                var script = Path.Combine(ManagerRoot, Kind == "seupjak" ? "SeupjakServer.py" : "StaticServer.py");
                start.Arguments = "-X utf8 -u " + Quote(script) + " ";
                if (Kind == "seupjak")
                {
                    start.Arguments += Quote(ServerRoot) + " " + Quote(WebRoot);
                    start.EnvironmentVariables["EPUB_CONFIG"] = Path.Combine(ServerRoot, "config.json");
                    start.EnvironmentVariables["EPUB_DATA_DIR"] = DataRoot;
                    start.EnvironmentVariables["TRAY_INSTANCE"] = Instance;
                    start.EnvironmentVariables["EPUB_HOST"] = host;
                    start.EnvironmentVariables["EPUB_PORT"] = Port.ToString();
                    start.EnvironmentVariables["EPUB_BASE_PATH"] = BasePath ?? "";
                }
                else start.Arguments += Quote(WebRoot) + " " + host + " " + Port;
            }
            return start;
        }
    }

    internal static class Settings
    {
        private static readonly object Gate = new object();
        private static readonly string FileName = Path.Combine(Server.ManagerRoot, "servers.json");

        public static Server[] Read()
        {
            return new JavaScriptSerializer().Deserialize<Server[]>(File.ReadAllText(FileName, Encoding.UTF8));
        }

        public static void Validate(Server server)
        {
            if (!System.Text.RegularExpressions.Regex.IsMatch(server.Id ?? "", "^[a-z0-9-]+$") ||
                String.IsNullOrWhiteSpace(server.Name) || server.Name.Length > 60 || server.Port < 1 || server.Port > 65535 ||
                !Path.IsPathRooted(server.WebRoot ?? "") || !Path.IsPathRooted(server.ServerRoot ?? "") ||
                !Directory.Exists(server.WebRoot) || !Directory.Exists(server.ServerRoot))
                throw new InvalidOperationException("이름, 웹 폴더, 서버 폴더와 포트를 확인해 주세요.");
            if (server.Kind != "static" && server.Kind != "hanja" && server.Kind != "seupjak" && server.Kind != "suno")
                throw new InvalidOperationException("지원하지 않는 서버 종류입니다.");
            if (server.Kind != "seupjak" && !File.Exists(Path.Combine(server.WebRoot, "index.html")))
                throw new InvalidOperationException("웹 폴더에 index.html이 있어야 합니다.");
            if (server.Kind == "seupjak" && (!File.Exists(Path.Combine(server.WebRoot, "library.html")) ||
                !File.Exists(Path.Combine(server.ServerRoot, "server.py"))))
                throw new InvalidOperationException("습작 웹 폴더와 서버 폴더를 확인해 주세요.");
            if (server.Kind == "suno" && (!File.Exists(server.Executable) ||
                !File.Exists(Path.Combine(server.ServerRoot, "webstudio", "server.py"))))
                throw new InvalidOperationException("hoon's music studio 서버와 Python 실행 파일을 확인해 주세요.");
            if (server.Kind == "hanja" && (!File.Exists(server.Executable) ||
                !File.Exists(Path.Combine(server.ServerRoot, "server", "http.ts"))))
                throw new InvalidOperationException("한자 서버 폴더와 Node 실행 파일을 확인해 주세요.");
        }

        public static void Save(IEnumerable<Server> servers)
        {
            var items = servers.ToArray();
            if (items.Select(item => item.Port).Distinct().Count() != items.Length ||
                items.Select(item => item.Id).Distinct().Count() != items.Length)
                throw new InvalidOperationException("같은 서버 또는 포트가 이미 등록되어 있습니다.");
            lock (Gate)
            {
                var pending = FileName + ".next";
                File.WriteAllText(pending, new JavaScriptSerializer().Serialize(items), new UTF8Encoding(false));
                if (File.Exists(FileName)) File.Replace(pending, FileName, FileName + ".previous");
                else File.Move(pending, FileName);
            }
        }
    }
}
