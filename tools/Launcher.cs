using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class Launcher
{
    [STAThread]
    private static void Main()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(root, ".venv", "Scripts", "pythonw.exe");
        string main = Path.Combine(root, "main.py");
        if (!File.Exists(python) || !File.Exists(main))
        {
            MessageBox.Show("프로그램 폴더에서 Setup.cmd를 먼저 실행해 주세요.\n실행 파일은 나머지 폴더와 함께 보관해야 합니다.", "Suno Studio");
            return;
        }
        try
        {
            var start = new ProcessStartInfo(python, "\"" + main + "\"");
            start.WorkingDirectory = root;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            using (Process child = Process.Start(start))
            {
                // Keep the launcher alive for shells that track GUI process lifetime.
                if (child != null) child.WaitForExit();
            }
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, "Suno Studio 실행 오류");
        }
    }
}
