import asyncio
import json
import signal
import sys
import threading
import urllib.request
from pathlib import Path
import websockets
import datetime
import time

# When stdout is redirected to a file (tray runner) Windows defaults to cp1252, and printing
# a console message with e.g. "≈" or emoji raised UnicodeEncodeError, which dropped the CDP
# connection. Always write UTF-8 and never fail on an unencodable character.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Each Designer starts its embedded Chromium engines on one debug port: 9222, or the one set with
# -Dignition.jxBrowser.debugPort (8.1) / -Dignition.client.jxBrowser.debugPort (8.3+) (host/services/debug_ports.py sets a different one per gateway, so
# several Designers can be open at once). A Designer has more than one engine on that port: the
# first to bind gets 127.0.0.1, the next falls back to [::1], and which engine holds the
# Perspective pages varies per launch. So every (address, port) found listening in
# debug_ports.DEBUG_PORTS gets its own watcher.
sys.path.insert(0, str(Path(__file__).parent / "services"))
import debug_ports  # noqa: E402
import components  # noqa: E402  (host/, the script's own folder)

SCAN_S = 2  # look for newly started / stopped Designer engines this often

# Never route local debug traffic through a system proxy
_http = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# Runtime.enable replays the page's whole console history; ignore anything logged
# before we attached (keyed by session id, value = epoch ms at attach time)
attach_times: dict[str, float] = {}
# Page scripts come from every component that has a "scripts" folder (see components.py)

# ---- File bridge for the injected scripts ----
# Page scripts can't touch the disk, so each page gets a CDP binding: calling
# window.__designerToolsBridge(JSON) raises Runtime.bindingCalled here, the request is handled
# below, and the answer goes back through window.__designerToolsBridgeReply(...).
# Only <name>.json files directly inside PRESETS_DIR can be listed / read / written / deleted.
BRIDGE_BINDING = "__designerToolsBridge"
BRIDGE_REPLY = "__designerToolsBridgeReply"
PRESETS_DIR = components.presets_dir() or (Path(__file__).parent / "presets")
PRESET_MAX_BYTES = 1_000_000
_BAD_NAME_CHARS = set('<>:"/\\|?*')
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def _preset_path(name) -> Path:
    """presets/<name>.json for a safe name, else ValueError."""
    if not isinstance(name, str):
        raise ValueError("missing preset name")
    name = name.strip()
    if (not name or len(name) > 100 or name.startswith(".") or name.endswith(".")
            or any(c in _BAD_NAME_CHARS or ord(c) < 32 for c in name)
            or name.split(".")[0].upper() in _RESERVED_NAMES):
        raise ValueError(f"not a valid preset name: {name!r}")
    path = (PRESETS_DIR / f"{name}.json").resolve()
    if path.parent != PRESETS_DIR.resolve():
        raise ValueError(f"not a valid preset name: {name!r}")
    return path


def handle_bridge_request(req: dict):
    """Run one bridge request; returns the result or raises with a message for the page."""
    op = req.get("op")
    if op == "listPresets":
        if not PRESETS_DIR.is_dir():
            return []
        return sorted((f.stem for f in PRESETS_DIR.glob("*.json") if f.is_file()), key=str.casefold)
    if op == "readPreset":
        path = _preset_path(req.get("name"))
        if not path.is_file():
            raise ValueError(f"presets/{path.name} doesn't exist")
        return path.read_text(encoding="utf-8")
    if op == "writePreset":
        path = _preset_path(req.get("name"))
        data = req.get("data")
        if not isinstance(data, str) or len(data.encode("utf-8")) > PRESET_MAX_BYTES:
            raise ValueError("preset data missing or too large")
        layout = json.loads(data)  # only valid JSON is written, pretty-printed for diffs
        if not isinstance(layout, dict):
            raise ValueError("preset data must be a JSON object")
        PRESETS_DIR.mkdir(parents=True, exist_ok=True)
        existed = path.exists()
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(layout, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(path)
        return {"updated": existed}
    if op == "deletePreset":
        path = _preset_path(req.get("name"))
        if path.is_file():
            path.unlink()
        return True
    raise ValueError(f"unknown request: {op!r}")


async def answer_bridge_call(ws, msg_id: int, session_id: str, params: dict, label: str) -> int:
    """Handle Runtime.bindingCalled from a page and send the reply back into it."""
    try:
        req = json.loads(params.get("payload") or "{}")
    except Exception:
        return msg_id
    if not isinstance(req, dict):
        return msg_id
    reply = {"id": req.get("id")}
    try:
        reply["result"] = await asyncio.to_thread(handle_bridge_request, req)
        reply["ok"] = True
        if req.get("op") in ("writePreset", "deletePreset"):
            print(f"[Presets] {req.get('op')} {req.get('name')!r} from {label}")
    except Exception as exc:
        reply["ok"] = False
        reply["error"] = str(exc) or type(exc).__name__
        print(f"[Presets] {req.get('op')} failed: {reply['error']}")
    expression = f"window.{BRIDGE_REPLY} && window.{BRIDGE_REPLY}({json.dumps(reply)})"
    eval_params = {"expression": expression}
    if params.get("executionContextId"):
        eval_params["contextId"] = params["executionContextId"]
    return await send_cdp(ws, "Runtime.evaluate", msg_id, session_id=session_id, params=eval_params)
IGNORED_TITLES = {"DrawingEditor"}

# JS snippet to strip all injected UI, listeners, observers, and globals from a live tab
CLEANUP_JS = r"""
(() => {
  let removedAny = false;
  if (window.__toolbarUnshift) {
    // "Dock above ruler" moves the view editor down; put it back first
    window.__toolbarUnshift();
    delete window.__toolbarUnshift;
    removedAny = true;
  }
  if (document.getElementById('__ignition-custom-toolbar-strip')) {
    document.getElementById('__ignition-custom-toolbar-strip').remove();
    removedAny = true;
  }
  if (document.getElementById('__ignition-custom-toolbar-host')) {
    document.getElementById('__ignition-custom-toolbar-host').remove();
    removedAny = true;
  }
  if (document.getElementById('__ignition-custom-toolbar-menu')) {
    document.getElementById('__ignition-custom-toolbar-menu').remove();
    removedAny = true;
  }
  if (document.getElementById('__ignition-custom-toolbar-restore')) {
    document.getElementById('__ignition-custom-toolbar-restore').remove();
    removedAny = true;
  }
  if (window.__customPropsCleanup) {
    window.__customPropsCleanup();
    removedAny = true;
  }
  if (document.getElementById('__ignition-custom-props-panel')) {
    document.getElementById('__ignition-custom-props-panel').remove();
    removedAny = true;
  }
  if (window.__toolbarDockObserver) {
    window.__toolbarDockObserver.disconnect();
    delete window.__toolbarDockObserver;
    removedAny = true;
  }
  if (window.__toolbarMenuCloser) {
    window.removeEventListener('pointerdown', window.__toolbarMenuCloser, true);
    delete window.__toolbarMenuCloser;
    removedAny = true;
  }
  if (window.__toolbarZoomHandler) {
    window.removeEventListener('resize', window.__toolbarZoomHandler);
    window.visualViewport?.removeEventListener('resize', window.__toolbarZoomHandler);
    delete window.__toolbarZoomHandler;
    removedAny = true;
  }
  if (window.__toolbarKeyHandler) {
    window.removeEventListener('keydown', window.__toolbarKeyHandler, true);
    delete window.__toolbarKeyHandler;
    removedAny = true;
  }
  if (window.__centerSelectionHandler) {
    window.removeEventListener('keydown', window.__centerSelectionHandler, true);
    delete window.__centerSelectionHandler;
    removedAny = true;
  }
  if (window.__centerSelectionObserver) {
    window.__centerSelectionObserver.disconnect();
    delete window.__centerSelectionObserver;
    removedAny = true;
  }
  if (window.__selectionObserver) {
    window.__selectionObserver.disconnect();
    delete window.__selectionObserver;
    removedAny = true;
  }
  if (window.__centerSelectionInteractionHandler) {
    window.removeEventListener('mousedown', window.__centerSelectionInteractionHandler, true);
    window.removeEventListener('pointerdown', window.__centerSelectionInteractionHandler, true);
    window.removeEventListener('wheel', window.__centerSelectionInteractionHandler, true);
    delete window.__centerSelectionInteractionHandler;
    removedAny = true;
  }
  if (window.__centerSelectionScrollHandler) {
    window.removeEventListener('scroll', window.__centerSelectionScrollHandler, true);
    delete window.__centerSelectionScrollHandler;
    removedAny = true;
  }
  if (window.__toolbarHiddenSync) {
    window.removeEventListener('storage', window.__toolbarHiddenSync);
    window.removeEventListener('focus', window.__toolbarHiddenSync);
    delete window.__toolbarHiddenSync;
    removedAny = true;
  }
  if (window.__zoomKeyHandler) {
    window.removeEventListener('keydown', window.__zoomKeyHandler, true);
    delete window.__zoomKeyHandler;
    removedAny = true;
  }
  if (document.body && document.body.style.zoom) {
    document.body.style.zoom = '';
    removedAny = true;
  }
  for (const key of ['__toolbarQueue', 'DesignerToolbar', 'DesignerFind', 'DesignerZoom', '__designerZoomLevel', '__designerToolsBridgeReply']) {
    if (key in window) {
      delete window[key];
      removedAny = true;
    }
  }
  if (removedAny) {
    console.log('[Cleanup] All injected scripts and UI removed.');
  }
})();
"""


def is_ignored_target(target_info: dict) -> bool:
    title = target_info.get("title", "")
    url = target_info.get("url", "")
    return any(ignored in title for ignored in IGNORED_TITLES) or "drawing-editor" in url.lower()


def is_replayed(session_id: str | None, params: dict) -> bool:
    """True for console/exception events that happened before we attached to the session."""
    attached = attach_times.get(session_id)
    ts = params.get("timestamp")
    # Small slack so messages from our own injected scripts are never dropped
    return attached is not None and isinstance(ts, (int, float)) and ts < attached - 250


def load_scripts() -> list[tuple[str, str]]:
    """Every component's scripts/*.js, in file-name order across components (00_..., 01_..., ...)."""
    scripts = []
    files = [f for d in components.script_dirs() for f in d.glob("*.js")]
    for js_file in sorted(files, key=lambda f: (f.name.casefold(), str(f))):
        try:
            scripts.append((js_file.name, js_file.read_text(encoding="utf-8")))
        except Exception as e:
            print(f"[Error] Failed to read {js_file.name}: {e}")
    return scripts


def format_console_args(args: list[dict]) -> str:
    parts = []
    for arg in args:
        if "value" in arg:
            val = arg["value"]
            parts.append(json.dumps(val) if isinstance(val, (dict, list)) else str(val))
        elif "unserializableValue" in arg:
            parts.append(arg["unserializableValue"])
        elif "description" in arg:
            parts.append(arg["description"])
        else:
            parts.append(f"[{arg.get('type', 'unknown')}]")
    return " ".join(parts)


def get_browser_ws_url(host: str, port: int) -> str:
    with _http.open(f"http://{host}:{port}/json/version", timeout=2) as resp:
        ws_url = json.loads(resp.read().decode())["webSocketDebuggerUrl"]
    # Chromium reports ws://localhost:..., which may resolve to the *other* engine; pin the host
    return f"ws://{host}:{port}/devtools/{ws_url.split('/devtools/', 1)[1]}"


async def send_cdp(ws, method: str, msg_id: int, session_id: str | None = None, params: dict | None = None) -> int:
    payload = {"id": msg_id, "method": method}
    if session_id:
        payload["sessionId"] = session_id
    if params is not None:
        payload["params"] = params
    await ws.send(json.dumps(payload))
    return msg_id + 1


async def inject_into_session(
    ws,
    session_id: str,
    target_info: dict,
    msg_id: int,
    injected_sessions: set[str],
) -> int:
    if session_id in injected_sessions:
        return msg_id

    url = target_info.get("url", "")
    label = target_info.get("title") or url or session_id[:8]

    attach_times[session_id] = time.time() * 1000
    msg_id = await send_cdp(ws, "Page.enable", msg_id, session_id=session_id)
    msg_id = await send_cdp(ws, "Runtime.enable", msg_id, session_id=session_id)
    # File bridge for the scripts (e.g. presets/); stays in place across page reloads
    msg_id = await send_cdp(
        ws, "Runtime.addBinding", msg_id, session_id=session_id, params={"name": BRIDGE_BINDING}
    )

    # Always run cleanup first so re-attaching starts from a clean slate
    msg_id = await send_cdp(
        ws,
        "Runtime.evaluate",
        msg_id,
        session_id=session_id,
        params={"expression": CLEANUP_JS},
    )

    scripts = load_scripts()
    if not scripts:
        print("[Warning] No .js files found in any component's scripts folder")
        injected_sessions.add(session_id)
        return msg_id

    for filename, source in scripts:
        tagged_source = f"{source}\n//# sourceURL=injected/{filename}"
        msg_id = await send_cdp(
            ws,
            "Page.addScriptToEvaluateOnNewDocument",
            msg_id,
            session_id=session_id,
            params={"source": tagged_source},
        )

        if url and url != "about:blank":
            msg_id = await send_cdp(
                ws,
                "Runtime.evaluate",
                msg_id,
                session_id=session_id,
                params={"expression": tagged_source},
            )

    injected_sessions.add(session_id)
    print(f"[Injected {len(scripts)} script(s)] -> {label} #{session_id[:6]}")
    return msg_id


async def cleanup_all_sessions(
    ws,
    sessions: dict[str, str],
    injected_sessions: set[str],
    msg_id: int,
) -> int:
    """Runs CLEANUP_JS across all active sessions, waits for execution to finish, and detaches."""
    eval_ids: set[int] = set()

    for sid, label in list(sessions.items()):
        eval_id = msg_id
        eval_ids.add(eval_id)
        msg_id = await send_cdp(
            ws,
            "Runtime.evaluate",
            msg_id,
            session_id=sid,
            params={"expression": CLEANUP_JS},
        )
        print(f"[Cleaning] -> {label} #{sid[:6]}")

    # Drain incoming frames until every CLEANUP_JS Runtime.evaluate reply returns (or timeout)
    if eval_ids:
        deadline = asyncio.get_running_loop().time() + 3.0
        while eval_ids and asyncio.get_running_loop().time() < deadline:
            remaining = max(0.05, deadline - asyncio.get_running_loop().time())
            try:
                raw_msg = await asyncio.wait_for(ws.recv(), timeout=remaining)
            except asyncio.TimeoutError:
                break
            try:
                msg = json.loads(raw_msg)
            except Exception:
                continue

            if "id" in msg and msg["id"] in eval_ids:
                eval_ids.discard(msg["id"])
            elif msg.get("method") == "Runtime.consoleAPICalled":
                sid = msg.get("sessionId")
                if sid in sessions:
                    params = msg.get("params", {})
                    level = params.get("type", "log").upper()
                    text = format_console_args(params.get("args", []))
                    # print(f"[{sessions[sid]} #{sid[:6]}] [Console:{level}] {text}")
                    ts = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
                    print(f"[{ts}] [{sessions[sid]} #{sid[:6]}] [Console:{level}] {text}")

    for sid, label in list(sessions.items()):
        msg_id = await send_cdp(
            ws,
            "Target.detachFromTarget",
            msg_id,
            params={"sessionId": sid},
        )
        print(f"[Detached] -> {label} #{sid[:6]}")

    sessions.clear()
    injected_sessions.clear()
    return msg_id


async def watch_designer(clean_only: bool = False):
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()

    # Signals (SIGINT, SIGTERM, SIGBREAK)
    signals = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, "SIGBREAK"):
        signals.append(signal.SIGBREAK)
    for sig in signals:
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, AttributeError):
            try:
                signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop_event.set))
            except Exception:
                pass

    # Listen on stdin for quit command from parent runner
    def stdin_listener():
        try:
            for line in sys.stdin:
                if line.strip().lower() == "quit":
                    break
        except Exception:
            pass
        loop.call_soon_threadsafe(stop_event.set)

    if sys.stdin and not sys.stdin.closed:
        threading.Thread(target=stdin_listener, daemon=True).start()

    if clean_only:
        endpoints = await asyncio.to_thread(debug_ports.debug_endpoints)
        await asyncio.gather(*(watch_engine(host, port, stop_event, True) for host, port in endpoints))
        return

    # One watcher per listening debug endpoint (see debug_ports); a watcher returns when its
    # engine goes away and is started again if the endpoint is listening again
    print(f"[Watching] Designer debug ports {debug_ports.PORT_FIRST}-{debug_ports.PORT_LAST}")
    watchers: dict[tuple[str, int], asyncio.Task] = {}
    scan_error = None
    while not stop_event.is_set():
        try:
            endpoints = await asyncio.to_thread(debug_ports.debug_endpoints)
            scan_error = None
        except Exception as exc:
            if str(exc) != scan_error:
                print(f"[Error] Couldn't list debug ports: {exc}")
                scan_error = str(exc)
            endpoints = []
        for endpoint in endpoints:
            task = watchers.get(endpoint)
            if task is None or task.done():
                watchers[endpoint] = asyncio.create_task(watch_engine(*endpoint, stop_event, False))
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=SCAN_S)
        except asyncio.TimeoutError:
            pass
    # Let every watcher clean its tabs before exiting
    await asyncio.gather(*watchers.values(), return_exceptions=True)


# Last connection error per endpoint, so a listener that isn't a Designer engine is logged once
_endpoint_errors: dict[tuple[str, int], str] = {}


async def watch_engine(host: str, port: int, stop_event: asyncio.Event, clean_only: bool):
    """Inject into every page of the engine at host:port until it goes away or we are stopped."""
    msg_id = 1
    sessions: dict[str, str] = {}
    target_to_sid: dict[str, str] = {}
    injected_sessions: set[str] = set()
    where = f"{host}:{port}"

    if not stop_event.is_set():
        try:
            ws_url = await asyncio.to_thread(get_browser_ws_url, host, port)
            async with websockets.connect(ws_url, max_size=None, proxy=None) as ws:
                _endpoint_errors.pop((host, port), None)
                print(f"[Connected] Ignition Designer engine at {where}...")
                msg_id = await send_cdp(
                    ws,
                    "Target.setAutoAttach",
                    msg_id,
                    params={
                        "autoAttach": True,
                        "waitForDebuggerOnStart": False,
                        "flatten": True,
                    },
                )

                # If launched with --clean, attach briefly, scrub all open tabs, and exit
                if clean_only:
                    await asyncio.sleep(0.5)
                    while True:
                        try:
                            raw_msg = await asyncio.wait_for(ws.recv(), timeout=0.3)
                            msg = json.loads(raw_msg)
                            if msg.get("method") == "Target.attachedToTarget":
                                info = msg["params"].get("targetInfo", {})
                                if info.get("type") == "page" and not is_ignored_target(info):
                                    sid = msg["params"]["sessionId"]
                                    sessions[sid] = info.get("title") or sid[:8]
                        except asyncio.TimeoutError:
                            break
                    msg_id = await cleanup_all_sessions(ws, sessions, injected_sessions, msg_id)
                    print(f"[Fresh State] {where}: all sessions cleaned and detached.")
                    return

                while not stop_event.is_set():
                    try:
                        raw_msg = await asyncio.wait_for(ws.recv(), timeout=0.5)
                    except asyncio.TimeoutError:
                        continue

                    msg = json.loads(raw_msg)
                    method = msg.get("method")
                    params = msg.get("params", {})
                    session_id = msg.get("sessionId")

                    if method == "Target.attachedToTarget":
                        target_info = params.get("targetInfo", {})
                        if target_info.get("type") == "page":
                            sid = params["sessionId"]
                            tid = target_info.get("targetId", "")
                            label = target_info.get("title") or target_info.get("url") or sid[:8]

                            if is_ignored_target(target_info):
                                msg_id = await send_cdp(
                                    ws,
                                    "Target.detachFromTarget",
                                    msg_id,
                                    params={"sessionId": sid},
                                )
                                continue

                            sessions[sid] = label
                            if tid:
                                target_to_sid[tid] = sid
                            msg_id = await inject_into_session(
                                ws, sid, target_info, msg_id, injected_sessions
                            )

                    elif method == "Target.targetInfoChanged":
                        target_info = params.get("targetInfo", {})
                        tid = target_info.get("targetId", "")
                        sid = target_to_sid.get(tid)
                        if sid and sid in sessions:
                            title = target_info.get("title", "")
                            if is_ignored_target(target_info):
                                sessions.pop(sid, None)
                                injected_sessions.discard(sid)
                                target_to_sid.pop(tid, None)
                                msg_id = await send_cdp(
                                    ws,
                                    "Target.detachFromTarget",
                                    msg_id,
                                    params={"sessionId": sid},
                                )
                            elif title:
                                sessions[sid] = title

                    elif method == "Target.detachedFromTarget":
                        sid = params.get("sessionId")
                        sessions.pop(sid, None)
                        injected_sessions.discard(sid)
                        attach_times.pop(sid, None)

                    elif method == "Runtime.bindingCalled" and session_id in sessions:
                        if params.get("name") == BRIDGE_BINDING:
                            msg_id = await answer_bridge_call(ws, msg_id, session_id, params, sessions[session_id])

                    elif method in ("Runtime.consoleAPICalled", "Runtime.exceptionThrown") and is_replayed(session_id, params):
                        continue  # console history replayed by Runtime.enable

                    elif method == "Runtime.consoleAPICalled" and session_id in sessions:
                        ts = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
                        level = params.get("type", "log").upper()
                        text = format_console_args(params.get("args", []))
                        # print(f"[{sessions[session_id]} #{session_id[:6]}] [Console:{level}] {text}")
                        print(f"[{ts}] [{sessions[session_id]} #{session_id[:6]}] [Console:{level}] {text}")

                    elif method == "Runtime.exceptionThrown" and session_id in sessions:
                        details = params.get("exceptionDetails", {})
                        exc_text = details.get("exception", {}).get("description") or details.get("text", "Unknown error")
                        print(f"[{sessions[session_id]} #{session_id[:6]}] [Console:EXCEPTION] {exc_text}")

                # Graceful shutdown on quit / Ctrl+C: clean all tabs before closing socket
                if sessions:
                    print("\n[Stopping] Cleaning up injected scripts across all open tabs...")
                    msg_id = await cleanup_all_sessions(ws, sessions, injected_sessions, msg_id)

        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            # The scan retries every SCAN_S; log each distinct error once per endpoint
            if _endpoint_errors.get((host, port)) != err:
                print(f"[Disconnected / Error] {where}: {err}")
                _endpoint_errors[(host, port)] = err
            for sid in sessions:
                attach_times.pop(sid, None)


if __name__ == "__main__":
    clean_mode = "--clean" in sys.argv
    try:
        asyncio.run(watch_designer(clean_only=clean_mode))
    except KeyboardInterrupt:
        pass