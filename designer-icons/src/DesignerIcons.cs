// DesignerIcons - gives every Ignition Designer its own icon, based on its project
// and gateway, styled in the "Edit icons" window.
//
// Java ignores icons set from outside its process, so this tray helper renders the
// icon as PNGs and loads a small Java agent (DesignerIconsAgent.jar) into each running
// Designer, which loads those PNGs and applies them with Frame.setIconImages().
//
// C# 5 (.NET Framework 4 compiler that ships with Windows). Build with build.ps1.

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: System.Reflection.AssemblyTitle("Designer Icons")]
[assembly: System.Reflection.AssemblyVersion("3.0.0.0")]

namespace DesignerIcons
{
    static class Program
    {
        [STAThread]
        static void Main(string[] args)
        {
            if (args.Length >= 3 && args[0] == "--button")
            {
                // One stand-in taskbar button, started by the helper (see TaskbarProxies.cs).
                // Per-monitor aware (v2), so it sees scaling changes live and picks the matching icon size.
                try { if (!NativeMethods.SetProcessDpiAwarenessContext(new IntPtr(-4))) NativeMethods.SetProcessDPIAware(); }
                catch { try { NativeMethods.SetProcessDPIAware(); } catch { } }
                ButtonProcess.Run(args[1], int.Parse(args[2]));
                return;
            }

            if (args.Length >= 2 && args[0] == "--command")
            {
                // Drive the running helper (see CommandPipe.cs); never starts one.
                string reply = CommandPipe.Send(args[1], 3000);
                if (reply != null) Console.Out.WriteLine(reply);
                Environment.Exit(reply != null && reply != "unknown" && !reply.StartsWith("error") ? 0 : 1);
                return;
            }

            // --no-tray: no tray icon of its own, for when a launcher shows its menu items instead.
            bool noTray = Array.IndexOf(args, "--no-tray") >= 0;

            bool created;
            using (var mutex = new Mutex(true, "Local\\DesignerIcons.SingleInstance", out created))
            {
                if (!created) return; // already running
                try { NativeMethods.SetProcessDPIAware(); } catch { } // real pixel sizes for the taskbar icon
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new TrayContext(noTray));
            }
        }
    }

    sealed class TrayContext : ApplicationContext
    {
        const string TitleSuffix = " - Ignition Designer";
        const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
        const string RunName = "DesignerIcons";

        readonly NotifyIcon tray;
        readonly Icon trayIcon;
        readonly System.Windows.Forms.Timer timer;
        // Data lives next to the exe: %LOCALAPPDATA% is silently redirected to a private
        // copy when the helper is started from a packaged (MSIX) app.
        readonly string appDir = Path.GetDirectoryName(Application.ExecutablePath);
        readonly string logPath, iconDir, agentJar;
        readonly IconSettings settings;
        readonly object logLock = new object();

        readonly Dictionary<uint, string> attached = new Dictionary<uint, string>(); // pid -> payload sent
        List<string[]> openDesigners = new List<string[]>();                          // { project, gateway }
        string attachJava;
        bool warnedNoJava;
        ToolStripMenuItem startupItem, standInItem;
        EditorForm editor;
        Control invoker;                    // runs pipe commands on the UI thread
        TaskbarProxies standIns;            // null when stand-in taskbar buttons are off
        bool restoreButtonsOnce;            // put back buttons a crashed run may have left hidden
        readonly string optionsPath;

        public TrayContext(bool noTray)
        {
            logPath = Path.Combine(appDir, "log.txt");
            optionsPath = Path.Combine(appDir, "options.ini");
            iconDir = Path.Combine(appDir, "icons");
            IconRenderer.ImageDir = Path.Combine(appDir, "images"); // custom images; never cleaned up
            try { if (File.Exists(logPath) && new FileInfo(logPath).Length > 512 * 1024) File.Delete(logPath); } catch { }

            settings = new IconSettings(Path.Combine(appDir, "icons.ini"));
            try { settings.MigrateLabels(Path.Combine(appDir, "labels.txt")); } catch (Exception ex) { Log("labels import: " + ex.Message); }
            settings.ReloadIfChanged();
            CleanupOldFiles();

            agentJar = StageAgentJar(Path.Combine(appDir, "DesignerIconsAgent.jar"));
            attachJava = FindAttachJava();
            Log("Started. agent=" + agentJar + " java=" + (attachJava ?? "(none found)"));

            var menu = new ContextMenuStrip();
            var edit = new ToolStripMenuItem("Edit icons...", null, delegate { OpenEditor(); });
            edit.Font = new Font(edit.Font, FontStyle.Bold);
            menu.Items.Add(edit);
            menu.Items.Add("Re-apply icons now", null, delegate { attached.Clear(); Scan(); });
            menu.Items.Add("Open folder", null, delegate { OpenFolder(); });
            startupItem = new ToolStripMenuItem("Start with Windows", null, delegate { ToggleStartup(); });
            startupItem.Checked = IsStartupEnabled();
            menu.Items.Add(startupItem);
            standInItem = new ToolStripMenuItem("Stand-in taskbar buttons (experimental)", null, delegate { SetStandIns(!standInItem.Checked); });
            menu.Items.Add(standInItem);
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Exit (restore original icons)", null, delegate { ExitThread(); });

            var trayStyle = new IconStyle { Title = "DI", Main = Color.FromArgb(0x4A, 0x3C, 0x9E), Band = Color.FromArgb(0xF0, 0x30, 0x8A) };
            using (var bmp = IconRenderer.Draw(SystemInformation.SmallIconSize.Width, trayStyle))
                trayIcon = Icon.FromHandle(bmp.GetHicon());

            tray = new NotifyIcon();
            tray.Icon = trayIcon;
            tray.Text = "Designer Icons";
            tray.ContextMenuStrip = menu;
            tray.MouseUp += delegate (object s, MouseEventArgs e)
            {
                if (e.Button != MouseButtons.Left) return;
                // Left-click opens the same menu (NotifyIcon only does this for right-click).
                var show = typeof(NotifyIcon).GetMethod("ShowContextMenu", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic);
                if (show != null) show.Invoke(tray, null);
            };
            tray.DoubleClick += delegate { OpenEditor(); };
            tray.Visible = !noTray;
            if (noTray) Log("Started without a tray icon (--no-tray); driven with --command.");

            invoker = new Control();
            invoker.CreateControl(); // its handle belongs to this (UI) thread
            CommandPipe.Serve(HandleCommand, Log);

            timer = new System.Windows.Forms.Timer();
            timer.Interval = 2000;
            timer.Tick += delegate { Scan(); };
            timer.Start();
            SetStandIns(ReadOption("standInButtons", "1") == "1");
            restoreButtonsOnce = standIns == null;
            Scan();
        }

        // ---- stand-in taskbar buttons (experimental) ------------------------

        void SetStandIns(bool on)
        {
            if (on && standIns == null)
            {
                try { standIns = new TaskbarProxies(Log, iconDir, Path.Combine(appDir, "buttons")); }
                catch (Exception ex) { Log("stand-ins: " + ex.Message); standIns = null; }
            }
            else if (!on && standIns != null)
            {
                standIns.Dispose(); // puts the Designers' own buttons back
                standIns = null;
            }
            standInItem.Checked = standIns != null;
            WriteOption("standInButtons", standIns != null ? "1" : "0");
            Log("stand-in taskbar buttons " + (standIns != null ? "on (icon " + TaskbarProxies.TaskbarIconSize + "px)" : "off"));
            Scan();
        }

        string ReadOption(string key, string fallback)
        {
            try
            {
                if (File.Exists(optionsPath))
                    foreach (var line in File.ReadAllLines(optionsPath))
                    {
                        int eq = line.IndexOf('=');
                        if (eq > 0 && line.Substring(0, eq).Trim() == key) return line.Substring(eq + 1).Trim();
                    }
            }
            catch { }
            return fallback;
        }

        void WriteOption(string key, string value)
        {
            try
            {
                var lines = new List<string>();
                bool found = false;
                if (File.Exists(optionsPath))
                    foreach (var line in File.ReadAllLines(optionsPath))
                    {
                        int eq = line.IndexOf('=');
                        if (eq > 0 && line.Substring(0, eq).Trim() == key) { lines.Add(key + "=" + value); found = true; }
                        else lines.Add(line);
                    }
                if (!found) lines.Add(key + "=" + value);
                File.WriteAllLines(optionsPath, lines.ToArray());
            }
            catch (Exception ex) { Log("options.ini: " + ex.Message); }
        }

        // ---- commands from CommandPipe (another program, e.g. the launcher) ---

        // Runs on the pipe's thread: answer at once, do the work on the UI thread.
        string HandleCommand(string command)
        {
            switch (command)
            {
                case "ping":
                    return "ok";
                case "status":
                    return "standins=" + (standIns != null ? "1" : "0") + ";tray=" + (tray.Visible ? "1" : "0");
                case "edit":
                case "reapply":
                case "standins-on":
                case "standins-off":
                case "standins-toggle":
                case "open-folder":
                case "show-tray":
                case "hide-tray":
                case "exit":
                    invoker.BeginInvoke((MethodInvoker)delegate { RunCommand(command); });
                    return "ok";
                default:
                    return "unknown";
            }
        }

        void RunCommand(string command)
        {
            Log("command: " + command);
            switch (command)
            {
                case "edit": OpenEditor(); break;
                case "reapply": attached.Clear(); Scan(); break;
                case "standins-on": SetStandIns(true); break;
                case "standins-off": SetStandIns(false); break;
                case "standins-toggle": SetStandIns(standIns == null); break;
                case "open-folder": OpenFolder(); break;
                case "show-tray": tray.Visible = true; break;
                case "hide-tray": tray.Visible = false; break;
                case "exit": ExitThread(); break;
            }
        }

        void OpenFolder()
        {
            Launch(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe"), "\"" + appDir + "\"");
        }

        void OpenEditor()
        {
            if (editor != null && !editor.IsDisposed) { editor.Activate(); return; }
            editor = new EditorForm(settings, delegate { return new List<string[]>(openDesigners); }, delegate { Scan(); }, trayIcon);
            editor.Show();
            editor.Activate();
        }

        // ---- scanning --------------------------------------------------------

        void Scan()
        {
            try { settings.ReloadIfChanged(); } catch (Exception ex) { Log("icons.ini: " + ex.Message); }

            var found = new Dictionary<uint, string[]>();
            var windows = new List<DesignerWindow>();
            Native.EnumWindows(delegate (IntPtr h, IntPtr l)
            {
                if (!Native.IsWindowVisible(h) || Native.GetClass(h) != "SunAwtFrame") return true;
                string title = Native.GetTitle(h), project, gateway;
                if (!ParseTitle(title, out project, out gateway)) return true;
                uint pid;
                Native.GetWindowThreadProcessId(h, out pid);
                found[pid] = new[] { project, gateway };
                windows.Add(new DesignerWindow { Hwnd = h, Pid = pid, Title = title, Project = project, Gateway = gateway });
                return true;
            }, IntPtr.Zero);
            openDesigners = new List<string[]>(found.Values);

            if (standIns != null)
            {
                try { standIns.Sync(windows, delegate (DesignerWindow d) { return settings.Resolve(d.Project, d.Gateway); }); }
                catch (Exception ex) { Log("stand-ins: " + ex.Message); }
            }
            else if (restoreButtonsOnce && windows.Count > 0)
            {
                restoreButtonsOnce = false;
                TaskbarProxies.RestoreButtons(windows);
            }

            foreach (var kv in found)
            {
                string payload;
                try
                {
                    var style = settings.Resolve(kv.Value[0], kv.Value[1]);
                    payload = "icons=" + IconRenderer.EnsurePngs(iconDir, style);
                }
                catch (Exception ex) { Log("render: " + ex.Message); continue; }

                string prev;
                if (attached.TryGetValue(kv.Key, out prev) && prev == payload) continue;
                attached[kv.Key] = payload;
                Log("Designer pid " + kv.Key + ": project='" + kv.Value[0] + "' gateway='" + kv.Value[1] + "'");
                AttachAsync(kv.Key, payload);
            }

            var dead = new List<uint>();
            foreach (var pid in attached.Keys) if (!Native.ProcessAlive(pid)) dead.Add(pid);
            foreach (var pid in dead) attached.Remove(pid);
        }

        static bool ParseTitle(string title, out string project, out string gateway)
        {
            project = gateway = null;
            if (string.IsNullOrEmpty(title) || !title.EndsWith(TitleSuffix, StringComparison.Ordinal)) return false;
            var rest = title.Substring(0, title.Length - TitleSuffix.Length).TrimStart('*', ' ');
            int i = rest.LastIndexOf(" - ", StringComparison.Ordinal);
            if (i <= 0) return false;
            project = rest.Substring(0, i).Trim();
            gateway = rest.Substring(i + 3).Trim();
            return project.Length > 0 && gateway.Length > 0;
        }

        // ---- attaching the agent ---------------------------------------------

        void AttachAsync(uint pid, string payload)
        {
            if (attachJava == null)
            {
                Log("  cannot attach: no JDK with jdk.attach found (see README)");
                if (!warnedNoJava)
                {
                    warnedNoJava = true;
                    tray.ShowBalloonTip(5000, "Designer Icons", "No JDK found to attach to the Designer. See README.", ToolTipIcon.Warning);
                }
                return;
            }
            ThreadPool.QueueUserWorkItem(delegate { RunAttach(pid, payload); });
        }

        bool RunAttach(uint pid, string payload)
        {
            try
            {
                // Agent args are "<jar>|<payload>"; the agent loads its code fresh from that jar.
                var psi = new ProcessStartInfo(attachJava,
                    "-cp \"" + agentJar + "\" designericons.Attach " + pid + " \"" + agentJar + "\" \"" + agentJar + "|" + payload + "\"");
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                psi.RedirectStandardOutput = true;
                psi.RedirectStandardError = true;
                using (var p = Process.Start(psi))
                {
                    var err = p.StandardError.ReadToEndAsync();
                    string output = p.StandardOutput.ReadToEnd();
                    if (!p.WaitForExit(20000)) { try { p.Kill(); } catch { } Log("  pid " + pid + ": attach timed out"); return false; }
                    bool ok = p.ExitCode == 0 && output.Contains("ok");
                    Log("  pid " + pid + ": " + (ok ? "agent loaded (" + payload + ")" : "attach failed: " + (output + " " + err.Result).Trim()));
                    return ok;
                }
            }
            catch (Exception ex) { Log("  pid " + pid + ": attach error: " + ex.Message); return false; }
        }

        // A Designer keeps the agent jar it loaded open until it exits, so attach a
        // content-versioned copy; rebuilding the original then never hits a locked file.
        string StageAgentJar(string source)
        {
            try
            {
                byte[] bytes = File.ReadAllBytes(source);
                string hash;
                using (var md5 = MD5.Create()) hash = BitConverter.ToString(md5.ComputeHash(bytes)).Replace("-", "").Substring(0, 10);
                string cache = Path.Combine(appDir, "agent-cache");
                Directory.CreateDirectory(cache);
                string dest = Path.Combine(cache, "agent-" + hash + ".jar");
                if (!File.Exists(dest)) File.WriteAllBytes(dest, bytes);
                foreach (var old in Directory.GetFiles(cache, "agent-*.jar"))
                    if (!string.Equals(old, dest, StringComparison.OrdinalIgnoreCase)) { try { File.Delete(old); } catch { } } // in use -> stays
                return dest;
            }
            catch (Exception ex)
            {
                Log("agent jar: " + ex.Message);
                return source;
            }
        }

        static string FindAttachJava()
        {
            var candidates = new List<string>();
            var env = Environment.GetEnvironmentVariable("DESIGNERICONS_JDK");
            if (!string.IsNullOrEmpty(env)) candidates.Add(env);
            try
            {
                var file = Path.Combine(Path.GetDirectoryName(Application.ExecutablePath), "jdk-path.txt");
                if (File.Exists(file)) candidates.Add(File.ReadAllText(file).Trim());
            }
            catch { }
            var jh = Environment.GetEnvironmentVariable("JAVA_HOME");
            if (!string.IsNullOrEmpty(jh)) candidates.Add(jh);
            foreach (var dir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'))
                if (dir.Length > 0) { try { candidates.Add(Path.GetDirectoryName(dir.TrimEnd('\\')) ?? dir); } catch { } }

            // A JDK (not a JRE) has javac and the jdk.attach module.
            foreach (var home in candidates)
            {
                try
                {
                    string java = Path.Combine(home, "bin", "java.exe");
                    if (File.Exists(java) && File.Exists(Path.Combine(home, "bin", "javac.exe"))) return java;
                }
                catch { }
            }
            return null;
        }

        void CleanupOldFiles()
        {
            try
            {
                // Rendered PNGs are regenerated on demand.
                if (Directory.Exists(iconDir)) foreach (var f in Directory.GetFiles(iconDir, "*.png")) File.Delete(f);
                // Left by older versions.
                var oldData = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "DesignerIcons");
                if (Directory.Exists(oldData)) Directory.Delete(oldData, true);
                var oldLinks = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Designer Icons");
                if (Directory.Exists(oldLinks)) Directory.Delete(oldLinks, true);
            }
            catch (Exception ex) { Log("cleanup: " + ex.Message); }
        }

        // ---- startup / launching ---------------------------------------------

        bool IsStartupEnabled()
        {
            using (var k = Registry.CurrentUser.OpenSubKey(RunKey))
                return k != null && k.GetValue(RunName) != null;
        }

        void ToggleStartup()
        {
            using (var k = Registry.CurrentUser.CreateSubKey(RunKey))
            {
                if (IsStartupEnabled()) k.DeleteValue(RunName, false);
                else k.SetValue(RunName, "\"" + Application.ExecutablePath + "\"");
            }
            startupItem.Checked = IsStartupEnabled();
        }

        // Starts the program directly (CreateProcess); going through the shell silently did nothing here.
        void Launch(string exe, string args)
        {
            try
            {
                var psi = new ProcessStartInfo(exe, args);
                psi.UseShellExecute = false;
                psi.WorkingDirectory = appDir;
                Process.Start(psi);
            }
            catch (Exception ex)
            {
                Log("open '" + exe + "': " + ex.Message);
                MessageBox.Show("Could not start:\n" + exe + " " + args + "\n\n" + ex.Message, "Designer Icons", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        // ---- exit ------------------------------------------------------------

        protected override void ExitThreadCore()
        {
            if (editor != null && !editor.IsDisposed) editor.Close();
            timer.Stop();
            if (standIns != null) { standIns.Dispose(); standIns = null; } // Designers get their own buttons back
            tray.Visible = false;
            if (attachJava != null)
            {
                var threads = new List<Thread>();
                foreach (var pid in attached.Keys)
                {
                    uint p = pid;
                    var t = new Thread(delegate () { RunAttach(p, "reset"); });
                    t.IsBackground = true;
                    t.Start();
                    threads.Add(t);
                }
                foreach (var t in threads) t.Join(15000);
            }
            tray.Dispose();
            Log("Exited");
            base.ExitThreadCore();
        }

        void Log(string msg)
        {
            lock (logLock)
            {
                try { File.AppendAllText(logPath, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  " + msg + "\r\n"); } catch { }
            }
        }
    }

    static class Native
    {
        public delegate bool EnumWindowsProc(IntPtr hwnd, IntPtr lParam);

        [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lParam);
        [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
        [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr hwnd, StringBuilder sb, int max);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowTextLength(IntPtr hwnd);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd, StringBuilder sb, int max);
        [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(uint access, bool inherit, uint pid);
        [DllImport("kernel32.dll")] static extern bool GetExitCodeProcess(IntPtr h, out uint code);
        [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);

        public static string GetTitle(IntPtr h)
        {
            int n = GetWindowTextLength(h);
            if (n <= 0) return "";
            var sb = new StringBuilder(n + 1);
            GetWindowText(h, sb, sb.Capacity);
            return sb.ToString();
        }

        public static string GetClass(IntPtr h)
        {
            var sb = new StringBuilder(256);
            GetClassName(h, sb, sb.Capacity);
            return sb.ToString();
        }

        public static bool ProcessAlive(uint pid)
        {
            IntPtr h = OpenProcess(0x1000 /* QUERY_LIMITED_INFORMATION */, false, pid);
            if (h == IntPtr.Zero) return false;
            try { uint code; return GetExitCodeProcess(h, out code) && code == 259 /* STILL_ACTIVE */; }
            finally { CloseHandle(h); }
        }
    }
}
