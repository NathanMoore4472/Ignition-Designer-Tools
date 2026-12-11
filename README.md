# Ignition Designer Tools

Quality-of-life tools for the Ignition Designer, as independent components, plus one launcher (a tray app)
that gets them into every open Designer automatically.

| Component | What it does | Works without the launcher? |
|---|---|---|
| [perspective-tools](perspective-tools/README.md) | Perspective Designer: toolbar, center/auto-follow, zoom, custom props panel | Only by pasting a script into a debugger |
| [tag-browser-tools](tag-browser-tools/README.md) | Designer (Swing) tools. Tag Browser: filter by path, copy value, copy as readBlocking, go to UDT definition, copy UDT path, go to parent type, go to tag. Property Editor: buttons to show a tag path in the Tag Browser or open a view path (module and agent) | Yes: as a module (8.3+) or a Jython script (8.1+). The launcher adds it to every Designer as a Java agent |
| [trial-reset](trial-reset/README.md) | Resets a gateway's 2-hour trial when it expires | Yes: `python trial_reset.py` |
| [designer-icons](designer-icons/README.md) | Its own icon per Designer (title bar, Alt-Tab, taskbar), styled in an editor | Yes: run `bin\DesignerIcons.exe` for its own tray icon. Under the launcher it has no icon of its own; its menu is in the launcher's |
| [host](#the-launcher-host) | The launcher: finds Designers, injects scripts, attaches Java agents, runs services, sets debug ports | (it is the launcher) |

Each component has its own README and can be downloaded on its own (see [Download](#download)).

## Project structure

```
ignition-designer-tools/
├── designer-tools.vbs    # starts the launcher with no console window (double-click, or use the shortcut)
├── designer-tools.lnk    # shortcut to the .vbs (adjust its target path, see below)
├── icon.ico              # tray icon
├── host/                 # the launcher
│   ├── backgroundScript.py   # tray app: runs the injector and the services, shows the log
│   ├── auto-injector.py      # CDP watcher: injects components' scripts into Perspective pages, routes their console
│   ├── components.py         # finds the components and what each provides (component.json)
│   └── services/
│       ├── apps.py           # runs components' helper apps (designer-icons) and puts their menus in the tray
│       ├── debug_ports.py    # gives each gateway's Designer its own debug port, so several can be open at once
│       └── java_agents.py    # attaches components' Java agents to every open Designer
├── designer-icons/       # component: C# tray app + icon agent (build with designer-icons\build.ps1)
├── perspective-tools/    # component: scripts/ injected into Perspective, presets/
├── tag-browser-tools/    # component: module/ (Ignition module + agent jar), jython/ (script version)
└── trial-reset/          # component: trial_reset.py service
```

## Components: component.json

The launcher loads every top-level folder that has a `component.json`. All keys except `name` are optional;
paths are relative to the component's folder:

```json
{
  "name": "Tag browser tools",
  "description": "shown in logs",
  "scripts": "scripts",
  "presets": "presets",
  "services": ["trial_reset.py"],
  "agents": ["module/build/Designer-Tools-agent.jar"],
  "app": {
    "path": "bin/DesignerIcons.exe",
    "args": ["--no-tray"],
    "menu": {"Edit icons...": "edit"}
  }
}
```

- `scripts`: a folder of `.js` files injected into every Perspective Designer page, in file-name order across components.
- `presets`: the folder the page scripts may read and write through the file bridge (only one component's is used).
- `services`: Python files run by the launcher (see [Services](#services)).
- `agents`: Java agent jars attached to every Designer once it has a project open (see [Java agents](#java-agents)).
- `app`: a helper program the launcher runs (see [Apps](#apps)), started with `args`; `menu` maps tray menu labels to its commands.

To turn a component off without deleting it, put an empty file named `.disabled` in its folder. A new
component is just a new folder with a `component.json`; the launcher itself doesn't change.

## The launcher (host)

### Requirements

Python 3.10+ and:

```
pip install websockets Pillow pystray
```

For Java agents (tag-browser-tools), also a full JDK (11 or later) on the PC: see [Java agents](#java-agents).

### Running

Double-click `designer-tools.vbs`. An icon appears in your task tray; right-click it for:

| Menu item | Action |
|---|---|
| Show Terminal | Opens a live view of the log (also the default on double-click) |
| Reload Scripts | Cleans up all open Designer sessions, re-injects the components' scripts (picks up edits, new or deleted scripts without restarting the Designer), and restarts the services |
| *App submenus* | One per helper app, e.g. **Designer icons** > Edit icons... / Re-apply icons now / Stand-in taskbar buttons on/off / Open icons folder |
| *Service items* | Added by services: **Designer Debug Ports...**, **Re-attach Java agents**, **Reset Trial Now** |
| Quit | Cleans up all Designer sessions, closes the helper apps (Designer icons puts the original icons back) and exits. Java agents stay loaded until the Designer closes |

There is also a `designer-tools` shortcut that you can move wherever you like. Right-click it > **Properties** and change the target path to your install location.
Logs go to `background_script.log`, cleared on every start.

To run only the injector in a terminal, with the Designers' console messages printed there: `python host/auto-injector.py`.

### Services

Services are Python that runs *alongside* the Designer, in the launcher: background jobs that don't belong to a Designer tab.
The launcher loads `host/services/*.py`, then each component's `services`, and uses any file that defines either of these:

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
Files starting with `_`, and files with neither `run` nor `MENU`, are not run; `host/services/` is on the import
path, so services can import its helpers (e.g. `import debug_ports`).
**Reload Scripts** stops every service (it sets the `stop` event and waits up to 30 s), re-imports them, and starts them again.

### Java agents

The Perspective side of the Designer is reached over its debug ports; the Swing side (Tag Browser, menus,
...) needs code inside the Designer's Java process. `host/services/java_agents.py` attaches each
component's agent jars to every Designer that has a project open (found by its window title,
`<project> - <gateway> - Ignition Designer`), using the JDK's `jcmd`.

- An agent is attached once per Designer and project, and again when its jar changes, so rebuilding
  tag-browser-tools reaches open Designers within a few seconds. The agent replaces the copy it finds running.
- What was attached where is remembered (`%LOCALAPPDATA%\IgnitionDesignerTools\agent-cache\attached.json`),
  so restarting the launcher doesn't re-attach. **Re-attach Java agents** forgets it and attaches again.
- Jars are attached from a content-versioned copy in that same folder, because a Designer keeps the jar it
  loaded open until it exits.
- Needs a full JDK (Ignition's bundled runtimes can receive an agent but don't include `jcmd`). Looked for in
  `DESIGNER_TOOLS_JDK`, `JAVA_HOME`, `jcmd` on `PATH`, then a portable JDK in a component's `module/.tools/`.
- Designers must be on Java 17+ (Ignition 8.3 and later) for the tag-browser-tools agent. Java 21+ Designers
  print a one-line "dynamically loaded agent" warning to their console; that's expected.

```
python host/services/java_agents.py    # dry run: the JDK, agent jars and open Designers it finds
```

### Apps

Some components are separate programs, such as designer-icons (C#: icon rendering, an editor window,
stand-in taskbar buttons). `host/services/apps.py` runs them under the launcher, so there is one tray icon:

- On start it runs each component's `app` with its `args` (`--no-tray`), or uses a copy that's already
  running and hides that copy's own tray icon. If the app dies it is started again.
- Its `menu` becomes a submenu in the tray, each item sending a command to the app.
- **Quit** closes the apps; **Reload Scripts** leaves them running.

An app's side of this: `<exe> --command <name>` hands the command to the running copy and exits with 0 if
accepted. It must answer `ping`, close cleanly on `exit`, and hide any tray icon on `hide-tray`.

The apps are single-instance. If a copy that can't take commands is running (an older build, or one from
another folder), the launcher's copy exits at once; the log says so, and the launcher tries again every minute.

Services may also define `shutdown(log)`, which the launcher calls on **Quit** only.

## Several Designers at once: debug ports (service)

The injector reaches a Designer through its embedded browser's debug port. Every Designer uses port 9222 unless told otherwise, and only one can have it, so with several Designers open only the first one launched gets the toolbar.

The fix is a JVM argument per gateway in the Designer Launcher. Its name depends on the Ignition version: 8.1 reads `-Dignition.jxBrowser.debugPort=9223`, 8.3 and later read `-Dignition.client.jxBrowser.debugPort=9223` and silently ignore the 8.1 name (Java property names are case-sensitive), so the tool writes both. Tray menu **Designer Debug Ports...** sets these for you: it lists every gateway in the Designer Launcher with its port and whether that port is free, in use by that gateway's Designer, or taken by something else. Edit a port by hand, or click **Auto-assign** to give every gateway a free port of its own (ports that already work are kept), then **Save**.

- The injector and the trial-reset service look on ports **9222-9241**, so keep ports in that range.
- A new port takes effect the next time that Designer is launched.
- The Designer Launcher keeps its settings in memory and writes them back when it closes, which would undo a change saved while it is open. If any Designer Launcher is open (every installed version shares the same config), **Save** offers to close it, save, and reopen it. The previous config is kept in `designer-launcher.json.debugports.bak` next to it.

```
python host/services/debug_ports.py                     # open the editor
python host/services/debug_ports.py --status            # each gateway's port and whether it is free
python host/services/debug_ports.py --auto [--dry-run]  # pick free ports for every gateway and save them
python host/services/debug_ports.py --auto --close-launcher  # ...closing and reopening an open Designer Launcher
```

## Download

Grab the latest zip from the [Releases](../../releases) page and extract it anywhere. To use only part of
the project, keep `host/` and the component folders you want (delete or `.disabled` the rest); the
tag-browser-tools module and script, and the trial reset, also work entirely on their own.
