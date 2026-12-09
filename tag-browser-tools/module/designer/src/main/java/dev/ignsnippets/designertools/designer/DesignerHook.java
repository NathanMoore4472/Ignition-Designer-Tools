package dev.ignsnippets.designertools.designer;

import javax.swing.SwingUtilities;

import com.inductiveautomation.ignition.common.licensing.LicenseState;
import com.inductiveautomation.ignition.designer.model.AbstractDesignerModuleHook;
import com.inductiveautomation.ignition.designer.model.DesignerContext;

public class DesignerHook extends AbstractDesignerModuleHook {

    private TagBrowserTools tagBrowserTools;

    @Override
    public void startup(DesignerContext context, LicenseState activationState) throws Exception {
        tagBrowserTools = new TagBrowserTools(context);
        SwingUtilities.invokeLater(tagBrowserTools::install);
    }

    @Override
    public void shutdown() {
        if (tagBrowserTools != null) {
            SwingUtilities.invokeLater(tagBrowserTools::uninstall);
        }
    }
}
