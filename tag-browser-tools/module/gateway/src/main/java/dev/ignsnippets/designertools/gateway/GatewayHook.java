package dev.ignsnippets.designertools.gateway;

import com.inductiveautomation.ignition.common.licensing.LicenseState;
import com.inductiveautomation.ignition.gateway.model.AbstractGatewayModuleHook;
import com.inductiveautomation.ignition.gateway.model.GatewayContext;

/** The module's tools all run in the Designer; the gateway only hosts and serves the Designer jar. */
public class GatewayHook extends AbstractGatewayModuleHook {

    @Override
    public void setup(GatewayContext context) {
    }

    @Override
    public void startup(LicenseState activationState) {
    }

    @Override
    public void shutdown() {
    }

    @Override
    public boolean isFreeModule() {
        return true;
    }
}
