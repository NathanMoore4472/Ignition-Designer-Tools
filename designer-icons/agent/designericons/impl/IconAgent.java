package designericons.impl;

import java.awt.AWTEvent;
import java.awt.Frame;
import java.awt.Image;
import java.awt.Toolkit;
import java.awt.event.AWTEventListener;
import java.awt.event.WindowEvent;
import java.awt.image.BufferedImage;
import java.io.File;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.WeakHashMap;
import javax.imageio.ImageIO;
import javax.swing.SwingUtilities;
import javax.swing.Timer;

/**
 * Runs inside the Designer. Payload: "icons=<file prefix>" loads <prefix>-16.png ... <prefix>-256.png
 * (rendered by the tray helper) and sets them on every Frame; "reset" restores the original icons.
 */
public final class IconAgent {
    private static final String STOP_KEY = "designericons.stop";
    private static final int[] SIZES = {16, 20, 24, 32, 40, 48, 64, 128, 256};

    public static void run(String payload) {
        final String p = payload == null ? "" : payload.trim();

        // Stop the first version of the agent (designericons.Agent) if this Designer has it.
        try {
            Class<?> legacy = Class.forName("designericons.Agent", true, ClassLoader.getSystemClassLoader());
            legacy.getMethod("agentmain", String.class).invoke(null, "reset");
        } catch (Throwable ignore) {
        }

        SwingUtilities.invokeLater(() -> {
            try {
                Object previous = System.getProperties().remove(STOP_KEY);
                if (previous instanceof Runnable) ((Runnable) previous).run();
                if (p.equals("reset")) return;

                String prefix = null;
                for (String part : p.split(";")) if (part.startsWith("icons=")) prefix = part.substring(6);
                if (prefix == null) return;

                List<Image> icons = new ArrayList<>();
                for (int s : SIZES) {
                    File f = new File(prefix + "-" + s + ".png");
                    if (!f.isFile()) continue;
                    BufferedImage img = ImageIO.read(f);
                    if (img != null) icons.add(img);
                }
                if (icons.isEmpty()) {
                    System.err.println("[DesignerIcons] no icon files at " + prefix);
                    return;
                }
                new Instance(icons).start();
            } catch (Throwable t) {
                System.err.println("[DesignerIcons] " + t);
            }
        });
    }

    /** One active icon set. Registered under STOP_KEY so the next attach can stop it. */
    private static final class Instance implements Runnable {
        private final List<Image> icons;
        private final Map<Frame, List<Image>> originals = new WeakHashMap<>();
        private AWTEventListener listener;
        private Timer timer;

        Instance(List<Image> icons) { this.icons = icons; }

        void start() {
            listener = e -> {
                if (e.getID() == WindowEvent.WINDOW_OPENED && e.getSource() instanceof Frame) apply((Frame) e.getSource());
            };
            Toolkit.getDefaultToolkit().addAWTEventListener(listener, AWTEvent.WINDOW_EVENT_MASK);
            timer = new Timer(3000, e -> applyAll()); // catches Ignition resetting the icon
            timer.start();
            System.getProperties().put(STOP_KEY, this);
            applyAll();
        }

        /** Stop and restore the icons each window had before. */
        @Override
        public void run() {
            Toolkit.getDefaultToolkit().removeAWTEventListener(listener);
            timer.stop();
            for (Map.Entry<Frame, List<Image>> e : originals.entrySet()) {
                if (e.getKey().isDisplayable()) e.getKey().setIconImages(e.getValue());
            }
            originals.clear();
        }

        private void applyAll() {
            for (Frame f : Frame.getFrames()) if (f.isDisplayable()) apply(f);
        }

        private void apply(Frame f) {
            List<Image> current = f.getIconImages();
            if (current.equals(icons)) return;
            if (!originals.containsKey(f)) originals.put(f, new ArrayList<>(current));
            f.setIconImages(icons);
        }
    }
}
