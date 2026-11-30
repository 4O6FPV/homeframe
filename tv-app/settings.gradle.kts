pluginManagement {
    repositories { google(); mavenCentral(); gradlePluginPortal() }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories { google(); mavenCentral() }
}
rootProject.name = "Homeframe"
include(":app")
include(":tablet")   // Homeframe for tablets (app.homeframe.tablet), see docs/TABLET-APP.md
// The tablet's voice satellite (docs/TABLET-APP.md, Voice satellite), ported from Ava
// (third_party/ava): the ESPHome native API's messages, and the wake word front end.
include(":esphomeproto")
include(":microfeatures")
