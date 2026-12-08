using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.ComponentModel;
using System.Threading;

namespace ServerTray
{
    internal static class HiddenServer
    {
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr CreateJobObject(IntPtr attributes, string name);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetInformationJobObject(IntPtr job, int type, IntPtr data, int length);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);

        private static string StopEvent(Server server)
        {
            return @"Local\STvision.ServerTray.v3.Stop." + server.Id;
        }

        public static bool IsRunning(Server server)
        {
            EventWaitHandle stop;
            if (!EventWaitHandle.TryOpenExisting(StopEvent(server), out stop)) return false;
            stop.Dispose();
            return true;
        }

        public static bool RequestStop(Server server)
        {
            EventWaitHandle stop;
            if (!EventWaitHandle.TryOpenExisting(StopEvent(server), out stop)) return false;
            using (stop) return stop.Set();
        }

        // Windows closes the job when this worker exits and terminates its child processes.
        public static int Run(Server server)
        {
            bool created;
            using (var stop = new EventWaitHandle(false, EventResetMode.ManualReset, StopEvent(server), out created))
            {
                if (!created) return 0;
                return RunInJob(server, stop);
            }
        }

        private static int RunInJob(Server server, EventWaitHandle stop)
        {
            IntPtr job = CreateJobObject(IntPtr.Zero, null);
            if (job == IntPtr.Zero) throw new Win32Exception();
            var limits = new JobLimits { LimitFlags = 0x2000 }; // KILL_ON_JOB_CLOSE
            IntPtr data = Marshal.AllocHGlobal(Marshal.SizeOf(limits));
            try
            {
                Marshal.StructureToPtr(limits, data, false);
                if (!SetInformationJobObject(job, 9, data, Marshal.SizeOf(limits)) ||
                    !AssignProcessToJobObject(job, Process.GetCurrentProcess().Handle))
                    throw new Win32Exception();
            }
            finally { Marshal.FreeHGlobal(data); }
            Settings.Validate(server);
            var directory = Path.Combine(Server.ManagerRoot, "logs");
            Directory.CreateDirectory(directory);
            var logPath = Path.Combine(directory, server.Id + ".log");
            if (File.Exists(logPath) && new FileInfo(logPath).Length > 2 * 1024 * 1024)
                File.Copy(logPath, logPath + ".previous", true);
            using (var log = new StreamWriter(logPath, false, System.Text.Encoding.UTF8) { AutoFlush = true })
            using (var process = new Process { StartInfo = server.Child() })
            {
                log.WriteLine(DateTime.Now.ToString("s") + " port " + server.Port);
                DataReceivedEventHandler record = (sender, args) =>
                {
                    if (args.Data != null) lock (log) log.WriteLine(args.Data);
                };
                process.OutputDataReceived += record;
                process.ErrorDataReceived += record;
                process.Start();
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                while (!stop.WaitOne(0))
                {
                    if (process.WaitForExit(200))
                    {
                        process.WaitForExit();
                        return process.ExitCode;
                    }
                }
                process.CancelOutputRead();
                process.CancelErrorRead();
                return 0;
            }
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct JobLimits
        {
            public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
            public uint LimitFlags;
            public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
            public uint ActiveProcessLimit;
            public UIntPtr Affinity;
            public uint PriorityClass, SchedulingClass;
            public ulong ReadOperations, WriteOperations, OtherOperations;
            public ulong ReadBytes, WriteBytes, OtherBytes;
            public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
        }
    }
}
