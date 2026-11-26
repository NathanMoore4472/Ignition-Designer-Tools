// Experimental: stand-in taskbar buttons.
//
// Java only ever gives Windows 16px and 32px window icons, and the taskbar shrinks the 32px one
// to 24px (at 100% scaling), which softens it. Here the helper hides each Designer's own taskbar
// button and starts a small "button" process per Designer instead: a window that only ever exists
// minimised, carrying an icon at exactly the taskbar's size.
//
// Why separate processes: the taskbar groups buttons by app. Giving our windows their own app IDs
// keeps them apart, but then the taskbar takes the icon from a 32px image and shrinks it again.
// Without an app ID the taskbar uses the window's own (exact) icon, but groups by the program's
// path, so each button runs from its own copy of the exe in bin\buttons\<designer>\.

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

namespace DesignerIcons
{
    sealed class DesignerWindow
    {
        public IntPtr Hwnd;
        public uint Pid;
        public string Title, Project, Gateway;
    }

    // ======================================================================= helper side

    /// Runs in the tray helper: hides the Designers' own buttons and keeps one button process per Designer.
    /// That process shows a stand-in for each of the Designer's windows that has a taskbar button (main
    /// window, Script Console, ...), so they combine under one taskbar button like a normal app.
    sealed class TaskbarProxies : IDisposable
    {
        sealed class Button
        {
            public string Dir, StatePath, LastState;
            public Process Process;
        }

        readonly Dictionary<uint, Button> buttons = new Dictionary<uint, Button>(); // by Designer pid
        HashSet<IntPtr> hidden = new HashSet<IntPtr>();                             // Java windows whose buttons we hid
        readonly Action<string> log;
        readonly string iconDir, buttonsDir;
        readonly NativeMethods.WinEventProc onWinEvent; // kept alive while hooks exist
        readonly List<IntPtr> hooks = new List<IntPtr>();

        public TaskbarProxies(Action<string> log, string iconDir, string buttonsDir)
        {
            this.log = log;
            this.iconDir = iconDir;
            this.buttonsDir = buttonsDir;
            onWinEvent = OnWinEvent;
            // Windows re-adds a hidden taskbar button when its window is shown or restored; hide it again at once.
            hooks.Add(NativeMethods.SetWinEventHook(EVENT_SYSTEM_MINIMIZEEND, EVENT_SYSTEM_MINIMIZEEND, IntPtr.Zero, onWinEvent, 0, 0, 0));
            hooks.Add(NativeMethods.SetWinEventHook(EVENT_OBJECT_SHOW, EVENT_OBJECT_SHOW, IntPtr.Zero, onWinEvent, 0, 0, 0));
        }

        /// The taskbar's icon size in pixels right now: 24 at 100% scaling on Windows 11, 30 at 125%,
        /// 36 at 150%, 48 at 200%. Uses the taskbar monitor's current DPI, so it follows scaling changes
        /// in a per-monitor DPI-aware process (the button processes); elsewhere it may report the DPI
        /// the process started with.
        public static int TaskbarIconSize
        {
            get
            {
                uint dpi = 0;
                try
                {
                    IntPtr tray = NativeMethods.FindWindow("Shell_TrayWnd", null);
                    uint x, y;
                    if (tray != IntPtr.Zero && NativeMethods.GetDpiForMonitor(NativeMethods.MonitorFromWindow(tray, 2 /* NEAREST */), 0, out x, out y) == 0) dpi = x;
                }
                catch { }
                if (dpi == 0) dpi = NativeMethods.GetDpiForSystem();
                return (int)Math.Round(24 * dpi / 96.0);
            }
        }

        public void Sync(List<DesignerWindow> designers, Func<DesignerWindow, IconStyle> styleFor)
        {
            var pids = new HashSet<uint>();
            foreach (var d in designers) pids.Add(d.Pid);
            var windowsByPid = NativeMethods.TaskbarWindowsOf(pids);

            var nowHidden = new HashSet<IntPtr>();
            foreach (var d in designers)
            {
                Button b;
                if (!buttons.TryGetValue(d.Pid, out b))
                {
                    b = new Button();
                    // Same folder (= same program path) for the same gateway/project, so Windows groups by it.
                    b.Dir = Path.Combine(buttonsDir, Util.Md5(d.Gateway + "/" + d.Project).Substring(0, 12));
                    b.StatePath = Path.Combine(b.Dir, "state-" + d.Pid + ".txt");
                    buttons[d.Pid] = b;
                }

                // Main window first, then the Designer's other windows that have a taskbar button.
                var windows = new List<IntPtr> { d.Hwnd };
                List<IntPtr> others;
                if (windowsByPid.TryGetValue(d.Pid, out others))
                    foreach (var h in others) if (h != d.Hwnd) windows.Add(h);

                // The button process watches this file: line 1 the .ico, then "hwnd<TAB>title" per window.
                var sb = new StringBuilder(IconRenderer.EnsureIco(iconDir, styleFor(d)));
                foreach (var h in windows)
                    sb.Append("\r\n").Append(h.ToInt64().ToString("X")).Append('\t').Append(Native.GetTitle(h).Replace("\t", " ").Replace("\r", " ").Replace("\n", " "));
                string state = sb.ToString();
                if (state != b.LastState)
                {
                    Directory.CreateDirectory(b.Dir);
                    File.WriteAllText(b.StatePath, state, Encoding.UTF8);
                    b.LastState = state;
                }

                if (b.Process == null || b.Process.HasExited) StartButton(b, d);
                foreach (var h in windows)
                {
                    NativeMethods.DeleteTab(h); // cheap; also covers anything the hooks missed
                    nowHidden.Add(h);
                }
            }
            hidden = nowHidden;

            var gone = new List<uint>();
            foreach (var pid in buttons.Keys) if (!pids.Contains(pid)) gone.Add(pid);
            foreach (var pid in gone) { StopButton(buttons[pid]); buttons.Remove(pid); }
        }

        void StartButton(Button b, DesignerWindow d)
        {
            try
            {
                string exe = Path.Combine(b.Dir, "DesignerIcons.exe");
                CopyIfChanged(Application.ExecutablePath, exe);
                var psi = new ProcessStartInfo(exe, "--button \"" + b.StatePath + "\" " + Process.GetCurrentProcess().Id);
                psi.UseShellExecute = false;
                psi.WorkingDirectory = b.Dir;
                b.Process = Process.Start(psi);
                log("button: started pid " + b.Process.Id + " for '" + d.Title + "'");
            }
            catch (Exception ex) { log("button: start failed: " + ex.Message); }
        }

        static void CopyIfChanged(string src, string dest)
        {
            var s = new FileInfo(src);
            var t = new FileInfo(dest);
            if (t.Exists && t.Length == s.Length && t.LastWriteTimeUtc == s.LastWriteTimeUtc) return;
            try { File.Copy(src, dest, true); File.SetLastWriteTimeUtc(dest, s.LastWriteTimeUtc); }
            catch (IOException) { if (!t.Exists) throw; } // an older copy still running; use it
        }

        void StopButton(Button b)
        {
            // Removing the state file tells the button to exit; it gives the Designer its button back.
            try { if (File.Exists(b.StatePath)) File.Delete(b.StatePath); } catch { }
        }

        public void Dispose()
        {
            foreach (var h in hooks) if (h != IntPtr.Zero) NativeMethods.UnhookWinEvent(h);
            hooks.Clear();
            foreach (var kv in buttons) StopButton(kv.Value);
            foreach (var h in hidden) if (NativeMethods.IsWindow(h)) NativeMethods.AddTab(h);
            hidden.Clear();
            foreach (var kv in buttons)
                if (kv.Value.Process != null) { try { kv.Value.Process.WaitForExit(3000); } catch { } }
            buttons.Clear();
        }

        /// Re-adds the Designers' own buttons, e.g. after a run that ended without cleaning up.
        public static void RestoreButtons(List<DesignerWindow> designers)
        {
            foreach (var d in designers) NativeMethods.AddTab(d.Hwnd);
        }

        void OnWinEvent(IntPtr hook, uint evt, IntPtr hwnd, int idObject, int idChild, uint thread, uint time)
        {
            if (hwnd != IntPtr.Zero && idObject == 0 /* OBJID_WINDOW */ && hidden.Contains(hwnd)) NativeMethods.DeleteTab(hwnd);
        }

        const uint EVENT_SYSTEM_MINIMIZEEND = 0x0017, EVENT_OBJECT_SHOW = 0x8002;
    }

    // ======================================================================= button process

    /// Runs as "DesignerIcons.exe --button <state file> <helper pid>": the taskbar button for one Designer,
    /// with a stand-in window per Designer window so they combine under that button.
    static class ButtonProcess
    {
        static IntPtr mainTarget, lastForeground;
        static readonly Dictionary<IntPtr, ProxyForm> forms = new Dictionary<IntPtr, ProxyForm>(); // Java window -> stand-in
        static string statePath;
        static DateTime stateStamp;
        static int helperPid;
        static NativeMethods.WinEventProc onForeground; // kept alive while the hook exists

        public static void Run(string state, int helper)
        {
            statePath = state;
            helperPid = helper;
            var targets = ReadState();
            if (targets == null || targets.Count == 0) return;
            mainTarget = targets[0].Key;
            if (!NativeMethods.IsWindow(mainTarget)) return;

            Application.EnableVisualStyles();
            lastTargets = targets;
            Apply(targets);

            onForeground = OnForeground;
            IntPtr hook = NativeMethods.SetWinEventHook(0x0003 /* EVENT_SYSTEM_FOREGROUND */, 0x0003, IntPtr.Zero, onForeground, 0, 0, 0);

            var timer = new Timer { Interval = 700 };
            timer.Tick += delegate { Check(); };
            timer.Start();
            Application.Run(); // no main form: ours must never be shown normally

            timer.Stop();
            NativeMethods.UnhookWinEvent(hook);
            foreach (var kv in forms)
            {
                kv.Value.CloseForGood();
                if (NativeMethods.IsWindow(kv.Key)) NativeMethods.AddTab(kv.Key); // give the Designer its buttons back
            }
        }

        static string iconPath;

        /// Line 1: the .ico; then "hwnd<TAB>title" per window, main window first.
        static List<KeyValuePair<IntPtr, string>> ReadState()
        {
            try
            {
                if (!File.Exists(statePath)) return null;
                stateStamp = File.GetLastWriteTimeUtc(statePath);
                var lines = File.ReadAllText(statePath, Encoding.UTF8).Split(new[] { "\r\n" }, StringSplitOptions.None);
                if (lines.Length < 2) return null;
                iconPath = lines[0];
                var list = new List<KeyValuePair<IntPtr, string>>();
                for (int i = 1; i < lines.Length; i++)
                {
                    int tab = lines[i].IndexOf('\t');
                    if (tab <= 0) continue;
                    list.Add(new KeyValuePair<IntPtr, string>(new IntPtr(Convert.ToInt64(lines[i].Substring(0, tab), 16)), lines[i].Substring(tab + 1)));
                }
                return list;
            }
            catch { return null; }
        }

        /// Creates, updates and removes stand-ins to match the Designer's current windows.
        static void Apply(List<KeyValuePair<IntPtr, string>> targets)
        {
            var keep = new HashSet<IntPtr>();
            foreach (var t in targets)
            {
                keep.Add(t.Key);
                ProxyForm f;
                if (!forms.TryGetValue(t.Key, out f))
                {
                    IntPtr target = t.Key;
                    f = new ProxyForm(delegate { OnClick(target); }, delegate { OnClose(target); });
                    forms[target] = f;
                }
                f.Update(t.Value, iconPath);
            }
            var gone = new List<IntPtr>();
            foreach (var h in forms.Keys) if (!keep.Contains(h)) gone.Add(h);
            foreach (var h in gone) { forms[h].CloseForGood(); forms.Remove(h); }
        }

        static List<KeyValuePair<IntPtr, string>> lastTargets;

        static void Check()
        {
            bool helperAlive;
            try { helperAlive = !Process.GetProcessById(helperPid).HasExited; } catch { helperAlive = false; }
            if (!helperAlive || !NativeMethods.IsWindow(mainTarget) || !File.Exists(statePath)) { Application.ExitThread(); return; }
            if (File.GetLastWriteTimeUtc(statePath) != stateStamp)
            {
                var targets = ReadState();
                if (targets != null) lastTargets = targets;
            }
            // Re-applying is cheap when nothing changed, and picks up a new display scaling (icon size).
            if (lastTargets != null) Apply(lastTargets);
        }

        static void OnForeground(IntPtr hook, uint evt, IntPtr hwnd, int idObject, int idChild, uint thread, uint time)
        {
            if (hwnd == IntPtr.Zero) return;
            var root = NativeMethods.GetAncestor(hwnd, 3 /* GA_ROOTOWNER */);
            if (root == IntPtr.Zero) root = hwnd;
            string cls = NativeMethods.ClassOf(root);
            // Clicking the taskbar briefly makes the taskbar (or one of our stand-ins) foreground; ignore that.
            if (cls == "Shell_TrayWnd" || cls == "Shell_SecondaryTrayWnd" || IsOurs(root)) return;
            lastForeground = root;
        }

        static bool IsOurs(IntPtr h)
        {
            foreach (var f in forms.Values) if (f.IsHandleCreated && f.Handle == h) return true;
            return false;
        }

        static void OnClick(IntPtr target)
        {
            if (lastForeground == target && !NativeMethods.IsIconic(target))
            {
                NativeMethods.ShowWindow(target, 6 /* SW_MINIMIZE */);
                lastForeground = IntPtr.Zero;
                return;
            }
            if (NativeMethods.IsIconic(target)) NativeMethods.ShowWindow(target, 9 /* SW_RESTORE */);
            NativeMethods.SetForegroundWindow(target);
        }

        static void OnClose(IntPtr target)
        {
            // Same as the window's own "Close window": Ignition asks about unsaved changes.
            NativeMethods.PostMessage(target, 0x0112 /* WM_SYSCOMMAND */, (IntPtr)0xF060 /* SC_CLOSE */, IntPtr.Zero);
        }
    }

    /// A window that only ever exists minimised, so all you see of it is its taskbar button.
    sealed class ProxyForm : Form
    {
        readonly Action onClick, onClose;
        string iconPath;
        int iconSize;
        IntPtr hicon;
        bool closing;

        public ProxyForm(Action onClick, Action onClose)
        {
            this.onClick = onClick;
            this.onClose = onClose;
            ShowInTaskbar = true;
            FormBorderStyle = FormBorderStyle.Sizable; // a normal frame, so the taskbar treats it as an app window
            StartPosition = FormStartPosition.Manual;
            Location = new Point(-32000, -32000);
            Size = new Size(200, 100);
        }

        public void Update(string title, string icoPath)
        {
            if (Text != title) Text = title;
            // Shown minimised and without focus; WinForms never "shows" it, so make sure it's visible.
            if (!NativeMethods.IsWindowVisible(Handle)) NativeMethods.ShowWindow(Handle, 7 /* SW_SHOWMINNOACTIVE */);
            int size = TaskbarProxies.TaskbarIconSize;
            if (icoPath == iconPath && size == iconSize) return;
            iconPath = icoPath;
            iconSize = size;
            // The .ico holds an image drawn at exactly this size; use it for both slots so whichever
            // the taskbar asks for needs no scaling.
            IntPtr newIcon = NativeMethods.LoadImage(IntPtr.Zero, icoPath, 1 /* IMAGE_ICON */, size, size, 0x10 /* LR_LOADFROMFILE */);
            if (newIcon == IntPtr.Zero) return;
            NativeMethods.SendMessage(Handle, 0x0080 /* WM_SETICON */, (IntPtr)0 /* ICON_SMALL */, newIcon);
            NativeMethods.SendMessage(Handle, 0x0080, (IntPtr)1 /* ICON_BIG */, newIcon);
            if (hicon != IntPtr.Zero) NativeMethods.DestroyIcon(hicon);
            hicon = newIcon;
        }

        public void CloseForGood()
        {
            closing = true;
            Close();
            Dispose();
            if (hicon != IntPtr.Zero) { NativeMethods.DestroyIcon(hicon); hicon = IntPtr.Zero; }
        }

        protected override void WndProc(ref Message m)
        {
            const int WM_SYSCOMMAND = 0x0112, WM_CLOSE = 0x0010, WM_ACTIVATE = 0x0006;
            if (m.Msg == WM_SYSCOMMAND)
            {
                int cmd = m.WParam.ToInt32() & 0xFFF0;
                if (cmd == 0xF120 /* SC_RESTORE */ || cmd == 0xF030 /* SC_MAXIMIZE */) { Fire(); return; }
                if (cmd == 0xF060 /* SC_CLOSE */) { onClose(); return; }
                if (cmd == 0xF020 /* SC_MINIMIZE */) return;
            }
            if (m.Msg == WM_CLOSE && !closing) { onClose(); return; }
            if (m.Msg == WM_ACTIVATE && (m.WParam.ToInt32() & 0xFFFF) != 0 && !closing)
            {
                // Activated another way (e.g. Alt-Tab): hand focus to the Designer.
                base.WndProc(ref m);
                BeginInvoke((Action)Fire);
                return;
            }
            base.WndProc(ref m);
        }

        // One taskbar click can deliver both WM_ACTIVATE and SC_RESTORE; act on the first only,
        // otherwise the second would see the Designer in front and minimise it again.
        int lastFire = Environment.TickCount - 10000;
        void Fire()
        {
            if (unchecked(Environment.TickCount - lastFire) < 400) return;
            lastFire = Environment.TickCount;
            onClick();
        }
    }

    // ======================================================================= Win32

    static class NativeMethods
    {
        public delegate void WinEventProc(IntPtr hook, uint evt, IntPtr hwnd, int idObject, int idChild, uint thread, uint time);

        [DllImport("user32.dll")] public static extern IntPtr SetWinEventHook(uint min, uint max, IntPtr mod, WinEventProc proc, uint pid, uint tid, uint flags);
        [DllImport("user32.dll")] public static extern bool UnhookWinEvent(IntPtr hook);
        [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
        [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
        [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
        [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
        [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
        [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr h, uint flags);
        [DllImport("user32.dll")] public static extern IntPtr SendMessage(IntPtr h, int msg, IntPtr wp, IntPtr lp);
        [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, int msg, IntPtr wp, IntPtr lp);
        [DllImport("user32.dll")] public static extern bool DestroyIcon(IntPtr h);
        [DllImport("user32.dll")] public static extern uint GetDpiForSystem();
        [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
        [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
        [DllImport("shcore.dll")] public static extern int GetDpiForMonitor(IntPtr monitor, int type, out uint dpiX, out uint dpiY);
        [DllImport("user32.dll")] public static extern IntPtr MonitorFromWindow(IntPtr h, uint flags);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr FindWindow(string cls, string title);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr LoadImage(IntPtr hinst, string name, uint type, int cx, int cy, uint flags);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder sb, int max);

        public static string ClassOf(IntPtr h)
        {
            var sb = new StringBuilder(256);
            GetClassName(h, sb, sb.Capacity);
            return sb.ToString();
        }

        [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr l);
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
        [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr h, uint cmd);
        [DllImport("user32.dll")] static extern IntPtr GetWindowLongPtr(IntPtr h, int index);
        delegate bool EnumProc(IntPtr h, IntPtr l);

        /// Java windows of the given processes that would get a taskbar button: visible, unowned
        /// (or forced onto the taskbar), and not tool windows.
        public static Dictionary<uint, List<IntPtr>> TaskbarWindowsOf(HashSet<uint> pids)
        {
            var result = new Dictionary<uint, List<IntPtr>>();
            EnumWindows(delegate (IntPtr h, IntPtr l)
            {
                uint pid;
                GetWindowThreadProcessId(h, out pid);
                if (!pids.Contains(pid) || !IsWindowVisible(h)) return true;
                if (!ClassOf(h).StartsWith("SunAwt", StringComparison.Ordinal)) return true;
                long ex = GetWindowLongPtr(h, -20 /* GWL_EXSTYLE */).ToInt64();
                bool appWindow = (ex & 0x40000 /* WS_EX_APPWINDOW */) != 0;
                bool tool = (ex & 0x80 /* WS_EX_TOOLWINDOW */) != 0;
                bool owned = GetWindow(h, 4 /* GW_OWNER */) != IntPtr.Zero;
                if (!appWindow && (tool || owned)) return true;
                List<IntPtr> list;
                if (!result.TryGetValue(pid, out list)) { list = new List<IntPtr>(); result[pid] = list; }
                list.Add(h);
                return true;
            }, IntPtr.Zero);
            return result;
        }

        // ---- taskbar buttons of any window (ITaskbarList) ----

        public static void DeleteTab(IntPtr hwnd) { WithTaskbar(delegate (ITaskbarList t) { t.DeleteTab(hwnd); }); }
        public static void AddTab(IntPtr hwnd) { WithTaskbar(delegate (ITaskbarList t) { t.AddTab(hwnd); }); }

        static ITaskbarList taskbar;
        static void WithTaskbar(Action<ITaskbarList> act)
        {
            try
            {
                if (taskbar == null) { taskbar = (ITaskbarList)new CTaskbarList(); taskbar.HrInit(); }
                act(taskbar);
            }
            catch { taskbar = null; }
        }

        [ComImport, Guid("56FDF344-FD6D-11d0-958A-006097C9A090")]
        class CTaskbarList { }

        [ComImport, Guid("56FDF342-FD6D-11d0-958A-006097C9A090"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface ITaskbarList
        {
            void HrInit();
            void AddTab(IntPtr hwnd);
            void DeleteTab(IntPtr hwnd);
            void ActivateTab(IntPtr hwnd);
            void SetActiveAlt(IntPtr hwnd);
        }
    }
}
