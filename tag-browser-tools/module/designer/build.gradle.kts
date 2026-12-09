plugins {
    `java-library`
}

java {
    toolchain {
        languageVersion.set(JavaLanguageVersion.of(17))
    }
}

val sdkVersion: String by rootProject.extra

dependencies {
    compileOnly("com.inductiveautomation.ignitionsdk:designer-api:$sdkVersion")
    compileOnly("com.inductiveautomation.ignitionsdk:client-api:$sdkVersion")
    compileOnly("com.inductiveautomation.ignitionsdk:ignition-common:$sdkVersion")
}

// Serial-port library pulled in transitively by the SDK; not used here, and corporate proxies
// often block its download because it bundles native DLLs.
configurations.all {
    exclude(group = "com.fazecast", module = "jSerialComm")
}

tasks.withType<JavaCompile>().configureEach {
    options.encoding = "UTF-8"
}

// The same classes as a Java agent jar, for loading into a running Designer without installing the module
// (see dev.ignsnippets.designertools.agent.Boot). Written to build/Designer-Tools-agent.jar.
val agentJar by tasks.registering(Jar::class) {
    archiveFileName.set("Designer-Tools-agent.jar")
    destinationDirectory.set(rootProject.layout.buildDirectory)
    from(sourceSets.main.get().output)
    manifest {
        attributes("Agent-Class" to "dev.ignsnippets.designertools.agent.Boot")
    }
}

tasks.named("assemble") {
    dependsOn(agentJar)
}
