package dev.ignsnippets.designertools.designer;

import java.awt.BorderLayout;
import java.awt.Component;
import java.awt.Container;
import java.awt.Insets;
import java.awt.LayoutManager;
import java.awt.event.KeyAdapter;
import java.awt.event.KeyEvent;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.function.Predicate;
import java.util.regex.Pattern;

import javax.swing.BorderFactory;
import javax.swing.JButton;
import javax.swing.JLabel;
import javax.swing.JPanel;
import javax.swing.JTextField;
import javax.swing.SwingUtilities;
import javax.swing.Timer;
import javax.swing.UIManager;
import javax.swing.event.ChangeListener;
import javax.swing.event.DocumentEvent;
import javax.swing.event.DocumentListener;

import com.inductiveautomation.ignition.common.browsing.BrowseFilter;
import com.inductiveautomation.ignition.common.browsing.Results;
import com.inductiveautomation.ignition.common.tags.browsing.NodeDescription;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import com.inductiveautomation.ignition.common.tags.paths.parser.TagPathParser;
import com.inductiveautomation.ignition.designer.model.DesignerContext;
import com.inductiveautomation.ignition.designer.tags.frame.TagBrowserFrame;
import com.inductiveautomation.ignition.designer.tags.frame.TagTabbedPanel;

/**
 * A search box above the Tag Browser's tabs that filters the Tag Browser tree in place, like the project
 * browser's filter: only matching tags, the folders leading to them, and the contents of matching folders
 * stay visible, and the folders leading to matches are expanded.
 *
 * <p>Matching is on the path inside the provider, case-insensitive. Space-separated words must all match.
 * Without wildcards a word matches anywhere in the path; with {@code *} (any characters) or {@code ?}
 * (one character) it is a wildcard pattern, also matched anywhere ({@code Motor*Speed}).
 *
 * <p>Filters the Tags tree for the provider picked in the Tag Browser, or the UDT Definitions tree while
 * that tab is showing. Matching uses an index of the provider's paths, browsed once and cached; the refresh
 * button re-reads it.
 */
class TagSearchPanel {

    private static final String TYPES_FOLDER = "_types_";

    private final DesignerContext context;

    private final JPanel bar = new JPanel(new BorderLayout(4, 0));
    private final JTextField field = new JTextField();
    private final JButton refreshButton = new JButton(String.valueOf((char) 0x21bb)); // clockwise arrow
    private final JButton pasteButton = new JButton("Paste");
    private final JButton clearButton = new JButton(String.valueOf((char) 0xd7)); // multiplication sign
    private final JLabel status = new JLabel();
    private final JPanel wrapper = new JPanel(new BorderLayout());
    private final Timer debounce;
    private final ChangeListener tabListener = e -> debounceSearch();

    /** Cached paths per "provider" or "provider/_types_". */
    private final Map<String, List<Entry>> index = new HashMap<>();
    private final Map<String, CompletableFuture<List<Entry>>> indexing = new HashMap<>();

    private TagTabbedPanel tabbed;
    private TagTreeFilter tagsFilter;
    private TagTreeFilter typesFilter;
    private Container originalParent;
    private Object originalConstraints;
    private int originalIndex;

    TagSearchPanel(DesignerContext context) {
        this.context = context;
        debounce = new Timer(250, e -> search());
        debounce.setRepeats(false);
    }

    // ---- install / uninstall --------------------------------------------------------

    void install() {
        TagBrowserFrame browser = context.getTagBrowser();
        tabbed = browser.getTabbedPanel();
        originalParent = tabbed.getParent();
        if (originalParent == null) {
            return;
        }
        tagsFilter = new TagTreeFilter(tabbed.getTagPanel(), false);
        typesFilter = new TagTreeFilter(tabbed.getUdtPanel(), true);
        tagsFilter.setOnRootChanged(this::debounceSearch);
        typesFilter.setOnRootChanged(this::debounceSearch);

        LayoutManager layout = originalParent.getLayout();
        originalConstraints = layout instanceof BorderLayout ? ((BorderLayout) layout).getConstraints(tabbed) : null;
        originalIndex = indexOf(originalParent, tabbed);

        field.putClientProperty("JTextField.placeholderText", "Filter tags by path  (Motor  Area1/*Speed  ...)");
        field.setToolTipText("<html>Filters the Tag Browser by path. Words must all match, anywhere in the path.<br>"
            + "<code>*</code> = any characters, <code>?</code> = one character.<br>"
            + "Enter selects the first match, Esc clears.</html>");
        refreshButton.setToolTipText("Re-read the provider's tag paths");
        pasteButton.setToolTipText("Filter by the path on the clipboard (a full tag path's [provider] is dropped)");
        clearButton.setToolTipText("Clear the filter (Esc)");
        clearButton.setEnabled(false);
        for (JButton b : new JButton[] {pasteButton, clearButton, refreshButton}) {
            b.setMargin(new Insets(0, 4, 0, 4));
            b.setFocusable(false);
        }
        pasteButton.addActionListener(e -> pasteFilter());
        clearButton.addActionListener(e -> clearFilter());
        status.setForeground(UIManager.getColor("Label.disabledForeground"));
        JPanel buttons = new JPanel(new BorderLayout(2, 0));
        buttons.setOpaque(false);
        buttons.add(pasteButton, BorderLayout.WEST);
        buttons.add(clearButton, BorderLayout.EAST);
        JPanel east = new JPanel(new BorderLayout(4, 0));
        east.setOpaque(false);
        east.add(buttons, BorderLayout.WEST);
        east.add(status, BorderLayout.CENTER);
        east.add(refreshButton, BorderLayout.EAST);
        bar.add(field, BorderLayout.CENTER);
        bar.add(east, BorderLayout.EAST);
        bar.setBorder(BorderFactory.createEmptyBorder(2, 2, 2, 2));

        field.getDocument().addDocumentListener(new DocumentListener() {
            @Override
            public void insertUpdate(DocumentEvent e) {
                debounceSearch();
            }

            @Override
            public void removeUpdate(DocumentEvent e) {
                debounceSearch();
            }

            @Override
            public void changedUpdate(DocumentEvent e) {
                debounceSearch();
            }
        });
        field.addKeyListener(new KeyAdapter() {
            @Override
            public void keyPressed(KeyEvent e) {
                if (e.getKeyCode() == KeyEvent.VK_ESCAPE) {
                    field.setText("");
                    e.consume();
                } else if (e.getKeyCode() == KeyEvent.VK_ENTER || e.getKeyCode() == KeyEvent.VK_DOWN) {
                    debounce.stop();
                    search();
                    TagTreeFilter f = activeFilter();
                    if (f != null) {
                        f.selectFirstMatch();
                    }
                    if (e.getKeyCode() == KeyEvent.VK_DOWN) {
                        activeTree().requestFocusInWindow();
                    }
                    e.consume();
                }
            }
        });
        refreshButton.addActionListener(e -> {
            String key = scopeKey();
            if (key != null) {
                index.remove(key);
            }
            search();
        });
        tabbed.getTabs().addChangeListener(tabListener);

        originalParent.remove(tabbed);
        wrapper.add(bar, BorderLayout.NORTH);
        wrapper.add(tabbed, BorderLayout.CENTER);
        if (originalConstraints != null) {
            originalParent.add(wrapper, originalConstraints);
        } else {
            originalParent.add(wrapper, originalIndex);
        }
        originalParent.revalidate();
        originalParent.repaint();
    }

    void uninstall() {
        debounce.stop();
        if (originalParent == null || tabbed == null) {
            return;
        }
        tabbed.getTabs().removeChangeListener(tabListener);
        tagsFilter.clear();
        typesFilter.clear();
        Container current = tabbed.getParent();
        if (current != null) {
            current.remove(tabbed);
        }
        originalParent.remove(wrapper);
        if (originalConstraints != null) {
            originalParent.add(tabbed, originalConstraints);
        } else {
            originalParent.add(tabbed, Math.min(originalIndex, originalParent.getComponentCount()));
        }
        originalParent.revalidate();
        originalParent.repaint();
    }

    /** Clears the filter if it would hide this tag (full path), so it can be selected. */
    void reveal(String fullPath) {
        if (tagsFilter == null) {
            return;
        }
        boolean types = fullPath.replaceFirst("^\\[[^\\]]*\\]", "").replaceFirst("^/+", "")
            .toLowerCase(Locale.ROOT).startsWith(TYPES_FOLDER);
        TagTreeFilter f = types ? typesFilter : tagsFilter;
        if (f.isActive() && !f.isVisiblePath(fullPath)) {
            debounce.stop();
            field.setText("");
            debounce.stop();
            tagsFilter.clear();
            typesFilter.clear();
            status.setText("");
        }
    }

    // ---- searching ----------------------------------------------------------------

    private void debounceSearch() {
        clearButton.setEnabled(!field.getText().isEmpty());
        debounce.restart();
    }

    /** Puts the clipboard's text in the filter box and filters at once. */
    private void pasteFilter() {
        String text;
        try {
            text = (String) java.awt.Toolkit.getDefaultToolkit().getSystemClipboard()
                .getData(java.awt.datatransfer.DataFlavor.stringFlavor);
        } catch (Exception e) {
            return;
        }
        String query = cleanPastedPath(text);
        if (query.isEmpty()) {
            return;
        }
        field.setText(query);
        field.requestFocusInWindow();
        debounce.stop();
        search();
    }

    /**
     * First non-blank line, without quotes, the "[provider]" of a full tag path, or a "_types_/" prefix
     * (paths in the filter are relative to the provider, or to the UDT definitions).
     */
    static String cleanPastedPath(String text) {
        if (text == null) {
            return "";
        }
        for (String line : text.split("\\R")) {
            String s = line.trim().replaceAll("^[\"',]+|[\"',]+$", "").trim();
            if (s.isEmpty()) {
                continue;
            }
            s = s.replaceFirst("^\\[[^\\]]*\\]", "").replaceFirst("^/+", "");
            if (s.toLowerCase(Locale.ROOT).startsWith(TYPES_FOLDER + "/")) {
                s = s.substring(TYPES_FOLDER.length() + 1);
            }
            return s;
        }
        return "";
    }

    private void clearFilter() {
        field.setText("");
        debounce.stop();
        search();
        field.requestFocusInWindow();
    }

    private void search() {
        String query = field.getText().trim();
        if (query.isEmpty()) {
            tagsFilter.clear();
            typesFilter.clear();
            status.setText("");
            status.setToolTipText(null);
            return;
        }
        String key = scopeKey();
        if (key == null) {
            status.setText("No provider");
            return;
        }
        List<Entry> entries = index.get(key);
        if (entries == null) {
            status.setText("Indexing...");
            indexing.computeIfAbsent(key, this::buildIndex).whenComplete((list, error) ->
                SwingUtilities.invokeLater(() -> {
                    indexing.remove(key);
                    if (error != null) {
                        status.setText("Browse failed");
                        status.setToolTipText(String.valueOf(error.getMessage()));
                        return;
                    }
                    index.put(key, list);
                    if (key.equals(scopeKey())) {
                        search();
                    }
                }));
            return;
        }

        Predicate<String> matcher = matcher(query);
        List<String> matches = new ArrayList<>();
        for (Entry e : entries) {
            if (matcher.test(e.relativePath)) {
                matches.add(e.relativePath);
            }
        }
        status.setText(matches.size() + (matches.size() == 1 ? " match" : " matches"));
        status.setToolTipText(entries.size() + " paths indexed");

        TagTreeFilter active = activeFilter();
        TagTreeFilter other = active == tagsFilter ? typesFilter : tagsFilter;
        other.clear();
        active.apply(matches, matcher);
    }

    /** Words separated by spaces must all match; "*" and "?" are wildcards; case-insensitive, anywhere in the path. */
    static Predicate<String> matcher(String query) {
        List<Predicate<String>> parts = new ArrayList<>();
        for (String word : query.trim().split("\\s+")) {
            if (word.isEmpty()) {
                continue;
            }
            if (word.contains("*") || word.contains("?")) {
                StringBuilder regex = new StringBuilder();
                for (char c : word.toCharArray()) {
                    if (c == '*') {
                        regex.append(".*");
                    } else if (c == '?') {
                        regex.append('.');
                    } else {
                        regex.append(Pattern.quote(String.valueOf(c)));
                    }
                }
                Pattern p = Pattern.compile(regex.toString(), Pattern.CASE_INSENSITIVE);
                parts.add(s -> p.matcher(s).find());
            } else {
                String lower = word.toLowerCase(Locale.ROOT);
                parts.add(s -> s.toLowerCase(Locale.ROOT).contains(lower));
            }
        }
        return s -> parts.stream().allMatch(p -> p.test(s));
    }

    // ---- indexing -----------------------------------------------------------------

    private CompletableFuture<List<Entry>> buildIndex(String key) {
        boolean types = key.endsWith("/" + TYPES_FOLDER);
        String provider = types ? key.substring(0, key.length() - TYPES_FOLDER.length() - 1) : key;
        String rootString = "[" + provider + "]" + (types ? TYPES_FOLDER : "");
        TagPath root;
        try {
            root = TagPathParser.parse(rootString);
        } catch (Exception e) {
            return CompletableFuture.failedFuture(e);
        }
        List<Entry> out = new ArrayList<>();
        return browseRecursive(root, null, out)
            .thenCompose(v -> {
                // Some providers ignore the recursive flag; then walk the folders ourselves.
                boolean anyDeep = out.stream().anyMatch(e -> e.relativePath.contains("/"));
                boolean anyChildren = out.stream().anyMatch(e -> e.hasChildren);
                if (!anyDeep && anyChildren) {
                    List<Entry> manual = new ArrayList<>();
                    return browseManual(root, manual).thenApply(x -> manual);
                }
                return CompletableFuture.completedFuture(out);
            })
            .thenApply(list -> finish(list, types));
    }

    private List<Entry> finish(List<Entry> list, boolean types) {
        List<Entry> result = new ArrayList<>();
        for (Entry e : list) {
            String rel = e.relativePath;
            if (types) {
                if (!rel.startsWith(TYPES_FOLDER + "/")) {
                    continue;
                }
                rel = rel.substring(TYPES_FOLDER.length() + 1);
            } else if (rel.equals(TYPES_FOLDER) || rel.startsWith(TYPES_FOLDER + "/")) {
                continue;
            }
            result.add(new Entry(rel, e.hasChildren));
        }
        return result;
    }

    private CompletableFuture<Void> browseRecursive(TagPath root, String continuation, List<Entry> out) {
        BrowseFilter filter = new BrowseFilter().setRecursive(true);
        if (continuation != null) {
            filter.setContinuationPoint(continuation);
        }
        return context.getTagManager().browseAsync(root, filter).thenCompose(results -> {
            add(results, out);
            String next = results.getContinuationPoint();
            return next != null && !next.isEmpty() && !next.equals(continuation)
                ? browseRecursive(root, next, out)
                : CompletableFuture.completedFuture(null);
        });
    }

    private CompletableFuture<Void> browseManual(TagPath folder, List<Entry> out) {
        return context.getTagManager().browseAsync(folder, new BrowseFilter()).thenCompose(results -> {
            List<Entry> added = add(results, out);
            List<CompletableFuture<Void>> children = new ArrayList<>();
            for (Entry e : added) {
                if (e.hasChildren && e.fullPath != null) {
                    children.add(browseManual(e.fullPath, out));
                }
            }
            return CompletableFuture.allOf(children.toArray(new CompletableFuture[0]));
        });
    }

    private static List<Entry> add(Results<NodeDescription> results, List<Entry> out) {
        List<Entry> added = new ArrayList<>();
        Collection<NodeDescription> nodes = results.getResults();
        if (nodes == null) {
            return added;
        }
        for (NodeDescription n : nodes) {
            TagPath full = n.getFullPath();
            if (full == null) {
                continue;
            }
            String s = full.toStringPartial();
            Entry e = new Entry(s.startsWith("/") ? s.substring(1) : s, n.hasChildren());
            e.fullPath = full;
            added.add(e);
        }
        synchronized (out) {
            out.addAll(added);
        }
        return added;
    }

    // ---- current scope ------------------------------------------------------------

    private boolean typesTabShowing() {
        return tabbed.getUdtPanel().isShowing();
    }

    private TagTreeFilter activeFilter() {
        return typesTabShowing() ? typesFilter : tagsFilter;
    }

    private Component activeTree() {
        return typesTabShowing() ? tabbed.getUdtPanel().getTree() : tabbed.getTagPanel().getTree();
    }

    private String scopeKey() {
        String provider = currentProvider();
        if (provider == null || provider.isEmpty()) {
            return null;
        }
        return typesTabShowing() ? provider + "/" + TYPES_FOLDER : provider;
    }

    private String currentProvider() {
        TagBrowserFrame browser = context.getTagBrowser();
        try {
            String p = browser.getToolbar().selectedProvider();
            if (p != null && !p.isEmpty()) {
                return p;
            }
        } catch (RuntimeException ignored) {
            // fall through
        }
        try {
            return tabbed.getTagPanel().getTree().getProviderProps().getName();
        } catch (RuntimeException e) {
            return context.getDefaultTagProviderName();
        }
    }

    private static int indexOf(Container parent, Component c) {
        for (int i = 0; i < parent.getComponentCount(); i++) {
            if (parent.getComponent(i) == c) {
                return i;
            }
        }
        return parent.getComponentCount();
    }

    private static final class Entry {
        final String relativePath;
        final boolean hasChildren;
        TagPath fullPath;

        Entry(String relativePath, boolean hasChildren) {
            this.relativePath = relativePath;
            this.hasChildren = hasChildren;
        }
    }
}
