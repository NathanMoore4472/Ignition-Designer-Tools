plugins {
    id("io.ia.sdk.modl") version ("0.5.0")
}

// Ignition SDK the module compiles against. 8.3 APIs used here are unchanged in 2027.x.
val sdkVersion by extra("8.3.11")

allprojects {
    version = "0.4.0"
}

ignitionModule {
    fileName.set("Designer-Tools")
    name.set("Designer Tools")
    id.set("dev.ignsnippets.designertools")
    moduleVersion.set("${project.version}")
    moduleDescription.set("Designer quality-of-life tools: tag browser path filter, copy tag values, go to UDT definition, go to tag (Ctrl+Shift+G).")
    requiredIgnitionVersion.set("8.3.0")
    freeModule.set(true)

    projectScopes.putAll(
        mapOf(
            ":gateway" to "G",
            ":designer" to "D",
        )
    )

    hooks.putAll(
        mapOf(
            "dev.ignsnippets.designertools.gateway.GatewayHook" to "G",
            "dev.ignsnippets.designertools.designer.DesignerHook" to "D",
        )
    )

    // Signing reads ignition.signing.* from gradle.properties (see README). Set to true to build unsigned.
    skipModlSigning.set(!project.hasProperty("ignition.signing.keystoreFile"))
}
