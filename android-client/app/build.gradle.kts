import java.io.File

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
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
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
}
