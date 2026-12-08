using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace ServerTray
{
    internal sealed class SettingsWindow : Form
    {
        private Server[] servers;
        private readonly ListBox list = new ListBox { Dock = DockStyle.Fill };
        private readonly TextBox name = new TextBox { Dock = DockStyle.Fill, MaxLength = 60 };
        private readonly TextBox web = new TextBox { Dock = DockStyle.Fill };
        private readonly TextBox source = new TextBox { Dock = DockStyle.Fill };
        private readonly NumericUpDown port = new NumericUpDown { Minimum = 1, Maximum = 65535, Value = 8080, Dock = DockStyle.Fill };
        private readonly CheckBox auto = new CheckBox { Text = "로그인 시 자동 실행", AutoSize = true };
        private readonly CheckBox network = new CheckBox { Text = "다른 기기에서 접속 허용", AutoSize = true };
        private readonly ComboBox kind = new ComboBox { Dock = DockStyle.Fill, DropDownStyle = ComboBoxStyle.DropDownList };
        private readonly Button remove = new Button { Text = "등록 삭제", AutoSize = true };
        private Server selected;

        public SettingsWindow(Server[] current)
        {
            servers = current;
            Text = "서버 관리 설정";
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(730, 390);
            ClientSize = new Size(800, 365);
            AutoScaleMode = AutoScaleMode.Dpi;
            Font = SystemFonts.MessageBoxFont;
            var grid = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(12), ColumnCount = 2 };
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 180));
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            grid.Controls.Add(list, 0, 0);
            list.SelectedIndexChanged += (s, e) => LoadServer(list.SelectedItem as Server);

            var fields = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(16, 0, 0, 0), ColumnCount = 3 };
            fields.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 95));
            fields.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            fields.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 80));
            Field(fields, 0, "서버 이름", name, false);
            Field(fields, 1, "웹 위치", web, true);
            Field(fields, 2, "서버 위치", source, true);
            Field(fields, 3, "포트", port, false);
            kind.Items.AddRange(new object[] { "웹 폴더", "한자", "습작", "hoon's music studio" });
            Field(fields, 4, "종류", kind, false);
            kind.SelectedIndexChanged += (s, e) =>
            {
                if (selected != null || kind.SelectedIndex < 1) return;
                var preset = Preset(kind.SelectedIndex);
                if (String.IsNullOrWhiteSpace(name.Text)) name.Text = preset.Name;
                if (String.IsNullOrWhiteSpace(web.Text)) web.Text = preset.WebRoot;
                if (String.IsNullOrWhiteSpace(source.Text)) source.Text = preset.ServerRoot;
                port.Value = preset.Port;
            };
            fields.Controls.Add(auto, 1, 5);
            fields.Controls.Add(network, 1, 6);
            var hint = new Label { Text = "새 서버의 웹 위치는 index.html이 있는 폴더입니다. 서버 위치는 실행 시 사용할 폴더입니다.",
                Dock = DockStyle.Fill };
            fields.Controls.Add(hint, 1, 7);
            fields.SetColumnSpan(hint, 2);
            var buttons = new FlowLayoutPanel { Dock = DockStyle.Fill, AutoSize = true };
            var add = new Button { Text = "새 서버", AutoSize = true };
            var save = new Button { Text = "저장", AutoSize = true };
            var close = new Button { Text = "닫기", AutoSize = true, DialogResult = DialogResult.OK };
            add.Click += (s, e) => { list.ClearSelected(); LoadServer(null); name.Focus(); };
            save.Click += (s, e) => SaveServer();
            remove.Click += (s, e) => RemoveServer();
            buttons.Controls.AddRange(new Control[] { add, save, remove, close });
            fields.Controls.Add(buttons, 0, 8);
            fields.SetColumnSpan(buttons, 3);
            grid.Controls.Add(fields, 1, 0);
            Controls.Add(grid);
            CancelButton = close;
            RefreshList(servers.FirstOrDefault());
        }

        private void Field(TableLayoutPanel panel, int row, string title, Control field, bool browse)
        {
            panel.RowStyles.Add(new RowStyle(SizeType.Absolute, 34));
            panel.Controls.Add(new Label { Text = title, AutoSize = true, Anchor = AnchorStyles.Left }, 0, row);
            panel.Controls.Add(field, 1, row);
            if (!browse) return;
            var path = (TextBox)field;
            var button = new Button { Text = "찾아보기", AutoSize = true };
            button.Click += (s, e) =>
            {
                using (var picker = new FolderBrowserDialog { SelectedPath = path.Text, ShowNewFolderButton = false })
                    if (picker.ShowDialog(this) == DialogResult.OK) path.Text = picker.SelectedPath;
            };
            panel.Controls.Add(button, 2, row);
        }

        private void RefreshList(Server active)
        {
            list.DataSource = null;
            list.DataSource = servers;
            list.DisplayMember = "Name";
            list.SelectedItem = active;
            LoadServer(active);
        }

        private void LoadServer(Server server)
        {
            selected = server;
            name.Text = server == null ? "" : server.Name;
            web.Text = server == null ? "" : server.WebRoot;
            source.Text = server == null ? "" : server.ServerRoot;
            port.Value = server == null ? 8080 : server.Port;
            auto.Checked = server != null && server.AutoStart;
            network.Checked = server != null && server.NetworkAccess;
            kind.Enabled = server == null;
            kind.SelectedIndex = server == null || server.Kind == "static" ? 0 : server.Kind == "hanja" ? 1 : server.Kind == "suno" ? 3 : 2;
            remove.Enabled = server != null;
        }

        private static Server Preset(int index)
        {
            if (index <= 0) return new Server { Id = Guid.NewGuid().ToString("N"), Kind = "static" };
            var path = Path.Combine(Server.ManagerRoot, "presets.json");
            var presets = new System.Web.Script.Serialization.JavaScriptSerializer().Deserialize<Server[]>(File.ReadAllText(path));
            return presets.Single(server => server.Kind == (index == 1 ? "hanja" : index == 3 ? "suno" : "seupjak"));
        }

        private void SaveServer()
        {
            try
            {
                var old = selected;
                var preset = old ?? Preset(kind.SelectedIndex);
                var entry = new Server
                {
                    Id = preset.Id, Kind = preset.Kind,
                    Name = name.Text.Trim(), WebRoot = web.Text.Trim(), ServerRoot = source.Text.Trim(),
                    Port = (int)port.Value, AutoStart = auto.Checked, NetworkAccess = network.Checked,
                    Executable = preset.Executable, DataRoot = preset.DataRoot, BasePath = preset.BasePath, Instance = preset.Instance
                };
                Settings.Validate(entry);
                entry.WebRoot = Path.GetFullPath(entry.WebRoot);
                entry.ServerRoot = Path.GetFullPath(entry.ServerRoot);
                if (old == null && servers.Any(server => server.Id == entry.Id))
                    throw new InvalidOperationException("이미 등록된 서버입니다.");
                if (entry.Kind == "hanja") entry.DataRoot = Path.Combine(entry.ServerRoot, "runtime");
                if (servers.Any(server => server.Id != entry.Id && server.Port == entry.Port))
                    throw new InvalidOperationException("이 포트는 다른 서버에 등록되어 있습니다.");
                if (old != null && HiddenServer.IsRunning(old) &&
                    (old.Port != entry.Port || old.WebRoot != entry.WebRoot || old.ServerRoot != entry.ServerRoot ||
                     old.NetworkAccess != entry.NetworkAccess))
                    throw new InvalidOperationException("웹 위치, 서버 위치, 포트나 접속 범위를 바꾸려면 서버를 먼저 꺼 주세요.");
                var updated = old == null ? servers.Concat(new[] { entry }).ToArray() :
                    servers.Select(server => server.Id == entry.Id ? entry : server).ToArray();
                Settings.Save(updated);
                servers = updated;
                RefreshList(entry);
            }
            catch (Exception error) { MessageBox.Show(this, error.Message, "서버 설정", MessageBoxButtons.OK, MessageBoxIcon.Error); }
        }

        private async void RemoveServer()
        {
            var server = selected;
            if (server == null) return;
            if (MessageBox.Show(this, server.Name + "를 종료하고 등록을 삭제할까요? 웹 폴더와 데이터는 보존됩니다.",
                "서버 등록 삭제", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2)
                != DialogResult.Yes) return;
            Enabled = false;
            ControlBox = false;
            try
            {
                await System.Threading.Tasks.Task.Run(() => server.Stop());
                var updated = servers.Where(item => item.Id != server.Id).ToArray();
                Settings.Save(updated);
                servers = updated;
                RefreshList(servers.FirstOrDefault());
            }
            catch (Exception error) { MessageBox.Show(this, error.Message, "서버 등록 삭제", MessageBoxButtons.OK, MessageBoxIcon.Error); }
            finally { ControlBox = true; Enabled = true; }
        }
    }
}

