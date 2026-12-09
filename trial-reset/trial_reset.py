"""Reset the Ignition trial on every gateway that has a Designer open, a few seconds after it expires.

Works on Ignition 8.1, 8.3 and later:
  1. Finds gateways from the open Designers (the gateway address on each Designer's Java command
     line, plus Perspective pages on the CDP debug ports, see debug_ports.py), plus any gateways listed in
     trial-reset.json with "always_watch": true. Gateways with "ignore": true are skipped.
  2. Reads how long the trial has left (no login needed):
       8.3+: GET /data/api/v1/overview/banners
       8.1:  GET /data/status/trial
       other: reads the trial timer from the gateway home page in a headless browser
  3. A few seconds after it expires, opens the gateway in headless Edge/Chrome, logs in and clicks
     "Reset Trial" (the gateway only offers the button once the trial has fully expired).

Login credentials come from environment variables, never from a file. Gateways whose
credentials aren't set are skipped (a reset needs a login):
  IGNITION_USERNAME / IGNITION_PASSWORD   (default for every gateway)
Per gateway you can name different variables in trial-reset.json (see trial-reset.example.json).

Runs as a tray-runner service (see run() / MENU at the bottom), or on its own:
  python trial_reset.py            # watch and reset forever (Ctrl+C to stop)
  python trial_reset.py --status   # print time left on each watched gateway
  python trial_reset.py --once     # reset every watched gateway whose trial has expired, then exit
  python trial_reset.py --gateway http://host:8088 [--status|--once]   # one gateway, Designer or not
"""
import asyncio
import contextlib
import email.utils
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import websockets

# debug_ports is shared from the launcher (host/services/, on sys.path under the tray runner)
sys.path.append(str(Path(__file__).resolve().parent.parent / "host" / "services"))
import debug_ports  # noqa: E402

CONFIG_FILE = Path(__file__).parent / "trial-reset.json"
BANNERS_PATH = "/data/api/v1/overview/banners"   # 8.3+
TRIAL_STATUS_PATH = "/data/status/trial"          # 8.1
DEFAULT_USER_ENV = "IGNITION_USERNAME"
DEFAULT_PASS_ENV = "IGNITION_PASSWORD"

EXPIRY_GRACE_S = 5          # reset this long after expiry, so the gateway agrees it has expired
SCAN_S = 30                 # look for newly opened / closed Designers this often
API_RECHECK_S = 300         # re-read time left at least this often (catches manual resets)
PAGE_RECHECK_S = 900        # ...less often when that needs a headless browser (8.1)
IDLE_S = 600                # no trial running (licensed)
RETRY_S = 60                # after an error
LOGIN_FAIL_BACKOFF_S = 900  # after a rejected login, so a wrong password can't lock the account

# Never route gateway / local debug traffic through a system proxy (matches auto-injector.py)
_http = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class LoginError(RuntimeError):
    pass


class ApiUnsupported(Exception):
    pass


def _log(msg: str, log=print):
    log(f"[{time.strftime('%H:%M:%S')}] [Trial] {msg}")


def _fmt(s: float) -> str:
    s = max(0, int(s))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def normalize(url: str) -> str:
    parts = urlsplit(url.strip())
    return f"{parts.scheme}://{parts.netloc}".lower()


# ---------------------------------------------------------------- config & credentials

def load_config() -> dict:
    if not CONFIG_FILE.exists():
        return {}
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except ValueError as e:
        raise RuntimeError(f"{CONFIG_FILE.name} is not valid JSON: {e}") from None


def gateway_config(cfg: dict, gw: str) -> dict:
    for url, settings in (cfg.get("gateways") or {}).items():
        if normalize(url) == gw:
            return settings or {}
    return {}


def credentials(cfg: dict, gw: str) -> tuple[str, str] | None:
    g = gateway_config(cfg, gw)
    user = os.environ.get(g.get("username_env") or DEFAULT_USER_ENV)
    pw = os.environ.get(g.get("password_env") or DEFAULT_PASS_ENV)
    return (user, pw) if user and pw else None


def credential_env_names(cfg: dict, gw: str) -> str:
    g = gateway_config(cfg, gw)
    return f"{g.get('username_env') or DEFAULT_USER_ENV} / {g.get('password_env') or DEFAULT_PASS_ENV}"


# ---------------------------------------------------------------- which gateways to watch

# The Designer's JVM is launched with its gateway: 8.3+ "-Dignition.gateway.addr.0=", 8.1 "-Djavaws.sr.gateway.addr.0="
GATEWAY_ARG_RE = re.compile(r"-D(?:ignition|javaws\.sr)\.gateway\.addr\.0=(https?://[^\s\"]+)")


# When an 8.1 Designer switches project it relaunches its JVM "retargeted": the new command line
# has an ia.retarget.token but no gateway address, so the gateway is found from its connections.
_JAVA_PROCS_PS = (
    "Get-CimInstance Win32_Process -Filter \"Name='java.exe' or Name='javaw.exe'\" "
    "| ForEach-Object { [pscustomobject]@{ pid = $_.ProcessId; cmd = [string]$_.CommandLine } } "
    "| ConvertTo-Json -Compress"
)


def _split_endpoint(addr: str) -> tuple[str, int]:
    host, _, port = addr.rpartition(":")
    return host.strip("[]"), int(port)


def tcp_connections() -> tuple[dict[int, int], list[tuple[int, str, int]]]:
    """From netstat: ({listening port: pid}, [(pid, remote host, remote port)] for established connections)."""
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=30,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    out += subprocess.run(["netstat", "-ano", "-p", "TCPv6"], capture_output=True, text=True, timeout=30,
                          creationflags=subprocess.CREATE_NO_WINDOW).stdout
    listening, established = {}, []
    for line in out.splitlines():
        cols = line.split()
        if len(cols) != 5 or not cols[0].startswith("TCP") or not cols[4].isdigit():
            continue
        try:
            (_, lport), (rhost, rport) = _split_endpoint(cols[1]), _split_endpoint(cols[2])
        except ValueError:
            continue
        if cols[3] == "LISTENING":
            listening[lport] = int(cols[4])
        elif cols[3] == "ESTABLISHED":
            established.append((int(cols[4]), rhost, rport))
    return listening, established


# "host|port" -> (gateway URL or None, when probed); "not a gateway" is re-probed after ENDPOINT_RECHECK_S
_endpoint_cache: dict[str, tuple[str | None, float]] = {}
ENDPOINT_RECHECK_S = 600


def java_processes() -> list[dict]:
    """[{cmd, remotes}] for running Java processes; remotes ("host|port") only for retargeted Designers."""
    try:
        if sys.platform != "win32":
            out = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True, timeout=30).stdout
            return [{"cmd": line, "remotes": []} for line in out.splitlines()]
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _JAVA_PROCS_PS],
            capture_output=True, text=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout
        procs = json.loads(out or "[]")
        procs = [p for p in (procs if isinstance(procs, list) else [procs]) if isinstance(p, dict)]
    except Exception:
        return []
    retargeted = {p["pid"] for p in procs
                  if "ia.retarget.token" in (p.get("cmd") or "") and not GATEWAY_ARG_RE.search(p.get("cmd") or "")}
    conns: dict[int, set[str]] = {}
    if retargeted:
        try:
            listening, established = tcp_connections()
        except Exception:
            listening, established = {}, []
        for pid, host, port in established:
            if pid not in retargeted:
                continue
            # Skip loopback connections to the Designer's own sockets (or to nothing listening)
            if (host.startswith("127.") or host == "::1") and listening.get(port, pid) == pid:
                continue
            conns.setdefault(pid, set()).add(f"{host}|{port}")
    return [{"cmd": p.get("cmd") or "", "remotes": sorted(conns.get(p.get("pid"), ()))} for p in procs]


def java_command_lines() -> list[str]:
    return [p.get("cmd") or "" for p in java_processes()]


def gateway_at(endpoint: str) -> str | None:
    """The gateway URL listening at "host|port", if it answers like an Ignition gateway."""
    cached = _endpoint_cache.get(endpoint)
    if cached and (cached[0] or time.time() - cached[1] < ENDPOINT_RECHECK_S):
        return cached[0]
    host, _, port = endpoint.rpartition("|")
    if host in ("127.0.0.1", "::1"):
        host = "localhost"  # matches how local gateways are named in the config
    elif ":" in host:
        host = f"[{host}]"
    found = None
    for scheme in ("http", "https"):
        url = f"{scheme}://{host}:{port}"
        try:
            with _http.open(url + "/StatusPing", timeout=2) as r:
                if "state" in json.load(r):
                    found = url
                    break
        except Exception:
            continue
    _endpoint_cache[endpoint] = (found, time.time())
    return found


def designer_gateways() -> set[str]:
    """Gateways that currently have a Designer open (any version, Perspective or Vision)."""
    found = set()
    for proc in java_processes():
        cmd = proc.get("cmd") or ""
        m = GATEWAY_ARG_RE.search(cmd)
        if m and "DesignerStartupHook" in cmd:
            found.add(normalize(m.group(1)))
        for endpoint in proc.get("remotes") or []:
            gw = gateway_at(endpoint)
            if gw:
                found.add(normalize(gw))
    # Also the Perspective pages on the CDP ports, in case the process list couldn't be read
    try:
        endpoints = debug_ports.debug_endpoints()
    except Exception:
        endpoints = []
    for host, port in endpoints:
        try:
            with _http.open(f"http://{host}:{port}/json/list", timeout=2) as r:
                targets = json.load(r)
        except Exception:
            continue
        for t in targets:
            url = t.get("url", "")
            if url.startswith("http") and "/data/perspective/" in url:
                found.add(normalize(url))
    return found


def watched_gateways(cfg: dict) -> set[str]:
    gws = designer_gateways() if cfg.get("watch_designer_gateways", True) else set()
    for url, settings in (cfg.get("gateways") or {}).items():
        if (settings or {}).get("always_watch"):
            gws.add(normalize(url))
    for url, settings in (cfg.get("gateways") or {}).items():
        if (settings or {}).get("ignore"):
            gws.discard(normalize(url))
    return gws


# ---------------------------------------------------------------- time left

def reachable(gw: str) -> bool:
    try:
        with _http.open(gw + "/StatusPing", timeout=5):
            return True
    except urllib.error.HTTPError:
        return True  # it answered
    except Exception:
        return False


def api_seconds_left(gw: str) -> float | None:
    """8.3+: seconds left from the banners API (None = no trial). Raises ApiUnsupported on 8.1."""
    try:
        with _http.open(gw + BANNERS_PATH, timeout=10) as r:
            data = json.load(r)
            date_hdr = r.headers.get("Date")
    except urllib.error.HTTPError:
        raise ApiUnsupported() from None
    except ValueError:
        raise ApiUnsupported() from None
    if not isinstance(data, dict) or "banners" not in data:
        raise ApiUnsupported()
    # Measure against the gateway's clock so a remote gateway with clock skew still works
    now_ms = email.utils.parsedate_to_datetime(date_hdr).timestamp() * 1000 if date_hdr else time.time() * 1000
    for banner in data["banners"]:
        if banner.get("type") in ("trial", "incomplete-license"):  # both show the trial timer / reset
            expire = (banner.get("data") or {}).get("expireTime")
            if isinstance(expire, (int, float)):
                return max(0.0, (expire - now_ms) / 1000)
            # Once the trial has expired the banner stays but expireTime is null
            # (the gateway UI treats null as 0 seconds left: "Trial Expired")
            return 0.0
    return None


def status_seconds_left(gw: str) -> float | None:
    """8.1: seconds left from /data/status/trial (None = no trial). Raises ApiUnsupported if missing."""
    try:
        with _http.open(gw + TRIAL_STATUS_PATH, timeout=10) as r:
            data = json.load(r)
    except (urllib.error.HTTPError, ValueError):
        raise ApiUnsupported() from None
    if not isinstance(data, dict) or "remainingSeconds" not in data:
        raise ApiUnsupported()
    if data.get("expired"):
        return 0.0
    left = data.get("remainingSeconds")
    return float(left) if isinstance(left, (int, float)) and left > 0 else None


# ---------------------------------------------------------------- headless browser (CDP)

def find_browser(cfg: dict) -> str:
    if cfg.get("browser"):
        return cfg["browser"]
    candidates = []
    for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            candidates += [
                Path(base) / "Microsoft/Edge/Application/msedge.exe",
                Path(base) / "Google/Chrome/Application/chrome.exe",
            ]
    for c in candidates:
        if c.exists():
            return str(c)
    for name in ("msedge", "chrome", "google-chrome", "chromium"):
        if shutil.which(name):
            return shutil.which(name)
    raise RuntimeError('No Edge or Chrome found; set "browser" in trial-reset.json')


class Page:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0

    async def send(self, method: str, **params):
        self._id += 1
        msg_id = self._id
        await self.ws.send(json.dumps({"id": msg_id, "method": method, "params": params}))
        while True:  # ignore events; commands are sent one at a time
            msg = json.loads(await asyncio.wait_for(self.ws.recv(), 30))
            if msg.get("id") == msg_id:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error'].get('message')}")
                return msg.get("result", {})

    async def eval(self, expr: str):
        try:
            r = await self.send("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        except RuntimeError:
            return None  # e.g. execution context destroyed by a navigation
        if "exceptionDetails" in r:
            return None
        return r.get("result", {}).get("value")

    async def wait_for(self, expr: str, timeout: float, interval: float = 0.25):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            value = await self.eval(expr)
            if value:
                return value
            await asyncio.sleep(interval)
        return None

    async def navigate(self, url: str):
        await self.send("Page.navigate", url=url)
        await asyncio.sleep(0.5)
        await self.wait_for("document.readyState === 'complete'", 20)

    async def type_into(self, selector: str, text: str):
        """Focus a visible input and type into it. The text goes through CDP input, never into page JS."""
        ok = await self.eval(f"""(() => {{
            const el = [...document.querySelectorAll({json.dumps(selector)})].find({VISIBLE});
            if (!el) return false;
            el.focus(); el.select && el.select(); return true; }})()""")
        if not ok:
            raise RuntimeError(f"field {selector} not found")
        await self.send("Input.insertText", text=text)

    async def press_enter(self):
        for kind in ("keyDown", "keyUp"):
            await self.send("Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter",
                            windowsVirtualKeyCode=13, nativeVirtualKeyCode=13,
                            **({"text": "\r"} if kind == "keyDown" else {}))


VISIBLE = "(e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length))"

# Trial banner state, same text/labels in 8.1 and 8.3+ ("Trial Mode 1:23:45", "Reset Trial", "Log In to Reset")
STATE_JS = f"""(() => {{
  const visible = {VISIBLE};
  const label = e => (e.getAttribute('data-label') || e.innerText || e.value || '').trim();
  const clickables = [...document.querySelectorAll('button, a, [role="button"], input[type="button"], input[type="submit"]')].filter(visible);
  const reset = clickables.some(e => /^reset( trial)?$/i.test(label(e)));
  const text = document.body ? document.body.innerText : '';
  const m = text.match(/trial[\\s\\S]{{0,80}}?\\b(\\d{{1,2}}):(\\d{{2}}):(\\d{{2}})\\b/i);
  const expired = reset || /trial (has )?expired/i.test(text);
  const left = m ? (+m[1]) * 3600 + (+m[2]) * 60 + (+m[3]) : null;
  return (expired || left !== null) ? {{ expired, left: expired ? 0 : left, hasReset: reset }} : null;
}})()"""


def click_js(pattern: str) -> str:
    return f"""(() => {{
  const visible = {VISIBLE};
  const label = e => (e.getAttribute('data-label') || e.innerText || e.value || '').trim();
  const el = [...document.querySelectorAll('button, a, [role="button"], input[type="button"], input[type="submit"]')]
    .filter(visible).find(e => {pattern}.test(label(e)));
  if (!el) return false;
  el.click(); return true;
}})()"""


CLICK_RESET_JS = click_js("/^reset( trial)?$/i")
CLICK_LOGIN_JS = click_js("/^(log ?in|sign ?in)( to reset)?$/i")  # 8.3+: "Log In to Reset", 8.1: "Sign in to Reset"
# The login page's CONTINUE is a div, not a button
CLICK_CONTINUE_JS = f"""(() => {{
  const el = [...document.querySelectorAll('.submit-button, button[type="submit"], [role="button"], button')]
    .filter({VISIBLE}).find(e => /continue|log ?in|sign ?in|submit/i.test(e.innerText) && !/exit|cancel/i.test(e.innerText));
  if (!el) return false;
  el.click(); return true;
}})()"""
VISIBLE_PASSWORD_JS = f"[...document.querySelectorAll('input[type=\"password\"]')].some({VISIBLE})"
VISIBLE_USERNAME_JS = f"[...document.querySelectorAll('input[name=\"username\"]')].some({VISIBLE})"


@contextlib.asynccontextmanager
async def headless_page(cfg: dict):
    profile = tempfile.mkdtemp(prefix="ignition-trial-")
    args = [find_browser(cfg), "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profile}",
            "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync",
            "--no-proxy-server", "--window-size=1400,900", "about:blank"]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    try:
        port_file = Path(profile) / "DevToolsActivePort"
        for _ in range(100):
            if port_file.exists() and port_file.read_text().strip():
                break
            if proc.poll() is not None:
                raise RuntimeError("headless browser exited on start")
            await asyncio.sleep(0.15)
        else:
            raise RuntimeError("headless browser did not start")
        port = int(port_file.read_text().split()[0])
        with _http.open(f"http://127.0.0.1:{port}/json/list", timeout=5) as r:
            ws_url = next(t["webSocketDebuggerUrl"] for t in json.load(r) if t.get("type") == "page")
        async with websockets.connect(ws_url, max_size=None) as ws:
            yield Page(ws)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
        for _ in range(20):  # child processes can hold the profile open for a moment
            try:
                shutil.rmtree(profile)
                break
            except OSError:
                await asyncio.sleep(0.25)
        shutil.rmtree(profile, ignore_errors=True)


async def read_state(page: Page, timeout: float = 20):
    """Trial banner state on the current page, or None if there is no trial banner (licensed)."""
    return await page.wait_for(STATE_JS, timeout)


async def login(page: Page, user: str, pw: str):
    if not await page.wait_for(VISIBLE_USERNAME_JS + " || " + VISIBLE_PASSWORD_JS, 20):
        raise RuntimeError("login page did not appear")
    if await page.eval(VISIBLE_USERNAME_JS):
        await page.type_into('input[name="username"]', user)
        await page.press_enter()
        if not await page.wait_for(VISIBLE_PASSWORD_JS, 3):
            await page.eval(CLICK_CONTINUE_JS)
            if not await page.wait_for(VISIBLE_PASSWORD_JS, 12):
                raise LoginError("username was not accepted")
    await page.type_into('input[type="password"]', pw)
    await page.press_enter()
    # 8.3+ logs in under /idp/..., 8.1 also passes through /web/idp-log-in
    left_login = r"!/\/idp[\/-]|log-?in/i.test(location.pathname)"
    if not await page.wait_for(left_login, 3):
        await page.eval(CLICK_CONTINUE_JS)
        if not await page.wait_for(left_login, 17):
            raise LoginError("username or password was rejected")
    await page.wait_for("document.readyState === 'complete'", 10)


async def browser_seconds_left(cfg: dict, gw: str) -> float | None:
    async with headless_page(cfg) as page:
        await page.navigate(gw + "/")
        state = await read_state(page)
        return None if state is None else float(state["left"])


async def browser_reset(cfg: dict, gw: str) -> str:
    """Log in and click Reset Trial. Returns 'reset', 'not-expired' or 'no-trial'."""
    async with headless_page(cfg) as page:
        await page.navigate(gw + "/")
        state = await read_state(page)
        if state is None:
            return "no-trial"
        if not state["expired"]:
            return "not-expired"
        if not state["hasReset"]:
            creds = credentials(cfg, gw)
            if not creds:
                raise LoginError(f"set the {credential_env_names(cfg, gw)} environment variables")
            if not await page.eval(CLICK_LOGIN_JS):
                await page.navigate(gw + "/web/login")
            await login(page, *creds)
            state = await read_state(page, 10)
            if not (state and state["hasReset"]):
                await page.navigate(gw + "/")
                state = await read_state(page)
            if not (state and state["hasReset"]):
                raise RuntimeError("logged in, but there is no Reset Trial button "
                                   "(does this user have gateway write permission?)")
        await page.eval(CLICK_RESET_JS)
        if not await page.wait_for(f"(() => {{ const s = {STATE_JS}; return s && !s.expired && s.left > 60; }})()", 20):
            raise RuntimeError("clicked Reset Trial, but the trial still shows as expired")
        return "reset"


# ---------------------------------------------------------------- per-gateway logic

CHECKS = {"api": api_seconds_left, "8.1": status_seconds_left}


def seconds_left(cfg: dict, gw: str, st: dict) -> float | None:
    """Time left, using the first method this gateway supports (remembered in st['mode'])."""
    for mode, check in CHECKS.items():
        if st.get("mode") in (None, mode):
            try:
                left = check(gw)
                st["mode"] = mode
                return left
            except ApiUnsupported:
                pass
    st["mode"] = "page"
    return asyncio.run(browser_seconds_left(cfg, gw))


def reset_now(cfg: dict, gw: str, log=print, st: dict | None = None) -> bool:
    """Reset gw if its trial has expired. Returns True if it was reset."""
    if st is None:  # manual reset: check cheaply first, only open a browser when it's due
        if not reachable(gw):
            _log(f"{gw}: unreachable; nothing to reset.", log)
            return False
        left = seconds_left(cfg, gw, {})
        if left is None or left > 0:
            _log(f"{gw}: {'no trial running' if left is None else f'trial has {_fmt(left)} left, not expired yet'}; nothing to reset.", log)
            return False
    result = asyncio.run(browser_reset(cfg, gw))
    if result == "reset":
        _log(f"{gw}: trial expired and was reset.", log)
        return True
    _log(f"{gw}: {'trial has not expired yet' if result == 'not-expired' else 'no trial running'}; nothing to reset.", log)
    return False


def check_gateway(cfg: dict, gw: str, st: dict, log=print):
    """Read time left, reset if expired, and set st['next'] to when to look again."""
    now = time.time()

    def note(state: str, msg: str):
        if st.get("last") != state:
            _log(f"{gw}: {msg}", log)
        st["last"] = state

    if not reachable(gw):
        note("unreachable", f"gateway unreachable; retrying every {RETRY_S}s.")
        st["next"] = now + RETRY_S
        return

    left = seconds_left(cfg, gw, st)
    if left is None:
        note("no-trial", f"no trial running (licensed?); checking again every {IDLE_S // 60} min.")
        st["next"] = now + IDLE_S
        return

    if left > 0:
        note("running", f"trial has {_fmt(left)} left; resetting {EXPIRY_GRACE_S}s after it expires"
                        f"{' (reading the gateway page)' if st['mode'] == 'page' else ''}.")
        recheck = PAGE_RECHECK_S if st["mode"] == "page" else API_RECHECK_S
        st["next"] = now + min(left + EXPIRY_GRACE_S, recheck)
        return

    st["last"] = "expired"
    try:
        reset_now(cfg, gw, log, st)
        st["next"] = time.time() + 5  # re-read the new time left
    except LoginError as e:
        _log(f"{gw}: reset failed, login problem: {e}. Next try in {LOGIN_FAIL_BACKOFF_S // 60} min.", log)
        st["next"] = time.time() + LOGIN_FAIL_BACKOFF_S
    except Exception as e:
        _log(f"{gw}: reset failed: {e}. Retrying in {RETRY_S}s.", log)
        st["next"] = time.time() + RETRY_S


def watch(stop: threading.Event, log=print, only: str | None = None) -> None:
    """Watch gateways with an open Designer (or just `only`) and reset each trial when it expires."""
    _log(f"Watching {only or 'gateways with an open Designer'}; resetting trials {EXPIRY_GRACE_S}s after they expire.", log)
    states: dict[str, dict] = {}
    skipped: set[str] = set()
    while not stop.is_set():
        try:
            cfg = load_config()
            found = {only} if only else watched_gateways(cfg)
        except Exception as e:
            _log(str(e), log)
            stop.wait(RETRY_S)
            continue

        # A reset needs a login, so gateways without credentials are left alone
        gws = {gw for gw in found if credentials(cfg, gw)}
        for gw in sorted(found - gws - skipped):
            _log(f"{gw}: skipped, {credential_env_names(cfg, gw)} not set.", log)
        skipped = found - gws

        for gone in set(states) - gws:
            _log(f"{gone}: {'credentials no longer set' if gone in found else 'no Designer open any more'}; stopped watching.", log)
            del states[gone]
        for gw in sorted(gws):
            if gw not in states:
                states[gw] = {"next": 0.0}
            st = states[gw]
            if time.time() >= st["next"]:
                try:
                    check_gateway(cfg, gw, st, log)
                except Exception as e:
                    _log(f"{gw}: check failed: {e}", log)
                    st["next"] = time.time() + RETRY_S

        wake = min((s["next"] for s in states.values()), default=time.time() + SCAN_S)
        stop.wait(max(1.0, min(wake - time.time(), SCAN_S)))


def reset_expired_now(log=print, only: str | None = None) -> None:
    """Reset every watched gateway whose trial has expired (tray 'Reset Trial Now' and --once)."""
    cfg = load_config()
    gws = {only} if only else watched_gateways(cfg)
    if not gws:
        _log("No open Designers (and no always_watch gateways) found.", log)
    for gw in sorted(gws):
        if not credentials(cfg, gw):
            _log(f"{gw}: skipped, {credential_env_names(cfg, gw)} not set.", log)
            continue
        try:
            reset_now(cfg, gw, log)
        except Exception as e:
            _log(f"{gw}: reset failed: {e}", log)



# ---------------------------------------------------------------- tray-runner service interface
# The launcher (host/backgroundScript.py) loads this as a service: trial-reset/component.json lists it.

NAME = "Trial Reset"


def run(stop: threading.Event, log) -> None:
    watch(stop, log=log)


MENU = {
    "Reset Trial Now": lambda log: reset_expired_now(log=log),
}



def main() -> int:
    args = sys.argv[1:]
    only = None
    if "--gateway" in args:
        i = args.index("--gateway")
        if i + 1 >= len(args):
            print("--gateway needs a URL, e.g. --gateway http://localhost:8088")
            return 2
        only = normalize(args[i + 1])

    if "--status" in args:
        cfg = load_config()
        gws = {only} if only else watched_gateways(cfg)
        if not gws:
            _log("No open Designers (and no always_watch gateways) found.")
        for gw in sorted(gws):
            st: dict = {}
            try:
                if not reachable(gw):
                    _log(f"{gw}: unreachable.")
                    continue
                left = seconds_left(cfg, gw, st)
                how = {"api": "8.3+ API", "8.1": "8.1 status", "page": "gateway page"}[st["mode"]]
                creds = "set" if credentials(cfg, gw) else "NOT set, so this gateway is skipped"
                state = "no trial running" if left is None else ("expired" if left <= 0 else f"{_fmt(left)} left")
                _log(f"{gw}: {state} (via {how}; {credential_env_names(cfg, gw)} {creds}).")
            except Exception as e:
                _log(f"{gw}: {e}")
        return 0

    if "--once" in args:
        reset_expired_now(only=only)
        return 0

    stop = threading.Event()
    try:
        watch(stop, only=only)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
