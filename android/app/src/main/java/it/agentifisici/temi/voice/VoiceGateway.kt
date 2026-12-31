package it.agentifisici.temi.voice

import android.util.Log
import com.robotemi.sdk.Robot
import com.robotemi.sdk.SttLanguage
import com.robotemi.sdk.Robot.TtsListener
import com.robotemi.sdk.TtsRequest
import com.robotemi.sdk.listeners.OnRobotReadyListener
import com.robotemi.sdk.voice.WakeupOrigin

/**
 * Tutto ciò che riguarda la voce, in un posto solo.
 *
 * Il resto dell'applicazione non deve sapere come funziona l'SDK del temi:
 * riceve tre cose — il robot è pronto, qualcuno ha pronunciato la wake word,
 * questa è la frase riconosciuta — e basta.
 *
 * La direzione arriva insieme alla wake word: 0 = davanti, 90 = sinistra,
 * 180 = dietro, 270 = destra, 555 = sconosciuta.
 */
class VoiceGateway(
    private val robot: Robot,
    private val onPronto: (Boolean) -> Unit,
    private val onWakeWord: (direzione: Int) -> Unit,
    private val onFrase: (String) -> Unit,
    private val onFineParlato: (TtsRequest) -> Unit,
    /**
     * Se in questo istante il robot ha qualcosa in bocca, e solo quando la
     * risposta **cambia**.
     *
     * Non è la stessa cosa di [onFineParlato], che riguarda una frase precisa e
     * serve a chi la stava aspettando. Questo riguarda la bocca: con due frasi
     * in fila l'una attaccata all'altra il robot non ha mai smesso di parlare, e
     * il volto non deve richiudere la bocca in mezzo.
     */
    private val onParla: (Boolean) -> Unit = {},
) : OnRobotReadyListener, Robot.WakeupWordListener, Robot.AsrListener {

    /** Per le scadenze di questa classe. Il volto vive sul thread principale. */
    private val orologio = android.os.Handler(android.os.Looper.getMainLooper())

    fun attach() {
        robot.addOnRobotReadyListener(this)
        robot.addTtsListener(ascoltatoreTts)
        robot.addWakeupWordListener(this)
        robot.addAsrListener(this)
    }

    fun detach() {
        robot.removeOnRobotReadyListener(this)
        robot.removeTtsListener(ascoltatoreTts)
        robot.removeWakeupWordListener(this)
        robot.removeAsrListener(this)
    }

    // ── cosa il robot sa di sé ──────────────────────────────────────────────

    /** Le location conosciute dal robot, lette dalla mappa. */
    val locationNote: List<String>
        get() = try {
            robot.locations
        } catch (errore: Exception) {
            Log.e(TAG, "getLocations() ha fallito", errore)
            emptyList()
        }

    /**
     * Se il robot ci riconosce come app kiosk selezionata.
     *
     * È la condizione da cui dipendono `KIOSK` e `OVERRIDE_NLU` nel manifest, e
     * anche la rilevazione di presenza: senza, quei metadata non hanno alcun
     * effetto. Meglio leggerlo che dedurlo dal comportamento.
     */
    val appKioskSelezionata: Boolean
        get() = try {
            robot.isSelectedKioskApp()
        } catch (errore: Exception) {
            Log.w(TAG, "isSelectedKioskApp() ha fallito", errore)
            false
        }

    // ── i modi di mettere il robot in ascolto ───────────────────────────────

    /**
     * Se la wake word deve mettere il robot in ascolto.
     *
     * **Non tocchiamo `toggleWakeup()` dell'SDK**, di proposito. Esiste, ma il
     * suo significato è ambiguo — `toggleWakeup(true)` attiva o disattiva? — e
     * `isWakeupDisabled()`, che permetterebbe di verificarlo, è deprecato a
     * livello *hidden*: c'è nel bytecode ma Kotlin non lo vede. Indovinare la
     * polarità significherebbe rischiare un robot che non risponde più al
     * proprio nome, per una configurazione che si usa di rado.
     *
     * Lo spegniamo quindi dal nostro lato: la wake word continua a scattare,
     * ma se l'innesco è disattivato la ignoriamo e chiudiamo subito la
     * conversazione, così la schermata di ascolto di temi non resta aperta.
     */
    var wakeWordAttiva: Boolean = true

    /**
     * Mette il robot in ascolto **senza wake word**.
     *
     * Usato dal tocco sullo schermo e dalla rilevazione di presenza. Misurato
     * sul campo: quando la wake word scatta tutto il resto funziona, ma il
     * rilevatore di temi non sempre sente, e quei tentativi non arrivano
     * nemmeno alla nostra app. Non possiamo renderlo più sensibile; possiamo
     * dare altre strade per arrivare allo stesso punto.
     */
    fun ascoltaOra() {
        try {
            robot.wakeup()
        } catch (errore: Exception) {
            Log.w(TAG, "wakeup() ha fallito", errore)
        }
    }

    /**
     * Mette il robot in ascolto perché **è lui** che ha appena fatto una
     * domanda, non perché qualcuno l'ha chiamato.
     *
     * La differenza non è cosmetica. `wakeup()` viene consegnato esattamente
     * come una wake word vera — misurato: 21 ms dopo, arriva `onWakeupWord` con
     * la parola `hi temi` — e il percorso normale di una wake word fa due cose
     * che qui sarebbero sbagliate: annuncia «Ti ascolto», e soprattutto segnala
     * all'esecutore un'interruzione dell'utente. Quest'ultima, per un secondo e
     * mezzo, trasforma un `ABORT` di navigazione in «interrotto dalla wake
     * word»: il robot che chiede «mi segui?» mentre cammina maschererebbe un
     * fallimento vero come una scelta della persona.
     *
     * `WakeupOrigin` esisterebbe apposta per distinguerli, ma sul launcher
     * 16405 arriva sempre `UNKNOWN` — misurato. Quindi ce lo ricordiamo noi.
     */
    fun ascoltaPerDomanda() {
        wakeupPerDomanda = true
        try {
            robot.wakeup()
        } catch (errore: Exception) {
            wakeupPerDomanda = false
            Log.w(TAG, "wakeup() per una domanda ha fallito", errore)
        }
    }

    /**
     * Smette di aspettare la wake word della nostra domanda.
     *
     * Se `wakeup()` non producesse l'evento — non è mai successo nelle prove,
     * ma dipende dal launcher — il contrassegno resterebbe acceso e la prossima
     * wake word **vera** verrebbe ingoiata. Un robot che smette di rispondere al
     * proprio nome è il peggior modo di fallire che questo sistema abbia.
     */
    fun dimenticaAscoltoPerDomanda() {
        wakeupPerDomanda = false
    }

    private var wakeupPerDomanda = false

    /**
     * Dice a temi che abbiamo finito di gestire questo turno.
     *
     * **Va chiamata sempre**, in ogni ramo. Con `OVERRIDE_NLU` la conversazione
     * è nostra: temi apre il proprio livello conversazionale, ci consegna il
     * testo e poi **resta in attesa** che qualcuno la chiuda. Senza questa
     * chiamata la sua rotella gira all'infinito sopra la nostra schermata, e il
     * robot sembra bloccato mentre in realtà sta aspettando noi.
     *
     * **Ma `finishConversation()` fa due cose, e una non la vogliamo sempre:
     * chiude il turno e zittisce il robot.** Il 30 ottobre 2026, in aula,
     * «Accoglienza in reception» ha detto quattro parole delle quaranta che
     * doveva dire in stanza paziente, e altrettante in farmacia. Misurato: la
     * frase da 172 caratteri è durata 4 secondi invece di 14. Il gruppo di
     * persone entrava nella stanza dietro al robot, il rilevatore apriva il
     * microfono, l'ASR consegnava una stringa vuota, e il ramo del vuoto qui
     * sotto chiudeva il turno — zittendo una frase che era ancora in volo.
     *
     * Un robot che smette di parlare perché qualcuno nella stanza ha tossito è
     * sbagliato, e di sicuro non è quello che intende chi ha scritto il piano.
     *
     * Quindi la chiusura **si rimanda**, non si salta: saltarla lascerebbe la
     * rotella di temi a girare, che è il difetto che questa funzione esiste per
     * evitare. Chi invece vuole zittire il robot davvero — chi ha detto
     * «ferma» — lo dice, con [subito].
     */
    fun terminaConversazione(subito: Boolean = false) {
        if (!subito && inCorsoTts.isNotEmpty()) {
            chiusuraInSospeso = true
            Log.d(TAG, "chiusura del turno rimandata: ci sono frasi in volo")
            return
        }
        chiudiIlTurno()
    }

    /** Una chiusura chiesta mentre il robot parlava, in attesa che finisca. */
    private var chiusuraInSospeso = false

    private fun chiudiIlTurno() {
        chiusuraInSospeso = false
        try {
            robot.finishConversation()
        } catch (errore: Exception) {
            Log.w(TAG, "finishConversation() ha fallito", errore)
        }
    }

    // ── schermo e parola ────────────────────────────────────────────────────

    /**
     * Nasconde la barra di stato del launcher.
     *
     * Come schermata iniziale l'app occupa tutto lo schermo, ma la barra di
     * temi — batteria, orologio, icone — resta sopra e si sovrappone alla
     * nostra intestazione. Va rinascosta ogni volta che il robot torna pronto:
     * il launcher la rimette da solo.
     */
    fun nascondiBarraDiTemi() {
        try {
            robot.hideTopBar(false)
        } catch (errore: Exception) {
            Log.w(TAG, "hideTopBar() ha fallito", errore)
        }
    }

    /**
     * Il controllo sul vuoto non è pedanteria: alla prima prova di M5 il robot
     * ha pronunciato ad alta voce la parola «null», arrivata da una risposta
     * JSON senza testo. La causa vera stava altrove ed è stata corretta, ma
     * questa è l'ultima porta prima dell'altoparlante e conviene che sia chiusa.
     */
    fun di(testo: String?): TtsRequest? {
        if (testo.isNullOrBlank() || testo == "null") {
            Log.w(TAG, "TTS ignorato: testo vuoto o non valido ($testo)")
            return null
        }
        val richiesta = TtsRequest.create(testo, MOSTRA_TESTO_A_SCHERMO)
        val taceva = coda.isEmpty()
        coda.add(richiesta)
        Log.d(TAG, "TTS [${breve(richiesta.id)}]"
            + (if (taceva) "" else " in coda (${coda.size})") + ": $testo")
        if (taceva) {
            onParla(true)
            manda(richiesta)
        }
        return richiesta
    }

    /**
     * **Le frasi si accodano qui, perché temi non le accoda.**
     *
     * È scritto da tempo in questa classe e misurato: una `speak()` mentre il
     * robot parla non si mette in fila, *rovina entrambe* — temi le chiude in
     * poche decine di millisecondi e non ne pronuncia nessuna. Finora la difesa
     * era `staParlando`, cioè chiedere a chi chiama di controllare prima. Il 28
     * agosto si è visto cosa vale una difesa che dipende da chi chiama: alla
     * fine della visita guidata sono partite **tre frasi in 133 millisecondi**
     * — l'annuncio d'arrivo dell'esecutore e i due `say` del piano — e
     * all'ultima tappa il robot non ha detto niente.
     *
     * Nessuno aveva sbagliato: ognuno dei tre parlava per conto suo e non
     * sapeva degli altri. Una regola che vale solo se tutti se la ricordano non
     * è una regola: la fila sta qui, dove passano tutte.
     */
    private val coda: MutableList<TtsRequest> =
        java.util.Collections.synchronizedList(mutableListOf())

    /** Manda davvero una frase all'altoparlante, e le dà una scadenza. */
    private fun manda(richiesta: TtsRequest) {
        inCorsoTts.add(richiesta.id)
        robot.speak(richiesta)
        // **Una frase in volo va data per finita anche se nessuno lo dice.**
        //
        // Il 28 agosto una `ask` è scaduta con «non è riuscito a pronunciare la
        // domanda» senza che arrivasse né COMPLETED né ERROR. Quell'identificativo
        // sarebbe rimasto dentro per sempre, e siccome la bocca del volto si
        // ferma quando l'insieme si svuota, **il robot ha continuato a muovere
        // le labbra in silenzio** — visibile a occhio, invisibile nel codice.
        // Adesso bloccherebbe anche la fila, che è peggio: nessuno parlerebbe più.
        //
        // La scadenza non prova a indovinare quando la frase finisce: aspetta
        // molto più del necessario e poi chiude comunque.
        orologio.postDelayed(
            { arrenditi(richiesta) }, quantoPuoDurare(richiesta.speech ?: "")
        )
    }

    /**
     * Una frase è finita: si toglie dalla fila e parte la successiva.
     *
     * **Un punto solo per tutte e due le strade** — lo stato terminale del TTS
     * e la scadenza. Due percorsi per far avanzare la fila sarebbero due
     * percorsi che possono divergere, e la fila resterebbe ferma o
     * raddoppierebbe.
     */
    private fun avanza(id: java.util.UUID) {
        inCorsoTts.remove(id)
        synchronized(coda) { coda.removeAll { it.id == id } }
        val prossima = coda.firstOrNull()
        if (prossima != null) {
            Log.d(TAG, "TTS [${breve(prossima.id)}] tocca a lei «${prossima.speech}»")
            manda(prossima)
        } else {
            onParla(false)
            // La bocca è chiusa: adesso la chiusura del turno rimandata non
            // interrompe più niente. Sta qui, dove la fila si svuota, e non
            // nello stato terminale del TTS: con due frasi in fila la prima
            // finisce ma il robot sta ancora parlando.
            if (chiusuraInSospeso) {
                Log.d(TAG, "frasi finite: chiudo il turno che avevo rimandato")
                chiudiIlTurno()
            }
        }
    }

    /**
     * Quanto si concede a una frase prima di darla per persa.
     *
     * Generosa di proposito: il parlato di temi va intorno alle dodici lettere
     * al secondo, e qui se ne contano quattro — tre volte il tempo vero, più un
     * fondo fisso per l'avvio. Non è una stima della durata, è un limite oltre
     * il quale **qualcosa è andato storto di sicuro**.
     */
    private fun quantoPuoDurare(testo: String): Long =
        (FONDO_TTS_MS + testo.length * MS_PER_LETTERA).coerceAtMost(MASSIMO_TTS_MS)

    /**
     * Toglie una frase dall'insieme perché è passato troppo tempo.
     *
     * Se era l'ultima, la bocca si ferma — ed è **la stessa riga** che esegue
     * lo stato terminale, non una scorciatoia parallela: due strade per fermare
     * la bocca sarebbero due strade che possono divergere.
     */
    private fun arrenditi(richiesta: TtsRequest) {
        if (richiesta.id !in inCorsoTts) return        // è finita per bene
        Log.w(TAG, "TTS [${breve(richiesta.id)}] non ha mai riferito di essere " +
                   "finito: lo do per concluso «${richiesta.speech}»")
        avanza(richiesta.id)
        onFineParlato(richiesta)
    }

    /**
     * Se in questo momento c'è una frase in bocca al robot.
     *
     * Serve a non parlargli sopra. Misurato sul campo: l'annuncio d'arrivo e la
     * domanda del passo successivo partivano a **202 ms** di distanza, e temi
     * chiudeva entrambe in poche decine di millisecondi — cioè non ne
     * pronunciava nessuna. Una `speak()` mentre il robot parla non si accoda:
     * fa danni a tutte e due.
     */
    val staParlando: Boolean get() = coda.isNotEmpty()

    /**
     * Le frasi ancora in corso, per identificativo.
     *
     * Un insieme e non un contatore, perché è l'identificativo che permette a
     * chi aspetta la **propria** frase di non scambiarla con quella di
     * qualcun altro.
     */
    private val inCorsoTts: MutableSet<java.util.UUID> =
        java.util.Collections.synchronizedSet(mutableSetOf())

    /**
     * Quando il robot **finisce davvero** di parlare.
     *
     * Serve perché il ritorno a riposo era a tempo fisso — sei secondi — e una
     * risposta più lunga veniva **troncata a metà**: scaduto il timer partiva
     * `finishConversation()`, che zittisce il robot. Con le risposte brevi non
     * si vedeva; è saltato fuori appena un servizio esterno ha cominciato a
     * restituire due frasi invece di una.
     *
     * La durata di una frase non si indovina: la si aspetta.
     */
    private val ascoltatoreTts = object : TtsListener {
        override fun onTtsStatusChanged(ttsRequest: TtsRequest) {
            when (ttsRequest.status) {
                TtsRequest.Status.COMPLETED,
                TtsRequest.Status.ERROR,
                TtsRequest.Status.CANCELED,
                TtsRequest.Status.NOT_ALLOWED -> {
                    avanza(ttsRequest.id)
                    // L'identificativo e il testo nel log non sono verbosità:
                    // con due frasi in volo insieme, uno stato senza nome non
                    // dice **di quale** frase sta parlando, ed è esattamente
                    // l'ambiguità che ha fatto aprire il microfono su una
                    // domanda mai pronunciata.
                    Log.d(
                        TAG,
                        "TTS ${ttsRequest.status} [${breve(ttsRequest.id)}] «${ttsRequest.speech}»",
                    )
                    onFineParlato(ttsRequest)
                }
                else -> Unit   // PENDING, PROCESSING, STARTED: sta ancora parlando
            }
        }
    }

    private fun breve(id: java.util.UUID) = id.toString().take(8)

    // ── ciò che arriva dal robot ────────────────────────────────────────────

    override fun onRobotReady(isReady: Boolean) {
        Log.d(TAG, "onRobotReady($isReady)")
        onPronto(isReady)
    }

    override fun onWakeupWord(wakeupWord: String, direction: Int, origin: WakeupOrigin) {
        Log.d(TAG, "wake word '$wakeupWord' da direzione $direction (origine $origin)")

        if (wakeupPerDomanda) {
            wakeupPerDomanda = false
            Log.d(TAG, "  è il nostro wakeup per una domanda: non è l'utente che chiama")
            return
        }

        if (!wakeWordAttiva) {
            Log.d(TAG, "innesco wake word disattivato: ignoro e chiudo la conversazione")
            terminaConversazione()
            return
        }

        onWakeWord(direction)
    }

    override fun onAsrResult(asrResult: String, sttLanguage: SttLanguage) {
        Log.d(TAG, "ASR [$sttLanguage]: $asrResult")
        onFrase(asrResult)
    }

    private companion object {
        const val TAG = "DomusMind.Voce"

        /**
         * `false` = il testo pronunciato non copre lo schermo con l'overlay del
         * launcher, che nasconderebbe la nostra schermata proprio mentre il
         * robot parla.
         */
        const val MOSTRA_TESTO_A_SCHERMO = false

        /**
         * Il limite oltre il quale una frase si dà per persa.
         *
         * Non è una stima della durata: il parlato di temi va intorno alle
         * dodici lettere al secondo e qui se ne contano quattro, cioè il triplo
         * del tempo vero. Serve solo a garantire che l'insieme delle frasi in
         * volo **si svuoti comunque**, perché è su quello che il volto decide
         * di chiudere la bocca.
         */
        const val FONDO_TTS_MS = 3_000L
        const val MS_PER_LETTERA = 250L
        const val MASSIMO_TTS_MS = 60_000L
    }
}
