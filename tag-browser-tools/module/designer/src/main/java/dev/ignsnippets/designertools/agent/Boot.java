package dev.ignsnippets.designertools.agent;

import java.io.File;
import java.lang.instrument.Instrumentation;
import java.net.URL;
import java.net.URLClassLoader;

/**
 * Java agent entry point, for loading the Designer tools into a running Designer without installing the
 * module (attached with the JDK attach API, e.g. by the Win-Logo tray helper). Keep this class small and
 * stable: the JVM keeps the first copy of it that it loads.
 *
 * <p>Agent args: {@code <path to this jar>} or {@code <path to this jar>|<command>}; the command
 * {@code stop} removes the tools. The real code is loaded from that jar on every attach, in a fresh class
 * loader whose parent is the Designer's own class loader, so it can use the Designer's classes, and a newer
 * jar always runs its own code (the previous copy is stopped first, see {@code AgentEntry}).
 */
public final class Boot {
    private static final String DESIGNER_CLASS = "com.inductiveautomation.ignition.designer.IgnitionDesigner";
    private static final String ENTRY_CLASS = "dev.ignsnippets.designertools.designer.AgentEntry";
    private static final String OWN_PACKAGES = "dev.ignsnippets.designertools.";

    private Boot() {
    }

    public static void agentmain(String args, Instrumentation inst) throws Exception {
        try {
            start(args, inst);
        } catch (Exception e) {
            log("attach failed: " + e.getMessage() + "  (args: " + args + ")");
            throw e;
        }
    }

    /** Same log as AgentEntry; the Designer's console is usually hidden. */
    private static void log(String message) {
        try (java.io.FileWriter w = new java.io.FileWriter(
                new File(System.getProperty("user.home"), ".ignition/designer-tools-agent.log"), true)) {
            w.write(java.time.Instant.now() + " [pid " + ProcessHandle.current().pid() + "] " + message
                + System.lineSeparator());
        } catch (Exception ignored) {
            // best effort
        }
    }

    private static void start(String args, Instrumentation inst) throws Exception {
        String a = args == null ? "" : args.trim();
        int bar = a.indexOf('|');
        String jar = bar >= 0 ? a.substring(0, bar) : a;
        String command = bar >= 0 ? a.substring(bar + 1) : "";
        if (jar.isEmpty() || !new File(jar).isFile()) {
            throw new IllegalArgumentException("Designer Tools agent: pass the agent jar's path as the agent args");
        }

        ClassLoader designerLoader = null;
        for (Class<?> c : inst.getAllLoadedClasses()) {
            if (DESIGNER_CLASS.equals(c.getName()) && c.getClassLoader() != null) {
                designerLoader = c.getClassLoader();
                break;
            }
        }
        if (designerLoader == null) {
            throw new IllegalStateException("Designer Tools agent: this JVM isn't an Ignition Designer (no "
                + DESIGNER_CLASS + ")");
        }

        ClassLoader loader = new ChildFirstLoader(new URL[] {new File(jar).toURI().toURL()}, designerLoader);
        loader.loadClass(ENTRY_CLASS).getMethod("start", String.class).invoke(null, command);
    }

    /**
     * Loads this project's classes from the jar itself, everything else from the Designer. Child-first for
     * our own classes, because the attach mechanism also puts the jar on the system class path, and copies
     * loaded from there couldn't see the Designer's classes.
     */
    private static final class ChildFirstLoader extends URLClassLoader {
        ChildFirstLoader(URL[] urls, ClassLoader parent) {
            super("designer-tools-agent", urls, parent);
        }

        @Override
        protected Class<?> loadClass(String name, boolean resolve) throws ClassNotFoundException {
            if (!name.startsWith(OWN_PACKAGES)) {
                return super.loadClass(name, resolve);
            }
            synchronized (getClassLoadingLock(name)) {
                Class<?> c = findLoadedClass(name);
                if (c == null) {
                    try {
                        c = findClass(name);
                    } catch (ClassNotFoundException e) {
                        c = super.loadClass(name, false);
                    }
                }
                if (resolve) {
                    resolveClass(c);
                }
                return c;
            }
        }
    }
}
