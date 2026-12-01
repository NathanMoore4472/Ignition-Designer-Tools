"""Give each Designer its own Chromium debug port, so the injector can reach every open Designer.

Every Designer starts its embedded Chromium engines with --remote-debugging-port=9222 unless its JVM
is given -Dignition.jxBrowser.debugPort=<port>. A port can only be bound once (once on 127.0.0.1 and
once on [::1]), so with several Designers open only the first one launched could be reached on 9222.

This tool sets that JVM argument per gateway in the Designer Launcher's config
(~/.ignition/clientlauncher-data/designer-launcher.json), checks each port is free, and can pick free
ports automatically. A new port takes effect the next time that Designer is launched.

The injector (auto-injector.py) and the trial-reset service look for Designers on every port in
DEBUG_PORTS, so keep the ports you assign inside that range.

Tray menu: "Designer Debug Ports..." opens the editor. On its own:
  python debug_ports.py                     # open the editor
  python debug_ports.py --status            # print each gateway's port and whether it is free
  python debug_ports.py --auto [--dry-run]  # pick free ports for every gateway and save them
                                            # (add --close-launcher if the Designer Launcher is open)

The Designer Launcher writes its own copy of the config back when it closes, so saving while it is
open would be undone. The editor offers to close it, save, and reopen it.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

PORT_FIRST = 9222
PORT_LAST = 9241
DEBUG_PORTS = range(PORT_FIRST, PORT_LAST + 1)  # where the injector looks for Designers
DEFAULT_PORT = 9222                              # Ignition's own default
PROP = "ignition.jxBrowser.debugPort"
ARG_RE = re.compile(r"^\s*-D" + re.escape(PROP) + r"=(.*?)\s*$")
CMD_PORT_RE = re.compile(r"-D" + re.escape(PROP) + r"=(\d+)")
# The Designer's JVM is launched with its gateway: 8.3+ "-Dignition.gateway.addr.0=", 8.1 "-Djavaws.sr.gateway.addr.0="
GATEWAY_ARG_RE = re.compile(r"-D(?:ignition|javaws\.sr)\.gateway\.addr\.0=(https?://[^\s\"]+)")
LAUNCHER_FILE = Path.home() / ".ignition" / "clientlauncher-data" / "designer-launcher.json"
BACKUP_FILE = LAUNCHER_FILE.with_name(LAUNCHER_FILE.name + ".debugports.bak")
# The Designer Launcher keeps the config in memory and writes it back when it closes, which undoes
# any change made while it is open. So saving closes it first (and reopens it afterwards).
LAUNCHER_MAIN = "ignition.launcher.designer.DesignerLauncher"
LAUNCHER_EXE_RE = re.compile(r'-Dlaunch4j\.exefile="?([^"]+?\.exe)"?(?:\s|$)', re.I)
LAUNCHER_NOTE = ("The Designer Launcher is open. It writes its own copy of these settings back when it closes, "
                 "which would undo changes saved now. Save will offer to close it first and reopen it after.")

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
LEVELS = ("ok", "warn", "error")


def _log(msg: str, log=print):
    log(f"[{time.strftime('%H:%M:%S')}] [Debug Ports] {msg}")


def normalize(url: str) -> str:
    parts = urlsplit((url or "").strip())
    return f"{parts.scheme}://{parts.netloc}".lower()


def parse_port(value) -> int | None:
    try:
        port = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return port if 1024 <= port <= 65535 else None


# ---------------------------------------------------------------- what is listening

def listeners() -> dict[int, list[tuple[str, int]]]:
    """{port: [(local address, pid)]} for every listening TCP socket (IPv4 and IPv6)."""
    out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=30,
                         creationflags=_NO_WINDOW).stdout
    found: dict[int, list[tuple[str, int]]] = {}
    for line in out.splitlines():
        cols = line.split()
        if len(cols) != 5 or cols[0] != "TCP" or cols[3] != "LISTENING" or not cols[4].isdigit():
            continue
        addr, _, port = cols[1].rpartition(":")
        if port.isdigit():
            found.setdefault(int(port), []).append((addr.strip("[]"), int(cols[4])))
    return found


def debug_endpoints() -> list[tuple[str, int]]:
    """(host, port) of every loopback listener in DEBUG_PORTS: where a Designer engine may be.

    Asking the OS beats probing: on Windows a refused connection to localhost takes ~2 s.
    """
    if sys.platform != "win32":
        return [(host, DEFAULT_PORT) for host in ("127.0.0.1", "[::1]")]
    found = set()
    for port, socks in listeners().items():
        if port not in DEBUG_PORTS:
            continue
        for addr, _ in socks:
            if addr in ("127.0.0.1", "0.0.0.0"):
                found.add(("127.0.0.1", port))
            elif addr in ("::1", "::"):
                found.add(("[::1]", port))
    return sorted(found)


_PROCS_PS = (
    "Get-CimInstance Win32_Process | ForEach-Object { [pscustomobject]@{ pid = $_.ProcessId; "
    "ppid = $_.ParentProcessId; name = [string]$_.Name; "
    "cmd = $(if ($_.Name -match '^(java|javaw)\\.exe$') { [string]$_.CommandLine } else { '' }) } } "
    "| ConvertTo-Json -Compress"
)


class Snapshot:
    """Listening ports, processes and open Designers at one moment."""

    def __init__(self):
        self.listeners = listeners() if sys.platform == "win32" else {}
        self.procs: dict[int, dict] = {}
        if sys.platform == "win32":
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PROCS_PS],
                                 capture_output=True, text=True, timeout=60, creationflags=_NO_WINDOW).stdout
            procs = json.loads(out or "[]")
            for p in procs if isinstance(procs, list) else [procs]:
                if isinstance(p, dict) and isinstance(p.get("pid"), int):
                    self.procs[p["pid"]] = p
        # Open Designer JVMs: pid -> (gateway, port it asked for)
        self.designers: dict[int, tuple[str, int]] = {}
        for pid, p in self.procs.items():
            cmd = p.get("cmd") or ""
            m = GATEWAY_ARG_RE.search(cmd)
            if m and "DesignerStartupHook" in cmd:
                port = CMD_PORT_RE.search(cmd)
                self.designers[pid] = (normalize(m.group(1)), int(port.group(1)) if port else DEFAULT_PORT)
        # Open Designer Launchers (any installed version): designerlauncher.exe hands over to its
        # bundled javaw.exe running ...launcher.designer.DesignerLauncher, then exits
        self.launchers: dict[int, str] = {}
        for pid, p in self.procs.items():
            cmd = p.get("cmd") or ""
            if LAUNCHER_MAIN in cmd:
                exe = LAUNCHER_EXE_RE.search(cmd)
                self.launchers[pid] = exe.group(1) if exe else ""
            elif re.fullmatch(r"designerlauncher\.exe", p.get("name") or "", re.I):
                self.launchers[pid] = ""

    @property
    def launcher_open(self) -> bool:
        return bool(self.launchers)

    def designer_of(self, pid: int) -> str | None:
        """Gateway of the Designer that owns pid (the JVM itself or one of its Chromium processes)."""
        for _ in range(4):
            if pid in self.designers:
                return self.designers[pid][0]
            pid = (self.procs.get(pid) or {}).get("ppid")
            if not pid:
                return None
        return None

    def holders(self, port: int) -> list[tuple[str | None, str]]:
        """[(Designer gateway or None, description)] of what listens on port."""
        seen, result = set(), []
        for _, pid in self.listeners.get(port, []):
            if pid in seen:
                continue
            seen.add(pid)
            gw = self.designer_of(pid)
            name = (self.procs.get(pid) or {}).get("name") or "a process"
            result.append((gw, f"the {gw} Designer" if gw else f"{name} (PID {pid})"))
        return result

    def designer_ports(self, gateway: str) -> set[int]:
        """Ports the open Designers of gateway asked for (set when each was launched)."""
        return {port for gw, port in self.designers.values() if gw == gateway}


def close_launchers(launchers: dict[int, str], timeout: float = 20) -> bool:
    """Close the Designer Launcher windows politely (as clicking X does) and wait for them to exit.
    They write their config while closing, so only edit the file after this returns True."""
    if not launchers:
        return True
    ids = ",".join(str(pid) for pid in launchers)
    ps = (f"$ps = Get-Process -Id {ids} -ErrorAction SilentlyContinue; "
          f"$ps | ForEach-Object {{ [void]$_.CloseMainWindow() }}; "
          f"$ok = $true; $ps | ForEach-Object {{ if (-not $_.WaitForExit({int(timeout * 1000)})) {{ $ok = $false }} }}; "
          f"if ($ok) {{ 'closed' }} else {{ 'still open' }}")
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                         text=True, timeout=timeout + 30, creationflags=_NO_WINDOW).stdout
    return "closed" in out


def reopen_launchers(launchers: dict[int, str]) -> None:
    for exe in sorted({exe for exe in launchers.values() if exe and Path(exe).exists()}):
        subprocess.Popen([exe], cwd=str(Path(exe).parent), close_fds=True)


# ---------------------------------------------------------------- the launcher config

def load_launcher() -> dict:
    if not LAUNCHER_FILE.exists():
        raise RuntimeError(f"Designer Launcher config not found: {LAUNCHER_FILE}")
    return json.loads(LAUNCHER_FILE.read_text(encoding="utf-8"))


def _arg_port(args) -> int | str | None:
    """The debug port set in a jvm.arguments list: int, the raw text if invalid, or None if not set."""
    for arg in args or []:
        m = ARG_RE.match(str(arg))
        if m:
            return parse_port(m.group(1)) or m.group(1)
    return None


def entries(data: dict) -> list[dict]:
    """One dict per gateway in the launcher: name, gateway, port (as configured now)."""
    default = _arg_port(((data.get("global") or {}).get("client.defaults") or {}).get("jvm.arguments"))
    default = default if isinstance(default, int) else DEFAULT_PORT
    result = []
    for i, app in enumerate(data.get("applications") or []):
        explicit = _arg_port(app.get("jvm.arguments"))
        result.append({
            "index": i,
            "name": app.get("name") or f"Gateway {i + 1}",
            "gateway": normalize(((app.get("gateway.info") or {}).get("gateway.address")) or ""),
            "explicit": explicit is not None,
            "port": explicit if explicit is not None else default,
        })
    return result


def changed_ports(rows: list[dict], ports: list) -> dict[tuple[str, str], int]:
    """{(name, gateway): port} for the rows whose valid proposed port differs from the current one."""
    return {(r["name"], r["gateway"]): parse_port(p) for r, p in zip(rows, ports)
            if parse_port(p) is not None and parse_port(p) != r["port"]}


def save(changes: dict[tuple[str, str], int], log=print) -> int:
    """Write {(name, gateway): port} into the launcher config. Re-reads the file first, so only the
    debug-port argument of those gateways changes. Returns how many gateways were changed."""
    data = load_launcher()
    changed = 0
    for app in data.get("applications") or []:
        key = (app.get("name") or "", normalize(((app.get("gateway.info") or {}).get("gateway.address")) or ""))
        if key not in changes:
            continue
        args = [a for a in (app.get("jvm.arguments") or []) if str(a).strip() and not ARG_RE.match(str(a))]
        args.append(f"-D{PROP}={changes[key]}")
        if args != app.get("jvm.arguments"):
            app["jvm.arguments"] = args
            changed += 1
    if not changed:
        return 0
    BACKUP_FILE.write_bytes(LAUNCHER_FILE.read_bytes())
    tmp = LAUNCHER_FILE.with_name(LAUNCHER_FILE.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, LAUNCHER_FILE)
    _log(f"Saved {changed} gateway(s) to {LAUNCHER_FILE} (previous version in {BACKUP_FILE.name}).", log)
    return changed


# ---------------------------------------------------------------- checks

def assess(rows: list[dict], ports: list, snap: Snapshot) -> list[tuple[str, str]]:
    """(level, message) per row for the proposed ports (ints, or raw text from the editor)."""
    parsed = [parse_port(p) for p in ports]
    port_of = {row["gateway"]: p for row, p in zip(rows, parsed)}
    results = []
    for row, port in zip(rows, parsed):
        if port is None:
            results.append(("error", "Not a valid port (1024-65535)"))
            continue
        same = [r["name"] for r, q in zip(rows, parsed) if q == port and r is not row]
        if same:
            results.append(("error", f"Same port as {', '.join(same) if len(same) <= 2 else f'{len(same)} other gateways'}"))
            continue
        level, notes = "ok", []
        holders = snap.holders(port)
        others = [(gw, desc) for gw, desc in holders if gw != row["gateway"]]
        if not others:
            notes.append("In use by this gateway's Designer" if holders else "Free")
        for gw, desc in others:
            if gw and port_of.get(gw) not in (None, port):
                # That Designer moves to another port when it is relaunched
                level = max(level, "warn", key=LEVELS.index)
                notes.append(f"Held by {desc} until it is relaunched")
            else:
                level = "error"
                notes.append(f"In use by {desc}")
        if port not in DEBUG_PORTS:
            level = max(level, "warn", key=LEVELS.index)
            notes.append(f"Outside {PORT_FIRST}-{PORT_LAST}: the injector won't look here")
        running = snap.designer_ports(row["gateway"])
        if running and port not in running:
            level = max(level, "warn", key=LEVELS.index)
            notes.append(f"Open Designer uses {', '.join(map(str, sorted(running)))}; relaunch it to apply")
        results.append((level, "; ".join(notes)))
    return results


def auto_assign(rows: list[dict], ports: list, snap: Snapshot) -> list[int | None]:
    """A unique, free port in DEBUG_PORTS for every row, keeping current ports where they work."""
    parsed = [parse_port(p) for p in ports]
    result: list[int | None] = [None] * len(rows)
    taken: set[int] = set()

    def blocked(port: int, row: dict) -> bool:
        return port in taken or any(gw != row["gateway"] for gw, _ in snap.holders(port))

    # 1. Ports an open Designer of the same gateway is actually listening on
    for i, (row, port) in enumerate(zip(rows, parsed)):
        if port in DEBUG_PORTS and any(gw == row["gateway"] for gw, _ in snap.holders(port)) and port not in taken:
            result[i] = port
            taken.add(port)
    # 2. Other current ports that are valid, in range and free
    for i, (row, port) in enumerate(zip(rows, parsed)):
        if result[i] is None and port in DEBUG_PORTS and not blocked(port, row):
            result[i] = port
            taken.add(port)
    # 3. The lowest free port for the rest
    for i, row in enumerate(rows):
        if result[i] is None:
            result[i] = next((p for p in DEBUG_PORTS if not blocked(p, row)), None)
            if result[i] is not None:
                taken.add(result[i])
    return result


# ---------------------------------------------------------------- editor window

_window_lock = threading.Lock()
COLORS = {"ok": "#2e7d32", "warn": "#b26a00", "error": "#c62828"}


def open_editor(log=print) -> None:
    if not _window_lock.acquire(blocking=False):
        _log("The Debug Ports window is already open.", log)
        return
    try:
        _run_editor(log)
    finally:
        _window_lock.release()


def _run_editor(log) -> None:
    import tkinter as tk
    from tkinter import messagebox, ttk

    rows = entries(load_launcher())
    root = tk.Tk()
    root.title("Designer Debug Ports")
    root.minsize(760, 200)
    try:
        root.iconbitmap(str(Path(__file__).resolve().parent.parent / "icon.ico"))
    except Exception:
        pass

    frame = ttk.Frame(root, padding=12)
    frame.grid(sticky="nsew")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)
    frame.columnconfigure(3, weight=1)

    ttk.Label(frame, wraplength=740, justify="left", text=(
        "Each Designer needs its own debug port for the toolbar to be injected. "
        f"Use ports {PORT_FIRST}-{PORT_LAST}. A new port takes effect the next time that Designer is launched."
    )).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 10))

    for col, title in enumerate(("Gateway", "Address", "Port", "Status")):
        ttk.Label(frame, text=title, font=("Segoe UI", 9, "bold")).grid(row=1, column=col, sticky="w", padx=(0, 12))

    state = {"snap": None}
    port_vars, status_labels = [], []
    for i, row in enumerate(rows, start=2):
        ttk.Label(frame, text=row["name"]).grid(row=i, column=0, sticky="w", padx=(0, 12), pady=2)
        ttk.Label(frame, text=row["gateway"] or "?").grid(row=i, column=1, sticky="w", padx=(0, 12))
        var = tk.StringVar(value=str(row["port"]))
        ttk.Spinbox(frame, from_=1024, to=65535, width=7, textvariable=var).grid(row=i, column=2, sticky="w", padx=(0, 12))
        lbl = tk.Label(frame, text="Checking...", anchor="w", justify="left", wraplength=360)
        lbl.grid(row=i, column=3, sticky="w")
        port_vars.append(var)
        status_labels.append(lbl)

    note = ttk.Label(frame, text="", foreground="#b26a00", wraplength=740, justify="left")
    note.grid(row=len(rows) + 2, column=0, columnspan=4, sticky="w", pady=(10, 0))

    def recheck(*_):
        snap = state["snap"]
        if snap is None:
            return
        for lbl, (level, text) in zip(status_labels, assess(rows, [v.get() for v in port_vars], snap)):
            lbl.configure(text=text, fg=COLORS[level])

    def refresh():
        note.configure(text="Checking ports...")
        root.update_idletasks()
        try:
            state["snap"] = Snapshot()
        except Exception as e:
            note.configure(text=f"Couldn't read the open ports: {e}")
            return
        note.configure(text=LAUNCHER_NOTE if state["snap"].launcher_open else "")
        recheck()

    def auto():
        if state["snap"] is None:
            refresh()
        for var, port in zip(port_vars, auto_assign(rows, [v.get() for v in port_vars], state["snap"])):
            if port is not None:
                var.set(str(port))
        recheck()

    def do_save():
        refresh()
        values = [v.get() for v in port_vars]
        results = assess(rows, values, state["snap"])
        if any(level == "error" for level, _ in results):
            if not messagebox.askyesno("Designer Debug Ports", "Some ports have problems (shown in red). Save anyway?", parent=root):
                return
        changes = changed_ports(rows, values)
        launchers = dict(state["snap"].launchers) if changes else {}
        if launchers:
            if not messagebox.askokcancel("Designer Debug Ports", (
                    "The Designer Launcher is open. It writes its own copy of these settings back when it "
                    "closes, which would undo this change.\n\nClose the Designer Launcher, save, and reopen it?"),
                    parent=root):
                return
            note.configure(text="Closing the Designer Launcher...")
            root.update_idletasks()
            if not close_launchers(launchers):
                note.configure(text=LAUNCHER_NOTE)
                messagebox.showerror("Designer Debug Ports", "The Designer Launcher didn't close (is a dialog "
                                     "open in it?). Close it yourself, then click Save again.", parent=root)
                return
        try:
            count = save(changes, log)
        except Exception as e:
            messagebox.showerror("Designer Debug Ports", f"Couldn't save: {e}", parent=root)
            return
        finally:
            if launchers:
                reopen_launchers(launchers)
        for k, p in changes.items():
            _log(f"{k[0]} ({k[1]}): debug port {p}.", log)
        relaunch = [r["name"] for r in rows if (r["name"], r["gateway"]) in changes
                    and state["snap"].designer_ports(r["gateway"])]
        msg = f"Saved {count} gateway(s)." if count else "Nothing to save."
        if launchers:
            msg += " The Designer Launcher was closed for the save and reopened."
        if relaunch:
            msg += "\n\nRelaunch these open Designers to use their new port:\n  " + "\n  ".join(relaunch)
        messagebox.showinfo("Designer Debug Ports", msg, parent=root)
        rows[:] = entries(load_launcher())
        refresh()  # the reopened launcher has new process ids

    buttons = ttk.Frame(frame)
    buttons.grid(row=len(rows) + 3, column=0, columnspan=4, sticky="e", pady=(12, 0))
    ttk.Button(buttons, text="Auto-assign", command=auto).pack(side="left", padx=4)
    ttk.Button(buttons, text="Re-check", command=refresh).pack(side="left", padx=4)
    ttk.Button(buttons, text="Save", command=do_save).pack(side="left", padx=4)
    ttk.Button(buttons, text="Close", command=root.destroy).pack(side="left", padx=4)

    for var in port_vars:
        var.trace_add("write", recheck)

    # Bring the window to the front (it is opened from the tray, which doesn't own the foreground)
    root.attributes("-topmost", True)
    root.after(300, lambda: root.attributes("-topmost", False))
    root.focus_force()
    root.after(50, refresh)
    root.mainloop()


# ---------------------------------------------------------------- tray-runner service interface
# backgroundScript.py loads every services/*.py that defines run() and/or MENU (see README).

NAME = "Debug Ports"

MENU = {
    "Designer Debug Ports...": lambda log: open_editor(log),
}


def print_status(rows, ports, snap):
    for row, port, (level, text) in zip(rows, ports, assess(rows, ports, snap)):
        print(f"{row['name']:<28} {row['gateway']:<42} {str(port):>6}  {level.upper():<5} {text}")


def main() -> int:
    args = sys.argv[1:]
    if "--status" in args or "--auto" in args:
        rows = entries(load_launcher())
        snap = Snapshot()
        ports = [r["port"] for r in rows]
        if "--auto" in args:
            ports = auto_assign(rows, ports, snap)
            changes = changed_ports(rows, ports)
            if "--dry-run" not in args:
                if changes and snap.launcher_open:
                    if "--close-launcher" not in args:
                        print("The Designer Launcher is open; it writes its own copy of the settings back when it "
                              "closes, undoing this. Close it first, or add --close-launcher to close and reopen it.")
                        return 1
                    if not close_launchers(snap.launchers):
                        print("The Designer Launcher didn't close; close it yourself and try again.")
                        return 1
                    try:
                        save(changes)
                    finally:
                        reopen_launchers(snap.launchers)
                else:
                    save(changes)
            else:
                print("Dry run, nothing saved. Would set:")
        print_status(rows, ports, snap)
        return 0
    open_editor()
    return 0


if __name__ == "__main__":
    sys.exit(main())
