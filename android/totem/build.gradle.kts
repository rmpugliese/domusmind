plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

/**
 * Totem — DomusMind su un telefono.
 *
 * **Un'applicazione a sé, non una variante.** Condivide lo stesso progetto
 * Gradle di `:app` per comodità — un solo `gradlew` costruisce tutti e due —
 * ma non una riga di codice: ciò che serviva è stato copiato, e da qui in poi
 * le due applicazioni evolvono per conto proprio. È una scelta, non una
 * rinuncia: il telefono ha sviluppi che il robot non avrà mai, e tenerli
 * legati sarebbe stato un freno invece che una protezione.
 *
 * La prova che la separazione è vera: qui sotto **non c'è `com.robotemi:sdk`**.
 */
android {
    namespace = "it.agentifisici.totem"
    compileSdk = 35

    defaultConfig {
        applicationId = "it.agentifisici.totem"

        // 23 non è imposto da niente, qui: l'A34 di sviluppo è Android 14.
        // È tenuto basso di proposito, perché il senso del Totem è riusare
        // telefoni che stanno in un cassetto, e 23 è Android 6.0 del 2015.
        minSdk = 23

        // 30 per la stessa ragione dell'app del robot: con targetSdk >= 28
        // Android blocca il traffico HTTP in chiaro, e la piattaforma sul NUC
        // parla in chiaro sulla LAN. Con 30 basta un network_security_config.
        targetSdk = 30

        versionCode = 1
        versionName = "0.1.0-scheletro"
    }

    // `BuildConfig.VERSION_NAME` a schermo: su un apparecchio appeso al muro
    // è l'unico modo di sapere cosa ci sta girando senza collegare un cavo.
    buildFeatures { buildConfig = true }

    buildTypes {
        debug { isMinifyEnabled = false }
        release { isMinifyEnabled = false }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }

    kotlinOptions { jvmTarget = "11" }
}

dependencies {
    /**
     * Vosk — il riconoscitore **locale**, e solo per la parola di richiamo.
     *
     * Non sostituisce `SpeechRecognizer`: fa l'altro mestiere. Quello di
     * Android e` un motore a colpo singolo, ottimo per capire una frase e
     * inadatto a restare acceso sedici ore. Questo gira dentro il telefono,
     * senza rete, e aspetta due sillabe.
     *
     * Il modello italiano piccolo dichiara un WER fra il 17% e il 26%: come
     * stenografo sarebbe pessimo. Non e` un problema, perche' non trascrive
     * niente — il vocabolario viene ristretto alla sola parola di richiamo, e
     * su due possibilita` l'errore e` un'altra cosa rispetto a quello
     * misurato su parlato libero.
     */
    implementation("com.alphacephei:vosk-android:0.3.47")

    testImplementation("junit:junit:4.13.2")
}
