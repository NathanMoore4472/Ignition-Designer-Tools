package designericons;

import com.sun.tools.attach.VirtualMachine;

/** Usage: java -cp DesignerIconsAgent.jar designericons.Attach <pid> <agent.jar> <agent args> */
public final class Attach {
    public static void main(String[] a) throws Exception {
        if (a.length < 2) {
            System.err.println("usage: Attach <pid> <agent.jar> [args]");
            System.exit(2);
        }
        VirtualMachine vm = VirtualMachine.attach(a[0]);
        try {
            vm.loadAgent(a[1], a.length > 2 ? a[2] : "");
        } finally {
            vm.detach();
        }
        System.out.println("ok");
    }
}
