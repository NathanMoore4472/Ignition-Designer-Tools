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
