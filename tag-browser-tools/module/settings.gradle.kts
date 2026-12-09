pluginManagement {
    repositories {
        gradlePluginPortal()
        maven("https://nexus.inductiveautomation.com/repository/public/")
    }
}

dependencyResolutionManagement {
    repositories {
        mavenCentral()
        maven("https://nexus.inductiveautomation.com/repository/public/")
    }
}

rootProject.name = "designer-tools"

include(":designer", ":gateway")
