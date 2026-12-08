using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Linq;
using System.Security.Principal;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace ServerTray
{
    internal sealed class Tray : ApplicationContext
    {
        private readonly NotifyIcon icon;
        
        private readonly ContextMenuStrip menu;
        private readonly Control dispatcher = new Control();
        private readonly System.Windows.Forms.Timer refresh = new System.Windows.Forms.Timer();
        private readonly List<Entry> entries = new List<Entry>();
        private bool busy;
        private bool closing;

        private sealed class Entry
        {
            public Server Server;
            public ToolStripMenuItem Menu;
            public ToolStripMenuItem Status;
            public ToolStripMenuItem Start;
            public ToolStripMenuItem Stop;
            public ToolStripMenuItem Auto;
        }

        public Tray(Server[] servers)
        {
            dispatcher.CreateControl();
            SynchronizationContext.SetSynchronizationContext(new WindowsFormsSynchronizationContext());

            menu = new ContextMenuStrip();
            foreach (Server server in servers) AddEntry(server);
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("서버 설정…", null, (s, e) => OpenSettings());
            menu.Items.Add("상태 새로 고침", null, (s, e) => ReadStatus());
            menu.Items.Add("트레이 닫기", null, (s, e) => { if (!busy) ExitThread(); });

            icon = new NotifyIcon { Icon = new Icon(typeof(Program).Assembly.GetManifestResourceStream("ServerTray.ico")), Text = "서버 관리", ContextMenuStrip = menu, Visible = true };
            icon.MouseClick += (s, e) => { if (e.Button == MouseButtons.Left) menu.Show(Cursor.Position); };
            refresh.Interval = 12000;
            refresh.Tick += (s, e) => ReadStatus();
            refresh.Start();
        }

        private void AddEntry(Server server)
        {
            var entry = new Entry { Server = server, Menu = new ToolStripMenuItem(server.Name),
                Status = new ToolStripMenuItem("상태 확인 중") { Enabled = false },
                Start = new ToolStripMenuItem("켜기"), Stop = new ToolStripMenuItem("끄기"),
                Auto = new ToolStripMenuItem("로그인 시 자동 실행") };
            entry.Start.Click += (s, e) => Work(entry.Server, entry.Server.Start, "서버가 켜졌습니다.");
            entry.Stop.Click += (s, e) => Work(entry.Server, entry.Server.Stop, "서버가 꺼졌습니다.");
            entry.Auto.Click += (s, e) => Work(entry.Server, () =>
                {
                    var previous = entry.Server.AutoStart;
                    entry.Server.AutoStart = !previous;
                    try { Settings.Save(entries.Select(item => item.Server)); }
                    catch { entry.Server.AutoStart = previous; throw; }
                }, "자동 실행 설정을 저장했습니다.");
            entry.Menu.DropDownItems.AddRange(new ToolStripItem[] {
                entry.Status, new ToolStripSeparator(), entry.Start, entry.Stop, entry.Auto });
            menu.Items.Insert(entries.Count, entry.Menu);
            entries.Add(entry);
        }

        private void OpenSettings()
        {
            if (busy || closing) return;
            busy = true;
            refresh.Stop();
            try
            {
                using (var settings = new SettingsWindow(entries.Select(entry => entry.Server).ToArray()))
                    settings.ShowDialog();
                foreach (var entry in entries) { menu.Items.Remove(entry.Menu); entry.Menu.Dispose(); }
                entries.Clear();
                foreach (var server in Settings.Read()) AddEntry(server);
            }
            catch (Exception error)
            {
                MessageBox.Show(error.Message, "서버 설정", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            finally { busy = false; refresh.Start(); }
            ReadStatus();
        }

        public async void StartAutomaticServers()
        {
            if (closing) return;
            refresh.Stop();
            busy = true;
            foreach (var entry in entries)
            {
                if (!entry.Server.AutoStart) continue;
                try { await Task.Run(() => entry.Server.Start()); }
                catch (Exception error)
                {
                    if (!closing) icon.ShowBalloonTip(6000, entry.Server.Name, error.Message, ToolTipIcon.Error);
                }
                if (closing) return;
            }
            busy = false;
            refresh.Start();
            ReadStatus();
        }

        public async void ReadStatus()
        {
            if (busy || closing) return;
            busy = true;
            try { await UpdateMenu(); }
            finally { busy = false; }
        }

        private async void Work(Server server, Action operation, string success)
        {
            if (busy || closing) return;
            busy = true;
            refresh.Stop();
            foreach (var entry in entries) entry.Menu.Enabled = false;
            icon.Text = server.Name + " 처리 중";
            try
            {
                await Task.Run(operation);
                if (!closing) icon.ShowBalloonTip(3500, server.Name, success, ToolTipIcon.Info);
            }
            catch (Exception error)
            {
                if (!closing) icon.ShowBalloonTip(6500, server.Name, error.Message, ToolTipIcon.Error);
            }
            try
            {
                if (!closing) await UpdateMenu();
            }
            finally
            {
                if (!closing) refresh.Start();
                busy = false;
            }
        }

        private async Task UpdateMenu()
        {
            foreach (var entry in entries)
            {
                string status = await Task.Run<string>(() => entry.Server.Status());
                if (closing) return;
                entry.Menu.Text = entry.Server.Name + " (" + status + ")";
                entry.Status.Text = entry.Server.Port + " 포트 · " + status;
                entry.Start.Enabled = status == "꺼짐";
                entry.Stop.Enabled = status == "실행 중" || status == "응답 확인 필요";
                entry.Auto.Checked = entry.Server.AutoStart;
                entry.Menu.Enabled = true;
            }
            if (!closing) icon.Text = "서버 관리 (" + entries.Count + "대)";
        }

        protected override void ExitThreadCore()
        {
            closing = true;
            refresh.Dispose();
            icon.Visible = false;
            var image = icon.Icon;
            icon.Dispose();
            image.Dispose();
            menu.Dispose();
            dispatcher.Dispose();
            base.ExitThreadCore();
        }
    }

    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            try
            {
                var servers = Settings.Read();
                if (servers == null) throw new InvalidOperationException("서버 설정을 읽지 못했습니다.");
                if (args.Length == 2 && args[0] == "--status")
                {
                    var lines = new List<string>();
                    foreach (var server in servers)
                        lines.Add(server.Name + ": " + server.Status() +
                            ", 자동 실행 " + (server.AutoStart ? "켜짐" : "꺼짐"));
                    File.WriteAllLines(args[1], lines.ToArray(), Encoding.UTF8);
                    return 0;
                }
                if (args.Length == 2 && args[0] == "--serve")
                    return HiddenServer.Run(servers.Single(server => server.Id == args[1]));
                if (args.Length == 3 && args[0] == "--control")
                {
                    var server = servers.Single(item => item.Id == args[2]);
                    if (args[1] == "start") server.Start();
                    else if (args[1] == "stop") server.Stop();
                    else throw new ArgumentException("Unknown control action.");
                    return 0;
                }
                bool created;
                using (var single = new Mutex(true, "Local\\STvision.ServerTray", out created))
                {
                    if (!created) return 0;
                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);
                    var tray = new Tray(servers);
                    if (args.Length == 1 && args[0] == "--autostart")
                    {
                        var startup = new System.Windows.Forms.Timer { Interval = 100 };
                        startup.Tick += (sender, e) => { startup.Dispose(); tray.StartAutomaticServers(); };
                        startup.Start();
                    }
                    else tray.ReadStatus();
                    Application.Run(tray);
                }
                return 0;
            }
            catch (Exception error)
            {
                if (args.Length == 2 && args[0] == "--status") File.WriteAllText(args[1], error.ToString(), Encoding.UTF8);
                else if (args.Length > 0 && (args[0] == "--serve" || args[0] == "--control"))
                    File.AppendAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "launch-errors.log"),
                        DateTime.Now.ToString("s") + " " + string.Join(" ",args) + " " + error.Message + Environment.NewLine, Encoding.UTF8);
                else MessageBox.Show(error.Message, "서버 관리", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }
    }
}





