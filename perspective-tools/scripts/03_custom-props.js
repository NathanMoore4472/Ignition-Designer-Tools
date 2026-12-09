(() => {
  // Custom props viewer / editor: a toolbar button that drops down the current view's custom
  // properties (key / value), read live from the Perspective client store and writable.
  //
  // Each Designer view tab is its own page, so window.__client.page.rootView is always the
  // view being edited. Its `custom` (and `params`) are property trees: there is no
  // .readValue(); use .read() for the whole plain object, .read('a.b') for one path,
  // .readKeys(path), .qualityOf(path), .subscribe(cb) (returns an unsubscribe function) and
  // .write(path, value) (like a script's self.view.custom.x = value; creates missing keys).
  const PANEL_ID = '__ignition-custom-props-panel';
  // Saved layout (folders + order), per view: localStorage is already per gateway, the key
  // adds the project and the view path (e.g. "__customPropsOrder:MyProject/Folder/MyView").
  // Folders are display only: every prop row still reads and writes its real path.
  const ORDER_PREFIX = '__customPropsOrder:';
  // Show moved props by their key only ("speed") instead of "settings.speed": all views
  const SHORT_KEY = '__customPropsShortNames';
  // Named layouts that can be applied to any view on this gateway
  const PRESET_PREFIX = '__customPropsPreset:';
  const BUTTON_ID = 'custom-props';
  const MAX_INLINE = 80; // characters of a value shown before it is truncated
  const FOOT_HINT = 'Click flips a boolean · Double-click edits · Drag ⋮⋮ to move · Right-click: more';

  // ---- Tear down a previous instance (re-injection) ----
  window.__customPropsCleanup?.();
  document.getElementById(PANEL_ID)?.remove();

  const getView = () => window.__client?.page?.rootView || null;
  const getTree = () => getView()?.custom || null;

  // Plain object of the current view's custom props (null if no view is open)
  const read = () => {
    const tree = getTree();
    try { return tree ? tree.read() : null; } catch { return null; }
  };

  // Quality level from an Ignition quality code: 0 good, 1 uncertain, 2 bad, 3 error
  const qualityLevel = (path) => {
    try {
      const code = getTree()?.qualityOf(path)?.code;
      return Number.isInteger(code) ? code >>> 30 : 0;
    } catch { return 0; }
  };

  // ---- Panel (its own fixed host so it is never clipped by the ruler bar) ----
  const panelHost = document.createElement('div');
  panelHost.id = PANEL_ID;
  panelHost.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;display:none;transform-origin:0 0;';
  const shadow = panelHost.attachShadow({ mode: 'open' });
  shadow.innerHTML = `
    <style>
      .panel {
        width: 360px;
        max-height: 60vh;
        display: flex;
        flex-direction: column;
        background: rgba(24, 26, 31, 0.97);
        border: 1px solid rgba(255, 255, 255, 0.12);
        border-radius: 6px;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.45);
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        font-size: 11px;
        color: #e4e7ec;
        user-select: none;
        overflow: hidden;
      }
      .head {
        display: flex;
        align-items: center;
        gap: 6px;
        padding: 6px 8px;
        border-bottom: 1px solid rgba(255, 255, 255, 0.1);
      }
      .title { font-weight: 600; }
      .path {
        flex: 1;
        min-width: 0;
        color: #8b949e;
        font-size: 10px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        direction: rtl; /* keep the end of a long path (the view name) visible */
        text-align: left;
      }
      .filter {
        margin: 6px 8px 2px;
        padding: 3px 6px;
        background: #2b2f38;
        color: inherit;
        border: 1px solid rgba(255, 255, 255, 0.1);
        border-radius: 4px;
        font: inherit;
        outline: none;
        user-select: text;
      }
      .filter:focus { border-color: #60a5fa; }
      .list { overflow: auto; padding: 4px; }
      .row {
        display: flex;
        align-items: baseline;
        gap: 8px;
        padding: 3px 6px;
        border-radius: 4px;
        cursor: pointer;
        white-space: nowrap;
      }
      .row:hover { background: #383e4a; }
      .grip {
        width: 8px;
        flex: none;
        color: #6b7280;
        font-size: 10px;
        letter-spacing: -2px;
        cursor: grab;
        visibility: hidden;
        touch-action: none;
      }
      .row:hover .grip, .row.dragging .grip { visibility: visible; }
      .grip.none { cursor: default; }
      .list.reordering, .list.reordering .row, .list.reordering .grip { cursor: grabbing; }
      .list.reordering .row:hover { background: none; }
      .row.dragging { opacity: 0.45; }
      .row.drop-before { box-shadow: inset 0 2px 0 #60a5fa; }
      .row.drop-after { box-shadow: inset 0 -2px 0 #60a5fa; }
      .row.drop-into { box-shadow: inset 0 0 0 1px #60a5fa; background: rgba(96, 165, 250, 0.14); }
      .list.reordering .row.drop-into:hover { background: rgba(96, 165, 250, 0.14); }
      .ficon { width: 12px; height: 10px; flex: none; align-self: center; color: #d4a72c; }
      .ficon svg { display: block; width: 100%; height: 100%; }
      .fname { flex: none; font-weight: 600; color: #e5c07b; }
      .row.folder .val { font-family: inherit; color: #8b949e; }
      .prefix { color: #6b7280; }
      .row.hiddenprop { opacity: 0.5; }
      .row.hiddenprop .key { font-style: italic; }
      .hbtn.on { background: #1d4ed8; color: #ffffff; }
      .hbtn.on:hover { background: #2563eb; }
      .moved { flex: none; color: #8b949e; font-size: 10px; font-style: italic; }
      .hbtn {
        flex: none;
        appearance: none;
        background: #2b2f38;
        color: inherit;
        border: none;
        border-radius: 4px;
        padding: 2px 6px;
        font: inherit;
        font-size: 10px;
        cursor: pointer;
      }
      .hbtn:hover { background: #383e4a; }
      .item .tick { display: inline-block; width: 12px; color: #60a5fa; }
      .twist { width: 10px; flex: none; color: #8b949e; text-align: center; }
      .key { flex: none; color: #93c5fd; }
      .val {
        margin-left: auto;
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        font-family: Consolas, "Cascadia Mono", monospace;
        font-size: 10.5px;
      }
      .val.string { color: #a5d6a7; }
      .val.number { color: #f9c97c; }
      .val.boolean { color: #c4a5fd; }
      .val.null { color: #8b949e; font-style: italic; }
      .val.container { color: #8b949e; }
      .row.bool .val { cursor: pointer; }
      .row.bool:hover .val { text-decoration: underline dotted; }
      .edit {
        flex: 1;
        min-width: 60px;
        padding: 1px 4px;
        background: #2b2f38;
        color: inherit;
        border: 1px solid #60a5fa;
        border-radius: 3px;
        font-family: Consolas, "Cascadia Mono", monospace;
        font-size: 10.5px;
        outline: none;
        user-select: text;
      }
      textarea.edit {
        display: block;
        box-sizing: border-box;
        width: calc(100% - 12px);
        margin: 2px 6px 4px;
        min-height: 90px;
        resize: vertical;
      }
      .edit.invalid { border-color: #ef4444; }
      .wrap { position: relative; }
      .menu {
        position: absolute;
        z-index: 1;
        min-width: 150px;
        padding: 4px;
        background: rgba(24, 26, 31, 0.98);
        border: 1px solid rgba(255, 255, 255, 0.14);
        border-radius: 6px;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.45);
        /* Sits beside .panel, not inside it, so it needs its own text styling */
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        font-size: 11px;
        color: #e4e7ec;
        user-select: none;
      }
      .menu { max-height: 320px; overflow-y: auto; }
      .menu[hidden] { display: none; }
      .item { display: flex; align-items: center; gap: 4px; max-width: 300px; }
      .item .label { overflow: hidden; text-overflow: ellipsis; }
      .item .del { margin-left: auto; padding: 0 4px; border-radius: 3px; color: #8b949e; }
      .item .del:hover { background: rgba(239, 68, 68, 0.25); color: #fca5a5; }
      .mhead { padding: 4px 8px 2px; color: #8b949e; font-size: 10px; font-weight: 600; }
      .mnote { padding: 2px 8px 4px; color: #6b7280; font-style: italic; }
      .menu .edit { width: 180px; flex: none; }
      .item { padding: 4px 8px; border-radius: 4px; cursor: pointer; white-space: nowrap; }
      .item:hover { background: #383e4a; }
      .item.disabled { color: #6b7280; cursor: default; }
      .item.disabled:hover { background: none; }
      .sep { height: 1px; margin: 4px 2px; background: rgba(255, 255, 255, 0.1); }
      .q { width: 6px; height: 6px; flex: none; border-radius: 50%; align-self: center; }
      .q1 { background: #eab308; }
      .q2, .q3 { background: #ef4444; }
      .empty { padding: 10px 8px; color: #8b949e; }
      .foot {
        padding: 4px 8px;
        border-top: 1px solid rgba(255, 255, 255, 0.1);
        color: #8b949e;
        font-size: 10px;
      }

      :host([data-theme="light"]) .panel {
        background: #ffffff;
        color: #1f2328;
        border-color: rgba(0, 0, 0, 0.12);
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.18);
      }
      :host([data-theme="light"]) .head,
      :host([data-theme="light"]) .foot { border-color: rgba(0, 0, 0, 0.1); }
      :host([data-theme="light"]) .filter { background: #f3f4f6; border-color: rgba(0, 0, 0, 0.12); }
      :host([data-theme="light"]) .filter:focus { border-color: #1d4ed8; }
      :host([data-theme="light"]) .row:hover { background: #eef1f5; }
      :host([data-theme="light"]) .grip { color: #9ca3af; }
      :host([data-theme="light"]) .fname { color: #9a6700; }
      :host([data-theme="light"]) .ficon { color: #bf8700; }
      :host([data-theme="light"]) .prefix,
      :host([data-theme="light"]) .moved { color: #9ca3af; }
      :host([data-theme="light"]) .hbtn { background: #eceef2; }
      :host([data-theme="light"]) .hbtn:hover { background: #dfe3e9; }
      :host([data-theme="light"]) .hbtn.on { background: #1d4ed8; color: #ffffff; }
      :host([data-theme="light"]) .item .tick { color: #1d4ed8; }
      :host([data-theme="light"]) .row.drop-into { box-shadow: inset 0 0 0 1px #1d4ed8; background: rgba(29, 78, 216, 0.08); }
      :host([data-theme="light"]) .row.drop-before { box-shadow: inset 0 2px 0 #1d4ed8; }
      :host([data-theme="light"]) .row.drop-after { box-shadow: inset 0 -2px 0 #1d4ed8; }
      :host([data-theme="light"]) .key { color: #1d4ed8; }
      :host([data-theme="light"]) .val.string { color: #15803d; }
      :host([data-theme="light"]) .val.number { color: #b45309; }
      :host([data-theme="light"]) .val.boolean { color: #7c3aed; }
      :host([data-theme="light"]) .edit { background: #ffffff; border-color: #1d4ed8; }
      :host([data-theme="light"]) .edit.invalid { border-color: #ef4444; }
      :host([data-theme="light"]) .menu {
        background: #ffffff;
        color: #1f2328;
        border-color: rgba(0, 0, 0, 0.12);
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.18);
      }
      :host([data-theme="light"]) .item:hover { background: #eef1f5; }
      :host([data-theme="light"]) .item.disabled { color: #9ca3af; }
      :host([data-theme="light"]) .item.disabled:hover { background: none; }
      :host([data-theme="light"]) .sep { background: rgba(0, 0, 0, 0.1); }
      :host([data-theme="light"]) .mhead,
      :host([data-theme="light"]) .item .del { color: #6b7280; }
      :host([data-theme="light"]) .mnote { color: #9ca3af; }
      :host([data-theme="light"]) .item .del:hover { background: rgba(239, 68, 68, 0.15); color: #b91c1c; }
      :host([data-theme="light"]) .path,
      :host([data-theme="light"]) .twist,
      :host([data-theme="light"]) .val.null,
      :host([data-theme="light"]) .val.container,
      :host([data-theme="light"]) .empty,
      :host([data-theme="light"]) .foot { color: #6b7280; }
    </style>
    <div class="wrap" id="wrap">
      <div class="panel" id="panel">
        <div class="head"><span class="title">Custom props</span><span class="path" id="path"></span><button class="hbtn" id="hiddenBtn" type="button" tabindex="-1" title="Show / hide the props you have hidden in this view"></button><button class="hbtn" id="layoutBtn" type="button" tabindex="-1" title="Presets, copy a layout from another view, undo, reset">Layout ▾</button><button class="hbtn" id="addFolder" type="button" tabindex="-1" title="New folder at the top (display only, saved for this view)">+ Folder</button></div>
        <input class="filter" id="filter" type="text" placeholder="Filter keys / values" spellcheck="false">
        <div class="list" id="list"></div>
        <div class="foot" id="foot">${FOOT_HINT}</div>
      </div>
      <div class="menu" id="menu" hidden></div>
    </div>
  `;
  const wrap = shadow.getElementById('wrap');
  const list = shadow.getElementById('list');
  const pathEl = shadow.getElementById('path');
  const filterEl = shadow.getElementById('filter');
  const foot = shadow.getElementById('foot');
  const menu = shadow.getElementById('menu');
  const addFolderBtn = shadow.getElementById('addFolder');
  const hiddenBtn = shadow.getElementById('hiddenBtn');
  const layoutBtn = shadow.getElementById('layoutBtn');

  const isTextBox = (el) => el?.tagName === 'INPUT' || el?.tagName === 'TEXTAREA';

  // Keep clicks and keys from reaching the Designer canvas (e.g. Delete / Backspace in a text
  // box must not delete the selected component). Window capture handlers still run first,
  // so the toolbar scripts check the composed target themselves.
  for (const type of ['mousedown', 'pointerdown', 'mouseup', 'pointerup', 'click', 'dblclick', 'contextmenu', 'wheel']) {
    wrap.addEventListener(type, (e) => {
      e.stopPropagation();
      if (type === 'contextmenu') e.preventDefault();
      // Only the text boxes may take focus
      if ((type === 'mousedown' || type === 'pointerdown') && !isTextBox(e.target)) e.preventDefault();
    }, { passive: type !== 'contextmenu' && type !== 'mousedown' && type !== 'pointerdown' });
  }
  for (const type of ['keydown', 'keyup', 'keypress']) {
    wrap.addEventListener(type, (e) => { if (isTextBox(e.target)) e.stopPropagation(); });
  }

  // ---- Shared helpers ----
  const expanded = new Set(); // paths of expanded objects / arrays, kept while the page lives
  let filterText = '';

  const childPath = (parent, key, isArray) =>
    isArray ? `${parent}[${key}]` : parent ? `${parent}.${key}` : String(key);

  const describe = (value) => {
    if (value === null || value === undefined) return { cls: 'null', text: String(value) };
    if (Array.isArray(value)) return { cls: 'container', text: `[ ${value.length} ]` };
    if (typeof value === 'object') return { cls: 'container', text: `{ ${Object.keys(value).length} }` };
    if (typeof value === 'string') {
      const text = JSON.stringify(value);
      return { cls: 'string', text: text.length > MAX_INLINE ? `${text.slice(0, MAX_INLINE)}…` : text };
    }
    return { cls: typeof value, text: String(value) };
  };

  const isContainer = (v) => v !== null && typeof v === 'object';

  // True if the key or a (nested) value contains the filter text
  const matches = (key, value) => {
    if (!filterText) return true;
    if (String(key).toLowerCase().includes(filterText)) return true;
    if (isContainer(value)) return Object.entries(value).some(([k, v]) => matches(k, v));
    return String(value).toLowerCase().includes(filterText);
  };

  // ---- Layout (display only), saved per view ----
  // {
  //   v: 2,
  //   items: [entry, ...],              // top level, in order
  //   order: { [dict path]: [keys] },   // order of the keys shown inside a real object
  //   hidden: [path, ...]               // props not shown (unless the "n hidden" button is on)
  // }
  // entry: a real prop path ("motor", or "settings.speed" = pulled out of its object), or a
  //        folder { folder: id, name, open (open by default), items: [entry, ...] }.
  // Every top-level prop is in `items`; a nested path listed there is drawn there instead of
  // inside its object. Paths that no longer exist are dropped; new props are added at the end.
  const orderKey = () => {
    const path = getView()?.resourcePath;
    return path ? `${ORDER_PREFIX}${window.__client?.projectName || ''}/${path}` : null;
  };

  const loadLayout = () => {
    const empty = { v: 2, items: [], order: {}, hidden: [] };
    const key = orderKey();
    if (!key) return empty;
    let saved;
    try { saved = JSON.parse(localStorage.getItem(key) || 'null'); } catch { return empty; }
    if (!saved || typeof saved !== 'object') return empty;
    if (saved.v === 2) {
      return {
        v: 2,
        items: Array.isArray(saved.items) ? saved.items : [],
        order: saved.order && typeof saved.order === 'object' ? saved.order : {},
        hidden: Array.isArray(saved.hidden) ? saved.hidden : []
      };
    }
    // Before folders: { [parent path ('' = top level)]: [keys] }
    const { '': top, ...order } = saved;
    return { v: 2, items: Array.isArray(top) ? top.slice() : [], order, hidden: [] };
  };

  const saveLayout = (layout) => {
    const key = orderKey();
    if (!key) return;
    try { localStorage.setItem(key, JSON.stringify(layout)); } catch {}
  };

  const resetLayout = () => {
    const key = orderKey();
    if (key) try { localStorage.removeItem(key); } catch {}
  };

  const hasLayout = () => {
    const key = orderKey();
    try { return Boolean(key && localStorage.getItem(key)); } catch { return false; }
  };

  // Value at a path ("a.b[2].c") inside the plain custom props object
  const getAt = (data, path) => {
    let node = data;
    for (const m of String(path).matchAll(/([^.[\]]+)|\[(\d+)\]/g)) {
      if (node === null || typeof node !== 'object') return undefined;
      node = node[m[1] !== undefined ? m[1] : Number(m[2])];
    }
    return node;
  };

  // Real parent object path and key of an object member ("a.b.c" -> "a.b", "c")
  const splitPath = (path) => {
    const i = path.lastIndexOf('.');
    return i < 0 ? { parent: '', key: path } : { parent: path.slice(0, i), key: path.slice(i + 1) };
  };

  const isFolder = (e) => Boolean(e && typeof e === 'object' && e.folder);

  // Drop missing / duplicate paths, add new top-level props at the end
  const normalize = (layout, data) => {
    const seen = new Set();
    const clean = (items) => (Array.isArray(items) ? items : []).filter((e) => {
      if (typeof e === 'string') {
        if (seen.has(e) || getAt(data, e) === undefined) return false;
        seen.add(e);
        return true;
      }
      if (!isFolder(e)) return false;
      e.name = String(e.name || 'Folder');
      e.open = e.open !== false;
      e.items = clean(e.items);
      return true;
    });
    layout.items = clean(layout.items);
    for (const k of Object.keys(data)) if (!seen.has(k)) layout.items.push(k);
    layout.placed = seen; // not saved (Set), rebuilt each time
    layout.hidden = [...new Set(layout.hidden || [])].filter((p) => typeof p === 'string' && getAt(data, p) !== undefined);
    layout.hiddenSet = new Set(layout.hidden);
    return layout;
  };

  const storable = (layout) => ({ v: 2, items: layout.items, order: layout.order, hidden: layout.hidden });

  // Find a folder anywhere in the layout
  const findFolder = (items, id) => {
    for (const e of items) {
      if (!isFolder(e)) continue;
      if (e.folder === id) return e;
      const inner = findFolder(e.items, id);
      if (inner) return inner;
    }
    return null;
  };

  // Remove an entry (path string or folder id) anywhere in the layout; returns it
  const removeEntry = (items, ref) => {
    for (let i = 0; i < items.length; i++) {
      const e = items[i];
      if (ref.folder ? (isFolder(e) && e.folder === ref.folder) : e === ref.path) {
        items.splice(i, 1);
        return e;
      }
      if (isFolder(e)) {
        const found = removeEntry(e.items, ref);
        if (found !== undefined) return found;
      }
    }
    return undefined;
  };

  // The folder (or null = top level) directly holding an entry
  const containerOf = (items, ref, folder = null) => {
    for (const e of items) {
      if (ref.folder ? (isFolder(e) && e.folder === ref.folder) : e === ref.path) return folder;
      if (isFolder(e)) {
        const found = containerOf(e.items, ref, e);
        if (found !== undefined) return found;
      }
    }
    return undefined;
  };

  // An object's keys in the saved order; keys added since come after, in their own order
  const orderedKeys = (obj, parentPath, order) => {
    const keys = Object.keys(obj);
    const saved = order[parentPath];
    if (!Array.isArray(saved)) return keys;
    const present = new Set(keys);
    const first = saved.filter((k) => present.has(k));
    const placed = new Set(first);
    return first.concat(keys.filter((k) => !placed.has(k)));
  };

  const newFolderId = () => `f${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;

  // ---- Rendering ----
  const folderOpen = new Map(); // folder id -> open, this session (default: the folder's setting)
  let showHidden = false;       // "n hidden" button: show hidden props (dimmed), this session
  const readShort = () => { try { return localStorage.getItem(SHORT_KEY) === '1'; } catch { return false; } };
  let shortNames = readShort();
  const isShown = (path, ctx) => showHidden || !ctx.layout.hiddenSet.has(path);
  const isFolderOpen = (f) => (folderOpen.has(f.folder) ? folderOpen.get(f.folder) : f.open);

  const FOLDER_SVG = '<svg viewBox="0 0 12 10" aria-hidden="true"><path d="M0.5 1.5a1 1 0 0 1 1-1h3l1.2 1.2h4.8a1 1 0 0 1 1 1v6.3a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1z" fill="currentColor"/></svg>';

  // Filter: does anything in this folder match?
  const folderMatches = (f, data) => {
    if (!filterText || f.name.toLowerCase().includes(filterText)) return true;
    return f.items.some((e) => (isFolder(e) ? folderMatches(e, data) : matches(splitPath(e).key, getAt(data, e))));
  };

  // Items a folder shows (hidden props don't count unless they are being shown)
  const visibleCount = (f, ctx) => f.items.filter((e) => isFolder(e) || isShown(e, ctx)).length;

  const makeRow = ({ depth, container, entry, grip = true }) => {
    const row = document.createElement('div');
    row.className = 'row';
    row.style.paddingLeft = `${6 + depth * 12}px`;
    row.dataset.depth = depth;
    row.dataset.container = container;
    row.dataset.entry = entry;
    const g = document.createElement('span');
    g.className = grip ? 'grip' : 'grip none';
    g.textContent = grip ? '⋮⋮' : '';
    if (grip) g.title = 'Drag to move (saved for this view)';
    row.appendChild(g);
    return row;
  };

  const renderFolder = (f, depth, container, out, ctx) => {
    if (!folderMatches(f, ctx.data)) return;
    const open = isFolderOpen(f) || Boolean(filterText);
    const row = makeRow({ depth, container, entry: `folder:${f.folder}` });
    row.classList.add('folder');
    row.dataset.folder = f.folder;
    row.title = `Folder (display only)\n${f.open ? 'Open' : 'Closed'} by default · Double-click to rename`;
    const twist = Object.assign(document.createElement('span'), { className: 'twist', textContent: open ? '▾' : '▸' });
    const icon = document.createElement('span');
    icon.className = 'ficon';
    icon.innerHTML = FOLDER_SVG;
    const name = Object.assign(document.createElement('span'), { className: 'fname', textContent: f.name });
    const count = Object.assign(document.createElement('span'), {
      className: 'val',
      textContent: (() => { const n = visibleCount(f, ctx); return n === 1 ? '1 item' : `${n} items`; })()
    });
    row.append(twist, icon, name, count);
    out.appendChild(row);
    if (open) renderEntries(f.items, depth + 1, `L:${f.folder}`, out, ctx);
  };

  // A real prop. `display` is how its key is shown: pulled-out paths show their parent dimmed.
  const renderProp = (path, value, depth, container, entry, out, ctx, { pulled = false, arrayItem = false } = {}) => {
    const { key } = splitPath(path);
    const shownKey = arrayItem ? path.slice(path.lastIndexOf('[')) : key;
    if (!isShown(path, ctx) || !matches(shownKey, value)) return;
    const open = isContainer(value) && (expanded.has(path) || Boolean(filterText));
    const { cls, text } = describe(value);

    const row = makeRow({ depth, container, entry, grip: !arrayItem });
    if (typeof value === 'boolean') row.classList.add('bool');
    if (ctx.layout.hiddenSet.has(path)) row.classList.add('hiddenprop');
    row.dataset.path = path;
    row.title = `view.custom.${path}\n${isContainer(value) ? JSON.stringify(value, null, 2).slice(0, 2000) : JSON.stringify(value)}`;

    const twist = Object.assign(document.createElement('span'), {
      className: 'twist',
      textContent: isContainer(value) ? (open ? '▾' : '▸') : ''
    });
    const keyEl = document.createElement('span');
    keyEl.className = 'key';
    if (pulled && !shortNames) {
      const prefix = Object.assign(document.createElement('span'), { className: 'prefix', textContent: `${splitPath(path).parent}.` });
      keyEl.append(prefix, document.createTextNode(key));
    } else {
      keyEl.textContent = shownKey;
    }
    const q = qualityLevel(path);
    const qEl = document.createElement('span');
    if (q) {
      qEl.className = `q q${q}`;
      qEl.title = q === 1 ? 'Uncertain quality' : 'Bad quality';
    }
    row.append(twist, keyEl, qEl);

    // An object with members shown elsewhere says so (they are still part of it)
    let movedOut = [];
    if (isContainer(value) && !Array.isArray(value)) {
      movedOut = Object.keys(value).filter((k) => ctx.layout.placed.has(`${path}.${k}`) && isShown(`${path}.${k}`, ctx));
      if (movedOut.length) {
        const m = Object.assign(document.createElement('span'), {
          className: 'moved',
          textContent: `${movedOut.length} shown elsewhere`,
          title: movedOut.map((k) => `${path}.${k}`).join('\n')
        });
        row.appendChild(m);
      }
    }
    const valEl = Object.assign(document.createElement('span'), { className: `val ${cls}`, textContent: text });
    row.appendChild(valEl);
    out.appendChild(row);

    if (!open) return;
    if (Array.isArray(value)) {
      value.forEach((v, i) => renderProp(`${path}[${i}]`, v, depth + 1, `A:${path}`, String(i), out, ctx, { arrayItem: true }));
      return;
    }
    for (const k of orderedKeys(value, path, ctx.layout.order)) {
      const child = `${path}.${k}`;
      if (ctx.layout.placed.has(child)) continue; // drawn where it was placed
      renderProp(child, value[k], depth + 1, `D:${path}`, k, out, ctx);
    }
  };

  const renderEntries = (items, depth, container, out, ctx) => {
    for (const e of items) {
      if (isFolder(e)) renderFolder(e, depth, container, out, ctx);
      else renderProp(e, getAt(ctx.data, e), depth, container, e, out, ctx, { pulled: e.includes('.') });
    }
  };

  let editing = null; // { el, cancel } while a value or folder name is being edited
  let drag = null;    // see "Drag to move"
  let renderPending = false;
  let lastCtx = null;

  const render = () => {
    // A redraw would throw away the field being typed in (or the row being dragged);
    // catch up once that ends
    if (editing || drag) { renderPending = true; return; }
    renderPending = false;
    const view = getView();
    pathEl.textContent = view?.resourcePath || '';
    pathEl.title = view?.resourcePath || '';
    addFolderBtn.style.display = view ? '' : 'none';
    layoutBtn.style.display = view ? '' : 'none';
    if (!view) hiddenBtn.style.display = 'none';
    const data = read();
    const frag = document.createDocumentFragment();
    if (!data) {
      list.replaceChildren(Object.assign(document.createElement('div'), { className: 'empty', textContent: 'No view open on this tab.' }));
      return;
    }
    const layout = normalize(loadLayout(), data);
    lastCtx = { data, layout };
    const nHidden = layout.hidden.length;
    if (!nHidden) showHidden = false;
    hiddenBtn.style.display = nHidden ? '' : 'none';
    hiddenBtn.textContent = `${nHidden} hidden`;
    hiddenBtn.classList.toggle('on', showHidden);
    renderEntries(layout.items, 0, 'L:', frag, lastCtx);
    if (!frag.childNodes.length) {
      frag.appendChild(Object.assign(document.createElement('div'), {
        className: 'empty',
        textContent: !layout.items.length ? 'This view has no custom props.'
          : filterText ? 'Nothing matches the filter.' : 'All props are hidden.'
      }));
    }
    const scroll = list.scrollTop;
    list.replaceChildren(frag);
    list.scrollTop = scroll;
  };

  // Load, change and save the layout in one go (normalized against the current props)
  const updateLayout = (change) => {
    const data = read();
    if (!data || !orderKey()) return false;
    const layout = normalize(loadLayout(), data);
    if (change(layout) === false) return false;
    saveLayout(storable(layout));
    return true;
  };

  // ---- Copy / paste ----
  // The last value copied from the panel, kept with its type: on plain-http gateways the
  // embedded browser won't let scripts read the system clipboard, so Paste falls back to it.
  let clip = null; // { text, value }

  const copy = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // The Designer's embedded browser may refuse the async clipboard (e.g. plain http)
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.cssText = 'position:fixed;left:-9999px;top:0;';
      shadow.appendChild(ta);
      ta.select();
      let ok = false;
      try { ok = document.execCommand('copy'); } catch {}
      ta.remove();
      return ok;
    }
  };

  const readClipboard = async () => {
    try { return await navigator.clipboard.readText(); } catch { return null; }
  };

  let footTimer = null;
  const flash = (msg) => {
    foot.textContent = msg;
    clearTimeout(footTimer);
    footTimer = setTimeout(() => { foot.textContent = FOOT_HINT; }, 2000);
  };

  // ---- Writing ----
  const readPath = (path) => {
    try { return getTree()?.read(path); } catch { return undefined; }
  };

  // Same as `self.view.custom.<path> = value` in a Perspective script: the value is synced
  // to the gateway (a bound prop is overwritten again by its binding)
  const writePath = (path, value) => {
    const tree = getTree();
    if (!tree) { flash('No view open on this tab.'); return false; }
    try {
      tree.write(path, value);
      flash(`Set ${path}`);
      render();
      return true;
    } catch (err) {
      flash(`Couldn't set ${path}: ${err.message || err}`);
      return false;
    }
  };

  // Text typed or pasted for a prop: kept as text for a string prop, otherwise read as JSON
  // (true, 12.5, null, "text", {...}), falling back to text when it isn't valid JSON
  const parseFor = (text, current) => {
    if (typeof current === 'string') return text;
    try { return JSON.parse(text); } catch { return text; }
  };

  const textOf = (value) => (typeof value === 'string' ? value : JSON.stringify(value, null, 2));

  // ---- Inline editing ----
  const finishEdit = () => {
    if (!editing) return;
    editing = null;
    render();
  };

  const startEdit = (row) => {
    if (editing) finishEdit();
    hideMenu();
    const path = row.dataset.path;
    if (!path) return;
    const current = readPath(path);
    if (current === undefined) return;

    if (isContainer(current)) {
      // Objects / arrays: JSON in a text area under the row; Ctrl+Enter saves
      const ta = document.createElement('textarea');
      ta.className = 'edit';
      ta.spellcheck = false;
      ta.value = JSON.stringify(current, null, 2);
      ta.style.marginLeft = `${6 + Number(row.dataset.depth || 0) * 12}px`;
      row.after(ta);
      const save = () => {
        let value;
        try { value = JSON.parse(ta.value); } catch {
          ta.classList.add('invalid');
          flash('Not valid JSON (Esc to cancel)');
          return false;
        }
        editing = null;
        if (JSON.stringify(value) !== JSON.stringify(current)) writePath(path, value); else render();
        return true;
      };
      ta.addEventListener('input', () => ta.classList.remove('invalid'));
      ta.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); }
      });
      ta.addEventListener('blur', () => { if (editing?.el === ta) save(); });
      editing = { path, el: ta, cancel: finishEdit };
      flash('Ctrl+Enter to save · Esc to cancel');
      ta.focus();
      return;
    }

    // Single values: a text box in place of the value; Enter or clicking away saves
    const valEl = row.querySelector('.val');
    const input = document.createElement('input');
    input.className = 'edit';
    input.type = 'text';
    input.spellcheck = false;
    input.value = typeof current === 'string' ? current : JSON.stringify(current);
    valEl.replaceWith(input);
    const save = () => {
      editing = null;
      const value = parseFor(input.value, current);
      if (JSON.stringify(value) !== JSON.stringify(current)) writePath(path, value); else render();
    };
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); save(); }
    });
    input.addEventListener('blur', () => { if (editing?.el === input) save(); });
    editing = { path, el: input, cancel: finishEdit };
    flash(typeof current === 'string'
      ? 'Enter to save · Esc to cancel'
      : 'Enter to save (JSON: 12, true, "text", null…) · Esc to cancel');
    input.focus();
    input.select();
  };

  const toggle = (path) => {
    const current = readPath(path);
    if (typeof current === 'boolean') writePath(path, !current);
  };

  const pasteInto = async (path) => {
    const current = readPath(path);
    const text = await readClipboard();
    let value;
    if (clip && (text === null || text === clip.text)) {
      value = clip.value; // copied from this panel: keep its type
    } else if (text !== null) {
      value = parseFor(text, current);
    } else {
      flash("Can't read the clipboard here; copy a value from this panel first.");
      return;
    }
    if (isContainer(current) && !isContainer(value)) {
      flash(`${path} is an ${Array.isArray(current) ? 'array' : 'object'}; paste JSON to replace it.`);
      return;
    }
    writePath(path, value);
  };

  // ---- Folders ----
  const folderRow = (id) => [...list.querySelectorAll('.row.folder')].find((r) => r.dataset.folder === id);

  const startRename = (id) => {
    if (editing) finishEdit();
    hideMenu();
    const row = folderRow(id);
    const nameEl = row?.querySelector('.fname');
    if (!nameEl) return;
    const input = document.createElement('input');
    input.className = 'edit';
    input.type = 'text';
    input.spellcheck = false;
    input.value = nameEl.textContent;
    nameEl.replaceWith(input);
    const save = () => {
      editing = null;
      const name = input.value.trim();
      if (name) {
        updateLayout((layout) => {
          const f = findFolder(layout.items, id);
          if (!f) return false;
          f.name = name;
        });
      }
      render();
    };
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); save(); }
    });
    input.addEventListener('blur', () => { if (editing?.el === input) save(); });
    editing = { el: input, cancel: finishEdit };
    flash('Enter to save the name · Esc to cancel');
    input.focus();
    input.select();
  };

  // New folder in a layout container ('' = top level), before `beforeEntry` (else first)
  const createFolder = (containerId, beforeEntry) => {
    const id = newFolderId();
    const ok = updateLayout((layout) => {
      const items = containerId ? findFolder(layout.items, containerId)?.items : layout.items;
      if (!items) return false;
      let at = beforeEntry ? items.findIndex((e) => entryId(e) === beforeEntry) : 0;
      if (at < 0) at = 0;
      items.splice(at, 0, { folder: id, name: 'New folder', open: true, items: [] });
    });
    if (!ok) return;
    if (containerId) folderOpen.set(containerId, true);
    render();
    startRename(id);
  };

  // Same id as a row's data-entry
  const entryId = (e) => (isFolder(e) ? `folder:${e.folder}` : e);
  const refOf = (entry) => (entry.startsWith('folder:') ? { folder: entry.slice(7) } : { path: entry });

  // Delete a folder: its contents take its place
  const deleteFolder = (id) => {
    updateLayout((layout) => {
      const parent = containerOf(layout.items, { folder: id });
      if (parent === undefined) return false;
      const items = parent ? parent.items : layout.items;
      const at = items.findIndex((e) => isFolder(e) && e.folder === id);
      items.splice(at, 1, ...items[at].items);
    });
    folderOpen.delete(id);
    flash('Folder deleted; its contents took its place');
    render();
  };

  // A pulled-out path goes back inside its object; a top-level prop in a folder goes to the
  // top level, just after the outermost folder that held it
  const putBack = (path) => {
    updateLayout((layout) => {
      const inFolder = (f) => f.items.some((e) => e === path || (isFolder(e) && inFolder(e)));
      const top = layout.items.findIndex((e) => isFolder(e) && inFolder(e));
      removeEntry(layout.items, { path });
      if (!path.includes('.')) layout.items.splice(top < 0 ? layout.items.length : top + 1, 0, path);
    });
    flash(path.includes('.') ? `${path} is back in ${splitPath(path).parent}` : `Moved ${path} out of its folder`);
    render();
  };

  // ---- Presets, copy from another view, undo ----
  // A layout only refers to prop paths, so it fits any view with the same custom props:
  // paths the view doesn't have are skipped, props it has in addition go at the end.
  let layoutUndo = null; // { key, value } of this view's layout before the last apply / copy / reset

  const backupLayout = () => {
    const key = orderKey();
    if (!key) return;
    let value = null;
    try { value = localStorage.getItem(key); } catch {}
    layoutUndo = { key, value };
  };

  const storageKeys = (prefix) => {
    const keys = [];
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const k = localStorage.key(i);
        if (k && k.startsWith(prefix)) keys.push(k);
      }
    } catch {}
    return keys;
  };

  const listPresets = () => storageKeys(PRESET_PREFIX)
    .map((k) => k.slice(PRESET_PREFIX.length))
    .sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }));

  // Other views on this gateway with a saved layout: this project first, then the rest
  const listOtherViews = () => {
    const project = window.__client?.projectName || '';
    const current = orderKey();
    return storageKeys(ORDER_PREFIX)
      .filter((k) => k !== current)
      .map((k) => {
        const rest = k.slice(ORDER_PREFIX.length);
        const i = rest.indexOf('/');
        return { key: k, project: rest.slice(0, i), path: rest.slice(i + 1) };
      })
      .sort((a, b) => ((a.project === project) === (b.project === project)
        ? `${a.project}/${a.path}`.localeCompare(`${b.project}/${b.path}`)
        : (a.project === project ? -1 : 1)))
      .map((v) => ({ ...v, label: v.project === project ? v.path : `${v.project} › ${v.path}` }));
  };

  // Every prop path a saved layout refers to
  const pathsIn = (layout) => {
    const out = [];
    const walk = (items) => items.forEach((e) => (isFolder(e) ? walk(e.items || []) : typeof e === 'string' && out.push(e)));
    walk(layout.items || []);
    return out.concat(layout.hidden || []);
  };

  // Replace this view's layout with a copy of another (old pre-folders format is fine too)
  const applyLayoutFrom = (raw, label) => {
    const data = read();
    if (!data || !orderKey()) { flash('No view open on this tab.'); return; }
    let src;
    try { src = JSON.parse(raw); } catch { flash(`${label} couldn't be read`); return; }
    if (!src || typeof src !== 'object') { flash(`${label} couldn't be read`); return; }
    const copy = JSON.parse(JSON.stringify(src.v === 2 ? src : (() => {
      const { '': top, ...order } = src;
      return { v: 2, items: Array.isArray(top) ? top : [], order, hidden: [] };
    })()));
    const skipped = [...new Set(pathsIn(copy))].filter((p) => getAt(data, p) === undefined);
    backupLayout();
    const layout = normalize({ v: 2, items: copy.items || [], order: copy.order || {}, hidden: copy.hidden || [] }, data);
    saveLayout(storable(layout));
    folderOpen.clear();
    showHidden = false;
    flash(skipped.length
      ? `Applied ${label}; ${skipped.length} prop${skipped.length > 1 ? 's' : ''} not in this view skipped (Layout ▾ > Undo)`
      : `Applied ${label} (Layout ▾ > Undo to go back)`);
    render();
  };

  const savePreset = (name) => {
    const data = read();
    if (!data) return;
    const existed = listPresets().includes(name);
    const layout = normalize(loadLayout(), data);
    try { localStorage.setItem(PRESET_PREFIX + name, JSON.stringify(storable(layout))); } catch { flash("Couldn't save the preset"); return; }
    flash(existed ? `Updated preset "${name}"` : `Saved preset "${name}"`);
  };

  // ---- Preset files in the project's presets/ folder (through the injector) ----
  // The page can't touch the disk: the injector (auto-injector.py) gives every page a CDP
  // binding, window.__designerToolsBridge(JSON), does the file work and answers through
  // window.__designerToolsBridgeReply. Without the injector (script pasted by hand) there is
  // no binding and the menu says so.
  let bridgeSeq = 0;
  const bridgePending = new Map(); // id -> { resolve, reject, timer }
  const hasBridge = () => typeof window.__designerToolsBridge === 'function';

  const bridgeCall = (op, args = {}) => new Promise((resolve, reject) => {
    if (!hasBridge()) { reject(new Error('the designer-tools injector is not running')); return; }
    const id = `cp${Date.now().toString(36)}-${++bridgeSeq}`;
    const timer = setTimeout(() => {
      bridgePending.delete(id);
      reject(new Error('no answer from the designer-tools injector'));
    }, 5000);
    bridgePending.set(id, { resolve, reject, timer });
    try {
      window.__designerToolsBridge(JSON.stringify({ id, op, ...args }));
    } catch (err) {
      clearTimeout(timer);
      bridgePending.delete(id);
      reject(err);
    }
  });

  window.__designerToolsBridgeReply = (msg) => {
    const p = msg && bridgePending.get(msg.id);
    if (!p) return;
    clearTimeout(p.timer);
    bridgePending.delete(msg.id);
    if (msg.ok) p.resolve(msg.result); else p.reject(new Error(msg.error || 'failed'));
  };

  let presetFiles = null;      // names in presets/, null until listed
  let presetFilesError = null;

  const refreshPresetFiles = () => {
    if (!hasBridge()) { presetFiles = null; presetFilesError = 'not running'; return Promise.resolve(); }
    return bridgeCall('listPresets').then((names) => {
      presetFiles = Array.isArray(names) ? names : [];
      presetFilesError = null;
    }, (err) => { presetFilesError = err.message; });
  };

  const fileLabel = (name) => `presets/${name}.json`;

  const undoLayout = () => {
    if (!layoutUndo || layoutUndo.key !== orderKey()) return;
    try {
      if (layoutUndo.value === null) localStorage.removeItem(layoutUndo.key);
      else localStorage.setItem(layoutUndo.key, layoutUndo.value);
    } catch {}
    layoutUndo = null;
    folderOpen.clear();
    flash('Layout change undone');
    render();
  };

  // fetch: also (re)list presets/ and redraw the menu once that answers
  const showLayoutMenu = (fetch = true) => {
    if (editing) finishEdit();
    menuTarget = { layout: true };
    const presets = listPresets();
    const views = listOtherViews();
    const items = [{ head: 'Preset files (presets/ folder)' }];
    if (!hasBridge()) {
      items.push({ note: 'Needs the designer-tools injector running' });
    } else {
      items.push(['savePresetFile', 'Save layout to presets/…']);
      if (presetFiles === null && !presetFilesError) items.push({ note: 'Loading…' });
      else if (presetFilesError) items.push({ note: `Couldn't list the folder: ${presetFilesError}` });
      else if (!presetFiles.length) items.push({ note: 'No preset files yet' });
      else presetFiles.forEach((n) => items.push(['applyFile', n, undefined, n, n]));
    }
    items.push(null, { head: 'Presets (this gateway only)' }, ['savePreset', 'Save layout as preset…']);
    if (presets.length) presets.forEach((n) => items.push(['applyPreset', n, undefined, n, n]));
    else items.push({ note: 'No presets yet' });
    items.push(null, { head: 'Copy layout from view' });
    if (views.length) views.forEach((v) => items.push(['copyFrom', v.label, undefined, v.key]));
    else items.push({ note: 'No other view has a layout yet' });
    const undo = layoutUndo && layoutUndo.key === orderKey();
    if (undo || hasLayout()) items.push(null);
    if (undo) items.push(['undoLayout', 'Undo last layout change']);
    if (hasLayout()) items.push(['resetLayout', 'Reset folders & order (this view)']);
    const r = layoutBtn.getBoundingClientRect();
    const scroll = menu.hidden ? 0 : menu.scrollTop;
    openMenu(items, r.left, r.bottom + 2);
    menu.scrollTop = scroll;
    if (fetch && hasBridge()) {
      refreshPresetFiles().then(() => {
        // Redraw with the list, unless the menu was closed or a name is being typed
        if (!menu.hidden && menuTarget?.layout && !menu.querySelector('input')) showLayoutMenu(false);
      });
    }
  };

  // "Save layout as preset…" turns into a name box inside the menu
  const askPresetName = (item, toFile) => {
    const input = document.createElement('input');
    input.className = 'edit';
    input.type = 'text';
    input.spellcheck = false;
    input.placeholder = toFile ? 'File name, Enter to save' : 'Preset name, Enter to save';
    item.replaceChildren(input);
    item.dataset.act = 'naming';
    input.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      const name = input.value.trim();
      if (!name) return;
      hideMenu();
      if (toFile) savePresetFile(name); else savePreset(name);
    });
    input.focus();
  };

  const savePresetFile = (name) => {
    const data = read();
    if (!data) return;
    const layout = normalize(loadLayout(), data);
    bridgeCall('writePreset', { name, data: JSON.stringify(storable(layout)) }).then(
      (res) => {
        flash(res?.updated ? `Updated ${fileLabel(name)}` : `Saved ${fileLabel(name)}`);
        presetFiles = null;
      },
      (err) => flash(`Couldn't save ${fileLabel(name)}: ${err.message}`)
    );
  };

  const LAYOUT_ACTS = new Set(['savePreset', 'savePresetFile', 'naming', 'applyPreset', 'applyFile', 'copyFrom', 'undoLayout']);

  const layoutAction = (act, arg, e, item) => {
    if (act === 'naming') return;
    if (act === 'savePreset') { askPresetName(item, false); return; }
    if (act === 'savePresetFile') { askPresetName(item, true); return; }
    if (act === 'applyFile' && e.target.closest('.del')) {
      bridgeCall('deletePreset', { name: arg }).then(
        () => { flash(`Deleted ${fileLabel(arg)}`); showLayoutMenu(); },
        (err) => flash(`Couldn't delete ${fileLabel(arg)}: ${err.message}`)
      );
      return;
    }
    if (act === 'applyFile') {
      hideMenu();
      bridgeCall('readPreset', { name: arg }).then(
        (raw) => applyLayoutFrom(raw, fileLabel(arg)),
        (err) => flash(`Couldn't read ${fileLabel(arg)}: ${err.message}`)
      );
      return;
    }
    if (act === 'applyPreset' && e.target.closest('.del')) {
      try { localStorage.removeItem(PRESET_PREFIX + arg); } catch {}
      flash(`Deleted preset "${arg}"`);
      showLayoutMenu(); // refresh the list
      return;
    }
    hideMenu();
    if (act === 'applyPreset') {
      let raw = null;
      try { raw = localStorage.getItem(PRESET_PREFIX + arg); } catch {}
      if (raw) applyLayoutFrom(raw, `preset "${arg}"`);
    } else if (act === 'copyFrom') {
      let raw = null;
      try { raw = localStorage.getItem(arg); } catch {}
      const label = arg.slice(arg.lastIndexOf('/') + 1);
      if (raw) applyLayoutFrom(raw, `the layout of ${label}`);
    } else if (act === 'undoLayout') undoLayout();
  };

  // ---- Right-click menu ----
  let menuTarget = null; // { row, path } or { row, folder }

  function hideMenu() {
    menu.hidden = true;
    menuTarget = null;
  }

  const showMenu = (row, clientX, clientY) => {
    if (editing) finishEdit();
    const container = row.dataset.container || '';
    const items = [];
    if (row.dataset.folder) {
      const f = findFolder(lastCtx?.layout.items || [], row.dataset.folder);
      if (!f) return;
      menuTarget = { row, folder: f.folder };
      items.push(['rename', 'Rename folder'], ['openDefault', 'Open by default', f.open], null);
      items.push(['newInside', 'New folder inside'], ['deleteFolder', 'Delete folder (keep contents)']);
    } else {
      const path = row.dataset.path;
      menuTarget = { row, path };
      const value = readPath(path);
      if (typeof value === 'boolean') items.push(['toggle', `Set to ${!value}`]);
      items.push(['edit', isContainer(value) ? 'Edit as JSON' : 'Edit value'], null);
      items.push(['copy', 'Copy value'], ['copyPath', 'Copy path'], ['paste', 'Paste value'], null);
      items.push(['newHere', 'New folder here']);
      if (container.startsWith('L:') && path.includes('.')) items.push(['putBack', `Put back in ${splitPath(path).parent}`]);
      else if (container.startsWith('L:') && container !== 'L:') items.push(['putBack', 'Move out of folder']);
      items.push(lastCtx?.layout.hiddenSet.has(path) ? ['unhide', 'Unhide'] : ['hide', 'Hide']);
    }
    // Only offered once something has been moved out of its object
    if ([...(lastCtx?.layout.placed || [])].some((x) => x.includes('.'))) {
      items.push(null, ['shortNames', 'Show full path of moved props', !shortNames]);
    }
    if (hasLayout()) items.push(null, ['resetLayout', 'Reset folders & order (this view)']);
    openMenu(items, clientX, clientY);
  };

  // Menu entries: null = separator, { head } = section title, { note } = dim text, or
  // [act, label, tick (true/false/undefined = no tick column), arg, deleteArg (adds a ×)]
  function openMenu(items, clientX, clientY) {
    menu.replaceChildren(...items.map((it) => {
      const el = document.createElement('div');
      if (!it) { el.className = 'sep'; return el; }
      if (it.head) { el.className = 'mhead'; el.textContent = it.head; return el; }
      if (it.note) { el.className = 'mnote'; el.textContent = it.note; return el; }
      const [act, label, tick, arg, delArg] = it;
      el.className = 'item';
      el.dataset.act = act;
      if (arg !== undefined) el.dataset.arg = arg;
      el.title = label;
      if (tick !== undefined) {
        el.append(Object.assign(document.createElement('span'), { className: 'tick', textContent: tick ? '✓' : '' }));
      }
      el.append(Object.assign(document.createElement('span'), { className: 'label', textContent: label }));
      if (delArg !== undefined) {
        el.append(Object.assign(document.createElement('span'), { className: 'del', textContent: '×', title: 'Delete' }));
      }
      return el;
    }));
    // The panel is scaled for the Designer zoom, so convert window px to its own px
    menu.hidden = false;
    menu.scrollTop = 0;
    const w = wrap.getBoundingClientRect();
    const scale = wrap.offsetWidth ? w.width / wrap.offsetWidth : 1;
    const x = (clientX - w.left) / scale;
    const y = (clientY - w.top) / scale;
    menu.style.left = `${Math.max(0, Math.min(x, wrap.offsetWidth - menu.offsetWidth))}px`;
    menu.style.top = `${Math.max(0, Math.min(y, wrap.offsetHeight - menu.offsetHeight))}px`;
  }

  // Where "New folder here" goes for a row: its own layout container, or for a row inside an
  // object, next to the object's row in the layout
  const layoutSpotOf = (row) => {
    let r = row;
    const rows = [...list.querySelectorAll('.row')];
    let i = rows.indexOf(row);
    while (r && !r.dataset.container.startsWith('L:')) {
      const depth = Number(r.dataset.depth);
      do { i -= 1; } while (i >= 0 && Number(rows[i].dataset.depth) >= depth);
      r = rows[i];
    }
    return r ? { container: r.dataset.container.slice(2), entry: r.dataset.entry } : { container: '', entry: null };
  };

  menu.addEventListener('click', async (e) => {
    if (isTextBox(e.target)) return;
    const item = e.target.closest?.('[data-act]');
    const act = item?.dataset.act;
    if (LAYOUT_ACTS.has(act)) { layoutAction(act, item.dataset.arg, e, item); return; }
    const target = menuTarget;
    hideMenu();
    if (!act || !target) return;

    if (act === 'shortNames') {
      shortNames = !shortNames;
      try { localStorage.setItem(SHORT_KEY, shortNames ? '1' : '0'); } catch {}
      flash(shortNames ? 'Moved props show their key only (hover for the full path)' : 'Moved props show their full path');
      render();
      return;
    }
    if (act === 'resetLayout') {
      backupLayout();
      resetLayout();
      folderOpen.clear();
      showHidden = false;
      flash('Folders & order reset for this view (Layout ▾ > Undo to go back)');
      render();
      return;
    }
    if (target.folder) {
      const id = target.folder;
      if (act === 'rename') startRename(id);
      else if (act === 'newInside') createFolder(id, null);
      else if (act === 'deleteFolder') deleteFolder(id);
      else if (act === 'openDefault') {
        updateLayout((layout) => {
          const f = findFolder(layout.items, id);
          if (!f) return false;
          f.open = !f.open;
          folderOpen.set(id, f.open);
          flash(`${f.name}: ${f.open ? 'open' : 'closed'} by default`);
        });
        render();
      }
      return;
    }

    const { path, row } = target;
    const value = readPath(path);
    if (act === 'toggle') toggle(path);
    else if (act === 'edit') {
      const r = [...list.querySelectorAll('.row')].find((x) => x.dataset.path === path);
      if (r) startEdit(r);
    } else if (act === 'copy') {
      const text = textOf(value);
      clip = { text, value };
      flash(await copy(text) ? `Copied ${path}` : `Copied ${path} (paste in this panel only)`);
    } else if (act === 'copyPath') {
      const text = `view.custom.${path}`;
      flash(await copy(text) ? `Copied ${text}` : `Couldn't copy ${text}`);
    } else if (act === 'paste') pasteInto(path);
    else if (act === 'newHere') {
      const spot = layoutSpotOf(row);
      createFolder(spot.container, spot.entry);
    } else if (act === 'putBack') putBack(path);
    else if (act === 'hide' || act === 'unhide') {
      updateLayout((layout) => {
        layout.hidden = layout.hidden.filter((x) => x !== path);
        if (act === 'hide') layout.hidden.push(path);
      });
      flash(act === 'hide'
        ? `Hid ${path} (the "hidden" button above shows it again)`
        : `${path} is shown again`);
      render();
    }
  });

  // A click anywhere else in the panel closes the menu
  wrap.addEventListener('pointerdown', (e) => {
    const path = e.composedPath();
    if (!menu.hidden && !path.includes(menu) && !path.includes(layoutBtn)) hideMenu();
  });

  addFolderBtn.addEventListener('click', () => createFolder('', null));
  layoutBtn.addEventListener('click', () => {
    if (!menu.hidden && menuTarget?.layout) hideMenu(); else showLayoutMenu();
  });
  hiddenBtn.addEventListener('click', () => {
    showHidden = !showHidden;
    flash(showHidden ? 'Showing hidden props (dimmed); right-click > Unhide' : 'Hidden props hidden again');
    render();
  });

  // ---- Drag to move ----
  // Rows can be dropped anywhere in the layout (top level / folders). A member of an object
  // can also go back into (or be reordered within) its own object, but never into another
  // object or array: that would look like moving data, which this never does.
  const clearDropMarks = () => {
    list.querySelectorAll('.drop-before, .drop-after, .drop-into')
      .forEach((r) => r.classList.remove('drop-before', 'drop-after', 'drop-into'));
  };

  // A row plus the rows drawn under it (its children)
  const blockOf = (row, rows) => {
    const i = rows.indexOf(row);
    const depth = Number(row.dataset.depth);
    let j = i + 1;
    while (j < rows.length && Number(rows[j].dataset.depth) > depth) j++;
    return rows.slice(i, j);
  };

  const dropAllowed = (container) => {
    if (container.startsWith('A:')) return false;
    if (container.startsWith('D:')) {
      return drag.path !== undefined && drag.path.includes('.') && splitPath(drag.path).parent === container.slice(2);
    }
    if (drag.folder) {
      // Not into itself or one of its own subfolders
      const id = container.slice(2);
      if (id === drag.folder) return false;
      const self = findFolder(lastCtx?.layout.items || [], drag.folder);
      if (self && id && findFolder(self.items, id)) return false;
    }
    return true;
  };

  const computeDrop = (y) => {
    const rows = [...list.querySelectorAll('.row')];
    const hidden = new Set(blockOf(drag.row, rows));
    const candidates = rows.filter((r) => !hidden.has(r));
    if (!candidates.length) return null;
    let hit = candidates.find((r) => y < r.getBoundingClientRect().bottom);
    if (!hit) {
      // Below everything: end of the top level
      const last = candidates[candidates.length - 1];
      return { container: 'L:', entry: null, after: true, mark: last, cls: 'drop-after' };
    }
    const rr = hit.getBoundingClientRect();
    const frac = (y - rr.top) / (rr.height || 1);
    if (hit.dataset.folder && frac >= 0.3) {
      return { container: `L:${hit.dataset.folder}`, entry: null, into: true, mark: hit, cls: 'drop-into' };
    }
    if (frac < 0.5 || hit.dataset.folder) {
      return { container: hit.dataset.container, entry: hit.dataset.entry, after: false, mark: hit, cls: 'drop-before' };
    }
    const block = blockOf(hit, candidates);
    return { container: hit.dataset.container, entry: hit.dataset.entry, after: true, mark: block[block.length - 1], cls: 'drop-after' };
  };

  const commitDrop = (spot) => {
    const { container } = spot;
    if (container.startsWith('D:')) {
      // Back into / within its own object: drop it from the layout, set the object's key order
      const dict = container.slice(2);
      const { key } = splitPath(drag.path);
      return updateLayout((layout) => {
        removeEntry(layout.items, { path: drag.path });
        const obj = getAt(read(), dict);
        if (!obj || typeof obj !== 'object') return false;
        const keys = orderedKeys(obj, dict, layout.order).filter((k) => k !== key);
        let at = spot.entry === null ? keys.length : keys.indexOf(spot.entry);
        if (at < 0) at = keys.length; else if (spot.after) at += 1;
        keys.splice(at, 0, key);
        layout.order[dict] = keys;
      });
    }
    const id = container.slice(2);
    return updateLayout((layout) => {
      const ref = drag.folder ? { folder: drag.folder } : { path: drag.path };
      let moved = removeEntry(layout.items, ref);
      if (moved === undefined) {
        if (drag.folder) return false;
        moved = drag.path; // a member of an object, pulled out
      }
      const items = id ? findFolder(layout.items, id)?.items : layout.items;
      if (!items) return false;
      let at;
      if (spot.into) at = 0;
      else if (spot.entry === null) at = items.length;
      else {
        at = items.findIndex((e) => entryId(e) === spot.entry);
        if (at < 0) at = items.length; else if (spot.after) at += 1;
      }
      items.splice(at, 0, moved);
      if (spot.into) folderOpen.set(id, true);
    });
  };

  const endDrag = (commit) => {
    if (!drag) return;
    const d = drag;
    try { d.grip.releasePointerCapture(d.pointerId); } catch {}
    list.classList.remove('reordering');
    d.row.classList.remove('dragging');
    clearDropMarks();
    if (commit && d.spot && dropAllowed(d.spot.container)) {
      const name = d.folder ? (d.row.querySelector('.fname')?.textContent || 'folder') : d.path;
      if (commitDrop(d.spot)) flash(`Moved ${name} (saved for this view)`);
    }
    drag = null;
    render();
  };

  list.addEventListener('pointerdown', (e) => {
    const grip = e.target.closest?.('.grip');
    if (!grip || grip.classList.contains('none') || e.button !== 0 || editing) return;
    const row = grip.closest('.row');
    hideMenu();
    drag = {
      row,
      grip,
      pointerId: e.pointerId,
      path: row.dataset.path,       // a prop
      folder: row.dataset.folder,   // or a folder
      spot: null
    };
    try { grip.setPointerCapture(e.pointerId); } catch {}
    row.classList.add('dragging');
    list.classList.add('reordering');
  });

  list.addEventListener('pointermove', (e) => {
    if (!drag || e.pointerId !== drag.pointerId) return;
    // Scroll the list when dragging near its top / bottom edge
    const lr = list.getBoundingClientRect();
    const edge = 18 * (lr.height / (list.offsetHeight || lr.height));
    if (e.clientY < lr.top + edge) list.scrollTop -= 8;
    else if (e.clientY > lr.bottom - edge) list.scrollTop += 8;

    clearDropMarks();
    const spot = computeDrop(e.clientY);
    drag.spot = spot && dropAllowed(spot.container) ? spot : null;
    if (drag.spot) drag.spot.mark.classList.add(drag.spot.cls);
  });

  list.addEventListener('pointerup', (e) => { if (drag && e.pointerId === drag.pointerId) endDrag(true); });
  list.addEventListener('pointercancel', (e) => { if (drag && e.pointerId === drag.pointerId) endDrag(false); });

  // ---- Row mouse actions ----
  // Click: booleans flip, objects / arrays / folders expand. Double-click: edit (or rename a
  // folder). Right-click: menu.
  list.addEventListener('click', (e) => {
    const row = e.target.closest?.('.row');
    if (!row || e.detail > 1 || e.target.closest('.grip') || (editing && row.contains(editing.el))) return;
    if (row.dataset.folder) {
      const f = findFolder(lastCtx?.layout.items || [], row.dataset.folder);
      if (f) folderOpen.set(f.folder, !isFolderOpen(f));
      render();
      return;
    }
    const path = row.dataset.path;
    const value = readPath(path);
    if (typeof value === 'boolean') {
      toggle(path);
    } else if (isContainer(value)) {
      if (expanded.has(path)) expanded.delete(path); else expanded.add(path);
      render();
    }
  });

  list.addEventListener('dblclick', (e) => {
    const row = e.target.closest?.('.row');
    if (!row || e.target.closest('.grip') || (editing && row.contains(editing.el))) return;
    if (row.dataset.folder) {
      // The first click toggled it; put that back, then rename
      const f = findFolder(lastCtx?.layout.items || [], row.dataset.folder);
      if (f) folderOpen.set(f.folder, !isFolderOpen(f));
      render();
      startRename(row.dataset.folder);
      return;
    }
    const value = readPath(row.dataset.path);
    // A boolean already flipped on the first click; objects / arrays use "Edit as JSON"
    if (typeof value === 'boolean' || isContainer(value)) return;
    startEdit(row);
  });

  list.addEventListener('contextmenu', (e) => {
    const row = e.target.closest?.('.row');
    if (row) showMenu(row, e.clientX, e.clientY);
  });

  filterEl.addEventListener('input', () => {
    filterText = filterEl.value.trim().toLowerCase();
    render();
  });

  // ---- Open / close ----
  let unsubscribe = null;
  let renderQueued = false;
  let anchor = null; // the toolbar button

  const isOpen = () => panelHost.style.display !== 'none';

  const position = () => {
    const toolbar = window.DesignerToolbar;
    panelHost.dataset.theme = toolbar?.theme || 'dark';
    // Same sizing as the toolbar's right-click menu: cancel the zoom controls' body zoom and
    // the Designer zoom, so the panel is always its normal size
    const bodyZoom = parseFloat(document.body.style.zoom) || 1;
    panelHost.style.zoom = bodyZoom === 1 ? '' : String(1 / bodyZoom);
    panelHost.style.transform = `scale(${toolbar?.baseScale?.() || 1})`;
    const r = anchor?.isConnected ? anchor.getBoundingClientRect() : { left: 8, bottom: 8 };
    const p = panelHost.getBoundingClientRect();
    panelHost.style.left = `${Math.max(0, Math.min(r.left, window.innerWidth - p.width))}px`;
    panelHost.style.top = `${Math.max(0, Math.min(r.bottom + 4, window.innerHeight - p.height))}px`;
  };

  const subscribe = () => {
    unsubscribe?.();
    unsubscribe = null;
    const tree = getTree();
    if (!tree?.subscribe) return;
    // Bindings can update many times a second; redraw at most every 250ms
    unsubscribe = tree.subscribe(() => {
      if (renderQueued) return;
      renderQueued = true;
      setTimeout(() => { renderQueued = false; if (isOpen()) render(); }, 250);
    });
  };

  function open(btn) {
    if (btn) anchor = btn;
    // Last element in <body>, so it paints above the toolbar (both use the max z-index)
    document.body.appendChild(panelHost);
    panelHost.style.display = 'block';
    shortNames = readShort(); // may have been changed in another tab
    render();
    position();
    subscribe();
    window.DesignerToolbar?.update(BUTTON_ID, { active: true });
  }

  function close() {
    endDrag(false);
    hideMenu();
    panelHost.style.display = 'none'; // an open edit is saved by its blur, like clicking away
    unsubscribe?.();
    unsubscribe = null;
    window.DesignerToolbar?.update(BUTTON_ID, { active: false });
  }

  const togglePanel = (btn) => (isOpen() ? close() : open(btn));

  // Click anywhere else (except the toolbar button, which toggles) closes the panel
  const outsideCloser = (e) => {
    if (!isOpen()) return;
    const path = e.composedPath();
    if (path.includes(panelHost) || (anchor && path.includes(anchor))) return;
    close();
  };
  // Esc closes the menu, else cancels an edit, else closes the panel
  const keyCloser = (e) => {
    if (e.key !== 'Escape' || !isOpen()) return;
    e.preventDefault();
    e.stopPropagation();
    if (drag) endDrag(false);
    else if (!menu.hidden) hideMenu();
    else if (editing) editing.cancel();
    else close();
  };
  const resizer = () => { if (isOpen()) position(); };
  window.addEventListener('pointerdown', outsideCloser, true);
  window.addEventListener('keydown', keyCloser, true);
  window.addEventListener('resize', resizer);

  window.__customPropsCleanup = () => {
    close();
    panelHost.remove();
    window.removeEventListener('pointerdown', outsideCloser, true);
    window.removeEventListener('keydown', keyCloser, true);
    window.removeEventListener('resize', resizer);
    delete window.__customPropsCleanup;
    delete window.__designerToolsBridgeReply;
    delete window.DesignerCustomProps;
  };

  // From the console: DesignerCustomProps.read() / .write('a.b', value) / .open() / .close()
  window.DesignerCustomProps = { read, write: writePath, open, close, toggle: togglePanel };

  const cfg = {
    id: BUTTON_ID,
    label: 'Custom ▾',
    title: "Show the current view's custom props (live)",
    onClick: (btn) => togglePanel(btn)
  };
  const init = () => {
    if (window.DesignerToolbar) {
      window.DesignerToolbar.register(cfg);
    } else {
      window.__toolbarQueue = window.__toolbarQueue || [];
      window.__toolbarQueue.push(cfg);
    }
    console.log('[Custom Props] Active.');
  };

  // Register on DOMContentLoaded like the other scripts (when injected before the page has
  // loaded): those listeners run in injection order, so the buttons keep the file order.
  // Registering straight away would put this button first.
  if (document.body) {
    init();
  } else {
    window.addEventListener('DOMContentLoaded', init, { once: true });
  }
})();
