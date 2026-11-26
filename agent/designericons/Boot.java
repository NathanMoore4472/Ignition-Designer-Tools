package designericons;

import java.io.File;
import java.net.URL;
import java.net.URLClassLoader;

/**
 * Agent entry point. Keep this class unchanged: the JVM reuses the first copy it loads.
 *
 * Args: "<path to this jar>|<payload>". The real code is loaded from that jar in a fresh
 * class loader on every attach, so a newer agent always runs its own code in a Designer
 * that already loaded an older version.
 */
public final class Boot {
    public static void agentmain(String args) throws Exception {
        int i = args.indexOf('|');
        String jar = args.substring(0, i), payload = args.substring(i + 1);
        URLClassLoader loader = new URLClassLoader(new URL[] { new File(jar).toURI().toURL() },
                ClassLoader.getPlatformClassLoader());
        loader.loadClass("designericons.impl.IconAgent").getMethod("run", String.class).invoke(null, payload);
    }
}
