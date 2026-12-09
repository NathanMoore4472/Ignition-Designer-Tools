package dev.ignsnippets.designertools.designer;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Deque;
import java.util.Enumeration;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

import javax.swing.JTree;
import javax.swing.SwingUtilities;
import javax.swing.event.TreeExpansionListener;
import javax.swing.event.TreeModelEvent;
import javax.swing.event.TreeModelListener;
import javax.swing.tree.TreeModel;
import javax.swing.tree.TreePath;

import com.inductiveautomation.ignition.client.tags.tree.node.BrowseTreeNode;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.designer.tags.frame.TreeTablePanel;

/**
 * Filters one Tag Browser tree (Tags or UDT Definitions) in place: hides everything that isn't a match, a
 * folder leading to a match, or inside a matching folder, and expands the folders leading to matches.
 *
 * <p>Paths are compared relative to the provider (or to {@code _types_} for the UDT Definitions tree),
 * case-insensitively, as in the search index.
 */
final class TagTreeFilter {

    /** Don't auto-expand more folders than this (each unloaded folder is a browse). */
    private static final int MAX_AUTO_EXPAND = 400;
    /** Above this many matches, filter but don't auto-expand. */
    private static final int MAX_MATCHES_TO_EXPAND = 1000; // shallowest matches (see apply)
    private static final String TYPES = "_types_";

    private final TreeTablePanel panel;
    private final JTree tree;
    private final boolean typesTree;

    private FilteredTreeModel model;
    private TreeModel realModel;
    private Object rowModel;
    private List<TreePath> expandedBefore = Collections.emptyList();

    private Set<String> matches = Collections.emptySet();
    private Set<String> ancestors = Collections.emptySet();
    /** Matches with no matching folder above them; auto-expand is skipped when there are too many. */
    private int topMatches;
    private boolean expandScheduled;
    private Runnable onRootChanged = () -> { };

    TagTreeFilter(TreeTablePanel panel, boolean typesTree) {
        this.panel = panel;
        this.tree = panel.getTree();
        this.typesTree = typesTree;
    }

    boolean isActive() {
        return model != null;
    }

    void setOnRootChanged(Runnable onRootChanged) {
        this.onRootChanged = onRootChanged;
    }

    /** Shows only these paths (relative, any case), their folders and their contents. */
    void apply(Collection<String> relativeMatches) {
        apply(relativeMatches, name -> false);
    }

    /**
     * @param opensItself tested with a shallowest match's own name (last path part): when it matches, that
     *     node is opened one level too, so searching "240098" shows the 240098 folder's children (collapsed)
     */
    void apply(Collection<String> relativeMatches, java.util.function.Predicate<String> opensItself) {
        Set<String> m = new HashSet<>();
        for (String rel : relativeMatches) {
            m.add(rel.toLowerCase(Locale.ROOT));
        }
        // Expand down to the shallowest matches: a match inside a matching folder (e.g. the tags in
        // "CC24/240098" when searching "240098") is shown but doesn't open its folders. A shallowest match whose
        // own name matches is opened one level, so its children show, collapsed; with "240098/" the children
        // are the shallowest matches and stay closed. "a" is the set of paths to expand (and always show).
        Set<String> a = new HashSet<>();
        int top = 0;
        for (String rel : m) {
            if (insideMatch(rel, m)) {
                continue;
            }
            top++;
            if (opensItself.test(rel.substring(rel.lastIndexOf('/') + 1))) {
                a.add(rel); // the search names this node itself: open it, so its children show
            }
            String lower = rel;
            int slash = lower.lastIndexOf('/');
            while (slash > 0) {
                lower = lower.substring(0, slash);
                if (!a.add(lower)) {
                    break;
                }
                slash = lower.lastIndexOf('/');
            }
        }
        matches = m;
        ancestors = a;
        topMatches = top;

        if (model == null) {
            wrap();
        }
        model.setFilter(this::isVisibleNode);
        if (tree.getModel() != model) {
            return;
        }
        notifyRowModel();
        if (topMatches <= MAX_MATCHES_TO_EXPAND) {
            expandTowardMatches();
        }
    }

    /** Whether a folder above this path is itself a match. */
    private static boolean insideMatch(String rel, Set<String> matches) {
        int slash = rel.lastIndexOf('/');
        while (slash > 0) {
            rel = rel.substring(0, slash);
            if (matches.contains(rel)) {
                return true;
            }
            slash = rel.lastIndexOf('/');
        }
        return false;
    }

    /** Removes the filter and puts back the folders that were expanded before filtering. */
    void clear() {
        if (model == null) {
            return;
        }
        boolean stillOurs = tree.getModel() == model;
        // The filtered view's nodes are the real ones, so the selection's paths are valid in the real model.
        TreePath[] selected = stillOurs ? tree.getSelectionPaths() : null;
        TreePath lead = stillOurs ? tree.getLeadSelectionPath() : null;
        model.dispose();
        if (rowModel instanceof TreeModelListener) {
            model.removeTreeModelListener((TreeModelListener) rowModel);
            realModel.addTreeModelListener((TreeModelListener) rowModel);
        }
        if (stillOurs) {
            tree.setModel(realModel);
            for (TreePath p : expandedBefore) {
                tree.expandPath(p);
            }
            if (selected != null && selected.length > 0) {
                for (TreePath p : selected) {
                    if (p.getParentPath() != null) {
                        tree.expandPath(p.getParentPath());
                    }
                }
                tree.setSelectionPaths(selected);
            }
        }
        model = null;
        realModel = null;
        matches = Collections.emptySet();
        ancestors = Collections.emptySet();
        notifyRowModel();
        if (selected != null && selected.length > 0) {
            TreePath target = lead != null ? lead : selected[0];
            // After the tree and value columns have laid out the full tree again.
            SwingUtilities.invokeLater(() -> scrollToCenter(target));
        }
    }

    /** Scrolls so the row is in the middle of the visible area (or as near as the ends of the tree allow). */
    private void scrollToCenter(TreePath path) {
        if (model != null) {
            return; // filtered again before this ran
        }
        // Lay the tree out at its new size first, so the scroll isn't limited to the filtered tree's height.
        java.awt.Container scroll = SwingUtilities.getAncestorOfClass(javax.swing.JScrollPane.class, tree);
        if (scroll != null) {
            scroll.validate();
        }
        java.awt.Rectangle row = tree.getPathBounds(path);
        if (row == null) {
            return;
        }
        java.awt.Rectangle visible = tree.getVisibleRect();
        int y = row.y - Math.max(0, (visible.height - row.height) / 2);
        tree.scrollRectToVisible(new java.awt.Rectangle(visible.x, Math.max(0, y), visible.width, visible.height));
    }


    /** Whether a tag path (full, e.g. "[default]A/B") would be shown under the current filter. */
    boolean isVisiblePath(String fullPath) {
        if (model == null) {
            return true;
        }
        String rel = relative(fullPath);
        return rel == null || isVisibleRelative(rel);
    }

    /** Selects the first matching node, if one is loaded. */
    void selectFirstMatch() {
        for (int row = 0; row < tree.getRowCount(); row++) {
            TreePath p = tree.getPathForRow(row);
            String rel = relativeOf(p.getLastPathComponent());
            if (rel != null && matches.contains(rel)) {
                tree.setSelectionPath(p);
                tree.scrollPathToVisible(p);
                return;
            }
        }
    }

    // ---- visibility -------------------------------------------------------------------

    private boolean isVisibleNode(Object node) {
        if (node instanceof BrowseTreeNode) {
            TagPath path = ((BrowseTreeNode) node).getTagPath();
            if (path == null || path.getProperty() != null) {
                return true; // loading/error placeholders, property and value nodes under a shown tag
            }
        }
        String rel = relativeOf(node);
        return rel == null || isVisibleRelative(rel);
    }

    private boolean isVisibleRelative(String rel) {
        if (rel.isEmpty() || matches.contains(rel) || ancestors.contains(rel)) {
            return true;
        }
        int slash = rel.lastIndexOf('/');
        while (slash > 0) {
            rel = rel.substring(0, slash);
            if (matches.contains(rel)) {
                return true; // inside a matching folder
            }
            slash = rel.lastIndexOf('/');
        }
        return false;
    }

    /** Lower-case path relative to the provider (or _types_), "" for the root, null if not a tag node. */
    private String relativeOf(Object node) {
        if (!(node instanceof BrowseTreeNode)) {
            return null;
        }
        TagPath p = ((BrowseTreeNode) node).getTagPath();
        return p == null ? null : relative(p.toStringFull());
    }

    private String relative(String full) {
        String s = full.replaceFirst("^\\[[^\\]]*\\]", "");
        while (s.startsWith("/")) {
            s = s.substring(1);
        }
        s = s.toLowerCase(Locale.ROOT);
        if (typesTree) {
            if (s.equals(TYPES)) {
                return "";
            }
            if (s.startsWith(TYPES + "/")) {
                return s.substring(TYPES.length() + 1);
            }
        } else if (s.equals(TYPES) || s.startsWith(TYPES + "/")) {
            return "/hidden"; // never a real relative path: the _types_ folder in the Tags tree never matches
        }
        return s;
    }

    // ---- wrapping the tree's model ------------------------------------------------------

    private void wrap() {
        realModel = tree.getModel();
        expandedBefore = new ArrayList<>();
        Object root = realModel.getRoot();
        if (root != null) {
            Enumeration<TreePath> e = tree.getExpandedDescendants(new TreePath(root));
            if (e != null) {
                while (e.hasMoreElements()) {
                    expandedBefore.add(e.nextElement());
                }
            }
        }
        model = new FilteredTreeModel(realModel, this::scheduleExpand);
        // The value columns follow the tree's rows and listen to its model: move them to the view,
        // before the tree's own listener, so they rebuild after the tree has updated.
        rowModel = panel.getTableModel();
        if (rowModel instanceof TreeModelListener) {
            realModel.removeTreeModelListener((TreeModelListener) rowModel);
            model.addTreeModelListener((TreeModelListener) rowModel);
        }
        tree.setModel(model);
    }

    private void notifyRowModel() {
        if (rowModel instanceof TreeModelListener && tree.getModel().getRoot() != null) {
            ((TreeModelListener) rowModel).treeStructureChanged(
                new TreeModelEvent(tree.getModel(), new TreePath(tree.getModel().getRoot())));
        }
    }

    // ---- expanding toward matches ------------------------------------------------------

    private void scheduleExpand() {
        if (expandScheduled || model == null) {
            return;
        }
        expandScheduled = true;
        SwingUtilities.invokeLater(() -> {
            expandScheduled = false;
            if (model == null || tree.getModel() != model) {
                return;
            }
            Object root = model.getRoot();
            if (root != null && root != lastRoot) {
                lastRoot = root;
                onRootChanged.run(); // provider switched or tree reset: search again
                return;
            }
            if (topMatches <= MAX_MATCHES_TO_EXPAND) {
                expandTowardMatches();
            }
        });
    }

    private Object lastRoot;

    private void expandTowardMatches() {
        Object root = model.getRoot();
        if (root == null) {
            return;
        }
        lastRoot = root;
        // Each expansion makes the value columns rebuild at once; pause that and rebuild once at the end.
        List<TreeExpansionListener> paused = new ArrayList<>();
        for (TreeExpansionListener l : tree.getTreeExpansionListeners()) {
            if (l == rowModel) {
                paused.add(l);
                tree.removeTreeExpansionListener(l);
            }
        }
        try {
            int expanded = 0;
            Deque<TreePath> queue = new ArrayDeque<>();
            TreePath rootPath = new TreePath(root);
            if (!tree.isExpanded(rootPath)) {
                tree.expandPath(rootPath);
            }
            queue.add(rootPath);
            while (!queue.isEmpty() && expanded < MAX_AUTO_EXPAND) {
                TreePath path = queue.poll();
                Object node = path.getLastPathComponent();
                int n = model.getChildCount(node);
                for (int i = 0; i < n; i++) {
                    Object child = model.getChild(node, i);
                    String rel = relativeOf(child);
                    if (rel == null || (!rel.isEmpty() && !ancestors.contains(rel)) || model.isLeaf(child)) {
                        continue;
                    }
                    TreePath childPath = path.pathByAddingChild(child);
                    if (!tree.isExpanded(childPath)) {
                        if (child instanceof BrowseTreeNode) {
                            ((BrowseTreeNode) child).maybeBrowseAsync();
                        }
                        tree.expandPath(childPath);
                        expanded++;
                    }
                    queue.add(childPath);
                }
            }
        } finally {
            for (TreeExpansionListener l : paused) {
                tree.addTreeExpansionListener(l);
            }
            notifyRowModel();
        }
    }
}
