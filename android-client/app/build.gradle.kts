import java.io.File

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("io.github.takahirom.roborazzi")
}

val versionNameProp = providers.gradleProperty("clereVersionName").orElse("1.0.0")
val versionCodeProp = providers.gradleProperty("clereVersionCode").orElse("1")

android {
    namespace = "com.clere.kiosk"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.clere.kiosk"
        minSdk = 26
        targetSdk = 35
        versionCode = versionCodeProp.get().toInt()
        versionName = versionNameProp.get()
    }

    val keystorePath = System.getenv("CLERE_KEYSTORE_PATH")
        ?: rootProject.file("keystore.jks").absolutePath
    val keystoreFile = File(keystorePath)
    val hasReleaseKey = keystoreFile.isFile

    signingConfigs {
        if (hasReleaseKey) {
            create("release") {
                storeFile = keystoreFile
                storePassword = System.getenv("CLERE_KEYSTORE_PASSWORD") ?: "clerekiosk"
                keyAlias = System.getenv("CLERE_KEY_ALIAS") ?: "clere"
                keyPassword = System.getenv("CLERE_KEY_PASSWORD") ?: "clerekiosk"
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = if (hasReleaseKey) {
                signingConfigs.getByName("release")
            } else {
                signingConfigs.getByName("debug")
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        buildConfig = true
        compose = true
    }

    testOptions {
        unitTests {
            isIncludeAndroidResources = true
            isReturnDefaultValues = true
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")

    // Jetpack Compose (Clean-Slate Native Kiosk Renderer)
    val composeBom = platform("androidx.compose:compose-bom:2024.10.01")
    implementation(composeBom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")

    // Hardware-accelerated media (Looping Video Wallpapers & RTSP/HTTP Streams)
    implementation("androidx.media3:media3-exoplayer:1.4.1")
    implementation("androidx.media3:media3-ui:1.4.1")

    // Async disk-cached image loading (Photos, Art, Camera Snapshots, Wallpapers)
    implementation("io.coil-kt:coil-compose:2.7.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")

    // Fast local JVM Compose screenshot testing (Roborazzi + Robolectric Native Graphics)
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.14.1")
    testImplementation("io.github.takahirom.roborazzi:roborazzi:1.39.0")
    testImplementation("io.github.takahirom.roborazzi:roborazzi-compose:1.39.0")
    testImplementation("io.github.takahirom.roborazzi:roborazzi-junit-rule:1.39.0")
    testImplementation(composeBom)
    testImplementation("androidx.compose.ui:ui-test-junit4")
    debugImplementation(composeBom)
    debugImplementation("androidx.compose.ui:ui-test-manifest")
    testImplementation("androidx.test.ext:junit:1.2.1")
}
