package it.agentifisici.totem.voce

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.util.Log

/**
 * L'orecchio del Totem.
 *
 * **Qui il telefono è più semplice del robot, non più complicato.** Sul temi
 * il parlato arriva dall'SDK — `Robot.AsrListener` — insieme a una wake word
 * e a un NLU nativo che, quando decide che una frase è sua, la trattiene: è
 * per questo che il robot ha bisogno della kiosk mode con `OVERRIDE_NLU`,
 * altrimenti `onAsrResult` non scatta affatto. Sul telefono nessuno scippa
 * niente: `SpeechRecognizer` consegna quello che ha sentito, e basta.
 *
 * **Non è Vosk, e non serve che lo sia.** Vosk serve per l'altra metà del
 * problema — stare in ascolto tutto il giorno aspettando «Ehi Domus» senza
 * mangiarsi la batteria — che è un lavoro di tutt'altra natura. Per
 * trascrivere una frase dopo un tocco, il riconoscitore che il telefono ha
 * già è migliore e costa zero.
 *
 * Due vincoli di `SpeechRecognizer` che non si vedono dalla documentazione e
 * si pagano subito:
 *
 * - **Vive sul thread principale.** Creato o chiamato altrove non si lamenta:
 *   non consegna mai un risultato.
 * - **Uno alla volta.** Due `startListening()` sovrapposti lasciano il
 *   microfono aperto e il secondo risultato non arriva. Da qui il controllo
 *   su [inAscolto], che non è prudenza ma necessità.
 */
class Orecchio(
    private val contesto: Context,
    private val log: (String) -> Unit,
) {

    private var motore: SpeechRecognizer? = null
    private val orologio = Handler(Looper.getMainLooper())

    /** Fino a quando vale la pena riaprire il microfono. */
    private var scadenza: Long = 0L

    /** Se il microfono è aperto adesso. */
    @Volatile var inAscolto: Boolean = false
        private set

    private var onTesto: (String) -> Unit = {}
    private var onErrore: (String) -> Unit = {}

    /**
     * Apre il microfono e consegna la frase trascritta.
     *
     * Va chiamato dal thread principale. Chi ascolta deve **aver smesso di
     * parlare**: il microfono sente l'altoparlante, e un Totem che si
     * trascrive da solo è il modo più rapido di mandare una frase senza senso
     * al modello.
     */
    fun ascolta(
        onTesto: (String) -> Unit,
        onErrore: (String) -> Unit,
        attesaMs: Int = ATTESA_NORMALE_MS,
    ) {
        if (inAscolto) {
            log("  microfono già aperto, ignoro")
            return
        }
        if (!SpeechRecognizer.isRecognitionAvailable(contesto)) {
            onErrore("questo telefono non ha un riconoscitore vocale")
            return
        }
        this.onTesto = onTesto
        this.onErrore = onErrore
        scadenza = SystemClock.elapsedRealtime() + attesaMs

        apri()
    }

    private fun apri() {
        val m = motore ?: SpeechRecognizer.createSpeechRecognizer(contesto).also {
            it.setRecognitionListener(ascoltatore)
            motore = it
        }
        inAscolto = true
        m.startListening(
            Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                    RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                // **La lingua si dice, non si eredita.** Senza questo il
                // riconoscitore usa quella di sistema: giusta oggi, sbagliata
                // il giorno in cui qualcuno tocca le impostazioni del telefono.
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, "it-IT")
                putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
                putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, contesto.packageName)
            }
        )
    }

    /**
     * Dice se il telefono sa riconoscere **senza rete**.
     *
     * Non e` una curiosita`: se la risposta e` no, un Totem senza linea e`
     * sordo, e questo va saputo prima che capiti.
     */
    fun senzaRete(): Boolean =
        android.os.Build.VERSION.SDK_INT >= 33 &&
            SpeechRecognizer.isOnDeviceRecognitionAvailable(contesto)

    /** Chiude il microfono senza aspettare. Per chi ha detto «lascia stare». */
    fun smetti() {
        scadenza = 0L
        orologio.removeCallbacksAndMessages(null)
        runCatching { motore?.cancel() }
        inAscolto = false
    }

    fun chiudi() {
        scadenza = 0L
        orologio.removeCallbacksAndMessages(null)
        runCatching { motore?.destroy() }
        motore = null
        inAscolto = false
    }

    /**
     * Riapre il microfono finche' c'e` tempo, poi si arrende.
     *
     * **La pazienza si fa cosi`, non allungando l'utterance.** Il
     * riconoscitore tiene il suo finale naturale — quello che riconosce bene —
     * e chi non ha ancora cominciato a parlare trova il microfono di nuovo
     * aperto.
     */
    private fun riprovaOppureArrenditi(motivo: String) {
        if (SystemClock.elapsedRealtime() < scadenza) {
            log("  $motivo, riapro")
            orologio.postDelayed({ apri() }, PAUSA_FRA_DUE_APERTURE_MS)
        } else {
            onErrore(motivo)
        }
    }

    private val ascoltatore = object : RecognitionListener {
        override fun onReadyForSpeech(parametri: Bundle?) = log("  microfono aperto")
        override fun onBeginningOfSpeech() = Unit
        override fun onRmsChanged(valore: Float) = Unit
        override fun onBufferReceived(dati: ByteArray?) = Unit
        override fun onEndOfSpeech() = log("  smesso di sentire")
        override fun onEvent(tipo: Int, parametri: Bundle?) = Unit
        override fun onPartialResults(risultati: Bundle?) = Unit

        override fun onResults(risultati: Bundle?) {
            inAscolto = false
            val frase = risultati
                ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                ?.firstOrNull()
                ?.trim()
            if (frase.isNullOrBlank()) {
                // **Una lista vuota e` un silenzio, non un guasto.** Arriva
                // per la stessa ragione di `ERROR_NO_MATCH` e merita lo
                // stesso trattamento: riaprire finche' c'e` tempo.
                riprovaOppureArrenditi("non ho capito")
            } else {
                Log.i(TAG, "sentito: $frase")
                onTesto(frase)
            }
        }

        /**
         * **I codici si traducono, non si stampano.**
         *
         * «errore 7» non dice niente a nessuno, e il Totem lo direbbe ad alta
         * voce. Tradotti, invece, distinguono le tre cose che capitano
         * davvero: non ha sentito niente, non c'è rete, manca il permesso.
         */
        override fun onError(codice: Int) {
            inAscolto = false

            // **La pazienza si fa riaprendo, non allungando.** Il
            // riconoscitore tiene il suo finale naturale — quello che
            // riconosce bene — e chi non ha ancora cominciato a parlare trova
            // il microfono di nuovo aperto. Solo il silenzio si ripete: un
            // permesso mancante o un motore occupato non migliorano a furia
            // di ritentare.
            val eSilenzio = codice == SpeechRecognizer.ERROR_NO_MATCH ||
                codice == SpeechRecognizer.ERROR_SPEECH_TIMEOUT
            if (eSilenzio) {
                riprovaOppureArrenditi(
                    if (codice == SpeechRecognizer.ERROR_NO_MATCH) "non ho capito"
                    else "non ho sentito niente"
                )
                return
            }

            // **Solo il silenzio si ripete.** Un permesso mancante o un motore
            // occupato non migliorano a furia di ritentare: si dicono subito.
            onErrore(
                when (codice) {
                    SpeechRecognizer.ERROR_NETWORK,
                    SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "il riconoscitore non ha rete"
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS ->
                        "manca il permesso del microfono"
                    SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> "il microfono è occupato"
                    else -> "il riconoscitore ha risposto con l'errore $codice"
                }
            )
        }
    }

    companion object {
        private const val TAG = "Totem.Orecchio"

        /** Un tocco: chi ha appena toccato sta per parlare. */
        const val ATTESA_NORMALE_MS = 5_000

        /**
         * Una domanda dentro un piano: la persona deve prima **capire** che le
         * e` stata fatta. Sul robot sono venti secondi, e la misura sul campo
         * diceva 6,4 s fra la fine della domanda e la risposta — quasi tutti
         * di essere umano che decide cosa dire.
         */
        const val ATTESA_PER_UNA_DOMANDA_MS = 20_000

        /**
         * **Nessun extra di temporizzazione, per misura.**
         *
         * `EXTRA_SPEECH_INPUT_MINIMUM_LENGTH_MILLIS`,
         * `..._COMPLETE_SILENCE_LENGTH_MILLIS` e il suo gemello `POSSIBLY_`
         * sono documentati da Google come «non garantiti». Qui non vengono
         * ignorati: **fanno danno**. Con MINIMUM a 20 s il riconoscitore ha
         * sentito la risposta, ha rilevato la fine tre volte, e` stato
         * costretto a proseguire e ha restituito niente. Tolto quello e
         * lasciati i due del silenzio, ha chiuso al momento giusto e ha
         * restituito **lo stesso** niente. Senza alcun extra, la stessa frase
         * era stata trascritta esatta. Quindi: nessun extra.
         */

        /** Il motore ha bisogno di un attimo fra una chiusura e un'apertura. */
        private const val PAUSA_FRA_DUE_APERTURE_MS = 150L

        /** Quanto silenzio, dopo che ha parlato, vuol dire «ho finito». */
        private const val SILENZIO_CHE_CHIUDE_MS = 1_500
    }
}
