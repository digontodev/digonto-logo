plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "dev.digonto.sync"
    compileSdk = 36

    defaultConfig {
        applicationId = "dev.digonto.sync"
        minSdk = 26
        targetSdk = 36
        // the version of Digonto Sync (digonto-app.json); the release workflow passes it in
        val v = (System.getenv("DG_VERSION") ?: "2.0.0").split(".").map { it.toIntOrNull() ?: 0 }
        versionCode = v.getOrElse(0) { 0 } * 10000 + v.getOrElse(1) { 0 } * 100 + v.getOrElse(2) { 0 }
        versionName = System.getenv("DG_VERSION") ?: "2.0.0"
        ndk { abiFilters += listOf("arm64-v8a") }
    }

    packaging {
        jniLibs { useLegacyPackaging = true }
    }

    signingConfigs {
        // the real key comes from GitHub secrets (ANDROID_KEYSTORE_B64 ...); without it the shared debug key in
        // keystore/ signs the APK, so every new version still installs over the old one
        create("dg") {
            val ks = System.getenv("DG_KEYSTORE")
            if (ks != null && file(ks).exists()) {
                storeFile = file(ks)
                storePassword = System.getenv("DG_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("DG_KEY_ALIAS")
                keyPassword = System.getenv("DG_KEY_PASSWORD")
            } else {
                storeFile = rootProject.file("keystore/debug.keystore")
                storePassword = "android"
                keyAlias = "androiddebugkey"
                keyPassword = "android"
            }
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("dg")
        }
        debug {
            signingConfig = signingConfigs.getByName("dg")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures {
        viewBinding = true
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
    implementation("androidx.constraintlayout:constraintlayout:2.1.4")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.4")
    implementation("androidx.recyclerview:recyclerview:1.3.2")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
}

kotlin {
    compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) }
}
