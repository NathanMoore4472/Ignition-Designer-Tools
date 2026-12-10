# Designer tools: script version
# ==============================
# The same Tag Browser tools as the Designer Tools module (../module), for gateways where you can't
# install modules. Works in Ignition 8.1 and later.
#
#   Right-click menu  Copy value > Value / Qualified value   (reads the selected tags, copies the result)
#                     Copy as system.tag.readBlocking(...)   (the selected paths as a script snippet)
#                     Go to UDT definition                   (for UDT instances and their members)
#                     Copy UDT path > UDT type / Definition path   (the UDT of the selected instances)
#                     Go to parent type                      (on a UDT definition that inherits from one)
#                     Go to tag...  Ctrl+Shift+G             (type or paste a path; selects it)
#   Search box        above the Tag Browser: filters the tree by path, words AND-ed, * and ? wildcards
#
# Two ways to use it. Either way it lasts until the Designer closes, and running install() again
# replaces the previous copy rather than adding a second one.
#
#   1. Paste this whole file into Tools > Script Console and run it. It installs itself.
#   2. Add it to the project as a library script named "designer_tools" (Scripting > Project Library),
#      then after opening the Designer run this in the Script Console:
#          designer_tools.install()
#      designer_tools.uninstall() removes everything again.
#      Only the Designer ever runs it; the gateway and clients just see an unused script.
#
# If the Designer Tools module is installed on the gateway, install() does nothing (pass force=True to
# install anyway), so the menu items don't appear twice.

import re

from java.awt import BorderLayout, Insets, Rectangle, Toolkit
from java.awt.datatransfer import DataFlavor, StringSelection
from java.awt.event import InputEvent, KeyAdapter, KeyEvent
from java.lang import Throwable
from java.util import IdentityHashMap
from javax.swing import (AbstractAction, BorderFactory, JButton, JComponent, JLabel, JMenu, JMenuItem,
                         JOptionPane, JPanel, JPopupMenu, JScrollPane, JTextField, KeyStroke, SwingUtilities, Timer,
                         UIManager)
from javax.swing.event import (ChangeListener, DocumentListener, PopupMenuListener, TreeModelEvent,
                               TreeModelListener)
from javax.swing.tree import DefaultTreeModel, TreePath

MODULE_ID = "dev.ignsnippets.designertools"
STATE_KEY = "ign_snippets.designerTools.script"
AGENT_ACTIVE_KEY = "dev.ignsnippets.designertools.agent.active"   # set while the agent version is installed
GOTO_ACTION_KEY = "ign_snippets.designerTools.gotoTag"
TYPES = "_types_"


# ---- install / uninstall -------------------------------------------------------------

def install(force=False):
    """Adds the tools to this Designer. Safe to run again."""
    if not force and _module_installed():
        print "Designer Tools module is installed on this gateway; not installing the script version " \
              "(use install(force=True) to install anyway)."
        return
    if not force and _agent_active():
        print "Designer Tools agent is active in this Designer; not installing the script version "               "(use install(force=True) to install anyway)."
        return
    SwingUtilities.invokeLater(_install)


def uninstall():
    """Removes everything install() added."""
    SwingUtilities.invokeLater(_uninstall)


def _install():
    _uninstall()
    browser = _browser()
    state = {}
    _install_menu(browser, state)
    _install_shortcut(state)
    search = _SearchPanel()
    search.install()
    state["search"] = search
    browser.putClientProperty(STATE_KEY, state)
    print "Designer tools installed: right-click a tag, Ctrl+Shift+G, or the filter box above the Tag Browser."


def _uninstall():
    browser = _browser()
    state = browser.getClientProperty(STATE_KEY)
    if not state:
        return
    for comp in state.get("items", []):
        parent = comp.getParent()
        if parent is not None:
            parent.remove(comp)
    popup = state.get("popup")
    if popup is not None:
        popup.removePopupMenuListener(state["popupListener"])
    root = _root_pane()
    if root is not None:
        root.getInputMap(JComponent.WHEN_IN_FOCUSED_WINDOW).remove(_goto_keystroke())
        root.getActionMap().remove(GOTO_ACTION_KEY)
    search = state.get("search")
    if search is not None:
        search.uninstall()
    browser.putClientProperty(STATE_KEY, None)


# ---- public helpers (usable from the Script Console) -----------------------------------

def goto_tag(path):
    """Shows the Tag Browser and selects a tag, e.g. goto_tag("[default]Area1/Motor/Speed")."""
    from com.inductiveautomation.ignition.common.tags.paths.parser import TagPathParser
    path = (path or "").strip().strip("\"'")
    if not path:
        return
    tag_path = TagPathParser.parse(path)
    ctx = _context()
    browser = ctx.getTagBrowser()
    state = browser.getClientProperty(STATE_KEY)
    if state and state.get("search") is not None:
        state["search"].reveal(tag_path.toStringFull())   # clear the filter if it would hide the tag
    ctx.getDockingManager().showFrame(browser.getKey())
    browser.selectNodeAtPath(tag_path)


def selected_nodes():
    """Tree nodes selected in whichever Tag Browser tab (Tags / UDT Definitions) is showing."""
    tabbed = _browser().getTabbedPanel()
    for panel in (tabbed.getTagPanel(), tabbed.getUdtPanel()):
        selection = panel.getTree().getSelectionPaths()
        if panel.isShowing() and selection:
            nodes = [p.getLastPathComponent() for p in selection]
            return [n for n in nodes if hasattr(n, "getTagPath") and n.getTagPath() is not None]
    return []


def selected_paths():
    """Full paths (strings) of the selected tags."""
    return [n.getTagPath().toStringFull() for n in selected_nodes()]


# ---- right-click menu ----------------------------------------------------------------

def copy_values(qualified=False):
    """Reads the selected tags and copies their values (or [value, quality, timestamp]), one per line."""
    paths = selected_paths()
    if not paths:
        return

    def work():
        try:
            qvs = system.tag.readBlocking(paths)
            if qualified:
                lines = [_format_qualified(qv) for qv in qvs]
            else:
                lines = [_format_value(qv.value) for qv in qvs]
            _set_clipboard(u"\n".join(lines))
        except (Exception, Throwable), e:
            message = "Couldn't read the selected tags:\n%s" % e
            SwingUtilities.invokeLater(lambda: _error("Copy value", message))

    system.util.invokeAsynchronous(work)


def copy_read_blocking():
    paths = selected_paths()
    if paths:
        body = ",\n    ".join('"%s"' % p for p in paths)
        _set_clipboard("system.tag.readBlocking([\n    %s\n])" % body)


def goto_udt_definition():
    nodes = selected_nodes()
    target = _udt_target(nodes[0]) if nodes else None
    if target is None:
        _error("Go to UDT definition", "The selected tag isn't a UDT instance or a member of one.")
        return
    instance_path, type_id, member = target
    if not type_id:
        type_id = system.tag.readBlocking([instance_path.toStringFull() + ".typeId"])[0].value
    if not type_id:
        _error("Go to UDT definition", "Couldn't find the UDT type of %s" % instance_path)
        return
    path = "[%s]%s/%s" % (instance_path.getSource(), TYPES, "/".join([unicode(type_id)] + member))
    try:
        goto_tag(path)
    except (Exception, Throwable), e:
        _error("Go to UDT definition", "Couldn't go to %s\n%s" % (path, e))


def copy_udt_paths(definition_path):
    """Copies the UDT of each selected UDT instance (or tag inside one), one line each: its type id
    ("Motors/Pump"), or with definition_path the definition's full path ("[default]_types_/Motors/Pump")."""
    targets = [t for t in (_udt_target(n) for n in selected_nodes()) if t is not None]
    if not targets:
        _error("Copy UDT path", "The selected tags aren't UDT instances or members of one.")
        return
    unknown = [i for i, t in enumerate(targets) if not t[1]]
    type_ids = [t[1] or None for t in targets]
    if unknown:
        values = system.tag.readBlocking([targets[i][0].toStringFull() + ".typeId" for i in unknown])
        for i, qv in zip(unknown, values):
            if qv.value:
                type_ids[i] = unicode(qv.value)
    lines, missing = [], []
    for (instance_path, _, _), type_id in zip(targets, type_ids):
        if not type_id:
            missing.append(instance_path.toStringFull())
        elif definition_path:
            lines.append(u"[%s]%s/%s" % (instance_path.getSource(), TYPES, type_id))
        else:
            lines.append(unicode(type_id))
    if lines:
        _set_clipboard(u"\n".join(lines))
    if missing:
        _error("Copy UDT path", "Couldn't find the UDT type of:\n" + "\n".join(missing))


def _parent_type_path(definition_path, parent_type_id):
    """"[provider]_types_/Folder/Parent" for a definition in that provider."""
    return u"[%s]%s/%s" % (definition_path.getSource(), TYPES, parent_type_id)


def _update_parent_type_item(item, nodes, state):
    """Shows "Go to parent type" only for a single selected UDT definition. Its parent is its typeId: from the
    browse info, or read in the background while the menu is open."""
    from com.inductiveautomation.ignition.common.tags.config.types import TagObjectType
    state["parentRequest"] = request = state.get("parentRequest", 0) + 1
    state["parentPath"] = None
    node = nodes[0] if len(nodes) == 1 else None
    info = node.getInfo() if node is not None and hasattr(node, "getInfo") else None
    if info is None or info.getObjectType() != TagObjectType.UdtType or node.getTagPath() is None:
        item.setVisible(False)
        return
    definition = node.getTagPath()
    item.setVisible(True)

    def show(parent_type_id):
        if not parent_type_id:
            state["parentPath"] = None
            item.setText("No parent type")
            item.setEnabled(False)
        else:
            state["parentPath"] = _parent_type_path(definition, parent_type_id)
            item.setText(u"Go to parent type  [%s]" % parent_type_id)
            item.setEnabled(True)

    if info.getSubTypeId():
        show(info.getSubTypeId())
        return
    item.setText("Go to parent type (checking...)")
    item.setEnabled(False)

    def work():
        try:
            value = system.tag.readBlocking([definition.toStringFull() + ".typeId"])[0].value
        except (Exception, Throwable):
            value = None
        def done():
            if state.get("parentRequest") == request:
                show(unicode(value) if value else None)
        SwingUtilities.invokeLater(done)

    system.util.invokeAsynchronous(work)


def _goto_parent_type(state):
    path = state.get("parentPath")
    if path:
        try:
            goto_tag(path)
        except (Exception, Throwable), e:
            _error("Go to parent type", "Couldn't go to %s\n%s" % (path, e))


def prompt_goto_tag():
    guess = _clipboard_text() or ""
    if not guess.strip().startswith("["):
        guess = ""
    path = JOptionPane.showInputDialog(_context().getFrame(), "Tag path:", "Go to tag",
                                       JOptionPane.PLAIN_MESSAGE, None, None, guess.strip())
    if path:
        try:
            goto_tag(path)
        except (Exception, Throwable), e:
            _error("Go to tag", "Couldn't go to %s\n%s" % (path, e))


def _udt_target(node):
    """(instance TagPath, typeId or None, [member path parts]) for the instance a node is in, else None."""
    from com.inductiveautomation.ignition.common.tags.config.types import TagObjectType
    member = []
    n = node
    while n is not None and hasattr(n, "getName"):
        info = n.getInfo() if hasattr(n, "getInfo") else None
        if info is not None and info.getObjectType() == TagObjectType.UdtInstance and n.getTagPath() is not None:
            return n.getTagPath(), info.getSubTypeId(), member
        member.insert(0, n.getName())
        n = n.getParent()
    return None


class _PopupListener(PopupMenuListener):
    def __init__(self, on_show):
        self.on_show = on_show

    def popupMenuWillBecomeVisible(self, e):
        self.on_show()

    def popupMenuWillBecomeInvisible(self, e):
        pass

    def popupMenuCanceled(self, e):
        pass


def _install_menu(browser, state):
    copy_menu = JMenu("Copy value")
    copy_menu.add(_item("Value", lambda: copy_values(False)))
    copy_menu.add(_item("Qualified value  [value, quality, timestamp]", lambda: copy_values(True)))
    udt_item = _item("Go to UDT definition", goto_udt_definition)
    udt_copy_menu = JMenu("Copy UDT path")
    udt_copy_menu.add(_item("UDT type  [Folder/Type]", lambda: copy_udt_paths(False)))
    udt_copy_menu.add(_item("Definition path  [[provider]_types_/Folder/Type]", lambda: copy_udt_paths(True)))
    parent_item = _item("Go to parent type", lambda: _goto_parent_type(state))
    parent_item.setVisible(False)
    goto_item = _item("Go to tag...", prompt_goto_tag)
    goto_item.setAccelerator(_goto_keystroke())
    items = [copy_menu, _item("Copy as system.tag.readBlocking(...)", copy_read_blocking), udt_item,
             udt_copy_menu, parent_item, goto_item, JPopupMenu.Separator()]
    for i, comp in enumerate(items):
        browser.addTagPopupMenuComponent(comp, i)
    state["items"] = items

    def update():
        nodes = selected_nodes()
        copy_menu.setEnabled(len(nodes) > 0)
        udt_item.setEnabled(len(nodes) == 1 and _udt_target(nodes[0]) is not None)
        udt_copy_menu.setEnabled(any(_udt_target(n) is not None for n in nodes))
        _update_parent_type_item(parent_item, nodes, state)

    popup = items[0].getParent()
    if isinstance(popup, JPopupMenu):
        listener = _PopupListener(update)
        popup.addPopupMenuListener(listener)
        state["popup"] = popup
        state["popupListener"] = listener


class _GotoAction(AbstractAction):
    def actionPerformed(self, e):
        prompt_goto_tag()


def _install_shortcut(state):
    root = _root_pane()
    if root is not None:
        root.getInputMap(JComponent.WHEN_IN_FOCUSED_WINDOW).put(_goto_keystroke(), GOTO_ACTION_KEY)
        root.getActionMap().put(GOTO_ACTION_KEY, _GotoAction())


# ---- value formatting ----------------------------------------------------------------

def _format_qualified(qv):
    if qv is None:
        return "None"
    return u"[%s, %s, %s]" % (_inline(qv.value), qv.quality, qv.timestamp)


def _format_value(v):
    """Datasets become tab-separated text with a header row (pastes into Excel); arrays become [a, b]."""
    from com.inductiveautomation.ignition.common import Dataset
    if isinstance(v, Dataset):
        lines = [u"\t".join(v.getColumnNames())]
        for r in range(v.getRowCount()):
            cells = []
            for c in range(v.getColumnCount()):
                cell = v.getValueAt(r, c)
                cells.append(u"" if cell is None else _inline(cell).replace(u"\t", u" ").replace(u"\n", u" "))
            lines.append(u"\t".join(cells))
        return u"\n".join(lines)
    return _inline(v)


def _inline(v):
    if v is None:
        return u"None"
    if isinstance(v, bool):
        return u"True" if v else u"False"
    if isinstance(v, basestring):
        return v
    if isinstance(v, (list, tuple)) or type(v).__name__ == "array":
        return u"[" + u", ".join(_inline(x) for x in v) + u"]"
    return unicode(v)


# ---- search box: filters the Tag Browser tree in place --------------------------------

MAX_AUTO_EXPAND = 400          # don't auto-expand more folders than this (each unloaded folder is a browse)
MAX_MATCHES_TO_EXPAND = 1000   # above this many shallowest matches, filter but don't auto-expand


def _matcher(query):
    """Space-separated words must all match; * and ? are wildcards; case-insensitive, anywhere in the path."""
    parts = []
    for word in query.split():
        if "*" in word or "?" in word:
            rx = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in word)
            parts.append(re.compile(rx, re.IGNORECASE).search)
        else:
            parts.append(lambda s, w=word.lower(): w in s.lower())
    return lambda s: all(p(s) for p in parts)


def _strip_provider(full):
    return re.sub(r"^\[[^\]]*\]", "", unicode(full)).lstrip("/")


def _clean_pasted_path(text):
    """First non-blank line, without quotes, the [provider] of a full tag path, or a _types_/ prefix
    (paths in the filter are relative to the provider, or to the UDT definitions)."""
    for line in (text or u"").splitlines():
        s = line.strip().strip("\"',").strip()
        if s:
            s = _strip_provider(s)
            if s.lower().startswith(TYPES + "/"):
                s = s[len(TYPES) + 1:]
            return s
    return u""


class _FilteredTreeModel(DefaultTreeModel, TreeModelListener):
    """A view of the tree's real model that hides nodes the filter rejects. Nodes are the real model's own
    objects, so selection, actions and editing keep working. Extends DefaultTreeModel because some
    Designer code casts the tree's model to it; its helpers fire with real child indices, translated here."""

    def __init__(self, real, on_structure_changed):
        DefaultTreeModel.__init__(self, real.getRoot())
        self.real = real
        self.on_structure_changed = on_structure_changed
        self.visible = lambda node: True
        self.kids_cache = IdentityHashMap()
        real.addTreeModelListener(self)

    def dispose(self):
        self.real.removeTreeModelListener(self)
        self.kids_cache.clear()

    def set_filter(self, visible):
        self.visible = visible
        self.kids_cache.clear()
        root = self.real.getRoot()
        if root is not None:
            self.super__fireTreeStructureChanged(self, [root], None, None)

    def _kids(self, parent):
        kids = self.kids_cache.get(parent)
        if kids is None:
            kids = []
            for i in range(self.real.getChildCount(parent)):
                child = self.real.getChild(parent, i)
                if child is not None and self.visible(child):
                    kids.append(child)
            self.kids_cache.put(parent, kids)
        return kids

    def _index(self, parent, child):
        for i, k in enumerate(self._kids(parent)):
            if k is child:
                return i
        return -1

    # TreeModel
    def getRoot(self):
        return self.real.getRoot()

    def getChildCount(self, parent):
        return len(self._kids(parent))

    def getChild(self, parent, index):
        kids = self._kids(parent)
        return kids[index] if 0 <= index < len(kids) else None

    def getIndexOfChild(self, parent, child):
        return self._index(parent, child)

    def isLeaf(self, node):
        return self.real.isLeaf(node)

    def valueForPathChanged(self, path, value):
        self.real.valueForPathChanged(path, value)

    # events from the real model
    def treeNodesChanged(self, e):
        self.fireTreeNodesChanged(self, e.getPath(), e.getChildIndices(), e.getChildren())

    def treeNodesInserted(self, e):
        self.fireTreeStructureChanged(self, e.getPath(), None, None)

    def treeNodesRemoved(self, e):
        self.fireTreeStructureChanged(self, e.getPath(), None, None)

    def treeStructureChanged(self, e):
        self.fireTreeStructureChanged(self, e.getPath(), None, None)

    # translated firing (also used by DefaultTreeModel's nodeChanged, nodesWereInserted, ...)
    def fireTreeNodesChanged(self, source, path, indices, children):
        if not path:
            return
        if not children:
            self.super__fireTreeNodesChanged(source, path, indices, children)
            return
        parent = path[len(path) - 1]
        idx, objs = [], []
        for c in children:
            i = self._index(parent, c)
            if i >= 0:
                idx.append(i)
                objs.append(c)
        if idx:
            self.super__fireTreeNodesChanged(source, path, idx, objs)

    def fireTreeNodesInserted(self, source, path, indices, children):
        self.fireTreeStructureChanged(source, path, None, None)

    def fireTreeNodesRemoved(self, source, path, indices, children):
        self.fireTreeStructureChanged(source, path, None, None)

    def fireTreeStructureChanged(self, source, path, indices, children):
        self.kids_cache.clear()
        if not path:
            root = self.real.getRoot()
            path = [root] if root is not None else None
        if path:
            self.super__fireTreeStructureChanged(source, path, None, None)
        self.on_structure_changed()

    def reload(self, node=None):
        node = node or self.real.getRoot()
        if node is not None:
            self.fireTreeStructureChanged(self, self.getPathToRoot(node), None, None)

    def nodesChanged(self, node, indices):
        if node is None or indices is None:
            return
        self.fireTreeNodesChanged(self, self.getPathToRoot(node), indices, [node.getChildAt(i) for i in indices])


class _TreeFilter(object):
    """Filters one Tag Browser tree (Tags or UDT Definitions): hides everything that isn't a match, a folder
    leading to a match, or inside a matching folder, and expands the folders leading to matches."""

    def __init__(self, panel, types_tree, on_root_changed):
        self.panel = panel
        self.tree = panel.getTree()
        self.types_tree = types_tree
        self.on_root_changed = on_root_changed
        self.model = None
        self.real_model = None
        self.row_model = None
        self.expanded_before = []
        self.matches = set()
        self.ancestors = set()
        self.top_matches = 0
        self.expand_scheduled = False
        self.last_root = None

    def is_active(self):
        return self.model is not None

    def apply(self, relative_matches, opens_itself=lambda name: False):
        """opens_itself is tested with a shallowest match's own name: when it matches, that node is opened one
        level too, so searching "240098" shows the 240098 folder's children (collapsed)."""
        matches = set(rel.lower() for rel in relative_matches)
        # Expand down to the shallowest matches: a match inside a matching folder (e.g. the tags in
        # "CC24/240098" when searching "240098") is shown but doesn't open its folders. A shallowest match whose
        # own name matches is opened one level, so its children show, collapsed; with "240098/" the children
        # are the shallowest matches and stay closed. "ancestors" is the set of paths to expand (and always show).
        ancestors, top = set(), 0
        for rel in matches:
            parts = rel.split("/")
            prefixes = ["/".join(parts[:i]) for i in range(1, len(parts))]
            if any(p in matches for p in prefixes):
                continue
            top += 1
            ancestors.update(prefixes)
            if opens_itself(parts[-1]):
                ancestors.add(rel)   # the search names this node itself: open it, so its children show
        self.matches, self.ancestors, self.top_matches = matches, ancestors, top
        if self.model is None:
            self._wrap()
        self.model.set_filter(self._visible_node)
        if self.tree.getModel() is not self.model:
            return
        self._notify_row_model()
        if self.top_matches <= MAX_MATCHES_TO_EXPAND:
            self._expand_toward_matches()

    def clear(self):
        if self.model is None:
            return
        still_ours = self.tree.getModel() is self.model
        # The filtered view's nodes are the real ones, so the selection's paths are valid in the real model.
        selected = (self.tree.getSelectionPaths() if still_ours else None) or []
        lead = self.tree.getLeadSelectionPath() if still_ours else None
        self.model.dispose()
        if isinstance(self.row_model, TreeModelListener):
            self.model.removeTreeModelListener(self.row_model)
            self.real_model.addTreeModelListener(self.row_model)
        if still_ours:
            self.tree.setModel(self.real_model)
            for p in self.expanded_before:
                self.tree.expandPath(p)
            if selected:
                for p in selected:
                    if p.getParentPath() is not None:
                        self.tree.expandPath(p.getParentPath())
                self.tree.setSelectionPaths(selected)
        self.model = None
        self.real_model = None
        self.matches, self.ancestors = set(), set()
        self._notify_row_model()
        if selected:
            target = lead or selected[0]
            # after the tree and value columns have laid out the full tree again
            SwingUtilities.invokeLater(lambda: self._scroll_to_center(target))

    def _scroll_to_center(self, path):
        """Scrolls so the row is in the middle of the visible area (or as near as the ends of the tree allow)."""
        if self.model is not None:
            return   # filtered again before this ran
        # lay the tree out at its new size first, so the scroll isn't limited to the filtered tree's height
        scroll = SwingUtilities.getAncestorOfClass(JScrollPane, self.tree)
        if scroll is not None:
            scroll.validate()
        row = self.tree.getPathBounds(path)
        if row is None:
            return
        visible = self.tree.getVisibleRect()
        y = row.y - max(0, (visible.height - row.height) // 2)
        self.tree.scrollRectToVisible(Rectangle(visible.x, max(0, y), visible.width, visible.height))

    def is_visible_path(self, full_path):
        if self.model is None:
            return True
        rel = self._relative(full_path)
        return rel is None or self._visible_relative(rel)

    def select_first_match(self):
        for row in range(self.tree.getRowCount()):
            path = self.tree.getPathForRow(row)
            rel = self._relative_of(path.getLastPathComponent())
            if rel is not None and rel in self.matches:
                self.tree.setSelectionPath(path)
                self.tree.scrollPathToVisible(path)
                return

    # visibility
    def _visible_node(self, node):
        if hasattr(node, "getTagPath"):
            path = node.getTagPath()
            if path is None or path.getProperty() is not None:
                return True   # loading/error placeholders, property and value nodes under a shown tag
        rel = self._relative_of(node)
        return rel is None or self._visible_relative(rel)

    def _visible_relative(self, rel):
        if not rel or rel in self.matches or rel in self.ancestors:
            return True
        parts = rel.split("/")
        for i in range(len(parts) - 1, 0, -1):
            if "/".join(parts[:i]) in self.matches:
                return True   # inside a matching folder
        return False

    def _relative_of(self, node):
        if not hasattr(node, "getTagPath"):
            return None
        path = node.getTagPath()
        return None if path is None else self._relative(path.toStringFull())

    def _relative(self, full):
        s = _strip_provider(full).lower()
        if self.types_tree:
            if s == TYPES:
                return ""
            if s.startswith(TYPES + "/"):
                return s[len(TYPES) + 1:]
        elif s == TYPES or s.startswith(TYPES + "/"):
            return "/hidden"   # never a real relative path: the _types_ folder in the Tags tree never matches
        return s

    # wrapping the tree's model
    def _wrap(self):
        self.real_model = self.tree.getModel()
        self.expanded_before = []
        root = self.real_model.getRoot()
        if root is not None:
            expanded = self.tree.getExpandedDescendants(TreePath(root))
            while expanded is not None and expanded.hasMoreElements():
                self.expanded_before.append(expanded.nextElement())
        self.model = _FilteredTreeModel(self.real_model, self._schedule_expand)
        # The value columns follow the tree's rows and listen to its model: move them to the view, before
        # the tree's own listener, so they rebuild after the tree has updated.
        self.row_model = self.panel.getTableModel()
        if isinstance(self.row_model, TreeModelListener):
            self.real_model.removeTreeModelListener(self.row_model)
            self.model.addTreeModelListener(self.row_model)
        self.tree.setModel(self.model)

    def _notify_row_model(self):
        model = self.tree.getModel()
        if isinstance(self.row_model, TreeModelListener) and model.getRoot() is not None:
            self.row_model.treeStructureChanged(TreeModelEvent(model, TreePath(model.getRoot())))

    # expanding toward matches
    def _schedule_expand(self):
        if self.expand_scheduled or self.model is None:
            return
        self.expand_scheduled = True

        def run():
            self.expand_scheduled = False
            if self.model is None or self.tree.getModel() is not self.model:
                return
            root = self.model.getRoot()
            if root is not None and root is not self.last_root:
                self.last_root = root
                self.on_root_changed()   # provider switched or tree reset: search again
                return
            if self.top_matches <= MAX_MATCHES_TO_EXPAND:
                self._expand_toward_matches()

        SwingUtilities.invokeLater(run)

    def _expand_toward_matches(self):
        root = self.model.getRoot()
        if root is None:
            return
        self.last_root = root
        # Each expansion makes the value columns rebuild at once; pause that and rebuild once at the end.
        paused = [l for l in self.tree.getTreeExpansionListeners() if l is self.row_model]
        for l in paused:
            self.tree.removeTreeExpansionListener(l)
        try:
            expanded = 0
            root_path = TreePath(root)
            if not self.tree.isExpanded(root_path):
                self.tree.expandPath(root_path)
            queue = [root_path]
            while queue and expanded < MAX_AUTO_EXPAND:
                path = queue.pop(0)
                node = path.getLastPathComponent()
                for child in list(self.model._kids(node)):
                    rel = self._relative_of(child)
                    if rel is None or (rel and rel not in self.ancestors) or self.model.isLeaf(child):
                        continue
                    child_path = path.pathByAddingChild(child)
                    if not self.tree.isExpanded(child_path):
                        if hasattr(child, "maybeBrowseAsync"):
                            child.maybeBrowseAsync()
                        self.tree.expandPath(child_path)
                        expanded += 1
                    queue.append(child_path)
        finally:
            for l in paused:
                self.tree.addTreeExpansionListener(l)
            self._notify_row_model()


class _FieldListener(DocumentListener):
    def __init__(self, on_change):
        self.on_change = on_change

    def insertUpdate(self, e):
        self.on_change()

    def removeUpdate(self, e):
        self.on_change()

    def changedUpdate(self, e):
        self.on_change()


class _TabListener(ChangeListener):
    def __init__(self, on_change):
        self.on_change = on_change

    def stateChanged(self, e):
        self.on_change()


class _FieldKeys(KeyAdapter):
    def __init__(self, panel):
        self.panel = panel

    def keyPressed(self, e):
        if e.getKeyCode() == KeyEvent.VK_ESCAPE:
            self.panel.field.setText("")
            e.consume()
        elif e.getKeyCode() in (KeyEvent.VK_DOWN, KeyEvent.VK_ENTER):
            self.panel.debounce.stop()
            self.panel.search()
            self.panel.active_filter().select_first_match()
            if e.getKeyCode() == KeyEvent.VK_DOWN:
                self.panel.active_tree().requestFocusInWindow()
            e.consume()


class _SearchPanel(object):
    """Search box above the Tag Browser's tabs that filters the showing tree (Tags or UDT Definitions)."""

    def __init__(self):
        self.tabbed = _browser().getTabbedPanel()
        self.index = {}        # "provider" or "provider/_types_" -> [relative path]
        self.indexing = set()
        self.field = JTextField()
        self.status = JLabel()
        self.refresh = JButton(unichr(0x21bb), actionPerformed=self._on_refresh)
        self.paste = JButton("Paste", actionPerformed=lambda e: self.paste_filter())
        self.clear = JButton(unichr(0xd7), actionPerformed=lambda e: self.clear_filter())
        self.bar = JPanel(BorderLayout(4, 0))
        self.wrapper = JPanel(BorderLayout())
        self.debounce = Timer(250, lambda e: self.search())
        self.debounce.setRepeats(False)
        self.tab_listener = _TabListener(self.debounce.restart)
        self.tags_filter = _TreeFilter(self.tabbed.getTagPanel(), False, self.debounce.restart)
        self.types_filter = _TreeFilter(self.tabbed.getUdtPanel(), True, self.debounce.restart)
        self.parent = None
        self.constraints = None
        self.position = 0

    def install(self):
        self.parent = self.tabbed.getParent()
        if self.parent is None:
            return
        layout = self.parent.getLayout()
        self.constraints = layout.getConstraints(self.tabbed) if isinstance(layout, BorderLayout) else None
        self.position = list(self.parent.getComponents()).index(self.tabbed)

        self.field.putClientProperty("JTextField.placeholderText", "Filter tags by path  (Motor  Area1/*Speed  ...)")
        self.field.setToolTipText("<html>Filters the Tag Browser by path. Words must all match, anywhere in the path.<br>"
                                  "<code>*</code> = any characters, <code>?</code> = one character.<br>"
                                  "Enter selects the first match, Esc clears.</html>")
        self.field.getDocument().addDocumentListener(_FieldListener(self._text_changed))
        self.field.addKeyListener(_FieldKeys(self))
        self.refresh.setToolTipText("Re-read the provider's tag paths")
        self.paste.setToolTipText("Filter by the path on the clipboard (a full tag path's [provider] is dropped)")
        self.clear.setToolTipText("Clear the filter (Esc)")
        self.clear.setEnabled(False)
        for b in (self.paste, self.clear, self.refresh):
            b.setMargin(Insets(0, 4, 0, 4))
            b.setFocusable(False)
        self.status.setForeground(UIManager.getColor("Label.disabledForeground"))
        buttons = JPanel(BorderLayout(2, 0))
        buttons.setOpaque(False)
        buttons.add(self.paste, BorderLayout.WEST)
        buttons.add(self.clear, BorderLayout.EAST)
        east = JPanel(BorderLayout(4, 0))
        east.setOpaque(False)
        east.add(buttons, BorderLayout.WEST)
        east.add(self.status, BorderLayout.CENTER)
        east.add(self.refresh, BorderLayout.EAST)
        self.bar.add(self.field, BorderLayout.CENTER)
        self.bar.add(east, BorderLayout.EAST)
        self.bar.setBorder(BorderFactory.createEmptyBorder(2, 2, 2, 2))
        self.tabbed.getTabs().addChangeListener(self.tab_listener)

        self.parent.remove(self.tabbed)
        self.wrapper.add(self.bar, BorderLayout.NORTH)
        self.wrapper.add(self.tabbed, BorderLayout.CENTER)
        if self.constraints is not None:
            self.parent.add(self.wrapper, self.constraints)
        else:
            self.parent.add(self.wrapper, self.position)
        self.parent.revalidate()
        self.parent.repaint()

    def uninstall(self):
        self.debounce.stop()
        if self.parent is None:
            return
        self.tabbed.getTabs().removeChangeListener(self.tab_listener)
        self.tags_filter.clear()
        self.types_filter.clear()
        current = self.tabbed.getParent()
        if current is not None:
            current.remove(self.tabbed)
        self.parent.remove(self.wrapper)
        if self.constraints is not None:
            self.parent.add(self.tabbed, self.constraints)
        else:
            self.parent.add(self.tabbed, min(self.position, self.parent.getComponentCount()))
        self.parent.revalidate()
        self.parent.repaint()

    def reveal(self, full_path):
        """Clears the filter if it would hide this tag (full path), so it can be selected."""
        f = self.types_filter if _strip_provider(full_path).lower().startswith(TYPES) else self.tags_filter
        if f.is_active() and not f.is_visible_path(full_path):
            self.debounce.stop()
            self.field.setText("")
            self.debounce.stop()
            self.tags_filter.clear()
            self.types_filter.clear()
            self.status.setText("")

    def _text_changed(self):
        self.clear.setEnabled(len(self.field.getText()) > 0)
        self.debounce.restart()

    def paste_filter(self):
        """Puts the clipboard's text in the filter box and filters at once."""
        query = _clean_pasted_path(_clipboard_text())
        if query:
            self.field.setText(query)
            self.field.requestFocusInWindow()
            self.debounce.stop()
            self.search()

    def clear_filter(self):
        self.field.setText("")
        self.debounce.stop()
        self.search()
        self.field.requestFocusInWindow()

    def types_tab_showing(self):
        return self.tabbed.getUdtPanel().isShowing()

    def active_filter(self):
        return self.types_filter if self.types_tab_showing() else self.tags_filter

    def active_tree(self):
        return (self.tabbed.getUdtPanel() if self.types_tab_showing() else self.tabbed.getTagPanel()).getTree()

    # -- searching

    def search(self):
        query = self.field.getText().strip()
        if not query:
            self.tags_filter.clear()
            self.types_filter.clear()
            self.status.setText("")
            self.status.setToolTipText(None)
            return
        provider, types = self._scope()
        if not provider:
            self.status.setText("No provider")
            return
        key = provider + ("/" + TYPES if types else "")
        entries = self.index.get(key)
        if entries is None:
            self.status.setText("Indexing...")
            if key not in self.indexing:
                self.indexing.add(key)
                system.util.invokeAsynchronous(lambda: self._build_index(key, provider, types))
            return

        match = _matcher(query)
        matches = [rel for rel in entries if match(rel)]
        self.status.setText("%d match%s" % (len(matches), "" if len(matches) == 1 else "es"))
        self.status.setToolTipText("%d paths indexed" % len(entries))
        active = self.active_filter()
        other = self.types_filter if active is self.tags_filter else self.tags_filter
        other.clear()
        active.apply(matches, match)

    def _build_index(self, key, provider, types):
        """Runs off the Swing thread: browses the provider (or its UDT definitions) recursively."""
        try:
            root = "[%s]%s" % (provider, TYPES if types else "")
            entries = []
            for r in system.tag.browse(root, {"recursive": True}).getResults():
                rel = _strip_provider(r["fullPath"])
                if types:
                    if not rel.startswith(TYPES + "/"):
                        continue
                    rel = rel[len(TYPES) + 1:]
                elif rel == TYPES or rel.startswith(TYPES + "/"):
                    continue
                entries.append(rel)
            error = None
        except (Exception, Throwable), e:
            entries, error = None, e

        def done():
            self.indexing.discard(key)
            if error is not None:
                self.status.setText("Browse failed")
                self.status.setToolTipText(unicode(error))
                return
            self.index[key] = entries
            provider_now, types_now = self._scope()
            if provider_now + ("/" + TYPES if types_now else "") == key:
                self.search()

        SwingUtilities.invokeLater(done)

    def _on_refresh(self, event):
        provider, types = self._scope()
        if provider:
            self.index.pop(provider + ("/" + TYPES if types else ""), None)
        self.search()

    def _scope(self):
        """(provider name, whether the UDT Definitions tab is showing)."""
        provider = None
        try:
            provider = _browser().getToolbar().selectedProvider()
        except (Exception, Throwable):
            pass
        if not provider:
            try:
                provider = self.tabbed.getTagPanel().getTree().getProviderProps().getName()
            except (Exception, Throwable):
                provider = _context().getDefaultTagProviderName()
        return provider, self.types_tab_showing()


# ---- small helpers -------------------------------------------------------------------

def _context():
    from com.inductiveautomation.ignition.designer import IgnitionDesigner
    return IgnitionDesigner.getFrame().getContext()


def _browser():
    return _context().getTagBrowser()


def _module_installed():
    try:
        return _context().getModule(MODULE_ID) is not None
    except (Exception, Throwable):
        return False


def _agent_active():
    from java.lang import System
    return System.getProperties().get(AGENT_ACTIVE_KEY) is not None


def _root_pane():
    frame = _context().getFrame()
    return frame.getRootPane() if hasattr(frame, "getRootPane") else None


def _goto_keystroke():
    return KeyStroke.getKeyStroke(KeyEvent.VK_G, InputEvent.CTRL_DOWN_MASK | InputEvent.SHIFT_DOWN_MASK)


def _item(label, on_click):
    return JMenuItem(label, actionPerformed=lambda e: on_click())


def _error(title, message):
    JOptionPane.showMessageDialog(_context().getFrame(), message, title, JOptionPane.ERROR_MESSAGE)


def _clipboard_text():
    try:
        return Toolkit.getDefaultToolkit().getSystemClipboard().getData(DataFlavor.stringFlavor)
    except (Exception, Throwable):
        return None


def _set_clipboard(text):
    Toolkit.getDefaultToolkit().getSystemClipboard().setContents(StringSelection(text), None)


# Pasted into the Script Console: install now. As a project library script: wait for install().
if not __name__.endswith("designer_tools"):
    install()
