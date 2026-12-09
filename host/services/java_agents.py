"""Attaches the Java agents that components list ("agents" in component.json) to every open Designer.

The Perspective side of the Designer is reached over the CDP debug ports (auto-injector.py); the Swing side
(Tag Browser, menus, ...) needs code inside the Designer's JVM, which a Java agent provides. An agent jar is
attached with the JDK's jcmd (JVMTI.agent_load) once a Designer has a project open, with the jar's path as
its agent args, and again when the jar changes or the Designer opens another project. An agent is expected
to replace the copy it finds running (see tag-browser-tools: AgentEntry).

Needs a full JDK on this PC (Ignition's bundled runtimes can receive an agent but have no jcmd). Looked for
in DESIGNER_TOOLS_JDK, JAVA_HOME, jcmd on PATH, then a portable JDK in any component's module/.tools/.

Windows only: Designers are found by their window title "<project> - <gateway> - Ignition Designer".
"""

import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

import components

NAME = "Java Agents"
SCAN_S = 3
TITLE_SUFFIX = " - Ignition Designer"
# Outside the repository, and without spaces in the usual case: jcmd passes the path through its own
# command parser, and Designers keep the jar they loaded open until they exit.
CACHE_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "IgnitionDesignerTools" / "agent-cache"
STATE_FILE = CACHE_DIR / "attached.json"
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

_lock = threading.Lock()
_staged: dict[str, tuple] = {}   # source jar -> (size, mtime, staged path)


def _ts():
    return time.strftime("%H:%M:%S")


# ---- finding Designers ----------------------------------------------------------------

def designers() -> dict[int, str]:
    """pid -> main window title, for each Designer with a project open."""
    if sys.platform != "win32":
        return {}
    user32 = ctypes.windll.user32
    found = {}
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls, 64)
        if cls.value != "SunAwtFrame":
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value.lstrip("* ")   # "*" marks unsaved changes
        if title.endswith(TITLE_SUFFIX):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found[pid.value] = title
        return True

    user32.EnumWindows(proc(visit), 0)
    return found


# ---- JDK and jars ---------------------------------------------------------------------

def find_jcmd():
    homes = [os.environ.get("DESIGNER_TOOLS_JDK"), os.environ.get("JAVA_HOME")]
    on_path = shutil.which("jcmd")
    if on_path:
        homes.append(str(Path(on_path).resolve().parent.parent))
    homes += [str(p) for p in sorted(components.ROOT.glob("*/module/.tools/jdk-*"), reverse=True)]
    for home in homes:
        if home:
            exe = Path(home) / "bin" / ("jcmd.exe" if sys.platform == "win32" else "jcmd")
            if exe.is_file():
                return str(exe)
    return None


def stage(jar: Path) -> str:
    """A content-versioned copy of the jar in CACHE_DIR (rebuilding the original never hits a locked file)."""
    st = jar.stat()
    key = str(jar)
    cached = _staged.get(key)
    if cached and cached[0] == st.st_size and cached[1] == st.st_mtime and Path(cached[2]).is_file():
        return cached[2]
    data = jar.read_bytes()
    digest = hashlib.md5(data).hexdigest()[:10]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    dest = CACHE_DIR / f"{jar.stem}-{digest}.jar"
    if not dest.exists():
        dest.write_bytes(data)
    for old in CACHE_DIR.glob(f"{jar.stem}-*.jar"):
        if old != dest:
            try:
                old.unlink()
            except OSError:
                pass   # still loaded by a running Designer
    _staged[key] = (st.st_size, st.st_mtime, str(dest))
    return str(dest)


def attach(jcmd: str, pid: int, jar: str, command: str = "") -> tuple[bool, str]:
    args = jar + ("|" + command if command else "")
    try:
        out = subprocess.run([jcmd, str(pid), "JVMTI.agent_load", f'"{jar}"', f'"{args}"'],
                             capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, repr(e)
    text = (out.stdout + out.stderr).strip()
    return out.returncode == 0 and "return code: 0" in text, text


# ---- state: what has been attached where (kept across launcher restarts and reloads) ------

def _load_state() -> dict[str, list[str]]:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(state: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps(state, indent=1), encoding="utf-8")
    except OSError:
        pass


def scan(jcmd, log, state) -> bool:
    """One pass: attach whatever is missing. Returns whether the state changed."""
    jars = components.agent_jars(log=log)
    if not jars:
        return False
    staged = []
    for jar in jars:
        try:
            staged.append(stage(jar))
        except OSError as e:
            log(f"[{_ts()}] Java agents: can't stage {jar}: {e}")
    open_now = designers()
    changed = False
    for pid in [p for p in state if int(p) not in open_now]:
        del state[pid]
        changed = True
    for pid, title in open_now.items():
        sent = state.setdefault(str(pid), [])
        for jar in staged:
            key = f"{jar}|{title}"
            if key in sent:
                continue
            sent.append(key)
            changed = True
            ok, detail = attach(jcmd, pid, jar)
            project = title[: -len(TITLE_SUFFIX)]
            log(f"[{_ts()}] Java agents: {Path(jar).name} -> pid {pid} ({project}): "
                + ("loaded" if ok else f"failed: {detail}"))
    return changed


def run(stop: threading.Event, log) -> None:
    if sys.platform != "win32":
        return
    jcmd = None
    warned = False
    while not stop.is_set():
        if components.agent_jars(log=log):
            jcmd = jcmd or find_jcmd()
            if jcmd is None:
                if not warned:
                    warned = True
                    log(f"[{_ts()}] Java agents: no JDK found (set DESIGNER_TOOLS_JDK); not attaching.")
            else:
                with _lock:
                    state = _load_state()
                    try:
                        if scan(jcmd, log, state):
                            _save_state(state)
                    except Exception as e:
                        log(f"[{_ts()}] Java agents: {e!r}")
        stop.wait(SCAN_S)


def reattach(log) -> None:
    """Menu: attach every agent to every open Designer again (each replaces its running copy)."""
    with _lock:
        _save_state({})
    log(f"[{_ts()}] Java agents: re-attaching to all open Designers.")


MENU = {
    "Re-attach Java agents": reattach,
}


if __name__ == "__main__":
    print("jcmd:", find_jcmd())
    print("agent jars:", [str(j) for j in components.agent_jars()])
    for pid, title in designers().items():
        print(f"Designer pid {pid}: {title}")
    print("attached (state):", json.dumps(_load_state(), indent=1))
