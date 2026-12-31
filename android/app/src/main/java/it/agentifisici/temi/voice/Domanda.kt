package it.agentifisici.temi.voice

import android.os.Handler
import android.util.Log
import com.robotemi.sdk.TtsRequest
import it.agentifisici.temi.actions.Esito
import java.util.UUID

/**
 * Una domanda che **aspetta la risposta**.
 *
 * È la prima capacità il cui esito trasporta un dato invece di limitarsi a
 * riuscire o fallire: `goto_location` può solo arrivare o non arrivare, `ask`
 * torna con quello che la persona ha detto.
 *
 * La sequenza è di quattro tempi, e ognuno viene da una misura sul robot:
 *
 *  1. **si aspetta che il robot abbia la bocca libera.** Nella prima prova sul
 *     campo la domanda partiva 202 ms dopo l'annuncio d'arrivo, e temi chiudeva
 *     entrambe le frasi in poche decine di millisecondi: non ne pronunciava
 *     nessuna. Una `speak()` sopra un'altra non si accoda, le rovina tutte e due;
 *  2. il robot pronuncia la domanda — **4,4 s** per una frase di otto parole;
 *  3. si aspetta il `COMPLETED` **della nostra frase** e solo allora si apre il
 *     microfono. Aspettare un `COMPLETED` qualunque è ciò che ha aperto il
 *     microfono su una domanda mai pronunciata: era la fine dell'annuncio
 *     d'arrivo, non della domanda. Dal `COMPLETED` giusto all'apertura passano
 *     **21 ms**;
 *  4. arriva la risposta — **6,4 s** nella prova, quasi tutti di essere umano
 *     che decide cosa dire.
 *
 * **Il timeout è nostro, per forza.** Misurato: se nessuno risponde, l'ASR non
 * consegna niente — né una stringa vuota né un errore. Semplicemente tace per
 * sempre.
 *
 * **Il silenzio è un fallimento**, e ferma il piano. Non è severità: se alla
 * domanda «mi segui?» non risponde nessuno, proseguire verso la stanza
 * successiva è la cosa sbagliata da fare. Interpretare invece un «no» non
 * spetta al robot — quello è lavoro della piattaforma, che vede l'intera
 * sequenza.
 */
class Domanda(
    private val orologio: Handler,
    private val di: (String) -> TtsRequest?,
    private val staParlando: () -> Boolean,
    private val ascolta: () -> Unit,
    private val dimenticaAscolto: () -> Unit,
    private val chiudiConversazione: () -> Unit,
    private val log: (String) -> Unit,
    private val onEsito: (azioneId: String, esito: Esito, dettaglio: String, risposta: String?) -> Unit,
) {

    private enum class Fase { FERMA, ATTENDE_SILENZIO, PARLA, ASCOLTA }

    /**
     * A chi va la risposta.
     *
     * Quasi sempre a un passo di un piano, che la riporta alla piattaforma. Ma
     * il robot ha anche **domande sue**, che nascono e muoiono quaggiù: la
     * conferma prima di spegnersi non appartiene a nessun piano, e riferirla
     * come esito vorrebbe dire inventare un'azione che nessuno ha chiesto.
     *
     * La meccanica — aspettare la bocca libera, pronunciare, aprire il
     * microfono sul `COMPLETED` giusto, contare il silenzio — è identica nei
     * due casi, ed è il motivo per cui vive in una classe sola: duplicarla
     * significherebbe due sequenze da tenere d'accordo, e questa è già costata
     * quattro correzioni misurate sul campo.
     */
    private sealed class Destinatario {
        data class Passo(val azioneId: String) : Destinatario()
        data class Qui(val quando: (risposta: String?) -> Unit) : Destinatario()
    }

    private var fase = Fase.FERMA
    private var destinatario: Destinatario? = null
    private var testoDomanda = ""
    private var idDomanda: UUID? = null
    private var tAscolto = 0L

    val inCorso: Boolean get() = fase != Fase.FERMA

    /**
     * La domanda è stata decisa ma **nessuno l'ha ancora sentita**.
     *
     * È la finestra fra «il piano ha chiesto di chiedere» e «la domanda è
     * uscita dall'altoparlante»: qui dentro il microfono per la risposta non è
     * aperto, perché si apre sul `COMPLETED` della nostra frase (fase 3 qui
     * sopra). Chi legge questo valore lo usa per sapere che **qualunque cosa
     * arrivi dall'ASR in questo momento non può essere una risposta** — e, se
     * non è una risposta, non è nemmeno un ordine: la persona non sa ancora
     * cosa le è stato chiesto.
     */
    val siStaPronunciando: Boolean
        get() = fase == Fase.ATTENDE_SILENZIO || fase == Fase.PARLA

    fun chiedi(testo: String, azioneId: String) {
        if (inCorso) {
            // Due domande insieme non hanno senso: la risposta finirebbe a
            // quella sbagliata. Meglio dirlo che indovinare.
            onEsito(azioneId, Esito.FAILED, "una domanda è già in corso", null)
            return
        }
        avvia(testo, Destinatario.Passo(azioneId))
    }

    /**
     * Una domanda che il robot fa per conto proprio.
     *
     * `quando` riceve la risposta, oppure `null` se non ne è arrivata
     * nessuna — silenzio, frase vuota, TTS fallito, o qualcuno che ha detto
     * «fermati» nel frattempo. **Viene chiamata sempre**, esattamente una
     * volta: una conferma che non torna indietro lascia chi l'ha chiesta ad
     * aspettare per sempre, ed è il difetto peggiore che possa avere.
     */
    fun chiediQui(testo: String, quando: (risposta: String?) -> Unit) {
        if (inCorso) {
            log("  ✗ non chiedo «$testo»: una domanda è già in corso")
            quando(null)
            return
        }
        avvia(testo, Destinatario.Qui(quando))
    }

    private fun avvia(testo: String, a: Destinatario) {
        destinatario = a
        testoDomanda = testo
        val azioneId = (a as? Destinatario.Passo)?.azioneId ?: "qui"
        Log.d(TAG, "chiedo «$testo» [$azioneId]")
        riarma(GUARDIA_PARLATO_MS)

        if (staParlando()) {
            // Tipicamente l'annuncio d'arrivo del passo precedente: la domanda
            // è il passo successivo dello stesso piano e arriva addosso.
            fase = Fase.ATTENDE_SILENZIO
            log("  aspetto che finisca la frase in corso, poi chiedo")
        } else {
            pronuncia()
        }
    }

    private fun pronuncia() {
        fase = Fase.PARLA
        idDomanda = di(testoDomanda)?.id
        if (idDomanda == null) {
            fallisci("il robot non ha accettato la domanda da pronunciare")
            return
        }
        log("  chiedo: \"$testoDomanda\"")
    }

    /**
     * Una frase è finita. Quale, lo dice l'identificativo.
     *
     * Restituisce `true` se l'evento riguardava questa domanda, e in quel caso
     * chi chiama non deve riportare la schermata a riposo: il ritorno a riposo
     * chiude la conversazione di temi, e con essa il microfono aperto un
     * istante prima. È lo stesso difetto che troncava le risposte lunghe, in
     * un'altra veste.
     */
    fun parlatoFinito(richiesta: TtsRequest): Boolean = when (fase) {
        Fase.ATTENDE_SILENZIO -> {
            // La bocca è libera: ora la domanda può partire da sola.
            pronuncia()
            true
        }

        Fase.PARLA -> when {
            richiesta.id != idDomanda -> false   // la frase di qualcun altro

            richiesta.status != TtsRequest.Status.COMPLETED -> {
                // Aprire il microfono su una domanda che nessuno ha sentito è
                // peggio che fallire: la persona tace perché non le è stato
                // chiesto niente, e noi lo registreremmo come un silenzio suo.
                fallisci("la domanda non è stata pronunciata (${richiesta.status})")
                true
            }

            else -> {
                fase = Fase.ASCOLTA
                tAscolto = System.currentTimeMillis()
                Log.d(TAG, "domanda pronunciata → apro il microfono")
                ascolta()
                riarma(ATTESA_RISPOSTA_MS)
                true
            }
        }

        else -> false
    }

    /**
     * È arrivata una frase dall'ASR.
     *
     * Restituisce `true` se era la risposta alla nostra domanda: chi chiama non
     * deve mandarla alla piattaforma come una frase nuova. «Sì» in risposta a
     * «mi segui?» non è una domanda per il modello, e trattarlo come tale
     * produrrebbe una risposta di cortesia a qualcosa che nessuno ha chiesto.
     *
     * **Anche la stringa vuota conta come risposta mancata.** Nella prova sul
     * robot il silenzio non produceva nulla, ma l'ASR consegna stringhe vuote in
     * altre circostanze, e una risposta vuota non è una risposta.
     */
    fun frase(testo: String): Boolean {
        if (fase != Fase.ASCOLTA) return false

        val ritardo = System.currentTimeMillis() - tAscolto
        val a = concludi()

        if (testo.isBlank()) {
            log("  ✗ risposta vuota dopo ${ritardo}ms")
            when (a) {
                is Destinatario.Passo -> onEsito(a.azioneId, Esito.FAILED, "risposta vuota", null)
                is Destinatario.Qui -> a.quando(null)
                null -> Unit
            }
        } else {
            log("  ← risposta dopo ${ritardo}ms: \"$testo\"")
            when (a) {
                is Destinatario.Passo ->
                    onEsito(a.azioneId, Esito.SUCCESS, "ha risposto: $testo", testo)
                is Destinatario.Qui -> a.quando(testo)
                null -> Unit
            }
        }
        return true
    }

    private val scaduta = Runnable {
        val motivo = if (fase == Fase.ASCOLTA) {
            "nessuna risposta in ${ATTESA_RISPOSTA_MS / 1000}s"
        } else {
            "il robot non è riuscito a pronunciare la domanda"
        }
        fallisci(motivo)
    }

    private fun fallisci(motivo: String) {
        val a = concludi() ?: return
        log("  ✗ $motivo")
        when (a) {
            is Destinatario.Passo -> onEsito(a.azioneId, Esito.FAILED, motivo, null)
            is Destinatario.Qui -> a.quando(null)
        }
    }

    /** Chiude la domanda e restituisce a chi apparteneva. */
    private fun concludi(): Destinatario? {
        orologio.removeCallbacks(scaduta)
        // Se il wakeup non ha mai prodotto la sua wake word, il gateway sta
        // ancora aspettandola e ingoierebbe la prossima vera: va disdetta.
        dimenticaAscolto()
        fase = Fase.FERMA
        idDomanda = null
        chiudiConversazione()
        return destinatario.also { destinatario = null }
    }

    private fun riarma(quanto: Long) {
        orologio.removeCallbacks(scaduta)
        orologio.postDelayed(scaduta, quanto)
    }

    /**
     * Chiude la domanda senza risposta — tipicamente perché qualcuno ha detto
     * «fermati», che ha la precedenza su tutto.
     *
     * Una domanda del robot **riceve comunque il suo `null`**. Prima qui il
     * risultato di `concludi()` veniva buttato via, e per un passo di un piano
     * andava bene — è la piattaforma a rimettere in ordine le cose quando un
     * piano viene fermato. Per una conferma no: chi aspettava di sapere se
     * spegnersi resterebbe ad aspettare, e nessuno gli direbbe mai di no.
     */
    fun annulla() {
        if (!inCorso) return
        val a = concludi()
        if (a is Destinatario.Qui) a.quando(null)
    }

    private companion object {
        const val TAG = "DomusMind.Domanda"

        /**
         * Quanto si aspetta una risposta.
         *
         * Misurato: una risposta pronta arriva in 6,4 secondi, di cui circa 3
         * sono il riconoscimento e il resto è la persona che decide. Venti
         * secondi lasciano spazio a chi ci mette di più senza che un piano
         * resti fermo mezzo minuto per un corridoio vuoto.
         */
        const val ATTESA_RISPOSTA_MS = 20_000L

        /**
         * Guardia su tutto ciò che precede l'ascolto: l'attesa che la bocca si
         * liberi più la domanda stessa. Misurato: 4,4 s per otto parole.
         */
        const val GUARDIA_PARLATO_MS = 30_000L
    }
}
