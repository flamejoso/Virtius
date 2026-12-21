import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val hasGoogleServices = file("google-services.json").exists()
if (hasGoogleServices) {
    apply(plugin = "com.google.gms.google-services")
}

val localProps = Properties().apply {
    val f = rootProject.file("local.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

fun propOrEnv(key: String, default: String = ""): String {
    return listOf(findProperty(key) as String?, localProps.getProperty(key), System.getenv(key)).firstOrNull { !it.isNullOrBlank() }?.trim() ?: default
}

fun resolveGitCommitShort(): String {
    val envSha = System.getenv("GITHUB_SHA")?.trim()
    if (!envSha.isNullOrBlank()) return envSha.take(7)
    return try {
        val proc = ProcessBuilder("git", "rev-parse", "--short=7", "HEAD")
            .directory(rootProject.projectDir.parentFile)
            .redirectErrorStream(true)
            .start()
        val out = proc.inputStream.bufferedReader().readText().trim()
        if (proc.waitFor() == 0 && out.matches(Regex("^[0-9a-f]{7,12}$"))) out.take(7) else "local"
    } catch (_: Exception) {
        "local"
    }
}

android {
    namespace = "com.virtius.app"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.virtius.app"
        minSdk = 26
        targetSdk = 36
        versionCode = 5
        versionName = "2.0.2"

        buildConfigField("boolean", "HAS_GOOGLE_SERVICES", hasGoogleServices.toString())
        buildConfigField("String", "GIT_COMMIT_SHORT", "\"${resolveGitCommitShort()}\"")
        buildConfigField("String", "GOOGLE_WEB_CLIENT_ID", "\"${propOrEnv("GOOGLE_WEB_CLIENT_ID")}\"")
        buildConfigField("String", "NOESIS_DEFAULT_MODEL", "\"${propOrEnv("NOESIS_MODEL", "gemini-3.5-flash-lite")}\"")
        buildConfigField("String", "NOESIS_BACKEND_MODE", "\"${propOrEnv("NOESIS_BACKEND", "ai_logic")}\"")
        buildConfigField("String", "NOESIS_FUNCTION_REGION", "\"${propOrEnv("NOESIS_FUNCTION_REGION", "southamerica-east1")}\"")
    }

    signingConfigs {
        create("release") {
            val storePath = propOrEnv("VIRTIUS_KEYSTORE_PATH")
            if (storePath.isNotBlank() && file(storePath).exists()) {
                storeFile = file(storePath)
                storePassword = propOrEnv("VIRTIUS_KEYSTORE_PASSWORD")
                keyAlias = propOrEnv("VIRTIUS_KEY_ALIAS")
                keyPassword = propOrEnv("VIRTIUS_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        debug {
            // Botão "Pular login e testar" existe APENAS em build de teste/debug
            buildConfigField("boolean", "ALLOW_TEST_SKIP_LOGIN", "true")
            versionNameSuffix = "-test"
        }
        release {
            // Produção: botão "Pular login e testar" completamente oculto/removido
            buildConfigField("boolean", "ALLOW_TEST_SKIP_LOGIN", "false")
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
            val relSign = signingConfigs.getByName("release")
            if (relSign.storeFile != null) {
                signingConfig = relSign
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        buildConfig = true
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.activity:activity-ktx:1.10.1")
    implementation("androidx.webkit:webkit:1.14.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-play-services:1.10.1")

    // Firebase BoM + Auth, Firestore, Storage, App Check, Remote Config, Functions, AI Logic
    implementation(platform("com.google.firebase:firebase-bom:35.3.0"))
    implementation("com.google.firebase:firebase-auth")
    implementation("com.google.firebase:firebase-firestore")
    implementation("com.google.firebase:firebase-storage")
    implementation("com.google.firebase:firebase-functions")
    implementation("com.google.firebase:firebase-ai")
    implementation("com.google.firebase:firebase-config")
    implementation("com.google.firebase:firebase-appcheck-playintegrity")
    debugImplementation("com.google.firebase:firebase-appcheck-debug")

    // Google Sign-In nativo (Android Credential Manager)
    implementation("androidx.credentials:credentials:1.6.0")
    implementation("androidx.credentials:credentials-play-services-auth:1.6.0")
    implementation("com.google.android.libraries.identity.googleid:googleid:1.2.1")

    // Android Health Connect
    implementation("androidx.health.connect:connect-client:1.1.0")
}
