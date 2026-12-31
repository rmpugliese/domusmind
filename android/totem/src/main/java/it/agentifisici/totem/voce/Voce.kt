package it.agentifisici.totem.voce

import android.content.Context
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import java.util.Locale
import java.util.UUID

/**
 * La voce del Totem.
 *
 * Sul robot il parlato passava dall'SDK di temi; qui è `android.speech.tts`,
 * cioè Android puro, servito dal motore di Google che su questo telefono è già
 * installato.
 *
 * **Una differenza grossa rispetto al robot, in meglio:** `TextToSpeech`
 * accoda da solo con [TextToSpeech.QUEUE_ADD]. Sul temi no — due `speak()`
 * ravvicinate si rovinavano a vicenda e non se ne sentiva nessuna, e per
 * questo l'app del robot ha una fila scritta a mano. Qui quella fila non
 * serve, e non la copio: copiare una difesa contro un difetto che non c'è
 * significa portarsi dietro codice che nessuno saprà più perché esiste.
 *
 * Quello che invece **vale su tutti e due i corpi** è il controllo sul vuoto:
 * alla prima prova dell'app del robot è stata pronunciata ad alta voce la
 * parola «null», arrivata da una risposta senza testo. È l'ultima porta prima
 * dell'altoparlante, e conviene che sia chiusa ovunque.
 */
class Voce(
    contesto: Context,
    private val onPronta: (Boolean, String) -> Unit,
    private val onFinita: (id: String, intera: Boolean) -> Unit = { _, _ -> },
    /**
     * Chiamata quando il Totem comincia e smette di parlare.
     *
     * Serve al volto, non al testo: la bocca si muove mentre c'e` una frase
     * in corso. Arriva dal thread del sintetizzatore, quindi chi la riceve
     * deve passare al proprio thread prima di toccare lo schermo.
     */
    private val onParla: (Boolean) -> Unit = {},
) {

    private var motore: TextToSpeech? = null

    /** `true` quando il motore è pronto **e** ha una voce italiana. */
    @Volatile var pronta: Boolean = false
        private set

    /**
     * Quante frasi sono in bocca adesso.
     *
     * Un conteggio e non un sì/no, perche` `QUEUE_ADD` accoda: due frasi di
     * fila sono due `onStart` e due `onDone`, e un booleano si spegnerebbe
     * alla fine della prima lasciando il volto fermo mentre la seconda parla.
     */
    private val inBocca = java.util.concurrent.atomic.AtomicInteger(0)

    /** Se in questo istante c'e` una frase in bocca al Totem. */
    val staParlando: Boolean get() = inBocca.get() > 0

    init {
        motore = TextToSpeech(contesto) { stato ->
            if (stato != TextToSpeech.SUCCESS) {
                Log.e(TAG, "motore di sintesi non disponibile (stato $stato)")
                onPronta(false, "motore di sintesi non disponibile")
                return@TextToSpeech
            }
            val tts = motore ?: return@TextToSpeech
            // **La lingua si verifica, non si suppone.** Un motore presente non
            // vuol dire una voce italiana scaricata: senza questo controllo il
            // Totem direbbe le frasi con la pronuncia inglese, che è peggio del
            // silenzio perché sembra che funzioni.
            val esito = tts.setLanguage(Locale.ITALIAN)
            if (esito == TextToSpeech.LANG_MISSING_DATA || esito == TextToSpeech.LANG_NOT_SUPPORTED) {
                Log.e(TAG, "voce italiana non disponibile (esito $esito)")
                onPronta(false, "manca la voce italiana")
                return@TextToSpeech
            }
            tts.setOnUtteranceProgressListener(ascoltatore)
            pronta = true
            val nome = tts.voice?.name ?: "voce predefinita"
            Log.i(TAG, "voce pronta: $nome")
            onPronta(true, nome)
        }
    }

    /**
     * Pronuncia una frase, e restituisce l'identificativo con cui l'esito
     * tornerà indietro.
     *
     * `null` se non c'era niente da dire o la voce non è pronta: chi chiama
     * deve poter distinguere «non detto» da «detto», perché su quello si
     * decide se un passo di un piano è riuscito.
     */
    fun di(testo: String?): String? {
        if (testo.isNullOrBlank() || testo == "null") {
            Log.w(TAG, "frase ignorata: vuota o non valida ($testo)")
            return null
        }
        val tts = motore
        if (tts == null || !pronta) {
            Log.w(TAG, "frase ignorata: la voce non è pronta")
            return null
        }
        val id = UUID.randomUUID().toString()
        Log.d(TAG, "dico [${id.take(8)}]: $testo")
        tts.speak(testo, TextToSpeech.QUEUE_ADD, null, id)
        return id
    }

    /** Zittisce tutto, anche ciò che è in fila. Per chi ha detto «fermati». */
    fun taci() {
        motore?.stop()
        // **Si azzera a mano.** `stop()` svuota anche la fila, e per cio` che
        // non era ancora cominciato non arriva nessun `onStop`: senza questa
        // riga il conteggio resterebbe sopra lo zero e il volto continuerebbe
        // a muovere la bocca a Totem zitto.
        if (inBocca.getAndSet(0) > 0) onParla(false)
    }

    fun chiudi() {
        motore?.stop()
        motore?.shutdown()
        motore = null
        pronta = false
    }

    private val ascoltatore = object : UtteranceProgressListener() {
        override fun onStart(id: String?) {
            if (inBocca.incrementAndGet() == 1) onParla(true)
        }

        /** Una frase in meno in bocca, comunque sia finita. */
        private fun unaInMeno() {
            if (inBocca.updateAndGet { if (it > 0) it - 1 else 0 } == 0) onParla(false)
        }

        override fun onDone(id: String?) {
            Log.d(TAG, "finita [${id?.take(8)}]")
            unaInMeno()
            if (id != null) onFinita(id, true)
        }

        /**
         * Chiamata quando la frase si interrompe — `stop()`, o un guasto.
         *
         * **Una frase troncata non è una frase detta**, ed è la lezione più
         * cara che l'app del robot ha pagato: il 30 ottobre 2026 una frase da
         * 172 caratteri è durata 4 secondi invece di 14, e nel registro il
         * passo risultava riuscito. Qui l'informazione c'è fin dal primo
         * giorno.
         */
        @Deprecated("Deprecata in Android, ma è quella che arriva su API < 21")
        override fun onError(id: String?) {
            Log.w(TAG, "interrotta [${id?.take(8)}]")
            unaInMeno()
            if (id != null) onFinita(id, false)
        }

        override fun onError(id: String?, codice: Int) {
            Log.w(TAG, "interrotta [${id?.take(8)}] (codice $codice)")
            unaInMeno()
            if (id != null) onFinita(id, false)
        }

        override fun onStop(id: String?, interrotta: Boolean) {
            Log.w(TAG, "fermata [${id?.take(8)}]")
            unaInMeno()
            if (id != null) onFinita(id, false)
        }
    }

    private companion object {
        const val TAG = "Totem.Voce"
    }
}
