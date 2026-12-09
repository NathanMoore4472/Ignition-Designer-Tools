package dev.ignsnippets.designertools.designer;

import java.awt.Component;
import java.awt.Container;
import java.awt.Frame;
import java.awt.Toolkit;
import java.awt.datatransfer.DataFlavor;
import java.awt.datatransfer.StringSelection;
import java.awt.event.ActionEvent;
import java.awt.event.InputEvent;
import java.awt.event.KeyEvent;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.stream.Collectors;

import javax.swing.AbstractAction;
import javax.swing.JComponent;
import javax.swing.JMenu;
import javax.swing.JMenuItem;
import javax.swing.JOptionPane;
import javax.swing.JPopupMenu;
import javax.swing.JRootPane;
import javax.swing.JTree;
import javax.swing.KeyStroke;
import javax.swing.RootPaneContainer;
import javax.swing.SwingUtilities;
import javax.swing.Timer;
import javax.swing.event.PopupMenuEvent;
import javax.swing.event.PopupMenuListener;
import javax.swing.tree.TreePath;

import com.inductiveautomation.ignition.client.tags.tree.node.BrowseTreeNode;
import com.inductiveautomation.ignition.common.model.values.QualifiedValue;
import com.inductiveautomation.ignition.common.tags.browsing.NodeBrowseInfo;
import com.inductiveautomation.ignition.common.tags.config.types.TagObjectType;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.paths.parser.TagPathParser;
import com.inductiveautomation.ignition.designer.model.DesignerContext;
import com.inductiveautomation.ignition.designer.tags.frame.TagBrowserFrame;
import com.inductiveautomation.ignition.designer.tags.frame.TagTabbedPanel;
import com.inductiveautomation.ignition.designer.tags.frame.TreeTablePanel;

/**
 * Adds to the Tag Browser:
 * <ul>
 *   <li>Right-click: Copy value (as system.tag.readBlocking would return it)</li>
 *   <li>Right-click: Go to UDT definition (for UDT instances and their members)</li>
 *   <li>Right-click: Copy as system.tag.readBlocking(...) and Go to tag... (also Ctrl+Shift+G)</li>
 *   <li>A search box above the tree that filters it by path (see {@link TagSearchPanel})</li>
 * </ul>
 * All methods run on the Swing thread.
 */
public class TagBrowserTools {

    private static final String GOTO_ACTION_KEY = "dev.ignsnippets.designertools.gotoTag";
    private static final KeyStroke GOTO_KEYSTROKE =
        KeyStroke.getKeyStroke(KeyEvent.VK_G, InputEvent.CTRL_DOWN_MASK | InputEvent.SHIFT_DOWN_MASK);

    private final DesignerContext context;
    private final List<Component> addedMenuItems = new ArrayList<>();
    private JMenu copyValueMenu;
    private JMenuItem udtDefinitionItem;
    private JPopupMenu popup;
    private final PopupMenuListener popupListener = new PopupMenuListener() {
        @Override
        public void popupMenuWillBecomeVisible(PopupMenuEvent e) {
            updateMenuState();
        }

        @Override
        public void popupMenuWillBecomeInvisible(PopupMenuEvent e) {
        }

        @Override
        public void popupMenuCanceled(PopupMenuEvent e) {
        }
    };
    private TagSearchPanel searchPanel;
    private Timer waitTimer;

    public TagBrowserTools(DesignerContext context) {
        this.context = context;
    }

    // ---- install / uninstall --------------------------------------------------------

    public void install() {
        if (context.getTagBrowser() == null || context.getTagBrowser().getTabbedPanel() == null) {
            // The tag browser is created after module startup on some versions: wait for it.
            waitTimer = new Timer(500, e -> {
                if (context.getTagBrowser() != null && context.getTagBrowser().getTabbedPanel() != null) {
                    waitTimer.stop();
                    waitTimer = null;
                    install();
                }
            });
            waitTimer.start();
            return;
        }

        TagBrowserFrame browser = context.getTagBrowser();

        copyValueMenu = new JMenu("Copy value");
        copyValueMenu.add(menuItem("Value", () -> copyValues(false)));
        copyValueMenu.add(menuItem("Qualified value  [value, quality, timestamp]", () -> copyValues(true)));
        udtDefinitionItem = menuItem("Go to UDT definition", this::gotoUdtDefinition);
        JMenuItem gotoItem = menuItem("Go to tag...", this::promptGotoTag);
        gotoItem.setAccelerator(GOTO_KEYSTROKE);

        addedMenuItems.add(copyValueMenu);
        addedMenuItems.add(menuItem("Copy as system.tag.readBlocking(...)", this::copyReadBlocking));
        addedMenuItems.add(udtDefinitionItem);
        addedMenuItems.add(gotoItem);
        addedMenuItems.add(new JPopupMenu.Separator());
        for (int i = 0; i < addedMenuItems.size(); i++) {
            browser.addTagPopupMenuComponent(addedMenuItems.get(i), i);
        }
        Container parent = addedMenuItems.get(0).getParent();
        if (parent instanceof JPopupMenu) {
            popup = (JPopupMenu) parent;
            popup.addPopupMenuListener(popupListener);
        }

        JRootPane root = rootPane();
        if (root != null) {
            root.getInputMap(JComponent.WHEN_IN_FOCUSED_WINDOW).put(GOTO_KEYSTROKE, GOTO_ACTION_KEY);
            root.getActionMap().put(GOTO_ACTION_KEY, new AbstractAction() {
                @Override
                public void actionPerformed(ActionEvent e) {
                    promptGotoTag();
                }
            });
        }

        searchPanel = new TagSearchPanel(context);
        searchPanel.install();
    }

    public void uninstall() {
        if (waitTimer != null) {
            waitTimer.stop();
            waitTimer = null;
        }
        if (popup != null) {
            popup.removePopupMenuListener(popupListener);
            popup = null;
        }
        for (Component c : addedMenuItems) {
            if (c.getParent() != null) {
                c.getParent().remove(c);
            }
        }
        addedMenuItems.clear();

        JRootPane root = rootPane();
        if (root != null) {
            root.getInputMap(JComponent.WHEN_IN_FOCUSED_WINDOW).remove(GOTO_KEYSTROKE);
            root.getActionMap().remove(GOTO_ACTION_KEY);
        }

        if (searchPanel != null) {
            searchPanel.uninstall();
            searchPanel = null;
        }
    }

    // ---- public API (used by TagSearchPanel and other tools in this module) ---------------

    /** Shows the Tag Browser and selects a tag, e.g. "[default]Area1/Motor/Speed". */
    public void gotoTag(String path) throws Exception {
        String clean = path == null ? "" : path.trim().replaceAll("^[\"']|[\"']$", "");
        if (clean.isEmpty()) {
            return;
        }
        TagPath tagPath = TagPathParser.parse(clean);
        if (searchPanel != null) {
            searchPanel.reveal(tagPath.toStringFull());
        }
        TagBrowserFrame browser = context.getTagBrowser();
        context.getDockingManager().showFrame(browser.getKey());
        browser.selectNodeAtPath(tagPath);
    }

    /** Tree nodes selected in whichever Tag Browser tab (Tags / UDT Definitions) is showing. */
    public List<BrowseTreeNode> selectedNodes() {
        TagTabbedPanel tabbed = context.getTagBrowser().getTabbedPanel();
        for (TreeTablePanel panel : new TreeTablePanel[] {tabbed.getTagPanel(), tabbed.getUdtPanel()}) {
            JTree tree = panel.getTree();
            TreePath[] selection = tree.getSelectionPaths();
            if (panel.isShowing() && selection != null && selection.length > 0) {
                List<BrowseTreeNode> out = new ArrayList<>();
                for (TreePath p : selection) {
                    Object node = p.getLastPathComponent();
                    if (node instanceof BrowseTreeNode && ((BrowseTreeNode) node).getTagPath() != null) {
                        out.add((BrowseTreeNode) node);
                    }
                }
                return out;
            }
        }
        return Collections.emptyList();
    }

    public List<TagPath> selectedTagPaths() {
        return selectedNodes().stream().map(BrowseTreeNode::getTagPath).collect(Collectors.toList());
    }

    // ---- right-click menu ------------------------------------------------------------

    private void updateMenuState() {
        List<BrowseTreeNode> nodes = selectedNodes();
        if (copyValueMenu != null) {
            copyValueMenu.setEnabled(!nodes.isEmpty());
        }
        if (udtDefinitionItem != null) {
            udtDefinitionItem.setEnabled(nodes.size() == 1 && UdtDefinitionTarget.find(nodes.get(0)) != null);
        }
    }

    /** Reads the selected tags and copies their values, one per line in selection order. */
    private void copyValues(boolean qualified) {
        List<TagPath> paths = selectedTagPaths();
        if (paths.isEmpty()) {
            return;
        }
        context.getTagManager().readAsync(paths).whenComplete((values, error) -> SwingUtilities.invokeLater(() -> {
            if (error != null) {
                showError("Copy value", "Couldn't read the selected tags:\n" + error.getMessage());
                return;
            }
            List<String> lines = new ArrayList<>();
            for (QualifiedValue qv : values) {
                lines.add(qualified ? ValueFormat.qualified(qv) : ValueFormat.value(qv == null ? null : qv.getValue()));
            }
            setClipboard(String.join("\n", lines));
        }));
    }

    private void copyReadBlocking() {
        List<String> paths = selectedTagPaths().stream()
            .map(p -> "\"" + p.toStringFull() + "\"")
            .collect(Collectors.toList());
        if (paths.isEmpty()) {
            return;
        }
        setClipboard("system.tag.readBlocking([\n    " + String.join(",\n    ", paths) + "\n])");
    }

    private void gotoUdtDefinition() {
        List<BrowseTreeNode> nodes = selectedNodes();
        UdtDefinitionTarget target = nodes.isEmpty() ? null : UdtDefinitionTarget.find(nodes.get(0));
        if (target == null) {
            showError("Go to UDT definition", "The selected tag isn't a UDT instance or a member of one.");
            return;
        }
        if (target.typeId != null && !target.typeId.isBlank()) {
            gotoDefinition(target, target.typeId);
            return;
        }
        // typeId not in the browse info: read the instance's typeId property instead.
        try {
            TagPath typeIdPath = TagPathParser.parse(target.instancePath.toStringFull() + ".typeId");
            context.getTagManager().readAsync(List.of(typeIdPath)).whenComplete((values, error) ->
                SwingUtilities.invokeLater(() -> {
                    Object typeId = error == null && !values.isEmpty() && values.get(0) != null
                        ? values.get(0).getValue() : null;
                    if (typeId == null || typeId.toString().isBlank()) {
                        showError("Go to UDT definition", "Couldn't find the UDT type of " + target.instancePath);
                    } else {
                        gotoDefinition(target, typeId.toString());
                    }
                }));
        } catch (Exception e) {
            showError("Go to UDT definition", e.getMessage());
        }
    }

    private void gotoDefinition(UdtDefinitionTarget target, String typeId) {
        String path = target.definitionPath(typeId);
        try {
            gotoTag(path);
        } catch (Exception e) {
            showError("Go to UDT definition", "Couldn't go to " + path + "\n" + e.getMessage());
        }
    }

    private void promptGotoTag() {
        String guess = clipboardText();
        if (guess == null || !guess.trim().startsWith("[")) {
            guess = "";
        }
        Object input = JOptionPane.showInputDialog(context.getFrame(), "Tag path:", "Go to tag",
            JOptionPane.PLAIN_MESSAGE, null, null, guess.trim());
        if (input == null || input.toString().isBlank()) {
            return;
        }
        try {
            gotoTag(input.toString());
        } catch (Exception e) {
            showError("Go to tag", "Couldn't go to " + input + "\n" + e.getMessage());
        }
    }

    // ---- helpers ------------------------------------------------------------------

    /** The UDT instance a node belongs to (itself or its nearest ancestor), and the member path inside it. */
    static final class UdtDefinitionTarget {
        final TagPath instancePath;
        final String typeId;
        final List<String> memberPath;

        private UdtDefinitionTarget(TagPath instancePath, String typeId, List<String> memberPath) {
            this.instancePath = instancePath;
            this.typeId = typeId;
            this.memberPath = memberPath;
        }

        static UdtDefinitionTarget find(BrowseTreeNode node) {
            List<String> member = new ArrayList<>();
            BrowseTreeNode n = node;
            while (n != null) {
                NodeBrowseInfo info = n.getInfo();
                if (info != null && info.getObjectType() == TagObjectType.UdtInstance && n.getTagPath() != null) {
                    return new UdtDefinitionTarget(n.getTagPath(), info.getSubTypeId(), member);
                }
                member.add(0, n.getName());
                n = n.getParent();
            }
            return null;
        }

        String definitionPath(String typeId) {
            StringBuilder sb = new StringBuilder("[").append(instancePath.getSource()).append("]_types_/").append(typeId);
            for (String m : memberPath) {
                sb.append('/').append(m);
            }
            return sb.toString();
        }
    }

    private void showError(String title, String message) {
        JOptionPane.showMessageDialog(context.getFrame(), message, title, JOptionPane.ERROR_MESSAGE);
    }

    private static JMenuItem menuItem(String label, Runnable onClick) {
        JMenuItem item = new JMenuItem(label);
        item.addActionListener(e -> onClick.run());
        return item;
    }

    private JRootPane rootPane() {
        Frame frame = context.getFrame();
        return frame instanceof RootPaneContainer ? ((RootPaneContainer) frame).getRootPane() : null;
    }

    private static String clipboardText() {
        try {
            return (String) Toolkit.getDefaultToolkit().getSystemClipboard().getData(DataFlavor.stringFlavor);
        } catch (Exception e) {
            return null;
        }
    }

    static void setClipboard(String text) {
        Toolkit.getDefaultToolkit().getSystemClipboard().setContents(new StringSelection(text), null);
    }
}
