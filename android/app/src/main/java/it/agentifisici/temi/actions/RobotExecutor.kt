package it.agentifisici.temi.actions

import android.os.Handler
import android.os.Looper
import android.util.Log
import com.robotemi.sdk.Robot
import com.robotemi.sdk.listeners.OnBeWithMeStatusChangedListener
import com.robotemi.sdk.listeners.OnGoToLocationStatusChangedListener
import com.robotemi.sdk.navigation.model.SpeedLevel

/** Come è finita un'azione chiesta dalla piattaforma (§6). */
enum class Esito { SUCCESS, FAILED, ABORTED, TIMEOUT }

/**
 * Esegue le azioni fisiche. È l'unico punto del programma che muove il robot.
 *
 * Vale la pena che resti l'unico: da M5 le azioni arrivano da due strade — il
 * fast-path locale e l'agente sulla piattaforma — ma passano tutte di qui, con
 * gli stessi controlli. Una sola porta, un solo posto dove mettere il lucchetto.
 *
 * Le azioni decise dalla piattaforma portano un `action_id`: quando finiscono,
 * l'esito torna indietro. Quelle locali no, e non devono: nascono e muoiono sul
 * robot, anche a rete staccata.
 */
class RobotExecutor(
    private val robot: Robot,
    private val di: (String) -> Unit,
    private val log: (String) -> Unit,
    private val onEsito: (azioneId: String, esito: Esito, dettaglio: String) -> Unit = { _, _, _ -> },
    private val onSeguimento: (attivo: Boolean) -> Unit = {},
    /**
     * La posizione dichiarata è cambiata.
     *
     * Separato dall'esito perché **succede anche senza un'azione**: il
     * fast-path locale muove il robot senza `action_id`, e la piattaforma deve
     * saperlo lo stesso. Era il buco per cui, a rete staccata o su un comando
     * locale, la posizione non arrivava mai.
     */
    private val onDove: (Dove) -> Unit = {},
) : OnGoToLocationStatusChangedListener, OnBeWithMeStatusChangedListener {

    private var destinazioneCorrente: String? = null
    private var azioneInCorso: String? = null

    /**
     * Dove il robot dichiara di trovarsi.
     *
     * Cambia in **quattro momenti soltanto** — avvio, partenza, arrivo,
     * fallimento — e mai per conto suo. Chi lo legge non innesca nessun
     * calcolo: legge un valore che qualcuno ha scritto perché è successo
     * qualcosa.
     */
    var dove: Dove = Dove.Sconosciuta
        private set

    /**
     * I cassetti comandati aperti, se c'è una cassettiera.
     *
     * **Il robot non cammina con un cassetto aperto**: si impiglia negli
     * stipiti e le medicine cadono. La guardia sta qui e non nel servizio
     * perché questo è l'unico punto del programma che muove il robot — una
     * seconda porta la renderebbe aggirabile.
     */
    var cassettiAperti: List<Int> = emptyList()

    private var azioneSeguimento: String? = null
    private var seguimentoAvviato = false
    private var ultimaWakeWordMs: Long = 0

    private val orologio = Handler(Looper.getMainLooper())

    private val scadenzaSeguimento = Runnable {
        val azione = azioneSeguimento ?: return@Runnable
        log("  il seguimento non è partito entro ${TIMEOUT_AVVIO_SEGUIMENTO_MS / 1000}s")
        di("Non riesco a vederti. Mettiti davanti a me.")
        azioneSeguimento = null
        onEsito(azione, Esito.FAILED, "seguimento non avviato: nessuno rilevato")
    }

    private val scadenza = Runnable {
        val azione = azioneInCorso ?: return@Runnable
        log("  timeout dopo ${TIMEOUT_MOVIMENTO_MS / 1000}s")
        di("Non ci sto riuscendo, mi fermo.")
        cambiaDove(Dove.Sconosciuta)
        robot.stopMovement()
        concludi(azione, Esito.TIMEOUT, "nessuna conclusione entro il tempo massimo")
    }

    /**
     * Da chiamare quando scatta la wake word.
     *
     * Misurato sul campo: **temi interrompe la navigazione da solo appena
     * qualcuno lo chiama**, 158 ms dopo la wake word. Senza saperlo, l'app
     * annunciava "non sono riuscito ad arrivare" ogni volta che l'utente
     * apriva bocca mentre il robot era in viaggio — un fallimento raccontato
     * a voce che non era mai avvenuto.
     */
    fun segnalaWakeWord() {
        ultimaWakeWordMs = System.currentTimeMillis()
    }

    private fun interruzioneChiestaDallUtente(): Boolean =
        System.currentTimeMillis() - ultimaWakeWordMs < FINESTRA_WAKE_WORD_MS

    fun attach() {
        robot.addOnGoToLocationStatusChangedListener(this)
        robot.addOnBeWithMeStatusChangedListener(this)
    }

    fun detach() {
        orologio.removeCallbacks(scadenza)
        orologio.removeCallbacks(scadenzaSeguimento)
        robot.removeOnGoToLocationStatusChangedListener(this)
        robot.removeOnBeWithMeStatusChangedListener(this)
    }

    /**
     * Gira sul posto di tanti gradi. Positivi a sinistra, negativi a destra.
     *
     * Serve a due cose diverse, e nessuna delle due è camminare: **guardare
     * chi ha parlato** — la direzione arriva insieme alla wake word — e
     * **coprire una stanza** senza navigare, alternando rotazione e fotografia.
     *
     * L'esito è immediato: `turnBy` ha il suo listener, ma per un piano conta
     * che la rotazione sia stata ordinata. Aspettarne la fine allungherebbe
     * ogni sequenza senza aggiungere niente di vero — e una rotazione che non
     * riesce si vede dalla fotografia che ne segue.
     */
    fun giraDi(gradi: Int, azioneId: String? = null) {
        val limitati = gradi.coerceIn(-360, 360)
        log("turnBy($limitati)")
        try {
            robot.turnBy(limitati)
            azioneId?.let { onEsito(it, Esito.SUCCESS, "girato di $limitati gradi") }
        } catch (errore: Exception) {
            Log.e(TAG, "turnBy fallito", errore)
            azioneId?.let { onEsito(it, Esito.FAILED, "rotazione fallita: ${errore.message}") }
        }
    }

    /**
     * Inclina la testa. **Da −30° (in giù) a +55° (in su)**, zero è l'orizzonte.
     *
     * È la metà mancante di `capture_image`: la telecamera sta a circa un metro
     * da terra e senza inclinare la testa il robot **non vede mai il pavimento**
     * né la faccia di chi è in piedi accanto a lui.
     */
    fun inclinaTesta(gradi: Int, azioneId: String? = null) {
        val limitati = gradi.coerceIn(TESTA_GIU, TESTA_SU)
        log("tiltAngle($limitati)")
        try {
            robot.tiltAngle(limitati)
            azioneId?.let { onEsito(it, Esito.SUCCESS, "testa a $limitati gradi") }
        } catch (errore: Exception) {
            Log.e(TAG, "tiltAngle fallito", errore)
            azioneId?.let { onEsito(it, Esito.FAILED, "inclinazione fallita: ${errore.message}") }
        }
    }

    /**
     * Quanto veloce si sposta il robot.
     *
     * Vale **sia per la navigazione sia per il seguimento**, di proposito: chi
     * dice «vai più piano» non sta distinguendo fra i due modi di muoversi, sta
     * dicendo che il robot gli corre. Trattarli separatamente vorrebbe dire due
     * comandi per la stessa richiesta.
     *
     * È l'unica capacità che **cambia il robot in modo duraturo**: resta così
     * finché qualcuno non la cambia di nuovo, anche dopo che chi l'ha chiesta è
     * andato via. Per una casa con una persona anziana questo è un bene — la si
     * mette piano una volta e resta piano — ma va detto, perché tutte le altre
     * azioni cominciano e finiscono.
     */
    fun cambiaVelocita(livello: SpeedLevel, azioneId: String? = null) {
        log("velocità → ${livello.name.lowercase()}")
        try {
            // `goToSpeed` è una proprietà in Kotlin — `setGoToSpeed` è solo il
            // nome che il setter assume sulla JVM. `setFollowSpeed` invece resta
            // un metodo, perché restituisce un intero e quindi non può essere
            // un setter. È la stessa asimmetria che mi ha già fatto perdere un
            // giro su `getPosition`.
            robot.goToSpeed = livello
            robot.setFollowSpeed(livello)
            azioneId?.let { onEsito(it, Esito.SUCCESS, "velocità ${livello.name.lowercase()}") }
        } catch (errore: Exception) {
            Log.e(TAG, "cambio di velocità fallito", errore)
            azioneId?.let { onEsito(it, Esito.FAILED, "velocità: ${errore.message}") }
        }
    }

    /** Com'è adesso, per il battito e per chi lo chiede a voce. */
    val velocita: String
        get() = runCatching { robot.goToSpeed.name.lowercase() }.getOrDefault("sconosciuta")

    /**
     * Ferma tutto, subito. Non valida niente, non chiede niente a nessuno:
     * è il comando che deve funzionare anche quando tutto il resto non va.
     */
    fun stop(azioneId: String? = null) {
        Log.d(TAG, "STOP")
        orologio.removeCallbacks(scadenza)
        orologio.removeCallbacks(scadenzaSeguimento)

        // Ferma tutto: navigazione **e** seguimento. `stopMovement()` è
        // l'interruttore unico di ogni movimento del robot, ed è la ragione per
        // cui "fermati" resta un comando solo anche quando le cose che il robot
        // sa fare aumentano.
        robot.stopMovement()
        if (dove == Dove.InMovimento) cambiaDove(Dove.Sconosciuta)

        // Se c'erano azioni della piattaforma in volo, vanno chiuse come
        // annullate: altrimenti resterebbero in sospeso per sempre dalla parte
        // del server.
        azioneInCorso?.let { onEsito(it, Esito.ABORTED, "interrotta dall'utente con stop") }
        azioneSeguimento?.let { onEsito(it, Esito.ABORTED, "interrotta dall'utente con stop") }

        if (seguimentoAvviato) {
            seguimentoAvviato = false
            onSeguimento(false)
        }

        destinazioneCorrente = null
        azioneInCorso = null
        azioneSeguimento = null
        di("Mi fermo.")
        log("STOP eseguito")

        azioneId?.let { onEsito(it, Esito.SUCCESS, "fermato") }
    }

    /**
     * Il robot segue la persona che ha parlato.
     *
     * Diversamente da `goTo`, seguire **non finisce**: dura finché qualcuno non
     * lo ferma. Per il contratto con la piattaforma (§6) questo è un problema,
     * perché un'azione senza fine resterebbe in sospeso per sempre. La
     * soluzione è distinguere il *comando* dall'*attività*: l'azione si
     * considera riuscita quando il robot **comincia** a seguire, e da lì in poi
     * il seguimento è uno stato, non un'azione in corso.
     *
     * Si ferma con `stop()`, come qualunque altro movimento.
     */
    fun seguimi(azioneId: String? = null) {
        log("beWithMe()" + if (azioneId != null) "  [$azioneId]" else "")
        azioneSeguimento = azioneId
        seguimentoAvviato = false

        // Se non parte entro il tempo previsto, l'azione non resta appesa.
        orologio.removeCallbacks(scadenzaSeguimento)
        orologio.postDelayed(scadenzaSeguimento, TIMEOUT_AVVIO_SEGUIMENTO_MS)

        robot.beWithMe()
    }

    override fun onBeWithMeStatusChanged(status: String) {
        Log.d(TAG, "beWithMe → $status")
        log("  seguimento: $status")

        when (status) {
            OnBeWithMeStatusChangedListener.START,
            OnBeWithMeStatusChangedListener.TRACK -> {
                if (!seguimentoAvviato) {
                    seguimentoAvviato = true
                    orologio.removeCallbacks(scadenzaSeguimento)
                    onSeguimento(true)
                    azioneSeguimento?.let {
                        azioneSeguimento = null
                        onEsito(it, Esito.SUCCESS, "sto seguendo")
                    }
                }
            }

            OnBeWithMeStatusChangedListener.ABORT -> {
                orologio.removeCallbacks(scadenzaSeguimento)
                if (seguimentoAvviato) {
                    seguimentoAvviato = false
                    onSeguimento(false)
                }
                azioneSeguimento?.let {
                    azioneSeguimento = null
                    onEsito(it, Esito.ABORTED, "seguimento interrotto")
                }
            }
        }
    }

    /**
     * Va in una location, ma solo dopo aver verificato che esista davvero
     * **adesso** sulla mappa del robot.
     *
     * La rilettura non è pignoleria: la mappa può cambiare mentre l'app è
     * aperta, e questa è la seconda delle due validazioni previste dalle
     * specifiche — la prima sta sulla piattaforma. Che l'ordine arrivi da un
     * modello linguistico o dal fast-path locale non fa differenza: **il robot
     * non prova mai ad andare in un posto che non conosce.**
     */
    fun vaiA(location: String, azioneId: String? = null) {
        if (cassettiAperti.isNotEmpty()) {
            val quali = cassettiAperti.joinToString(", ")
            Log.w(TAG, "movimento rifiutato: cassetti aperti $quali")
            di("Non posso muovermi con il cassetto aperto.")
            log("RIFIUTATA: cassetto $quali comandato aperto")
            azioneId?.let {
                onEsito(it, Esito.FAILED, "cassetto $quali comandato aperto")
            }
            return
        }

        val esistenti = robot.locations
        val confermata = esistenti.firstOrNull { it.equals(location, ignoreCase = true) }

        if (confermata == null) {
            Log.w(TAG, "location '$location' non presente in $esistenti")
            di("Non conosco un posto che si chiama $location.")
            log("RIFIUTATA: '$location' non è sulla mappa")
            azioneId?.let { onEsito(it, Esito.FAILED, "location inesistente sul robot: $location") }
            return
        }

        destinazioneCorrente = confermata
        azioneInCorso = azioneId
        // **Subito**, non al primo evento `GOING`: fra il comando e quello
        // passano quasi due secondi, e in mezzo il robot risponderebbe con la
        // stanza che sta lasciando.
        cambiaDove(Dove.InMovimento)
        log("goTo('$confermata')" + if (azioneId != null) "  [$azioneId]" else "")

        orologio.removeCallbacks(scadenza)
        orologio.postDelayed(scadenza, TIMEOUT_MOVIMENTO_MS)

        robot.goTo(confermata)
    }

    override fun onGoToLocationStatusChanged(
        location: String,
        status: String,
        descriptionId: Int,
        description: String,
    ) {
        Log.d(TAG, "goTo $location → $status ($description)")
        log("  $location: $status")

        when (status) {
            OnGoToLocationStatusChangedListener.COMPLETE -> {
                // **L'unica fonte di verità sulla posizione**: il robot è lì
                // perché ci è andato e il robot stesso dice di esserci
                // arrivato.
                cambiaDove(Dove.In(location))
                // **Dentro un piano, a parlare è il piano.**
                //
                // L'annuncio d'arrivo nasce per chi ha mandato il robot a voce
                // e lo aspetta dall'altra stanza: lì è l'unico modo di sapere
                // che è arrivato, e resta. Ma durante un piano scritto
                // raddoppia la battuta e racconta la propria navigazione:
                // «Siamo arrivati in stanza paziente» … pausa … «Questa è una
                // stanza di degenza». Davanti a un pubblico è la differenza fra
                // un sistema e un prototipo.
                //
                // E costa anche: la frase si accoda proprio nell'istante
                // dell'arrivo, cioè dove i piani mettono la pausa perché è il
                // momento più rumoroso e più fragile per l'altoparlante.
                //
                // `azioneInCorso` è non-nullo solo quando il viaggio viene da
                // un passo di piano: è già lì, e dice esattamente questo.
                if (azioneInCorso == null) di("Siamo arrivati in $location.")
                azioneInCorso?.let { concludi(it, Esito.SUCCESS, "arrivato in $location") }
                destinazioneCorrente = null
            }

            // Un viaggio interrotto lascia il robot in mezzo al nulla: la
            // stanza di partenza è persa e quella d'arrivo non è mai stata
            // raggiunta. L'unica risposta vera è che non lo sa.
            OnGoToLocationStatusChangedListener.ABORT -> when {
                destinazioneCorrente == null -> { cambiaDove(Dove.Sconosciuta) }

                // L'utente ha chiamato il robot: si è fermato per ascoltare,
                // non ha fallito. Dirgli "non ci sono riuscito" sarebbe falso.
                interruzioneChiestaDallUtente() -> {
                    cambiaDove(Dove.Sconosciuta)
                    log("  interrotto dalla wake word, nessun fallimento")
                    azioneInCorso?.let { concludi(it, Esito.ABORTED, "interrotto dalla wake word") }
                    destinazioneCorrente = null
                }

                else -> {
                    cambiaDove(Dove.Sconosciuta)
                    di("Non sono riuscito ad arrivare in $location.")
                    azioneInCorso?.let { concludi(it, Esito.FAILED, description.ifBlank { "abort" }) }
                    destinazioneCorrente = null
                }
            }
        }
    }

    /**
     * Cambia la posizione dichiarata **e lo dice subito**.
     *
     * Non passa dal battito: la piattaforma lo sa nell'istante in cui succede,
     * invece che entro venti secondi. Ed è l'unico punto da cui questo valore
     * cambia, il che è la ragione per cui adesso non può oscillare.
     */
    private fun cambiaDove(nuovo: Dove) {
        if (nuovo == dove) return
        dove = nuovo
        log("  dove: ${nuovo.comeTesto() ?: "sconosciuta"}")
        onDove(nuovo)
    }

    private fun concludi(azioneId: String, esito: Esito, dettaglio: String) {
        orologio.removeCallbacks(scadenza)
        azioneInCorso = null
        onEsito(azioneId, esito, dettaglio)
    }

    private companion object {
        const val TAG = "DomusMind.Esecutore"

        /**
         * L'escursione della testa, dalla documentazione di temi. Va misurata
         * sul robot vero: se il minimo fosse più alto, la porzione di pavimento
         * inquadrata sarebbe più piccola di quanto serve a vedere una persona
         * a terra — che è l'uso per cui questa capacità esiste.
         */
        const val TESTA_GIU = -30
        const val TESTA_SU = 55

        /**
         * Quanto tempo dopo una wake word un abort va attribuito all'utente.
         * Misurato: temi interrompe 158 ms dopo. Un secondo e mezzo copre il
         * caso reale con margine, senza mascherare fallimenti veri successivi.
         */
        const val FINESTRA_WAKE_WORD_MS = 1_500L

        /**
         * Oltre questo tempo un movimento si considera fallito.
         *
         * Misurato sul campo: la corsa più lunga in casa (soggiorno → home base)
         * ha impiegato 53 secondi, con due ostacoli per strada. Due minuti
         * lasciano margine abbondante e impediscono che un'azione resti in
         * sospeso per sempre dalla parte della piattaforma.
         */
        const val TIMEOUT_MOVIMENTO_MS = 120_000L

        /**
         * Quanto si attende che il seguimento parta davvero.
         *
         * Il robot deve prima *trovare* qualcuno: se nessuno gli sta davanti
         * resta a cercare all'infinito, e l'azione resterebbe appesa dalla
         * parte della piattaforma. Meglio ammettere che non vede nessuno.
         */
        const val TIMEOUT_AVVIO_SEGUIMENTO_MS = 20_000L
    }
}
