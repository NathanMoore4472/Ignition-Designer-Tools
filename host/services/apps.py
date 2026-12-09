"""Runs the helper apps that components declare ("app" in component.json) and puts their menus in the tray.

A component's app is a separate program with no tray icon of its own while the launcher runs it, for
example designer-icons (C#: icon rendering, an editor window, stand-in taskbar buttons):

    "app": {
      "path": "bin/DesignerIcons.exe",          # relative to the component's folder
      "args": ["--no-tray"],                    # how to start it under the launcher
      "menu": {"Edit icons...": "edit", ...}    # tray menu label -> command
    }

The app's side of the contract: "<exe> --command <name>" hands a command to the running copy and exits
with code 0 if it was accepted. "ping" must answer while it runs, "exit" closes it cleanly, and
"hide-tray" hides a tray icon it may have (when the launcher adopts a copy started by hand).

The launcher starts the app if it isn't running, adopts a copy that already runs, starts it again if it
dies, and closes it on Quit (not on Reload Scripts, so a reload doesn't restart it).
"""

import ctypes
import subprocess
import sys
import threading
import time
from pathlib import Path

import components

NAME = "Apps"
CHECK_S = 10            # how often to check the app is still running
RETRY_S = 60            # wait before trying again after a failed start
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

_procs: dict[str, subprocess.Popen] = {}   # exe -> process we started (lost on reload; then we ping)
_lock = threading.Lock()


def _ts():
    return time.strftime("%H:%M:%S")


def apps(log=print) -> list[tuple[str, Path, dict]]:
    """(component name, exe path, app settings) for each component with an app."""
    found = []
    for c in components.find(log):
        app = c.data.get("app")
        if isinstance(app, dict) and app.get("path"):
            found.append((c.name, c.folder / app["path"], app))
    return found


def send(exe: Path, command: str, timeout: float = 10) -> bool:
    """Hands a command to the running app; True if it accepted it."""
    try:
        result = subprocess.run([str(exe), "--command", command], capture_output=True, text=True,
                                timeout=timeout, creationflags=_NO_WINDOW, cwd=str(exe.parent))
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _running(exe: Path) -> bool:
    proc = _procs.get(str(exe))
    if proc is not None:
        if proc.poll() is None:
            return True
        _procs.pop(str(exe), None)
    return send(exe, "ping")


def _start(name: str, exe: Path, app: dict, log) -> bool:
    try:
        proc = subprocess.Popen([str(exe), *app.get("args", [])], cwd=str(exe.parent),
                                creationflags=_NO_WINDOW, close_fds=True)
    except OSError as e:
        log(f"[{_ts()}] {name}: can't start {exe.name}: {e}")
        return False
    for _ in range(20):          # up to ~5 s to answer
        time.sleep(0.25)
        if proc.poll() is not None:
            break
        if send(exe, "ping", timeout=3):
            _procs[str(exe)] = proc
            log(f"[{_ts()}] {name}: started {exe.name}")
            return True
    if proc.poll() is not None:
        # The app is single-instance: a copy that can't take commands (an older build, or one started from
        # another folder) makes ours exit at once.
        log(f"[{_ts()}] {name}: {exe.name} exited at once; another copy that doesn't take commands is "
            f"probably running (e.g. an older build). Close it and the launcher starts this one.")
    else:
        log(f"[{_ts()}] {name}: {exe.name} started but doesn't answer commands.")
    return False


def run(stop: threading.Event, log) -> None:
    next_try: dict[str, float] = {}
    adopted: set[str] = set()
    warned: set[str] = set()
    while not stop.is_set():
        for name, exe, app in apps(log):
            key = str(exe)
            if not exe.is_file():
                if key not in warned:
                    warned.add(key)
                    log(f"[{_ts()}] {name}: {exe} not found; build it first (see its README).")
                continue
            if key in next_try and time.time() < next_try[key]:
                continue                         # waiting to retry a failed start: don't ping meanwhile
            with _lock:
                if _running(exe):
                    if key not in _procs and key not in adopted:
                        adopted.add(key)
                        send(exe, "hide-tray")   # one started by hand: the launcher's menu replaces its icon
                        log(f"[{_ts()}] {name}: using the copy already running.")
                    continue
                adopted.discard(key)
                if time.time() >= next_try.get(key, 0):
                    quiet = key in next_try      # failed before: don't repeat the same message every minute
                    if _start(name, exe, app, (lambda m: None) if quiet else log):
                        next_try.pop(key, None)
                    else:
                        next_try[key] = time.time() + RETRY_S
        stop.wait(CHECK_S)


def shutdown(log) -> None:
    """Quit: close the apps (each restores what it changed, e.g. the Designers' own icons)."""
    for name, exe, _ in apps(log):
        if exe.is_file() and send(exe, "exit"):
            log(f"[{_ts()}] {name}: closed {exe.name}")
            proc = _procs.pop(str(exe), None)
            if proc is not None:
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    pass


def _menu_action(name: str, exe: Path, command: str):
    def action(log):
        if sys.platform == "win32":
            # Let the app bring its window (e.g. the icon editor) to the front: this process got the click.
            ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY
        if not send(exe, command):
            log(f"[{_ts()}] {name}: '{command}' wasn't accepted ({exe.name} not running?)")
    return action


def _build_menu() -> dict:
    menu = {}
    for name, exe, app in apps(log=lambda m: None):
        items = {label: _menu_action(name, exe, cmd) for label, cmd in (app.get("menu") or {}).items()}
        if items:
            menu[name] = items       # a submenu per app
    return menu


MENU = _build_menu()


if __name__ == "__main__":
    for name, exe, app in apps():
        print(f"{name}: {exe} exists={exe.is_file()} running={_running(exe) if exe.is_file() else False}")
