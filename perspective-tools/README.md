# Perspective tools

Quality-of-life tools for the Ignition Perspective Designer: a toolbar, center/auto-follow on selection, zoom controls and a custom props panel.
They are injected into every Designer page over the Chrome DevTools Protocol by the launcher (`../host`, see the [main README](../README.md)).
Without the launcher you can paste a script into the Designer's browser through an external debugger (e.g. `chrome://inspect`).

```
perspective-tools/
├── component.json        # tells the launcher to inject scripts/ and serve presets/
├── scripts/              # injected into every Designer page
│   ├── 00_toolbar.js         # toolbar, floating or docked in the ruler bar (Ctrl + \, right-click for options)
│   ├── 01_zoom-controls.js   # zoom in / out / reset (Alt+= / Alt+- / Alt+0)
│   ├── 02_designer-find.js   # auto-follow & center (F / Shift+F)
│   └── 03_custom-props.js    # view/edit the current view's custom props (live)
└── presets/              # custom props layout presets (<name>.json), read/written through the file bridge
```

## Writing scripts

Every `.js` file in `scripts/` is injected automatically into each Designer session by the launcher, in file-name order (across all components' `scripts/` folders).
This means you can use numbered prefixes to change the order that icons appear in the toolbar.

Scripts add buttons to the toolbar with `window.DesignerToolbar.register({ id, label, title, active, onClick })`
(or push the same config onto `window.__toolbarQueue` if the toolbar hasn't loaded yet).
Register once `document.body` exists (else on `DOMContentLoaded`), like the existing scripts: when a Designer page loads, every script is injected before the page exists, and a script that registers immediately would put its buttons ahead of earlier files'.

Logs are saved to `background_script.log` on each run; the log is cleared after every restart.
Upon quitting, a clean up is performed and the toolbar is removed from any Designer sessions.

## Features & shortcuts

### Toolbar

The toolbar has three modes. Right-click it to switch; the choice applies to all Designer tabs and is remembered.

- **Dock in ruler bar:** a compact strip at the left end of the view editor's top ruler. It sizes itself to the ruler and re-attaches if the Designer redraws the editor.
- **Dock above ruler:** its own strip across the top of the editor; the rulers and canvas are moved down to make room. Hiding the toolbar gives the space back.
- **Floating (default):** a free-floating bar you can drag anywhere over the Designer. Used until you pick another mode.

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
