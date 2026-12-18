pluginManagement {
    repositories { google(); mavenCentral(); gradlePluginPortal() }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories { google(); mavenCentral() }
}
rootProject.name = "cybertick"
include(":app")
// cybertick-voice's library: the app implements its DeviceTools (Voice.kt).
include(":voice")
project(":voice").projectDir = file("../cybertick-voice/voice")
