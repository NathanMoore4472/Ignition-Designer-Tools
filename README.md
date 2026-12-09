# Ignition Designer Tools

Quality-of-life tools for the Ignition Perspective Designer: a floating toolbar, center/auto-follow on selection, and zoom controls.
They are injected automatically into every Designer session over the Chrome DevTools Protocol.

## Project structure

```
designer-tools/
├── auto-injector.py      # Background CDP watcher & console router
├── backgroundScript.py   # Runs auto-injector in the background (task tray icon for logs, reloading scripts and quitting)
├── designer-tools.vbs    # Starts backgroundScript.py with no console window
├── designer-tools.lnk    # Shortcut to the .vbs (adjust its target path, see below)
├── icon.ico              # Tray icon
├── jython/
│   └── designer_tools.py     # Script version of the module (8.1+): paste into the Script Console, or use as a project library
├── module/                   # Ignition module (8.3+): tag browser filter, copy value, go to UDT definition, go to tag; see module/README.md
├── presets/                  # Custom props panel layout presets (<name>.json), see Custom props
├── scripts/                  # JS injected into every Designer session (toolbar buttons etc.)
│   ├── 00_toolbar.js         # Toolbar docked in the ruler bar or floating (Ctrl + \, right-click for options)
│   ├── 01_zoom-controls.js   # Zoom in / out / reset (Alt+= / Alt+- / Alt+0)
│   ├── 02_designer-find.js   # Auto-follow & Center (F / Shift+F)
│   └── 03_custom-props.js    # View/edit the current view's custom props (live)
└── services/                 # Python background services run by the tray runner
    ├── debug_ports.py        # Gives each Designer its own debug port, so several can be open at once
    ├── trial_reset.py        # Resets the gateway's 2-hour trial when it expires
    └── trial-reset.example.json  # Optional per-gateway settings (copy to trial-reset.json)
```

Every `.js` file in `scripts/` is injected automatically into each Designer session, in alphabetical order.
This means you can use numbered prefixes to change the order that icons appear in the toolbar.

Scripts add buttons to the toolbar with `window.DesignerToolbar.register({ id, label, title, active, onClick })`
(or push the same config onto `window.__toolbarQueue` if the toolbar hasn't loaded yet).
Register once `document.body` exists (else on `DOMContentLoaded`), like the existing scripts: when a Designer page loads, every script is injected before the page exists, and a script that registers immediately would put its buttons ahead of earlier files'.

Logs are saved to `background_script.log` on each run; the log is cleared after every restart.
Upon quitting, a clean up is performed and the toolbar is removed from any Designer sessions.

## Features & shortcuts

### Toolbar

The toolbar has three modes. Right-click it to switch; the choice applies to all Designer tabs and is remembered.

- **Dock in ruler bar (default):** a compact strip at the left end of the view editor's top ruler. It sizes itself to the ruler and re-attaches if the Designer redraws the editor.
- **Dock above ruler:** its own strip across the top of the editor; the rulers and canvas are moved down to make room. Hiding the toolbar gives the space back.
- **Floating:** a free-floating bar you can drag anywhere over the Designer.

The toolbar (and its menu and strip) comes in a dark (default) or light theme; toggle **Light theme** in the right-click menu. Like the mode, it applies to all tabs and is remembered.

A toolbar icon always sits in the ruler corner (the square where the two rulers meet at 0,0). Click it to show or hide the toolbar; it is highlighted while the toolbar is showing.

| Shortcut | Action |
|---|---|
| `Ctrl + \` | Show / hide the toolbar — applies to all Designer tabs and is remembered until shown again |
| Click the ruler-corner icon | Show / hide the toolbar |
| Right-click the toolbar | Menu: Dock above ruler / Dock in ruler bar / Floating / Reset floating position & size / Light theme / Hide toolbar |
| Drag the "⋮⋮ Tools" handle | Move the toolbar (floating; position is remembered) |
| Scroll over "⋮⋮ Tools" | Make the toolbar bigger / smaller (floating; size is remembered) |
| Double-click "⋮⋮ Tools" | Reset position to top-left and size to normal (floating; 100% zoom size) |

The floating toolbar keeps the same size when the Designer zoom changes, and stays on-screen when the window is resized.
Pages without a ruler bar fall back to floating.

From the console: `DesignerToolbar.setMode('docked' | 'above' | 'floating')`, `DesignerToolbar.setTheme('dark' | 'light')`, `DesignerToolbar.setHidden(true | false)`.

### Center / Auto-Follow / Zoom-to-Fit

| Shortcut | Action |
|---|---|
| `F` | Center the selected component(s) in the viewport (multi-select centers the whole group) |
| `Shift + F` | Toggle Auto-Follow (auto-center when selecting in the Project Browser) |
| `Shift + Z` | Toggle Zoom-to-Fit (remembered) |

- **Zoom-to-Fit OFF:** centering only pans.
- **Zoom-to-Fit ON:** centering also zooms so the whole selection fits on screen (e.g. selecting a container shows all its children). Never zooms in past 100%. Requires the zoom controls script to be loaded too.

### Custom props

The **Custom ▾** button drops down the current view's custom properties as key / value rows, read live from the Perspective client store (it updates while open as bindings change), and lets you change them.

| Action | Result |
|---|---|
| Click a boolean | Flip it (true ↔ false) |
| Click an object / array | Expand / collapse it |
| Double-click a value | Edit it in place: Enter or clicking away saves, Esc cancels |
| Drag a row's `⋮⋮` grip (shows on hover) | Move it: reorder, drop it into / out of a folder, or pull a member out of its object (see Folders) |
| Click / double-click a folder | Open / close it (this session) / rename it |
| **+ Folder** (panel header) | New folder at the top |
| Right-click a row | Set to true/false, Edit value / Edit as JSON, Copy value, Copy path, Paste value, New folder here, Put back / Move out of folder, Hide / Unhide, Show full path of moved props, Reset folders & order |
| **n hidden** (panel header, once something is hidden) | Show / hide the hidden props (shown dimmed, right-click > Unhide) |
| **Layout ▾** (panel header) | Save to / apply / delete (×) a preset file in `presets/`, the same for presets kept in the Designer (this gateway only), Copy layout from another view, Undo last layout change, Reset |
| Right-click a folder | Rename, Open by default, New folder inside, Delete folder (keep contents), Reset folders & order |

- Edited text stays text for a string prop; for any other prop it is read as JSON (`12`, `true`, `"text"`, `null`, `{...}`) and falls back to text. Objects and arrays are edited as JSON from the menu (Ctrl+Enter saves).
- **Folders and order are display only.** Every prop row still reads and writes its real path, wherever it is shown, so nothing about the view changes.
  - Folders can be nested, and each is open or closed by default (right-click > **Open by default**); clicking one opens / closes it for this session only.
  - A member of an object can be dragged out into a folder or the top level. It then shows its real path, the parent part dimmed (`settings.`**speed**), and its object says *n shown elsewhere* (it is still part of that object, e.g. for **Edit as JSON**). **Put back** returns it, as does dragging it back into its object.
  - **Show full path of moved props** (right-click, ticked by default) can be turned off to show moved props by their key only (`speed`); hovering still shows the full path. This setting applies to every view.
  - **Hide** takes a prop out of the list for this view. Hiding an object hides it and the members still inside it, but not members you moved elsewhere, so you can keep e.g. `settings.speed` in a folder and hide `settings` itself. The **n hidden** header button shows them again.
  - Rows can't be dropped into a different object or into an array (that would look like moving data); array items keep their index order.
  - **Delete folder** keeps its contents: they take the folder's place.
- The layout is saved in the Designer's local storage (so per gateway), keyed by project + view path, e.g. `__customPropsOrder:MyProject/Folder/MyView`. Props added later appear at the end; props that no longer exist are dropped from it. **Reset folders & order (this view)** clears it, hidden props included.
- **Preset files:** **Layout ▾ > Save layout to presets/…** writes the layout to `presets/<name>.json` in this project folder (pretty-printed, so it can be committed and shared); the files there are listed in the menu to apply, with × to delete. The page can't touch the disk itself, so this goes through the injector (see *File bridge* below) and needs it running.
- **Presets and copying:** a layout only refers to prop paths, so views built with the same custom props can share one. **Layout ▾ > Save layout as preset…** stores the current view's folders, order and hidden props under a name (per gateway, usable from any view or project on it, saved as `__customPropsPreset:<name>`). **Apply preset** or **Copy layout from view** (every other view with a saved layout, this project first) replaces this view's layout: paths this view doesn't have are skipped (the message says how many), props it has in addition go at the end. **Undo last layout change** puts back the layout from before the last apply / copy / reset.
- **Copy path** copies `view.custom.<path>`, ready for a binding expression.
- On plain-http gateways the Designer won't let scripts read the system clipboard, so **Paste value** uses the last value copied from this panel (keeping its type).
- Writes work like `self.view.custom.x = value` in a script: they go to the gateway, a bound prop is overwritten again by its binding, and (like values changed in Preview mode) an unbound value you change can end up saved with the view.
- The filter box matches keys and values at any depth. Hover a row for its full path and value.
- A yellow / red dot marks uncertain / bad quality (e.g. a failing binding).
- Esc closes the menu, cancels an edit, or closes the panel; a click elsewhere also closes it.

From the console: `DesignerCustomProps.read()` returns the custom props as a plain object, `DesignerCustomProps.write('a.b', value)` sets one.
Under the hood each Designer view tab is its own page, so the view is `window.__client.page.rootView`, and `rootView.custom` (likewise `.params`) is a property tree: `.read()` for the whole object, `.read('a.b[0]')` for one path, `.readKeys(path)`, `.qualityOf(path)`, `.subscribe(cb)`, `.write(path, value)` (creates the key if it doesn't exist). There is no `.readValue()`.

### Zoom

| Shortcut | Action |
|---|---|
| `Alt + =` | Zoom in |
| `Alt + -` | Zoom out |
| `Alt + 0` | Reset zoom to 100% |

Toolbar buttons: "−", current zoom % (click to reset), "+".
Zoom steps range from 1% to 300%. The selected component is re-centered after each zoom.

Also available from the console: `DesignerZoom.zoomIn()`, `.zoomOut()`, `.resetZoom()`, `.setZoom(1.5)`, `.level`

### File bridge (for scripts)

Injected scripts run inside the Designer's browser and can't read or write files. The injector gives every page a CDP binding, `window.__designerToolsBridge(JSON.stringify({ id, op, ... }))`; it handles the request in Python and calls `window.__designerToolsBridgeReply({ id, ok, result | error })` in the page. Operations: `listPresets`, `readPreset` / `writePreset` / `deletePreset` (`name`, and `data` for a write). Only `<name>.json` directly inside `presets/` can be touched: names with path separators, reserved Windows names or leading dots are refused, writes must be a JSON object under 1 MB. Any script in the page (including the gateway's own) could call it, which is why it is limited to that folder.

## Requirements

If you just want to manually paste `scripts/02_designer-find.js` into an external debugger, there are no prerequisites.

For auto-attaching to your Designer windows, with console messages routed to a command window, you need Python and `websockets`:

```
pip install websockets
```

To run in the background in the task tray you also need:

```
pip install Pillow pystray
```

## Running

### In a terminal

Open a terminal in the `designer-tools` folder (or Shift + right-click inside the folder > **Open in Terminal**), then run:

```
python auto-injector.py
```

### In the background (task tray)

Double-click `designer-tools.vbs`. An icon appears in your task tray; right-click it for:

| Menu item | Action |
|---|---|
| Show Terminal | Opens a live view of the log (also the default on double-click) |
| Reload Scripts | Cleans up all open Designer sessions, then re-injects the `scripts/` folder (picks up edits, new or deleted scripts without restarting the Designer), and restarts the services in `services/` |
| *Service items* | Added by services, e.g. **Designer Debug Ports...** and **Reset Trial Now** (see Services below) |
| Quit | Cleans up all Designer sessions and exits |

There is also a `designer-tools` shortcut that you can move wherever you like. Right-click it > **Properties** and change the target path to your install location.

## Services

`scripts/` holds JavaScript that runs *inside* the Designer. `services/` holds Python that runs *alongside* it, in the tray runner: background jobs that don't belong to a Designer tab.

When the tray runner starts, it loads every `services/*.py` (alphabetically) that defines either of these:

```python
NAME = "My Service"            # optional, used in log messages

def run(stop_event, log):      # optional: started on its own thread
    while not stop_event.wait(60):   # return promptly once stop_event is set (Quit)
        log("[My Service] still here")

MENU = {                       # optional: extra tray menu items
    "Do The Thing": lambda log: log("[My Service] did the thing"),
}
```

`log` writes a line to the tray log. A service that crashes is logged and doesn't affect the others or the injector.
Files starting with `_`, and files with neither `run` nor `MENU`, are not run; services can import them as shared helpers.
**Reload Scripts** stops every service (it sets the `stop` event and waits up to 30 s), re-imports `services/`, and starts them again, so added, edited or deleted services and their menu items take effect without restarting the tray runner.

## Several Designers at once: debug ports (service)

The injector reaches a Designer through its embedded browser's debug port. Every Designer uses port 9222 unless told otherwise, and only one can have it, so with several Designers open only the first one launched gets the toolbar.

The fix is a JVM argument per gateway in the Designer Launcher. Its name depends on the Ignition version: 8.1 reads `-Dignition.jxBrowser.debugPort=9223`, 8.3 and later read `-Dignition.client.jxBrowser.debugPort=9223` and silently ignore the 8.1 name (Java property names are case-sensitive), so the tool writes both. Tray menu **Designer Debug Ports...** sets these for you: it lists every gateway in the Designer Launcher with its port and whether that port is free, in use by that gateway's Designer, or taken by something else. Edit a port by hand, or click **Auto-assign** to give every gateway a free port of its own (ports that already work are kept), then **Save**.

- The injector and the trial-reset service look on ports **9222-9241**, so keep ports in that range.
- A new port takes effect the next time that Designer is launched.
- The Designer Launcher keeps its settings in memory and writes them back when it closes, which would undo a change saved while it is open. If any Designer Launcher is open (every installed version shares the same config), **Save** offers to close it, save, and reopen it. The previous config is kept in `designer-launcher.json.debugports.bak` next to it.

```
python services/debug_ports.py                     # open the editor
python services/debug_ports.py --status            # each gateway's port and whether it is free
python services/debug_ports.py --auto [--dry-run]  # pick free ports for every gateway and save them
python services/debug_ports.py --auto --close-launcher  # ...closing and reopening an open Designer Launcher
```

## Trial auto-reset (service)

`services/trial_reset.py` presses the gateway's "Reset Trial" button for you, on Ignition 8.1, 8.3 and later. It runs as a service in the tray runner (with a **Reset Trial Now** menu item) and logs to the same log, or on its own from the command line.

How it works:

1. **Which gateways:** every gateway that has a Designer open, any version, Perspective or Vision (read from the gateway address the Designer was launched with; an 8.1 Designer that has switched project relaunches without that address, so its gateway is found from the connections it has open), plus any gateway in `trial-reset.json` with `"always_watch": true`. Add `"ignore": true` to a gateway in `trial-reset.json` to never touch it (e.g. a shared or licensed gateway).
2. **Time left:** read from the gateway without logging in (`/data/api/v1/overview/banners` on 8.3+, `/data/status/trial` on 8.1). If neither exists it falls back to reading the trial timer from the gateway home page in a headless browser.
3. **Reset:** the gateway only allows a reset once the 2-hour trial has fully expired, so 5 seconds after expiry it opens the gateway in a hidden (headless) Edge or Chrome, logs in ("Log In to Reset" on 8.3+, "Sign in to Reset" on 8.1) and clicks **Reset Trial**. The browser uses a throw-away profile that is deleted afterwards.

### Credentials

The username and password are read from environment variables, never from a file. A gateway is only watched if its variables are set; without them it is skipped (logged once), since the reset needs a login. By default every gateway uses:

```
setx IGNITION_USERNAME "your-gateway-user"
setx IGNITION_PASSWORD "your-gateway-password"
```

`setx` only affects programs started afterwards, so restart the tray runner (or open a new terminal) after setting them. The user needs gateway write permission (the same as for the Reset Trial button).
For different logins per gateway, copy `services/trial-reset.example.json` to `services/trial-reset.json` and name other variables in `username_env` / `password_env` for that gateway. `trial-reset.json` holds no secrets, only variable names; it is gitignored anyway.

Other `trial-reset.json` settings: `"watch_designer_gateways": false` to only watch `always_watch` gateways, and `"browser"` to point at a specific `msedge.exe` / `chrome.exe`.

### Running on its own

```
python services/trial_reset.py                         # watch and reset forever
python services/trial_reset.py --status                # time left on each watched gateway
python services/trial_reset.py --once                  # reset any watched gateway that has expired
python services/trial_reset.py --gateway http://host:8088 --status   # one gateway, with or without a Designer
```

A rejected login backs off for 15 minutes so a wrong password can't lock the account.
The trial is meant for development and evaluation; don't use this to run a production gateway unlicensed.

## Download

Grab the latest zip from the [Releases](../../releases) page and extract it anywhere.
