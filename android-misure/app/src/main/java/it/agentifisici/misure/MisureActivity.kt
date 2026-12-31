package it.agentifisici.misure

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.graphics.Color
import android.graphics.ImageFormat
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.speech.ModelDownloadListener
import android.speech.RecognitionListener
import android.speech.RecognitionSupport
import android.speech.RecognitionSupportCallback
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.speech.tts.Voice
import android.util.Log
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Traguardo 0: **cosa c'è davvero dentro questo telefono.**
 *
 * Non è un pezzo dell'agente, è lo strumento che dice se l'agente si può
 * costruire come pensato. Una sola domanda, davvero, con due sottodomande:
 *
 *  - il **riconoscimento vocale italiano** funziona sul dispositivo, senza
 *    mandare l'audio ai server di Google?
 *  - esiste una **voce italiana offline** per la sintesi?
 *
 * Se la risposta è sì, l'agente può mantenere la promessa che è il suo unico
 * vantaggio reale: niente esce dalla rete di casa. Se è no, il piano cambia —
 * e cambiarlo adesso costa mezz'ora, cambiarlo fra due settimane costa due
 * settimane.
 *
 * ## Perché ci sono dei pulsanti invece di un rapporto e basta
 *
 * `isOnDeviceRecognitionAvailable()` è una bandiera, e una bandiera non è una
 * misura: dice cosa il sistema *dichiara*, non cosa succede quando ci provi.
 * È la stessa trappola di `DetectionData.angle` sul temi — un campo che
 * rispondeva sempre `0` ed era indistinguibile da una misura vera finché
 * nessuno guardava i valori grezzi accanto al fenomeno.
 *
 * Quindi qui ogni cosa dichiarata ha accanto un pulsante che la mette alla
 * prova sul serio, e il rapporto riporta tutti e due i risultati.
 *
 * ## La prova che conta
 *
 * La verifica decisiva non è nessuna di queste: è **rifarle in modalità
 * aereo**. Con la rete attiva un riconoscimento locale e uno remoto danno lo
 * stesso risultato, e non c'è modo di distinguerli. Senza rete, solo quello
 * locale risponde ancora. Per questo lo stato della connessione sta in cima al
 * rapporto e si aggiorna a ogni misura.
 *
 * Tutto finisce anche in Logcat, sotto il tag `Misure`, così il rapporto si
 * legge dal Mac senza ricopiarlo dallo schermo:
 *
 *     adb logcat -s Misure
 */
class MisureActivity : android.app.Activity() {

    private lateinit var rapporto: TextView
    private lateinit var colonna: LinearLayout

    private var tts: TextToSpeech? = null
    private var ttsPronto = false

    override fun onCreate(statoSalvato: Bundle?) {
        super.onCreate(statoSalvato)

        rapporto = TextView(this).apply {
            setTextColor(Color.parseColor("#E0E0E0"))
            textSize = 12f
            typeface = android.graphics.Typeface.MONOSPACE
            setPadding(24, 24, 24, 48)
            setTextIsSelectable(true)
        }

        colonna = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 48, 24, 24)
            addView(titolo("Misure del telefono"))
            addView(pulsante("Rifai tutte le misure") { misuraTutto() })
            addView(pulsante("Prova il riconoscimento SUL DISPOSITIVO") { provaAsr(locale = true) })
            addView(pulsante("Prova il riconoscimento NORMALE") { provaAsr(locale = false) })
            addView(pulsante("Scarica il modello italiano") { scaricaModello() })
            addView(pulsante("Prova la voce (TTS)") { provaTts() })
            addView(pulsante("Esenzione batteria") { apriEsenzioneBatteria() })
            addView(rapporto)
        }

        setContentView(ScrollView(this).apply {
            setBackgroundColor(Color.parseColor("#101010"))
            addView(
                colonna,
                ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                ),
            )
        })

        // Il microfono si chiede subito: senza, metà delle prove fallirebbe per
        // una ragione che non c'entra niente con quello che stiamo misurando.
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)
            != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), RICHIESTA_MICROFONO)
        }

        avviaTts()
        misuraTutto()
    }

    override fun onDestroy() {
        super.onDestroy()
        tts?.shutdown()
        riconoscitore?.destroy()
    }

    // ── il rapporto ─────────────────────────────────────────────────────────

    private fun riga(testo: String) {
        Log.i(TAG, testo)
        runOnUiThread { rapporto.append("$testo\n") }
    }

    private fun sezione(nome: String) {
        riga("")
        riga("── $nome " + "─".repeat(maxOf(0, 46 - nome.length)))
    }

    /** `true`/`false` scritti come li leggerebbe una persona. */
    private fun si(valore: Boolean) = if (valore) "SÌ" else "NO"

    // ── le misure che non chiedono niente a nessuno ─────────────────────────

    private fun misuraTutto() {
        rapporto.text = ""
        riga("Misure — ${SimpleDateFormat("dd/MM HH:mm:ss", Locale.ITALY).format(Date())}")

        misuraDispositivo()
        misuraRete()
        misuraRiconoscimento()
        misuraVoci()
        misuraFotocamere()
        misuraBatteria()

        riga("")
        riga("Ora premi i pulsanti: le bandiere qui sopra dicono cosa il")
        riga("sistema dichiara, non cosa succede quando ci provi.")
        riga("")
        riga("LA PROVA CHE CONTA: rifare tutto in MODALITÀ AEREO.")
        riga("Con la rete accesa, locale e remoto sono indistinguibili.")
    }

    private fun misuraDispositivo() {
        sezione("Dispositivo")
        riga("modello      ${Build.MANUFACTURER} ${Build.MODEL}")
        riga("Android      ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})")
        riga("targetSdk    ${applicationInfo.targetSdkVersion}")
        val servizi = runCatching {
            packageManager.getPackageInfo("com.google.android.gms", 0).versionName
        }.getOrNull()
        riga("Play Services ${servizi ?: "ASSENTI"}")
    }

    /**
     * Lo stato della rete non è un dettaglio d'ambiente: è **la variabile di
     * controllo** di tutto il resto del rapporto.
     */
    private fun misuraRete() {
        sezione("Rete  ← la variabile di controllo")
        val gestore = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val rete = gestore.activeNetwork
        val capacita = rete?.let { gestore.getNetworkCapabilities(it) }
        if (capacita == null) {
            riga("connessione  NESSUNA  ← ottimo: le prove che riescono sono locali")
            return
        }
        val come = when {
            capacita.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "Wi-Fi"
            capacita.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "dati mobili"
            else -> "altro"
        }
        val vera = capacita.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        riga("connessione  $come, internet raggiungibile: ${si(vera)}")
        riga("             ← con la rete accesa non puoi distinguere")
        riga("               un riconoscimento locale da uno remoto")
    }

    private fun misuraRiconoscimento() {
        sezione("Riconoscimento vocale — dichiarato")
        riga("riconoscimento disponibile      ${si(SpeechRecognizer.isRecognitionAvailable(this))}")
        riga("sul dispositivo disponibile     ${si(SpeechRecognizer.isOnDeviceRecognitionAvailable(this))}")

        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            riga("l'elenco delle lingue installate richiede Android 13")
            return
        }
        elencaLingue()
    }

    /**
     * Quali lingue il motore locale ha **installate**, non quali supporta.
     *
     * La distinzione è tutta qui: `supportedOnDeviceLanguages` dice cosa
     * potrebbe scaricare, `installedOnDeviceLanguages` cosa può usare adesso.
     * Un italiano supportato ma non installato è un italiano che, senza rete,
     * non capisce niente.
     */
    private fun elencaLingue() {
        val riconoscitore = runCatching {
            SpeechRecognizer.createOnDeviceSpeechRecognizer(this)
        }.getOrElse {
            riga("✗ nessun riconoscitore sul dispositivo: ${it.message}")
            return
        }

        riconoscitore.checkRecognitionSupport(
            intentoDiAscolto(),
            mainExecutor,
            object : RecognitionSupportCallback {
                override fun onSupportResult(supporto: RecognitionSupport) {
                    sezione("Lingue del motore locale")
                    val installate = supporto.installedOnDeviceLanguages
                    riga("installate   ${installate.ifEmpty { listOf("(nessuna)") }}")
                    riga("in corso     ${supporto.pendingOnDeviceLanguages}")
                    riga("supportate   ${supporto.supportedOnDeviceLanguages}")
                    riga("solo online  ${supporto.onlineLanguages}")
                    riga("")
                    val italiano = installate.any { it.startsWith("it") }
                    riga(
                        if (italiano) "→ ITALIANO INSTALLATO: l'agente può ascoltare offline."
                        else "→ italiano NON installato. Premi «Scarica il modello»."
                    )
                    riconoscitore.destroy()
                }

                override fun onError(errore: Int) {
                    riga("✗ non riesco a leggere le lingue: ${nomeErrore(errore)}")
                    riconoscitore.destroy()
                }
            },
        )
    }

    /**
     * Chi aspetta che il motore TTS finisca di accendersi.
     *
     * `TextToSpeech` si inizializza in modo asincrono, e alla prima misura ha
     * risposto «non sono pronto» — una riga che dava la colpa al telefono per
     * un difetto dello strumento. Una misura che arriva troppo presto non è
     * una misura mancante: è una misura **sbagliata**, e le due si confondono
     * benissimo nel rapporto.
     */
    private var attesaTts: (() -> Unit)? = null

    private fun misuraVoci() {
        sezione("Sintesi vocale — voci italiane")
        val motore = tts
        if (motore == null || !ttsPronto) {
            riga("aspetto che il motore TTS si accenda…")
            attesaTts = { misuraVoci() }
            return
        }
        riga("motore       ${motore.defaultEngine}")

        val voci: Set<Voice> = runCatching { motore.voices }.getOrNull().orEmpty()
        val italiane = voci.filter { it.locale.language == "it" }
        if (italiane.isEmpty()) {
            riga("✗ nessuna voce italiana")
            return
        }

        var offline = 0
        italiane.sortedBy { it.name }.forEach { voce ->
            val daScaricare = voce.features.contains(
                TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED
            )
            val rete = voce.isNetworkConnectionRequired
            if (!rete && !daScaricare) offline++
            riga(
                "  ${voce.name.padEnd(28).take(28)} " +
                    "rete:${if (rete) "SÌ" else "no "} " +
                    "installata:${if (daScaricare) "NO " else "sì "} " +
                    "qualità:${voce.quality}"
            )
        }
        riga("")
        riga(
            if (offline > 0) "→ $offline voci italiane OFFLINE: l'agente può parlare senza rete."
            else "→ nessuna voce italiana offline. Vanno scaricate dalle impostazioni."
        )
    }

    /**
     * Della fotocamera qui interessa poco: che ci sia, e quanto grande scatta.
     * `CameraManager` risponde senza chiedere il permesso, quindi la misura
     * non disturba nessuno.
     */
    private fun misuraFotocamere() {
        sezione("Fotocamere")
        val gestore = getSystemService(Context.CAMERA_SERVICE) as CameraManager
        runCatching {
            gestore.cameraIdList.forEach { id ->
                val caratteristiche = gestore.getCameraCharacteristics(id)
                val dove = when (caratteristiche.get(CameraCharacteristics.LENS_FACING)) {
                    CameraCharacteristics.LENS_FACING_FRONT -> "frontale"
                    CameraCharacteristics.LENS_FACING_BACK -> "posteriore"
                    else -> "altro"
                }
                val piuGrande = caratteristiche
                    .get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
                    ?.getOutputSizes(ImageFormat.JPEG)
                    ?.maxByOrNull { it.width.toLong() * it.height }
                riga("  camera $id  $dove  max ${piuGrande ?: "?"}")
            }
        }.onFailure { riga("✗ non riesco a leggere le fotocamere: ${it.message}") }
    }

    /**
     * Su Samsung è la misura che deciderà se l'agente vive per mesi o smette
     * di rispondere ogni tanto senza che nessuno capisca perché.
     */
    private fun misuraBatteria() {
        sezione("Batteria e background")
        val alimentazione = getSystemService(Context.POWER_SERVICE) as PowerManager
        val esente = alimentazione.isIgnoringBatteryOptimizations(packageName)
        riga("esente da ottimizzazione   ${si(esente)}")
        if (!esente) {
            riga("→ su Samsung serve anche: Batteria → Limiti uso in background")
            riga("  → «App che non entrano mai in sospensione»")
        }
    }

    // ── le prove vere ───────────────────────────────────────────────────────

    private var riconoscitore: SpeechRecognizer? = null

    private fun intentoDiAscolto() =
        Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(
                RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                RecognizerIntent.LANGUAGE_MODEL_FREE_FORM,
            )
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "it-IT")
        }

    /**
     * Prova ad ascoltare davvero, e cronometra.
     *
     * Il tempo conta quanto il testo: un riconoscimento locale risponde in
     * poche centinaia di millisecondi, uno che passa dalla rete ci mette di
     * più. Se i due numeri sono uguali, il «locale» non lo era.
     */
    private fun provaAsr(locale: Boolean) {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)
            != PackageManager.PERMISSION_GRANTED
        ) {
            riga("✗ manca il permesso microfono")
            return
        }

        riconoscitore?.destroy()
        val nuovo = runCatching {
            if (locale) SpeechRecognizer.createOnDeviceSpeechRecognizer(this)
            else SpeechRecognizer.createSpeechRecognizer(this)
        }.getOrElse {
            riga("✗ non riesco a creare il riconoscitore: ${it.message}")
            return
        }
        riconoscitore = nuovo

        sezione(if (locale) "Prova ASR sul dispositivo" else "Prova ASR normale")
        riga("PARLA ADESSO — di' una frase in italiano")
        val inizio = System.currentTimeMillis()

        nuovo.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(parametri: Bundle?) {
                riga("  microfono aperto dopo ${System.currentTimeMillis() - inizio}ms")
            }

            override fun onResults(risultati: Bundle?) {
                val trascritto = risultati
                    ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull()
                riga("  ← \"$trascritto\"  dopo ${System.currentTimeMillis() - inizio}ms")
                riga("  (senza rete questo numero è la prova che era locale)")
            }

            override fun onError(errore: Int) {
                riga("  ✗ ${nomeErrore(errore)}  dopo ${System.currentTimeMillis() - inizio}ms")
            }

            override fun onBeginningOfSpeech() = Unit
            override fun onEndOfSpeech() = Unit
            override fun onRmsChanged(valore: Float) = Unit
            override fun onBufferReceived(dati: ByteArray?) = Unit
            override fun onPartialResults(parziali: Bundle?) = Unit
            override fun onEvent(tipo: Int, extra: Bundle?) = Unit
        })

        nuovo.startListening(intentoDiAscolto())
    }

    /** Scarica il modello italiano locale, se il sistema lo permette. */
    private fun scaricaModello() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            riga("✗ lo scaricamento del modello richiede Android 13")
            return
        }
        sezione("Scaricamento del modello italiano")
        val nuovo = runCatching {
            SpeechRecognizer.createOnDeviceSpeechRecognizer(this)
        }.getOrElse {
            riga("✗ ${it.message}")
            return
        }
        riga("chiesto lo scaricamento di it-IT…")
        nuovo.triggerModelDownload(
            intentoDiAscolto(),
            mainExecutor,
            object : ModelDownloadListener {
                override fun onProgress(percentuale: Int) = riga("  $percentuale%")
                override fun onSuccess() {
                    riga("  ✓ scaricato. Rifai le misure per confermarlo.")
                    nuovo.destroy()
                }
                override fun onScheduled() = riga("  messo in coda dal sistema")
                override fun onError(errore: Int) {
                    riga("  ✗ ${nomeErrore(errore)}")
                    nuovo.destroy()
                }
            },
        )
    }

    private fun avviaTts() {
        tts = TextToSpeech(this) { stato ->
            ttsPronto = stato == TextToSpeech.SUCCESS
            if (!ttsPronto) {
                riga("✗ il motore TTS non è partito (stato $stato)")
                attesaTts = null
                return@TextToSpeech
            }
            // Il callback arriva su un thread suo: la misura tocca la
            // schermata, quindi va riportata su quello principale.
            runOnUiThread { attesaTts?.invoke().also { attesaTts = null } }
        }
    }

    /**
     * Dice una frase e riferisce **quando ha finito**, non quando ha
     * cominciato. È la lezione più cara del temi: tre `speak()` in 133
     * millisecondi, nessuna pronunciata, e il sistema che le dava tutte per
     * riuscite.
     */
    private fun provaTts() {
        val motore = tts
        if (motore == null || !ttsPronto) {
            riga("✗ il motore TTS non è pronto")
            return
        }
        sezione("Prova della voce")
        val disponibile = motore.setLanguage(Locale.ITALY)
        riga("setLanguage(it-IT) → " + when (disponibile) {
            TextToSpeech.LANG_MISSING_DATA -> "DATI MANCANTI"
            TextToSpeech.LANG_NOT_SUPPORTED -> "NON SUPPORTATA"
            else -> "ok"
        })
        riga("voce scelta   ${runCatching { motore.voice?.name }.getOrNull()}")

        val inizio = System.currentTimeMillis()
        motore.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(id: String?) =
                riga("  comincia dopo ${System.currentTimeMillis() - inizio}ms")
            override fun onDone(id: String?) =
                riga("  ✓ finita dopo ${System.currentTimeMillis() - inizio}ms")
            @Deprecated("richiesto dalla classe base")
            override fun onError(id: String?) = riga("  ✗ fallita")
            override fun onError(id: String?, codice: Int) = riga("  ✗ fallita (codice $codice)")
        })
        motore.speak(
            "Ciao. Se mi senti senza rete, posso parlare in casa tua.",
            TextToSpeech.QUEUE_FLUSH,
            null,
            "prova",
        )
    }

    private fun apriEsenzioneBatteria() {
        runCatching {
            startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
        }.onFailure { riga("✗ non riesco ad aprire le impostazioni: ${it.message}") }
    }

    // ── strumenti ───────────────────────────────────────────────────────────

    /**
     * I codici d'errore del riconoscimento, in parole.
     *
     * Non è cortesia: `ERROR_NO_MATCH` e `ERROR_NETWORK` significano due cose
     * opposte per quello che stiamo misurando, e distinguere `8` da `2`
     * guardando un numero è il modo di sbagliare conclusione.
     */
    private fun nomeErrore(codice: Int): String = when (codice) {
        SpeechRecognizer.ERROR_AUDIO -> "problema audio"
        SpeechRecognizer.ERROR_CLIENT -> "errore del client"
        SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "permessi insufficienti"
        SpeechRecognizer.ERROR_NETWORK -> "RETE — non era locale"
        SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "RETE scaduta — non era locale"
        SpeechRecognizer.ERROR_NO_MATCH -> "non ha capito (ma ha ascoltato)"
        SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> "riconoscitore occupato"
        SpeechRecognizer.ERROR_SERVER -> "errore del server — non era locale"
        SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "silenzio"
        SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED -> "lingua non supportata"
        SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE -> "LINGUA NON INSTALLATA"
        SpeechRecognizer.ERROR_SERVER_DISCONNECTED -> "server disconnesso"
        SpeechRecognizer.ERROR_TOO_MANY_REQUESTS -> "troppe richieste"
        SpeechRecognizer.ERROR_CANNOT_CHECK_SUPPORT -> "non posso verificare il supporto"
        else -> "errore $codice"
    }

    private fun titolo(testo: String) = TextView(this).apply {
        text = testo
        textSize = 24f
        setTextColor(Color.parseColor("#40E0D0"))
        setPadding(0, 0, 0, 24)
    }

    private fun pulsante(testo: String, azione: () -> Unit) = Button(this).apply {
        text = testo
        textSize = 15f
        setOnClickListener { azione() }
    }

    private companion object {
        const val TAG = "Misure"
        const val RICHIESTA_MICROFONO = 1
    }
}
