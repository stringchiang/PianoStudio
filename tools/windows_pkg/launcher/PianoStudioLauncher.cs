using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

namespace PianoStudioLauncher
{
    internal static class NativeMethods
    {
        public const int SW_RESTORE = 9;
        public const int SW_SHOW = 5;

        public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        public static extern int GetClassName(IntPtr hWnd, StringBuilder lpClassName, int nMaxCount);

        [DllImport("user32.dll")]
        public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

        [DllImport("user32.dll")]
        public static extern int GetWindowTextLength(IntPtr hWnd);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool IsWindowVisible(IntPtr hWnd);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool IsIconic(IntPtr hWnd);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        [DllImport("user32.dll")]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool SetForegroundWindow(IntPtr hWnd);
    }

    internal sealed class SplashForm : Form
    {
        public SplashForm()
        {
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(30, 41, 59);
            ForeColor = Color.FromArgb(248, 250, 252);
            ClientSize = new Size(400, 128);
            ShowInTaskbar = false;
            TopMost = true;

            try
            {
                Icon exeIcon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
                if (exeIcon != null)
                {
                    Icon = exeIcon;
                }
            }
            catch
            {
            }

            Label titleLabel = new Label();
            titleLabel.AutoSize = false;
            titleLabel.Dock = DockStyle.Top;
            titleLabel.Height = 76;
            titleLabel.Padding = new Padding(16, 24, 16, 0);
            titleLabel.TextAlign = ContentAlignment.MiddleCenter;
            titleLabel.Font = new Font("Microsoft JhengHei UI", 14.5f, FontStyle.Bold);
            titleLabel.ForeColor = Color.FromArgb(248, 250, 252);
            titleLabel.Text = "\uD83C\uDFB9 PianoStudio 啟動中，請稍候...";

            Label subtitleLabel = new Label();
            subtitleLabel.AutoSize = false;
            subtitleLabel.Dock = DockStyle.Fill;
            subtitleLabel.Padding = new Padding(16, 0, 16, 18);
            subtitleLabel.TextAlign = ContentAlignment.TopCenter;
            subtitleLabel.Font = new Font("Microsoft JhengHei UI", 9.5f, FontStyle.Regular);
            subtitleLabel.ForeColor = Color.FromArgb(148, 163, 184);
            subtitleLabel.Text = "正在初始化本地服務與操作介面";

            Controls.Add(subtitleLabel);
            Controls.Add(titleLabel);

            Paint += new PaintEventHandler(OnSplashPaint);
        }

        private void OnSplashPaint(object sender, PaintEventArgs e)
        {
            using (Pen borderPen = new Pen(Color.FromArgb(71, 85, 105), 1))
            {
                e.Graphics.DrawRectangle(borderPen, 0, 0, ClientSize.Width - 1, ClientSize.Height - 1);
            }
        }
    }

    internal static class Program
    {
        private const string SingleInstanceMutexName = "Local\\PianoStudio_SingleInstance";
        private const string StartupMutexName = "Local\\PianoStudio_Starting";
        private const string WebView2ClientKey = "SOFTWARE\\Microsoft\\EdgeUpdate\\Clients\\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}";
        private const string TargetWindowTitle = "PianoStudio";
        private const int StartupTimeoutMs = 60000;
        private const int PollIntervalMs = 100;

        [STAThread]
        private static int Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            bool checkOnly = HasCheckOnlyFlag(args);

            string exeDir = Path.GetDirectoryName(Application.ExecutablePath);
            if (string.IsNullOrEmpty(exeDir))
            {
                exeDir = AppDomain.CurrentDomain.BaseDirectory;
            }
            string rootDir = Path.GetFullPath(exeDir);
            string appDir = Path.Combine(rootDir, "app");
            string pythonwExe = Path.Combine(appDir, "runtime", "python", "pythonw.exe");

            if (checkOnly)
            {
                return RunCheckOnly(pythonwExe);
            }

            if (IsMainInstanceRunning())
            {
                ActivateExistingWindow();
                return 0;
            }

            bool startingCreated = false;
            Mutex startingMutex = null;
            try
            {
                startingMutex = new Mutex(true, StartupMutexName, out startingCreated);
                if (!startingCreated)
                {
                    // Another launcher instance is already spawning PianoStudio.
                    Thread.Sleep(250);
                    ActivateExistingWindow();
                    return 0;
                }

                if (IsMainInstanceRunning())
                {
                    ActivateExistingWindow();
                    return 0;
                }

                if (!File.Exists(pythonwExe))
                {
                    MessageBox.Show(
                        "找不到程式檔案，請先將壓縮檔完整解壓縮到電腦資料夾後再執行 PianoStudio.exe。",
                        "PianoStudio",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Warning);
                    return 1;
                }

                if (!EnsureWebView2Available(appDir))
                {
                    return 1;
                }

                return LaunchAndWait(rootDir, appDir, pythonwExe);
            }
            finally
            {
                if (startingMutex != null)
                {
                    if (startingCreated)
                    {
                        try
                        {
                            startingMutex.ReleaseMutex();
                        }
                        catch
                        {
                        }
                    }
                    startingMutex.Dispose();
                }
            }
        }

        private static bool HasCheckOnlyFlag(string[] args)
        {
            if (args == null)
            {
                return false;
            }
            for (int i = 0; i < args.Length; i++)
            {
                if (string.Equals(args[i], "--check-only", StringComparison.OrdinalIgnoreCase))
                {
                    return true;
                }
            }
            return false;
        }

        private static void WriteStatusLine(bool isError, string text)
        {
            try
            {
                Stream raw = isError ? Console.OpenStandardError() : Console.OpenStandardOutput();
                if (raw != null && raw.CanWrite)
                {
                    StreamWriter writer = new StreamWriter(raw, new UTF8Encoding(false));
                    writer.WriteLine(text);
                    writer.Flush();
                    return;
                }
            }
            catch
            {
            }

            if (isError)
            {
                Console.Error.WriteLine(text);
            }
            else
            {
                Console.Out.WriteLine(text);
            }
        }

        private static int RunCheckOnly(string pythonwExe)
        {
            if (!File.Exists(pythonwExe))
            {
                WriteStatusLine(true, string.Format("MISSING_RUNTIME: {0}", pythonwExe));
                return 1;
            }

            if (!IsWebView2Installed())
            {
                WriteStatusLine(true, "MISSING_WEBVIEW2: Microsoft Edge WebView2 Runtime is not installed.");
                return 1;
            }

            WriteStatusLine(false, string.Format("OK: pythonw={0}; webview2=installed", pythonwExe));
            return 0;
        }

        private static bool IsMainInstanceRunning()
        {
            Mutex existing = null;
            try
            {
                if (Mutex.TryOpenExisting(SingleInstanceMutexName, out existing))
                {
                    return true;
                }
            }
            catch
            {
            }
            finally
            {
                if (existing != null)
                {
                    existing.Dispose();
                }
            }
            return false;
        }

        private static void ActivateExistingWindow()
        {
            IntPtr found = IntPtr.Zero;
            NativeMethods.EnumWindows(
                delegate(IntPtr candidate, IntPtr lParam)
                {
                    if (!NativeMethods.IsWindowVisible(candidate))
                    {
                        return true;
                    }

                    int len = NativeMethods.GetWindowTextLength(candidate);
                    if (len <= 0)
                    {
                        return true;
                    }
                    StringBuilder titleBuf = new StringBuilder(len + 1);
                    NativeMethods.GetWindowText(candidate, titleBuf, titleBuf.Capacity);
                    string title = titleBuf.ToString();
                    if (!string.Equals(title, TargetWindowTitle, StringComparison.Ordinal) &&
                        !title.StartsWith(TargetWindowTitle + " ", StringComparison.Ordinal))
                    {
                        return true;
                    }

                    StringBuilder classBuf = new StringBuilder(256);
                    if (NativeMethods.GetClassName(candidate, classBuf, classBuf.Capacity) > 0)
                    {
                        string cls = classBuf.ToString();
                        if (string.Equals(cls, "CabinetWClass", StringComparison.OrdinalIgnoreCase) ||
                            string.Equals(cls, "ExploreWClass", StringComparison.OrdinalIgnoreCase))
                        {
                            return true;
                        }
                    }

                    uint pid = 0;
                    NativeMethods.GetWindowThreadProcessId(candidate, out pid);
                    if (pid == 0)
                    {
                        return true;
                    }

                    try
                    {
                        using (Process owner = Process.GetProcessById((int)pid))
                        {
                            if (!string.Equals(owner.ProcessName, "pythonw", StringComparison.OrdinalIgnoreCase))
                            {
                                return true;
                            }
                        }
                    }
                    catch
                    {
                        return true;
                    }

                    found = candidate;
                    return false;
                },
                IntPtr.Zero);

            if (found != IntPtr.Zero)
            {
                if (NativeMethods.IsIconic(found))
                {
                    NativeMethods.ShowWindow(found, NativeMethods.SW_RESTORE);
                }
                else
                {
                    NativeMethods.ShowWindow(found, NativeMethods.SW_SHOW);
                }
                NativeMethods.SetForegroundWindow(found);
            }
        }

        private static bool IsWebView2Installed()
        {
            if (HasWebView2Version(RegistryHive.LocalMachine, RegistryView.Registry64))
            {
                return true;
            }
            if (HasWebView2Version(RegistryHive.LocalMachine, RegistryView.Registry32))
            {
                return true;
            }
            if (HasWebView2Version(RegistryHive.CurrentUser, RegistryView.Registry64))
            {
                return true;
            }
            if (HasWebView2Version(RegistryHive.CurrentUser, RegistryView.Registry32))
            {
                return true;
            }
            return false;
        }

        private static bool HasWebView2Version(RegistryHive hive, RegistryView view)
        {
            try
            {
                using (RegistryKey baseKey = RegistryKey.OpenBaseKey(hive, view))
                using (RegistryKey subKey = baseKey.OpenSubKey(WebView2ClientKey, false))
                {
                    if (subKey == null)
                    {
                        return false;
                    }
                    object raw = subKey.GetValue("pv");
                    string pv = raw as string;
                    if (string.IsNullOrEmpty(pv))
                    {
                        return false;
                    }
                    pv = pv.Trim();
                    return pv.Length > 0 && !string.Equals(pv, "0.0.0.0", StringComparison.Ordinal);
                }
            }
            catch
            {
                return false;
            }
        }

        private static bool EnsureWebView2Available(string appDir)
        {
            if (IsWebView2Installed())
            {
                return true;
            }

            string redistInstaller = Path.Combine(appDir, "redist", "MicrosoftEdgeWebview2Setup.exe");
            if (File.Exists(redistInstaller))
            {
                DialogResult answer = MessageBox.Show(
                    "PianoStudio 需要 Microsoft Edge WebView2 Runtime 才能顯示視窗。\n\n是否立即執行內附的安裝程式？",
                    "PianoStudio",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Information);

                if (answer != DialogResult.Yes)
                {
                    return false;
                }

                try
                {
                    ProcessStartInfo installPsi = new ProcessStartInfo();
                    installPsi.FileName = redistInstaller;
                    installPsi.UseShellExecute = true;
                    using (Process installProc = Process.Start(installPsi))
                    {
                        if (installProc != null)
                        {
                            installProc.WaitForExit();
                        }
                    }
                }
                catch (Exception ex)
                {
                    MessageBox.Show(
                        string.Format("無法執行 WebView2 安裝程式：\n{0}", ex.Message),
                        "PianoStudio",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error);
                    return false;
                }

                if (IsWebView2Installed())
                {
                    return true;
                }

                MessageBox.Show(
                    "WebView2 Runtime 安裝尚未完成，請稍後再試或手動下載安裝：\nhttps://developer.microsoft.com/en-us/microsoft-edge/webview2/",
                    "PianoStudio",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
                return false;
            }

            MessageBox.Show(
                "電腦尚未安裝 Microsoft Edge WebView2 Runtime。\n\n請前往以下官方網址下載並安裝後，再重新執行 PianoStudio.exe：\nhttps://developer.microsoft.com/en-us/microsoft-edge/webview2/",
                "PianoStudio",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return false;
        }

        private static string QuoteArg(string arg)
        {
            if (arg == null)
            {
                return "\"\"";
            }

            StringBuilder sb = new StringBuilder();
            sb.Append('"');
            int backslashes = 0;
            for (int i = 0; i < arg.Length; i++)
            {
                char c = arg[i];
                if (c == '\\')
                {
                    backslashes++;
                }
                else if (c == '"')
                {
                    sb.Append('\\', backslashes * 2 + 1);
                    sb.Append('"');
                    backslashes = 0;
                }
                else
                {
                    if (backslashes > 0)
                    {
                        sb.Append('\\', backslashes);
                        backslashes = 0;
                    }
                    sb.Append(c);
                }
            }
            if (backslashes > 0)
            {
                sb.Append('\\', backslashes * 2);
            }
            sb.Append('"');
            return sb.ToString();
        }

        private static int LaunchAndWait(string rootDir, string appDir, string pythonwExe)
        {
            int pid = Process.GetCurrentProcess().Id;
            string readyEventName = string.Format("Local\\PianoStudio_Ready_{0}", pid);

            using (EventWaitHandle readyEvent = new EventWaitHandle(false, EventResetMode.ManualReset, readyEventName))
            {
                Process proc = null;
                try
                {
                    ProcessStartInfo psi = new ProcessStartInfo();
                    psi.FileName = pythonwExe;
                    psi.Arguments = string.Format(
                        "-m pianosheet.desktop --portable-root {0} --ready-event {1}",
                        QuoteArg(rootDir),
                        QuoteArg(readyEventName));
                    psi.UseShellExecute = false;
                    psi.CreateNoWindow = true;
                    psi.WorkingDirectory = appDir;
                    psi.EnvironmentVariables["PYTHONUTF8"] = "1";
                    psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";

                    proc = Process.Start(psi);
                    if (proc == null)
                    {
                        MessageBox.Show(
                            "無法啟動 PianoStudio 背景程序，請檢查檔案是否完整。",
                            "PianoStudio 啟動失敗",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Error);
                        return 1;
                    }
                }
                catch (Exception ex)
                {
                    MessageBox.Show(
                        string.Format("無法啟動 PianoStudio 背景程序：\n{0}", ex.Message),
                        "PianoStudio 啟動失敗",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error);
                    return 1;
                }

                int exitCode = 0;
                bool earlyExit = false;
                int childExitCode = 1;
                Stopwatch sw = Stopwatch.StartNew();

                using (SplashForm splash = new SplashForm())
                using (System.Windows.Forms.Timer pollTimer = new System.Windows.Forms.Timer())
                {
                    pollTimer.Interval = PollIntervalMs;
                    pollTimer.Tick += delegate(object sender, EventArgs e)
                    {
                        if (readyEvent.WaitOne(0))
                        {
                            pollTimer.Stop();
                            exitCode = 0;
                            splash.Close();
                            return;
                        }

                        if (proc.HasExited)
                        {
                            pollTimer.Stop();
                            earlyExit = true;
                            try
                            {
                                childExitCode = proc.ExitCode;
                            }
                            catch
                            {
                                childExitCode = 1;
                            }
                            exitCode = (childExitCode != 0) ? childExitCode : 1;
                            splash.Close();
                            return;
                        }

                        if (sw.ElapsedMilliseconds >= StartupTimeoutMs)
                        {
                            // Keep pythonw.exe alive on slow HDD/Defender first-run cold start.
                            pollTimer.Stop();
                            exitCode = 0;
                            splash.Close();
                        }
                    };

                    splash.Shown += delegate(object sender, EventArgs e)
                    {
                        pollTimer.Start();
                    };

                    Application.Run(splash);
                }

                if (earlyExit)
                {
                    string logPath = Path.Combine(rootDir, "logs", "desktop.log");
                    string localAppLog = Path.Combine(
                        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                        "PianoStudio",
                        "logs",
                        "desktop.log");
                    MessageBox.Show(
                        string.Format(
                            "PianoStudio 啟動時意外結束（結束代碼：{0}）。\n\n請查看紀錄檔以取得詳細資訊：\n{1}\n\n（若程式資料夾為唯讀，請改查看：{2}）",
                            childExitCode,
                            logPath,
                            localAppLog),
                        "PianoStudio 啟動錯誤",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error);
                }

                // Dispose wrapper handle only; never kill proc.
                proc.Dispose();
                return exitCode;
            }
        }
    }
}
