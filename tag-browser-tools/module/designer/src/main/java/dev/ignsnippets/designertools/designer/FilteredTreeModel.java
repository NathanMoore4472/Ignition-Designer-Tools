package dev.ignsnippets.designertools.designer;

import java.util.ArrayList;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Predicate;

import javax.swing.event.TreeModelEvent;
import javax.swing.event.TreeModelListener;
import javax.swing.tree.DefaultTreeModel;
import javax.swing.tree.TreeModel;
import javax.swing.tree.TreeNode;
import javax.swing.tree.TreePath;

/**
 * A view of another tree model that hides the nodes a predicate rejects. Nodes are the real model's own
 * objects, so code that works with the tree's nodes (selection, actions, editing) keeps working.
 *
 * <p>Extends {@link DefaultTreeModel} because some Designer code casts the tree's model to it. Its
 * convenience methods (nodeChanged, nodesWereInserted, ...) fire with the real model's child indices; the
 * fire methods below translate those to this view's indices.
 */
final class FilteredTreeModel extends DefaultTreeModel implements TreeModelListener {

    private final TreeModel real;
    private final Runnable onStructureChanged;
    private Predicate<Object> visible = n -> true;
    private final Map<Object, List<Object>> children = new IdentityHashMap<>();

    FilteredTreeModel(TreeModel real, Runnable onStructureChanged) {
        super(real.getRoot() instanceof TreeNode ? (TreeNode) real.getRoot() : null);
        this.real = real;
        this.onStructureChanged = onStructureChanged;
        real.addTreeModelListener(this);
    }

    TreeModel getRealModel() {
        return real;
    }

    void dispose() {
        real.removeTreeModelListener(this);
        children.clear();
    }

    void setFilter(Predicate<Object> visible) {
        this.visible = visible;
        children.clear();
        Object r = getRoot();
        if (r != null) {
            super.fireTreeStructureChanged(this, new Object[] {r}, null, null);
        }
    }

    // ---- TreeModel ---------------------------------------------------------------------

    @Override
    public Object getRoot() {
        return real.getRoot();
    }

    @Override
    public int getChildCount(Object parent) {
        return kids(parent).size();
    }

    @Override
    public Object getChild(Object parent, int index) {
        List<Object> k = kids(parent);
        return index >= 0 && index < k.size() ? k.get(index) : null;
    }

    @Override
    public int getIndexOfChild(Object parent, Object child) {
        List<Object> k = kids(parent);
        for (int i = 0; i < k.size(); i++) {
            if (k.get(i) == child) {
                return i;
            }
        }
        return -1;
    }

    @Override
    public boolean isLeaf(Object node) {
        return real.isLeaf(node);
    }

    @Override
    public void valueForPathChanged(TreePath path, Object newValue) {
        real.valueForPathChanged(path, newValue);
    }

    private List<Object> kids(Object parent) {
        List<Object> k = children.get(parent);
        if (k == null) {
            k = new ArrayList<>();
            int n = real.getChildCount(parent);
            for (int i = 0; i < n; i++) {
                Object c = real.getChild(parent, i);
                if (c != null && visible.test(c)) {
                    k.add(c);
                }
            }
            children.put(parent, k);
        }
        return k;
    }

    // ---- events from the real model --------------------------------------------------

    @Override
    public void treeNodesChanged(TreeModelEvent e) {
        fireTreeNodesChanged(this, e.getPath(), e.getChildIndices(), e.getChildren());
    }

    @Override
    public void treeNodesInserted(TreeModelEvent e) {
        fireTreeStructureChanged(this, e.getPath(), null, null);
    }

    @Override
    public void treeNodesRemoved(TreeModelEvent e) {
        fireTreeStructureChanged(this, e.getPath(), null, null);
    }

    @Override
    public void treeStructureChanged(TreeModelEvent e) {
        fireTreeStructureChanged(this, e.getPath(), null, null);
    }

    // ---- translated firing (used by the forwarding above and DefaultTreeModel's helpers) ----

    @Override
    protected void fireTreeNodesChanged(Object source, Object[] path, int[] childIndices, Object[] childObjects) {
        if (path == null || path.length == 0) {
            return;
        }
        if (childObjects == null || childObjects.length == 0) {
            super.fireTreeNodesChanged(source, path, childIndices, childObjects);
            return;
        }
        Object parent = path[path.length - 1];
        List<Integer> idx = new ArrayList<>();
        List<Object> objs = new ArrayList<>();
        for (Object c : childObjects) {
            int i = getIndexOfChild(parent, c);
            if (i >= 0) {
                idx.add(i);
                objs.add(c);
            }
        }
        if (!idx.isEmpty()) {
            super.fireTreeNodesChanged(source, path, idx.stream().mapToInt(Integer::intValue).toArray(), objs.toArray());
        }
    }

    @Override
    protected void fireTreeNodesInserted(Object source, Object[] path, int[] childIndices, Object[] children) {
        fireTreeStructureChanged(source, path, null, null);
    }

    @Override
    protected void fireTreeNodesRemoved(Object source, Object[] path, int[] childIndices, Object[] children) {
        fireTreeStructureChanged(source, path, null, null);
    }

    @Override
    protected void fireTreeStructureChanged(Object source, Object[] path, int[] childIndices, Object[] children) {
        this.children.clear();
        Object r = real.getRoot();
        if (r instanceof TreeNode && r != root) {
            root = (TreeNode) r;
        }
        if (path == null || path.length == 0) {
            path = r == null ? null : new Object[] {r};
        }
        if (path != null) {
            super.fireTreeStructureChanged(source, path, null, null);
        }
        onStructureChanged.run();
    }

    @Override
    public void reload(TreeNode node) {
        if (node != null) {
            fireTreeStructureChanged(this, getPathToRoot(node), null, null);
        }
    }

    @Override
    public void nodesChanged(TreeNode node, int[] childIndices) {
        if (node == null || childIndices == null) {
            return;
        }
        Object[] objs = new Object[childIndices.length];
        for (int i = 0; i < childIndices.length; i++) {
            objs[i] = node.getChildAt(childIndices[i]);
        }
        fireTreeNodesChanged(this, getPathToRoot(node), childIndices, objs);
    }
}
