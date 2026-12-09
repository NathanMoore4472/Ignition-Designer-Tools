import importlib.util
import os
import signal
import subprocess
import sys
import threading
import time
from PIL import Image, ImageDraw
import pystray

BASE_DIR = os.path.dirname(os.path.abspath(__file__))   # host/
ROOT_DIR = os.path.dirname(BASE_DIR)                     # the repository: components live next to host/
TARGET_SCRIPT = os.path.join(BASE_DIR, "auto-injector.py")
LOG_FILE = os.path.join(ROOT_DIR, "background_script.log")
SERVICES_DIR = os.path.join(BASE_DIR, "services")        # the launcher's own services (debug ports, Java agents)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
import components  # noqa: E402
stop_event = threading.Event()
restart_event = threading.Event()
reload_lock = threading.Lock()
proc_lock = threading.Lock()
log_lock = threading.Lock()
current_proc = None
tray_icon = None
services_stop = threading.Event()  # replaced on each reload; set to stop the running services
service_threads = []
loaded_services = []  # the service modules currently loaded (for their shutdown hooks on Quit)


def create_icon_image():
    for icon_name in ("icon.png", "icon.jpg", "icon.ico"):
        icon_path = os.path.join(ROOT_DIR, icon_name)
        if os.path.exists(icon_path):
            # Image.open is lazy and keeps the file handle open for the life of the
            # image, which locks icon.ico while the tray runs (breaking git checkouts).
            # Copy it into memory and let the with-block close the file.
            with Image.open(icon_path) as img:
                return img.copy()
    img = Image.new("RGB", (64, 64), color=(30, 144, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([16, 16, 48, 48], fill=(255, 255, 255))
    return img


def run_existing_script():
    global current_proc

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8:replace"  # log file is UTF-8; never crash on odd characters

    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        creationflags = 0

    while not stop_event.is_set():
        log_line(f"\n[{time.strftime('%H:%M:%S')}] Launching {TARGET_SCRIPT}")

        # The child's output goes through a pipe and is written by log_line, the one writer
        # for the log. Handing the child the log file directly let it overwrite lines written
        # by the tray and services: an inherited Windows handle writes at its own offset
        # instead of appending.
        with proc_lock:
            current_proc = subprocess.Popen(
                [sys.executable, TARGET_SCRIPT],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=creationflags,
            )
        reader = threading.Thread(target=pipe_to_log, args=(current_proc.stdout,), daemon=True)
        reader.start()

        while current_proc.poll() is None:
            if stop_event.wait(0.5):
                break

        if stop_event.is_set():
            try:
                current_proc.wait(timeout=11.0)
            except Exception:
                pass

        reader.join(timeout=2.0)  # write the child's last lines (cleanup messages) first
        exit_code = current_proc.poll()
        log_line(f"[{time.strftime('%H:%M:%S')}] Script exited (code {exit_code}).")

        # Reload requested: relaunch immediately instead of waiting
        if restart_event.is_set():
            restart_event.clear()
            continue

        if stop_event.wait(5):
            break


def pipe_to_log(stream):
    try:
        for raw in iter(stream.readline, b""):
            log_line(raw.decode("utf-8", errors="replace").rstrip("\r\n"))
    except Exception:
        pass


def stop_child_process(proc, timeout=10.0):
    if proc is None or proc.poll() is not None:
        return

    # 1. Send "quit" via stdin pipe so the child wakes up immediately
    try:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.write(b"quit\n")
            proc.stdin.flush()
            proc.stdin.close()
    except Exception:
        pass

    # 2. Send OS signal as fallback
    try:
        if sys.platform == "win32":
            os.kill(proc.pid, signal.CTRL_BREAK_EVENT)
        else:
            os.kill(proc.pid, signal.SIGINT)
    except ProcessLookupError:
        return
    except Exception:
        pass

    # Give the child script time to run CLEANUP_JS and detach CDP
    try:
        proc.wait(timeout=timeout)
        return
    except subprocess.TimeoutExpired:
        pass

    # Force-kill only if still running after grace period
    try:
        proc.terminate()
        proc.wait(timeout=2)
    except (subprocess.TimeoutExpired, Exception):
        try:
            proc.kill()
        except Exception:
            pass


def open_terminal(icon, item):
    if sys.platform == "win32":
        ps_cmd = f"Get-Content -Path '{LOG_FILE}' -Tail 100 -Wait"
        cmd = f'start "Python Script Output" powershell -NoExit -Command "{ps_cmd}"'
        subprocess.Popen(cmd, shell=True)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-a", "Terminal", LOG_FILE])
    else:
        subprocess.Popen(["x-terminal-emulator", "-e", f"tail -n 100 -f '{LOG_FILE}'"])


def _reload_worker():
    # Non-blocking guard so repeated clicks don't stack up reloads
    if not reload_lock.acquire(blocking=False):
        return
    try:
        log_line(f"\n[{time.strftime('%H:%M:%S')}] Reload requested: cleaning sessions and reloading scripts and services...")
        restart_event.set()
        # Services stop alongside the injector's cleanup, then reload once both are done
        services_done = threading.Thread(target=stop_services, daemon=True)
        services_done.start()
        # Graceful stop runs CLEANUP_JS in every tab and detaches (which also drops
        # the on-new-document scripts); the runner loop then relaunches the injector,
        # which re-reads the scripts folder.
        with proc_lock:
            stop_child_process(current_proc, timeout=10.0)
        services_done.join()
        if not stop_event.is_set():
            start_services()
    finally:
        reload_lock.release()


def reload_scripts(icon, item):
    if stop_event.is_set():
        return
    # Run off the tray thread so the menu stays responsive during cleanup
    threading.Thread(target=_reload_worker, daemon=True).start()


def log_line(msg):
    # The one writer for the log; called from several threads (injector output, services, menu)
    with log_lock:
        with open(LOG_FILE, "a", encoding="utf-8") as log_f:
            log_f.write(msg + "\n")


def service_paths():
    """host/services/*.py, then the services each component lists in its component.json."""
    paths = []
    if os.path.isdir(SERVICES_DIR):
        paths += [os.path.join(SERVICES_DIR, f) for f in sorted(os.listdir(SERVICES_DIR))
                  if f.endswith(".py") and not f.startswith("_")]
    paths += [str(p) for p in components.service_files(log=log_line)]
    return paths


def load_services():
    """Import every service file that defines run(stop_event, log) and/or a MENU dict.

    Files starting with "_" are skipped, and files without run/MENU are treated as helpers
    (services can import them, since host/services/ is on sys.path).
    """
    services = []
    if SERVICES_DIR not in sys.path:
        sys.path.insert(0, SERVICES_DIR)
    for path in service_paths():
        filename = os.path.basename(path)
        name = filename[:-3]
        try:
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
        except Exception as e:
            log_line(f"[{time.strftime('%H:%M:%S')}] Service {filename} failed to load: {e!r}")
            continue
        if callable(getattr(module, "run", None)) or getattr(module, "MENU", None):
            services.append(module)
            log_line(f"[{time.strftime('%H:%M:%S')}] Loaded service: {service_name(module)}")
    return services


def service_name(module):
    return getattr(module, "NAME", module.__name__)


def run_service(module, stop):
    try:
        module.run(stop, log_line)
    except Exception as e:
        log_line(f"[{time.strftime('%H:%M:%S')}] Service {service_name(module)} stopped: {e!r}")


def start_services():
    """(Re)load the services, start their run() threads and put their MENU items in the tray menu."""
    global services_stop
    services_stop = threading.Event()
    service_threads.clear()
    service_items = []
    loaded_services[:] = load_services()
    for module in loaded_services:
        if callable(getattr(module, "run", None)):
            t = threading.Thread(target=run_service, args=(module, services_stop), daemon=True,
                                 name=f"service-{module.__name__}")
            t.start()
            service_threads.append(t)
        for label, action in (getattr(module, "MENU", None) or {}).items():
            service_items.append(menu_item(module, label, action))
    if tray_icon is not None:
        tray_icon.menu = build_menu(service_items)
        tray_icon.update_menu()
    return service_items


def stop_services(timeout=30.0):
    services_stop.set()
    deadline = time.time() + timeout
    for t in service_threads:
        t.join(max(0.0, deadline - time.time()))
        if t.is_alive():
            log_line(f"[{time.strftime('%H:%M:%S')}] {t.name} didn't stop within {timeout:.0f}s; starting the new one anyway.")


def build_menu(service_items):
    return pystray.Menu(
        pystray.MenuItem("Show Terminal", open_terminal, default=True),
        pystray.MenuItem("Reload Scripts", reload_scripts),
        *([pystray.Menu.SEPARATOR] + service_items if service_items else []),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", quit_app),
    )


def menu_item(module, label, action):
    """A MENU entry: a callable becomes an item, a dict of them becomes a submenu."""
    if isinstance(action, dict):
        return pystray.MenuItem(label, pystray.Menu(*[menu_item(module, k, v) for k, v in action.items()]))
    return pystray.MenuItem(label, service_menu_action(module, label, action))


def service_menu_action(module, label, action):
    def worker():
        try:
            action(log_line)
        except Exception as e:
            log_line(f"[{time.strftime('%H:%M:%S')}] {service_name(module)} > {label} failed: {e!r}")

    # Run off the tray thread so the menu stays responsive
    return lambda icon, item: threading.Thread(target=worker, daemon=True).start()


def quit_app(icon, item):
    stop_event.set()
    services_stop.set()
    # Only on Quit (not on Reload): services may define shutdown(log), e.g. to close an app they started
    for module in loaded_services:
        if callable(getattr(module, "shutdown", None)):
            try:
                module.shutdown(log_line)
            except Exception as e:
                log_line(f"[{time.strftime('%H:%M:%S')}] {service_name(module)} shutdown failed: {e!r}")
    with proc_lock:
        stop_child_process(current_proc, timeout=10.0)
    icon.stop()


def main():
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%H:%M:%S')}] Tray runner started.\n")

    t = threading.Thread(target=run_existing_script, daemon=True)
    t.start()

    global tray_icon
    menu = build_menu(start_services())
    tray_icon = pystray.Icon("designer-tools", create_icon_image(), "Designer Tools", menu)
    tray_icon.run()


if __name__ == "__main__":
    main()