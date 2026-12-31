plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "it.agentifisici.misure"
    compileSdk = 35

    defaultConfig {
        applicationId = "it.agentifisici.misure"

        // 31 è Android 12: sotto quella versione non esiste il riconoscimento
        // vocale sul dispositivo, che è la cosa che questa app deve misurare.
        // Un telefono più vecchio non ha la domanda, ha già la risposta.
        minSdk = 31

        // **Qui 34, non 30 come sul temi.** Sull'app del robot il target basso
        // serve a parlare in chiaro sulla rete di casa; quest'app non fa
        // nessuna chiamata di rete propria, quindi quella ragione non c'è — e
        // un target basso cambierebbe il comportamento delle stesse API che
        // siamo venuti a misurare, che è il modo più sicuro di misurare la cosa
        // sbagliata.
        //
        // Per l'agente vero la scelta andrà rifatta da capo: da API 34 i
        // servizi in primo piano devono dichiarare un tipo, e va deciso con
        // quel vincolo davanti.
        targetSdk = 34

        versionCode = 1
        versionName = "0.1-misure"
    }

    buildTypes {
        debug { isMinifyEnabled = false }
        release { isMinifyEnabled = false }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }

    kotlinOptions {
        jvmTarget = "11"
    }
}

// **Nessuna dipendenza, di proposito.** Questa app deve dire cosa c'è dentro
// il telefono, e ogni libreria aggiunta è una cosa che porta con sé e che
// falserebbe la misura.
dependencies {
}
