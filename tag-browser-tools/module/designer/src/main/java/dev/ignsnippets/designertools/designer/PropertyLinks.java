package dev.ignsnippets.designertools.designer;

import java.awt.AWTEvent;
import java.awt.Component;
import java.awt.Container;
import java.awt.Insets;
import java.awt.Toolkit;
import java.awt.Window;
import java.awt.event.AWTEventListener;
import java.awt.event.ContainerEvent;
import java.awt.event.HierarchyEvent;
import java.awt.event.HierarchyListener;
import java.beans.PropertyChangeListener;
import java.lang.reflect.Field;
import java.util.Collections;
import java.util.Locale;
import java.util.Set;
import java.util.WeakHashMap;
import java.util.function.Consumer;
import java.util.regex.Pattern;

import javax.swing.AbstractButton;
import javax.swing.Icon;
import javax.swing.JButton;
import javax.swing.JComponent;
import javax.swing.JPanel;
import javax.swing.SwingUtilities;

import com.inductiveautomation.ignition.client.jsonedit.DocumentNode;
import com.inductiveautomation.ignition.client.jsonedit.ValueEditor;
import com.inductiveautomation.ignition.designer.model.DesignerContext;

/**
 * Adds link buttons to property rows in the Property Editor (and any other JSON editor in the Designer), where
 * Perspective puts its "go to view" button:
 *
 * <ul>
 *   <li>"Show in Tag Browser", with the Designer's tag icon, when the value is a tag path: a qualified
 *       {@code [provider]path}, or a plain path under a key mentioning "tagPath" (the project's default provider
 *       is used then).</li>
 *   <li>Perspective's own "go to view" button on every row, not only on the props whose schema says they hold a
 *       view path (an Embedded View's {@code path}). It shows itself only when the value names a view in the
 *       project, so a view path in a view parameter, a custom prop or a popup's params gets one too.</li>
 * </ul>
 *
 * <p>Each button hides itself while the value doesn't qualify. Rows are found as they are created, by watching
 * for components added to a {@link ValueEditor}. Perspective clears a row's helper panel whenever the row's
 * schema is set, so the buttons are put back afterwards.
 */
final class PropertyLinks {

    private static final String BUTTON_KEY = "dev.ignsnippets.designertools.tagLink";
    private static final String VIEW_BUTTON_KEY = "dev.ignsnippets.designertools.viewLink";
    private static final String PERSPECTIVE_ID = "com.inductiveautomation.perspective";
    private static final String GO_TO_VIEW_CLASS =
        "com.inductiveautomation.perspective.designer.workspace.propertyeditor.GoToViewPath";
    /**
     * "[provider]path": a provider name without spaces, then the path, which doesn't start with a space (so
     * "[INFO] text" doesn't count). "[default]" alone, the provider's root, counts too.
     */
    private static final Pattern QUALIFIED = Pattern.compile("^\\[[A-Za-z0-9_\\-]+\\](?!\\s)[^\\r\\n]*$");
    /** An unqualified path for a "...tagPath" key: no brackets, braces, quotes or line breaks. */
    private static final Pattern PLAIN = Pattern.compile("^[^\\[\\]{}\"'\\r\\n]+$");
    private static final int MAX_LENGTH = 500;

    private final DesignerContext context;
    private final Consumer<String> gotoTag;
    /** Rows that have our button, so uninstall can take it out again. */
    private final Set<ValueEditor> decorated = Collections.newSetFromMap(new WeakHashMap<>());
    /** Rows waiting for an ensure() on the next event-queue turn (coalesces bursts of container events). */
    private final Set<ValueEditor> pending = Collections.newSetFromMap(new WeakHashMap<>());
    private final AWTEventListener containerListener = this::onContainerEvent;
    private boolean installed;

    private static Field nodeField;
    private static Field helperPanelField;
    private static Icon icon;

    PropertyLinks(DesignerContext context, Consumer<String> gotoTag) {
        this.context = context;
        this.gotoTag = gotoTag;
    }

    void install() {
        if (installed) {
            return;
        }
        try {
            nodeField = field("node");
            helperPanelField = field("schemaHelperComponents");
        } catch (ReflectiveOperationException | RuntimeException e) {
            // A Designer whose property editor is built differently: leave it alone.
            return;
        }
        installed = true;
        Toolkit.getDefaultToolkit().addAWTEventListener(containerListener, AWTEvent.CONTAINER_EVENT_MASK);
        for (Window w : Window.getWindows()) {
            scan(w);
        }
    }

    void uninstall() {
        if (!installed) {
            return;
        }
        installed = false;
        Toolkit.getDefaultToolkit().removeAWTEventListener(containerListener);
        pending.clear();
        for (ValueEditor editor : decorated.toArray(new ValueEditor[0])) {
            JPanel panel = helperPanel(editor);
            if (panel == null) {
                continue;
            }
            for (Component c : panel.getComponents()) {
                if (c instanceof JComponent && (((JComponent) c).getClientProperty(BUTTON_KEY) != null
                    || ((JComponent) c).getClientProperty(VIEW_BUTTON_KEY) != null)) {
                    panel.remove(c);
                }
            }
            panel.revalidate();
            panel.repaint();
        }
        decorated.clear();
        goToViewConstructor = null;
        workspace = null;
    }

    // ---- finding rows ----------------------------------------------------------------

    private void onContainerEvent(AWTEvent event) {
        if (!installed || !(event instanceof ContainerEvent)) {
            return;
        }
        Container container = ((ContainerEvent) event).getContainer();
        if (container instanceof ValueEditor) {
            // A row being built (its helper panel and fields going in).
            schedule((ValueEditor) container);
        } else if (container != null && container.getParent() instanceof ValueEditor
            && event.getID() == ContainerEvent.COMPONENT_REMOVED) {
            // The helper panel was cleared (Perspective does this when it sets the schema): put ours back.
            schedule((ValueEditor) container.getParent());
        }
    }

    private void schedule(ValueEditor editor) {
        if (pending.add(editor)) {
            SwingUtilities.invokeLater(() -> {
                pending.remove(editor);
                if (installed) {
                    ensure(editor);
                }
            });
        }
    }

    private void scan(Component c) {
        if (c instanceof ValueEditor) {
            ensure((ValueEditor) c);
        } else if (c instanceof Container) {
            for (Component child : ((Container) c).getComponents()) {
                scan(child);
            }
        }
    }

    /** Gives the row our buttons, if it doesn't have them (once its helper panel exists). */
    private void ensure(ValueEditor editor) {
        JPanel panel = helperPanel(editor);
        DocumentNode node = node(editor);
        if (panel == null || node == null) {
            return;
        }
        boolean changed = false;
        if (findButton(panel) == null) {
            // The same constraints Perspective uses for its "go to view" button (MigLayout).
            panel.add(createButton(node), "pad 0 -6 0 0, hidemode 3");
            changed = true;
        }
        if (!hasViewButton(panel)) {
            JButton view = createViewButton(node);
            if (view != null) {
                panel.add(view, "pad 0 -6 0 0, hidemode 3");
                changed = true;
            }
        }
        if (changed) {
            decorated.add(editor);
            panel.revalidate();
            panel.repaint();
        }
    }

    // ---- the view button ---------------------------------------------------------------

    private java.lang.reflect.Constructor<?> goToViewConstructor;
    private Object workspace;
    private boolean viewButtonUnavailable;

    /**
     * Perspective's own GoToViewPath button for this row: it shows itself only when the value is the path of a
     * view in the project, and opens that view. Null when Perspective isn't in this Designer.
     */
    private JButton createViewButton(DocumentNode node) {
        if (viewButtonUnavailable) {
            return null;
        }
        try {
            if (goToViewConstructor == null || workspace == null) {
                Object hook = context.getModule(PERSPECTIVE_ID);
                if (hook == null) {
                    return null; // not loaded yet, or no Perspective: try again for later rows
                }
                Object ws = hook.getClass().getMethod("getWorkspace").invoke(hook);
                if (ws == null) {
                    return null;
                }
                Class<?> c = Class.forName(GO_TO_VIEW_CLASS, true, hook.getClass().getClassLoader());
                goToViewConstructor = c.getConstructor(findParamType(c, ws), DocumentNode.class);
                workspace = ws;
            }
            JButton button = (JButton) goToViewConstructor.newInstance(workspace, node);
            button.putClientProperty(VIEW_BUTTON_KEY, Boolean.TRUE);
            return button;
        } catch (ReflectiveOperationException | RuntimeException | LinkageError e) {
            // A Perspective version without this button: stop trying.
            viewButtonUnavailable = true;
            return null;
        }
    }

    /** The GoToViewPath constructor's workspace parameter type (ViewWorkspace), matched against the instance. */
    private static Class<?> findParamType(Class<?> goToView, Object ws) throws NoSuchMethodException {
        for (java.lang.reflect.Constructor<?> c : goToView.getConstructors()) {
            Class<?>[] p = c.getParameterTypes();
            if (p.length == 2 && p[0].isInstance(ws) && p[1] == DocumentNode.class) {
                return p[0];
            }
        }
        throw new NoSuchMethodException("GoToViewPath(ViewWorkspace, DocumentNode)");
    }

    /** Whether the panel has a go-to-view button already: ours, or Perspective's for a view-path prop. */
    private static boolean hasViewButton(Container panel) {
        for (Component c : panel.getComponents()) {
            if (c.getClass().getName().equals(GO_TO_VIEW_CLASS)) {
                return true;
            }
        }
        return false;
    }

    // ---- the button ------------------------------------------------------------------

    private JButton createButton(DocumentNode node) {
        JButton button = newToolbarButton(icon(), "Show in Tag Browser");
        button.putClientProperty(BUTTON_KEY, Boolean.TRUE);
        button.setMargin(new Insets(5, 4, 5, 4));

        Runnable update = () -> {
            String path = tagPathFor(node.getKeyAsString(), node.getValue(), defaultProvider());
            button.setVisible(path != null);
            button.setToolTipText(path == null ? null : "Show " + path + " in the Tag Browser");
        };
        PropertyChangeListener valueListener = e -> SwingUtilities.invokeLater(update);
        // Follow the value only while the button is on screen, so a discarded row doesn't stay referenced.
        button.addHierarchyListener(new HierarchyListener() {
            private boolean listening;

            @Override
            public void hierarchyChanged(HierarchyEvent e) {
                if ((e.getChangeFlags() & HierarchyEvent.DISPLAYABILITY_CHANGED) == 0) {
                    return;
                }
                if (button.isDisplayable() && !listening) {
                    node.addPropertyChangeListener(valueListener);
                    listening = true;
                    update.run();
                } else if (!button.isDisplayable() && listening) {
                    node.removePropertyChangeListener(valueListener);
                    listening = false;
                }
            }
        });
        button.addActionListener(e -> {
            String path = tagPathFor(node.getKeyAsString(), node.getValue(), defaultProvider());
            if (path != null) {
                gotoTag.accept(path);
            }
        });
        update.run();
        return button;
    }

    /** The Designer's flat toolbar button, as Perspective uses; a plain flat button if it isn't there. */
    private static JButton newToolbarButton(Icon icon, String tooltip) {
        try {
            Class<?> c = Class.forName("com.inductiveautomation.ignition.client.util.gui.JideToolbarButton",
                true, ValueEditor.class.getClassLoader());
            return (JButton) c.getConstructor(Icon.class, String.class).newInstance(icon, tooltip);
        } catch (ReflectiveOperationException | RuntimeException | LinkageError e) {
            JButton b = new JButton(icon);
            b.setToolTipText(tooltip);
            b.setBorderPainted(false);
            b.setContentAreaFilled(false);
            b.setFocusable(false);
            return b;
        }
    }

    private static Icon icon() {
        if (icon == null) {
            try {
                Class<?> icons = Class.forName("com.inductiveautomation.ignition.client.icons.VectorIcons",
                    true, ValueEditor.class.getClassLoader());
                Object vector = icons.getMethod("get", String.class).invoke(null, "tag");
                icon = (Icon) vector.getClass().getMethod("scaleToSize", int.class).invoke(vector, 14);
            } catch (ReflectiveOperationException | RuntimeException | LinkageError e) {
                icon = null;
            }
        }
        return icon;
    }

    private static JButton findButton(Container panel) {
        for (Component c : panel.getComponents()) {
            if (c instanceof AbstractButton && ((JComponent) c).getClientProperty(BUTTON_KEY) != null) {
                return (JButton) c;
            }
        }
        return null;
    }

    private String defaultProvider() {
        try {
            return context.getDefaultTagProviderName();
        } catch (RuntimeException | LinkageError e) {
            return null;
        }
    }

    // ---- detection ---------------------------------------------------------------------

    /**
     * The tag path a property's value names, or null. "[provider]path" counts whatever the key is; a plain
     * "Folder/Tag" counts when the key mentions "tagPath", and is qualified with the default provider.
     */
    static String tagPathFor(String key, Object value, String defaultProvider) {
        if (!(value instanceof String)) {
            return null;
        }
        String s = ((String) value).trim();
        if (s.isEmpty() || s.length() > MAX_LENGTH) {
            return null;
        }
        if (QUALIFIED.matcher(s).matches()) {
            return s;
        }
        if (key != null && key.toLowerCase(Locale.ROOT).contains("tagpath") && PLAIN.matcher(s).matches()
            && defaultProvider != null && !defaultProvider.isEmpty()) {
            return "[" + defaultProvider + "]" + s;
        }
        return null;
    }

    // ---- reflection into ValueEditor -------------------------------------------------------

    private static Field field(String name) throws NoSuchFieldException {
        Field f = ValueEditor.class.getDeclaredField(name);
        f.setAccessible(true);
        return f;
    }

    private static JPanel helperPanel(ValueEditor editor) {
        try {
            Object p = helperPanelField.get(editor);
            return p instanceof JPanel ? (JPanel) p : null;
        } catch (IllegalAccessException e) {
            return null;
        }
    }

    private static DocumentNode node(ValueEditor editor) {
        try {
            Object n = nodeField.get(editor);
            return n instanceof DocumentNode ? (DocumentNode) n : null;
        } catch (IllegalAccessException e) {
            return null;
        }
    }
}
