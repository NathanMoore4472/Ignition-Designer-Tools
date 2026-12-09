# Designer Icons

Gives every Ignition Designer its own icon (title bar, Alt-Tab and taskbar), based on the window
title `<Project> - <Gateway> - Ignition Designer`, and lets you style each one in an editor.

Part of [Ignition Designer Tools](../README.md) (formerly the separate Win-Logo repository). It works on
its own, with its own tray icon, or under the launcher (`../host`), which starts it with `--no-tray` and
shows its menu in the launcher's tray menu (see *Apps* in the main README).

Driving a running copy from another program:

```
DesignerIcons.exe --no-tray            # start without a tray icon
DesignerIcons.exe --command <name>     # exit code 0 if the running copy accepted it
```

Commands: `ping`, `status`, `edit`, `reapply`, `standins-on` / `standins-off` / `standins-toggle`,
`open-folder`, `show-tray` / `hide-tray`, `exit` (restores the original icons). They travel over a named
pipe, `DesignerIcons.Commands.<session id>` (`src\CommandPipe.cs`).

## Using it

Run `bin\DesignerIcons.exe` (or tick **Start with Windows**). It sits in the tray. Double-click the tray
icon, or use **Edit icons...**, to open the editor:

- **List**: open Designers (●) and saved entries.
- **Applies to**: this project on this gateway, or this project on any gateway.
- **Title**: 1-3 characters read best at taskbar size.
- **Subtitle**: shown in the band at 32px and up, e.g. `PROD` or `DEV`.
- **Symbol**: a corner badge (32px and up), or the main glyph when Title is empty.
- **Colours**: background, band and text.
- **Image**: use your own picture (square PNG, 256px recommended) instead of a drawn icon. It's copied into
  `bin\images\`, and the drawing controls are disabled while it's set. At 100% display scaling the taskbar
  shows icons at 24px, so design for that size: big shapes, 1-3 bold characters, no fine text.
- **Preview**: 128px plus the real 64/48/32/24/16px sizes on dark and light backgrounds.
- **Save & apply** updates the open Designers within a couple of seconds. **Reset to automatic** removes the saved style.

Without a saved style, an icon gets automatic colours (hash of `gateway/project` for the square, hash of the
gateway for the band) and the project initials. If the project name contains digits, the title is the first
initial plus the last 2 digits (`DataGateway05_06` → `D06`).

Styles are stored in `bin\icons.ini` (editable by hand too; changes are picked up automatically).
An old `labels.txt` is imported once and renamed to `labels.txt.old`.

## How it works

Java ignores window icons set from outside its process. So the tray helper renders each style to PNGs in
`bin\icons\`, then loads a small Java agent (`DesignerIconsAgent.jar`) into each running Designer through the
standard JDK attach mechanism. The agent loads those PNGs and calls `Frame.setIconImages()` on every Designer
window, including windows opened later, and re-applies the icon if Ignition resets it. Each attach loads the
agent's code fresh and stops the previous one, so new versions take effect without restarting Designers.
Nothing is installed on any gateway.

Requirements:
- **A JDK 11+ on this PC**, used to compile the agent and to attach it. Ignition's bundled runtimes can receive
  an agent but cannot attach one. `build.ps1` finds the JDK via `DESIGNERICONS_JDK`, `JAVA_HOME` or `javac` on
  `PATH` and records it in `bin\jdk-path.txt`.
- The Designer must not be started with `-XX:+DisableAttachMechanism` (Ignition doesn't do this). Java 21+
  Designers print a one-line "dynamically loaded agent" warning to their console; that's expected.

## Build

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

Sources: `src\*.cs` (tray helper and editor, built with the .NET Framework compiler that ships with Windows)
and `agent\**\*.java`. Output goes to `bin\`. The helper attaches a content-versioned copy of the jar from
`bin\agent-cache\`, because a Designer keeps the jar it loaded open until it exits.

## Tray menu

- **Edit icons...**: opens the editor (also opens on double-click).
- **Re-apply icons now**: re-attaches the agent to every open Designer.
- **Open folder**: opens `bin\`, which holds `icons.ini` and `log.txt`.
- **Start with Windows**: adds or removes an HKCU Run entry.
- **Exit (restore original icons)**: puts each Designer's original icons back.
- Left-clicking the tray icon opens the same menu.

All data lives next to the exe on purpose. When the helper is started from a packaged (MSIX) app such as the
Claude desktop app, Windows redirects its `%LOCALAPPDATA%` and HKCU writes into a private copy that Explorer,
Notepad and the Designers can't see. Start it from Explorer, or let *Start with Windows* start it.

## Stand-in taskbar buttons (experimental)

Tray menu → **Stand-in taskbar buttons (experimental)**, on by default on this branch.

Java only gives Windows 16px and 32px window icons, and the taskbar shrinks the 32px one to 24px
(at 100% scaling), which softens it. With this option the helper hides each Designer's own taskbar
buttons and starts one small "button" process per Designer (`DesignerIcons.exe --button`, run
from its own copy in `bin\buttons\<gateway/project hash>\`). That process shows a stand-in window,
which only ever exists minimised, for each Designer window that has a taskbar button (main window,
Script Console, ...). Each stand-in carries an icon drawn at exactly the taskbar's size.

- **Clicking** a stand-in brings that window forward, or minimises it if it's already in front.
  "Close window" asks the Designer to close as usual.
- **Grouping:** windows of one Designer combine under one button. Different Designers stay separate
  even with *Combine taskbar buttons* set to *Always*, because Windows groups by program path. We
  can't use per-window app IDs for this: the taskbar would then load a 32px icon and shrink it again.
- **Exiting:** switching the option off, exiting the helper, or the helper dying gives the Designers
  their own buttons back.
- **Known gaps:**
  - The hover preview shows the empty stand-in.
  - The button doesn't light up for the active window.
  - A newly opened window keeps its own button for up to ~2s before it joins the group.
  - Subtitles aren't drawn at 24px.

## Taskbar tip

With *Combine taskbar buttons* on, Designers on the same Ignition version share one taskbar button. Set
Settings → Personalization → Taskbar → Taskbar behaviors → *Combine taskbar buttons* to **Never** to see one
icon per Designer.
