package it.agentifisici.totem.voce

import android.util.Log
import org.json.JSONObject
import org.vosk.Model
import org.vosk.Recognizer
import org.vosk.android.RecognitionListener
import org.vosk.android.SpeechService
import java.io.File

/**
 * Sta in ascolto tutto il giorno e si sveglia su **«Ehi Domus»**.
 *
 * **Perché non basta [Orecchio].** Il riconoscitore di Android è un motore a
 * colpo singolo: lo apri, ti dà una frase, si chiude. Tenerlo acceso sedici
 * ore vorrebbe dire mandare audio alla rete di continuo e consumare la
 * batteria per nulla. Vosk fa l'altro mestiere: gira **dentro il telefono**,
 * non manda niente da nessuna parte, e aspetta.
 *
 * **Perché un modello con il 17% di errore va benissimo.** Il modello
 * italiano piccolo dichiara un WER fra 17% e 26% su parlato libero. Qui non
 * c'è parlato libero: la grammatica è ristretta a **due possibilità** — la
 * parola di richiamo e «qualunque altra cosa». Su due possibilità il compito
 * non è trascrivere, è distinguere, e quel numero non si applica. È un
 * campanello, non un dattilografo.
 *
 * **Perché la parola non è una sola.** «Domus» è latino, e un modello
 * addestrato sull'italiano parlato può consegnarlo come «domos», «domas» o
 * «do mus». Elencarle tutte nella grammatica non è una toppa: è il modo in
 * cui si dice a Vosk «questi suoni, comunque li scriva, sono il nome di
 * casa». Vedi [RICHIAMI].
 */
class Richiamo(
    private val cartellaDelModello: File?,
    private val log: (String) -> Unit,
    private val onChiamato: () -> Unit,
) {

    private var modello: Model? = null
    private var servizio: SpeechService? = null

    @Volatile var acceso: Boolean = false
        private set

    /** Se il modello è sul telefono. Senza, il Totem funziona ma non ha nome. */
    fun modelloPresente(): Boolean = cartellaDelModello?.isDirectory == true

    /**
     * Accende l'ascolto continuo.
     *
     * **Non fa niente se il modello manca**, e non è un guasto: è un Totem che
     * si usa toccandolo, esattamente com'era prima. Un apparecchio che si
     * rifiuta di partire perché gli manca un di più è peggio di uno che parte
     * con meno.
     */
    fun accendi() {
        if (acceso) return
        val cartella = cartellaDelModello
        if (cartella == null || !cartella.isDirectory) {
            log("richiamo: manca il modello, si usa il tocco")
            return
        }
        try {
            val m = modello ?: Model(cartella.absolutePath).also { modello = it }
            // **16 kHz non è una preferenza**: è la frequenza a cui il modello
            // è stato addestrato. Dargliene un'altra non dà un errore, dà
            // risultati sbagliati.
            val riconoscitore = Recognizer(m, FREQUENZA, grammatica())
            servizio = SpeechService(riconoscitore, FREQUENZA).also {
                it.startListening(ascoltatore)
            }
            acceso = true
            log("richiamo: in ascolto di «$PAROLA»")
        } catch (errore: Exception) {
            Log.e(TAG, "il richiamo non parte", errore)
            log("richiamo: non parte — ${errore.message}")
        }
    }

    /**
     * Spegne l'ascolto.
     *
     * **Va spento mentre il Totem parla o ascolta davvero.** Due cose che
     * contendono lo stesso microfono non si spartiscono: una delle due non
     * riceve niente, e non lo dice.
     */
    fun spegni() {
        if (!acceso) return
        runCatching { servizio?.stop() }
        servizio = null
        acceso = false
        log("richiamo: sospeso")
    }

    fun chiudi() {
        spegni()
        runCatching { modello?.close() }
        modello = null
    }

    /**
     * La grammatica: la parola di richiamo, le sue varianti, e `[unk]`.
     *
     * **`[unk]` non è un dettaglio.** Senza, Vosk deve per forza ricondurre
     * ogni suono a una delle parole elencate, e qualunque frase detta in
     * cucina diventa «ehi domus». È la differenza fra un apparecchio che
     * aspetta il suo nome e uno che si sveglia quando tossisci.
     *
     * **E le esche non sono un dettaglio nemmeno loro.** Misurato in casa:
     * dicendo «Ehi temi» al robot, si svegliava *anche* il Totem. Non era il
     * filtro troppo largo — era la grammatica troppo stretta. In un
     * vocabolario chiuso ogni suono deve finire da qualche parte, e «ehi
     * temi» condivide l'attacco col nome di casa: senza una casella propria
     * veniva archiviato nella più vicina. `[unk]` non bastava, perché una
     * parola *quasi* uguale a una elencata non somiglia all'ignoto.
     *
     * La cura non è stringere il confronto, è **allargare il vocabolario**:
     * si insegna a Vosk anche il nome del robot, e poi non gli si apre.
     */
    private fun grammatica(): String =
        (RICHIAMI + ESCHE + "[unk]").joinToString(prefix = "[", postfix = "]") { "\"$it\"" }

    private val ascoltatore = object : RecognitionListener {

        /**
         * **Si risponde al parziale, non al definitivo.**
         *
         * Il risultato definitivo arriva quando Vosk decide che il parlato è
         * finito — un attimo dopo, che su una parola di richiamo si sente
         * tutto. Il parziale arriva mentre la si sta ancora dicendo.
         */
        override fun onPartialResult(ipotesi: String?) {
            val detto = campo(ipotesi, "partial") ?: return
            if (contiene(detto)) scattato(detto)
        }

        override fun onResult(ipotesi: String?) {
            val detto = campo(ipotesi, "text") ?: return
            if (contiene(detto)) scattato(detto)
        }

        override fun onFinalResult(ipotesi: String?) = Unit
        override fun onTimeout() = Unit

        override fun onError(errore: Exception?) {
            Log.e(TAG, "richiamo in errore", errore)
            log("richiamo in errore: ${errore?.message}")
            acceso = false
        }
    }

    private var ultimoScatto = 0L

    /**
     * **Un richiamo per volta.** Il parziale e il definitivo della stessa
     * parola arrivano a pochi decimi l'uno dall'altro: senza questo, dire il
     * nome una volta aprirebbe il microfono due.
     */
    private fun scattato(detto: String) {
        val ora = System.currentTimeMillis()
        if (ora - ultimoScatto < PAUSA_FRA_DUE_RICHIAMI_MS) return
        ultimoScatto = ora
        log("richiamo: «$detto»")
        onChiamato()
    }

    /**
     * **Prima si guarda se e` un'esca.** Un parziale puo` contenere «ehi
     * temi» mentre il modello sta ancora decidendo: se si cercasse solo il
     * richiamo, «ehi temi» non verrebbe trovato e la frase proseguirebbe
     * fino a somigliare a qualcos'altro.
     */
    private fun contiene(detto: String): Boolean {
        if (ESCHE.any { detto.contains(it) }) {
            log("richiamo: «$detto» — e` il robot, non io")
            return false
        }
        return RICHIAMI.any { detto.contains(it) }
    }

    private fun campo(json: String?, nome: String): String? =
        runCatching { JSONObject(json ?: return null).optString(nome).trim() }
            .getOrNull()
            ?.takeIf { it.isNotEmpty() }

    companion object {
        private const val TAG = "Totem.Richiamo"
        private const val FREQUENZA = 16_000f
        private const val PAUSA_FRA_DUE_RICHIAMI_MS = 2_000L

        /** Come si chiama, per chi parla. */
        const val PAROLA = "Ehi Domus"

        /**
         * Come può arrivare, per chi ascolta.
         *
         * Da misurare sul campo: queste sono le forme plausibili per un
         * modello addestrato sull'italiano che incontra una parola latina.
         * L'elenco si corregge con quello che il registro mostra davvero, non
         * con quello che sembra ragionevole adesso.
         */
        val RICHIAMI = listOf("ehi domus", "ehi domos", "ehi domas", "ei domus", "hey domus")

        /**
         * Nomi che Vosk deve **saper riconoscere senza rispondere**.
         *
         * In questa casa vivono due apparecchi che si chiamano, e il robot
         * risponde al suo. Il Totem deve poter distinguere «Ehi temi» dal
         * proprio nome, e per distinguerlo deve conoscerlo: una parola che
         * non esiste nel vocabolario non viene scartata, viene **scambiata**.
         */
        val ESCHE = listOf("ehi temi", "ei temi", "hey temi", "ehi tami")
    }
}
