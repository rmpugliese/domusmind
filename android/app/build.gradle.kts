plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "it.agentifisici.temi"
    compileSdk = 35

    defaultConfig {
        applicationId = "it.agentifisici.temi"

        // 23 è imposto dal temi V2 (Android 6.0.1).
        minSdk = 23

        // 30 è una scelta: con targetSdk >= 28 Android blocca il traffico HTTP
        // in chiaro, e in sviluppo parliamo in chiaro col Mac sulla LAN.
        // Con 30 basta un network_security_config; con target più recenti
        // arrivano restrizioni che qui non servono.
        targetSdk = 30

        versionCode = 107
        versionName = "0.46.2-mappa"
    }

    buildTypes {
        debug {
            isMinifyEnabled = false
        }
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }

    kotlinOptions {
        jvmTarget = "11"
    }
}

dependencies {
    // Unica dipendenza di produzione: l'SDK del robot.
    // 1.136.0 è verificata funzionante sul launcher 16405 del temi V2.
    implementation("com.robotemi:sdk:1.136.0")
    implementation("com.github.mik3y:usb-serial-for-android:3.8.1")

    // L'interpretazione locale dei comandi è logica pura, senza Android:
    // si prova sulla JVM in un secondo, senza robot.
    testImplementation("junit:junit:4.13.2")
}
