package dev.ignsnippets.designertools.designer;

import java.io.File;
import java.io.FileWriter;
import java.io.PrintWriter;
import java.lang.management.ManagementFactory;
import java.time.Instant;

import javax.swing.JComponent;
import javax.swing.SwingUtilities;
import javax.swing.Timer;

import com.inductiveautomation.ignition.designer.IgnitionDesigner;
import com.inductiveautomation.ignition.designer.model.DesignerContext;

/**
 * Starts the tools when they are loaded as a Java agent ({@code dev.ignsnippets.designertools.agent.Boot})
 * instead of as a module. Waits for the Designer to finish opening a project, then installs the same
 * {@link TagBrowserTools} the module uses.
 *
 * <p>Each attach stops the previous agent copy first (registered under {@link #STOP_KEY}), so re-attaching
 * a newer jar replaces the old one cleanly. Stays idle when the module or the script version is already
 * active in this Designer. Logs to {@code ~/.ignition/designer-tools-agent.log}.
 */
public final class AgentEntry {
    /** System property holding a Runnable that removes the active agent copy (read by the script version too). */
    public static final String STOP_KEY = "dev.ignsnippets.designertools.agent.stop";
    /** System property set while the agent's tools are installed (the script version checks it). */
    public static final String ACTIVE_KEY = "dev.ignsnippets.designertools.agent.active";
    private static final String MODULE_ID = "dev.ignsnippets.designertools";
    private static final String SCRIPT_STATE_KEY = "ign_snippets.designerTools.script";
    private static final int MAX_WAIT_SECONDS = 600;

    private Timer waitTimer;
    private TagBrowserTools tools;
    private int waited;
    private final boolean force;

    private AgentEntry(boolean force) {
        this.force = force;
    }

    /**
     * Called by Boot in the agent's class loader. Commands: "" installs (unless the module or script version
     * is active), "force" installs anyway, "stop" only removes the tools.
     */
    public static void start(String command) {
        String cmd = command == null ? "" : command.trim().toLowerCase(java.util.Locale.ROOT);
        SwingUtilities.invokeLater(() -> {
            Object previous = System.getProperties().remove(STOP_KEY);
            if (previous instanceof Runnable) {
                try {
                    ((Runnable) previous).run();
                    log("stopped the previous copy");
                } catch (Throwable t) {
                    log("stopping the previous copy failed: " + t);
                }
            }
            if (cmd.equals("stop")) {
                log("stopped");
                return;
            }
            AgentEntry entry = new AgentEntry(cmd.equals("force"));
            System.getProperties().put(STOP_KEY, (Runnable) entry::stop);
            entry.waitForDesigner();
        });
    }

    private void waitForDesigner() {
        waitTimer = new Timer(1000, e -> tryInstall());
        waitTimer.setInitialDelay(0);
        waitTimer.start();
    }

    private void tryInstall() {
        DesignerContext context = context();
        if (context == null) {
            if (++waited > MAX_WAIT_SECONDS) {
                waitTimer.stop();
                log("gave up: no Designer project opened within " + MAX_WAIT_SECONDS + " s");
            }
            return;
        }
        waitTimer.stop();
        if (!force && otherCopyActive(context)) {
            return;
        }
        try {
            tools = new TagBrowserTools(context);
            tools.install();
            System.getProperties().put(ACTIVE_KEY, Boolean.TRUE);
            log("installed (" + context.getProjectName() + (force ? ", forced" : "") + ")");
        } catch (Throwable t) {
            log("install failed: " + t);
            tools = null;
        }
    }

    private static boolean otherCopyActive(DesignerContext context) {
        try {
            if (context.getModule(MODULE_ID) != null) {
                log("the Designer Tools module is installed on this gateway; the agent stays idle");
                return true;
            }
        } catch (Throwable ignored) {
            // older/newer API: assume not installed
        }
        JComponent browser = context.getTagBrowser();
        if (browser != null && browser.getClientProperty(SCRIPT_STATE_KEY) != null) {
            log("the script version is active in this Designer; the agent stays idle (attach with \"force\" to install anyway)");
            return true;
        }
        return false;
    }

    private void stop() {
        if (waitTimer != null) {
            waitTimer.stop();
        }
        if (tools != null) {
            tools.uninstall();
            tools = null;
            System.getProperties().remove(ACTIVE_KEY);
        }
    }

    private static DesignerContext context() {
        try {
            Object frame = IgnitionDesigner.getFrame();
            return frame instanceof IgnitionDesigner ? ((IgnitionDesigner) frame).getContext() : null;
        } catch (Throwable t) {
            return null;
        }
    }

    static void log(String message) {
        String line = Instant.now() + " [pid " + pid() + "] " + message;
        System.out.println("[DesignerTools] " + message);
        try {
            File file = new File(System.getProperty("user.home"), ".ignition/designer-tools-agent.log");
            if (file.length() > 512 * 1024) {
                file.delete();
            }
            try (PrintWriter w = new PrintWriter(new FileWriter(file, true))) {
                w.println(line);
            }
        } catch (Exception ignored) {
            // logging is best effort
        }
    }

    private static String pid() {
        try {
            return String.valueOf(ProcessHandle.current().pid());
        } catch (Throwable t) {
            return ManagementFactory.getRuntimeMXBean().getName();
        }
    }
}
