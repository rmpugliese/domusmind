package it.agentifisici.temi.actions

import android.util.Log
import com.robotemi.sdk.Robot
import com.robotemi.sdk.listeners.OnTelepresenceEventChangedListener
import com.robotemi.sdk.listeners.OnTelepresenceStatusChangedListener
import com.robotemi.sdk.model.CallEventModel
import com.robotemi.sdk.telepresence.CallState

/**
 * La videochiamata verso un contatto temi.
 *
 * È la prima capacità che **apre una telecamera e un microfono verso qualcuno
 * fuori da questa casa**, ed è anche l'unica cosa in tutto il sistema il cui
 * flusso passa dai server di temi invece che restare sulla rete locale. Non è
 * una contraddizione — una videochiamata deve uscire di casa — ma smette di
 * essere vero che niente lascia questa rete, e sta scritto nei limiti (§9).
 *
 * Va verso **account temi**, non verso numeri di telefono: il destinatario deve
 * essere fra i contatti del robot. Sono due, letti dal robot stesso e messi nel
 * contesto del manifest, così il modello può scegliere fra quelli e non può
 * inventarsi una persona da chiamare.
 */
class Videochiamata(
    private val robot: Robot,
    private val log: (String) -> Unit,
    private val onEsito: (azioneId: String, esito: Esito, dettaglio: String) -> Unit,
    private val onEvento: (tipo: String, direzione: String) -> Unit,
) {

    private var azioneInCorso: String? = null

    /**
     * Se una chiamata è davvero in corso.
     *
     * Lo si sa dal listener e non da noi, di proposito: così vale anche per le
     * chiamate **in arrivo**, che non passano da `chiama()`. Serve perché
     * `end_call` possa dire la verità — alla prima prova ha risposto «chiamata
     * chiusa» senza che ci fosse nessuna chiamata, che è il tipo di bugia
     * cortese che questo progetto ha passato giorni a togliere di mezzo.
     */
    private var inChiamata = false

    private val ascoltatore = object : OnTelepresenceStatusChangedListener("") {
        override fun onTelepresenceStatusChanged(stato: CallState) {
            Log.d(TAG, "chiamata ${stato.sessionId} → ${stato.state}")

            // **Prima** dell'uscita anticipata qui sotto, non dopo: appena la
            // chiamata è iniziata `azioneInCorso` viene azzerato, e da quel
            // momento tutti gli stati successivi — `ENDED` compreso — uscirebbero
            // di qui senza aggiornare niente. Il risultato sarebbe un robot
            // convinto di essere ancora in chiamata per sempre.
            inChiamata = stato.state == CallState.State.STARTED ||
                stato.state == CallState.State.INITIALIZED

            val azione = azioneInCorso ?: return

            when (stato.state) {
                // `STARTED` è quando l'altra persona ha davvero risposto. È
                // quello il momento in cui l'azione è riuscita, non quando la
                // chiamata parte: una chiamata che squilla a vuoto non è un
                // successo, ed è la distinzione che tiene onesto il registro.
                CallState.State.STARTED -> {
                    azioneInCorso = null
                    log("  videochiamata in corso")
                    onEsito(azione, Esito.SUCCESS, "chiamata iniziata")
                }

                CallState.State.DECLINED,
                CallState.State.NOT_ANSWERED,
                CallState.State.BUSY,
                CallState.State.CANT_JOIN,
                CallState.State.ENDED -> {
                    azioneInCorso = null
                    val motivo = descrivi(stato.state)
                    log("  videochiamata non riuscita: $motivo")
                    onEsito(azione, Esito.FAILED, motivo)
                }

                else -> Unit   // INITIALIZED, POOR_CONNECTION: la chiamata è ancora in ballo
            }
        }
    }

    /**
     * Le chiamate **in arrivo**, che non passano da `chiama()`.
     *
     * L'SDK non permette di rispondere né di rifiutare — non esiste nessun
     * `answer` né `reject`: chi decide è l'impostazione di temi, non noi. Quello
     * che possiamo fare, e che conta, è **renderle visibili**. In una casa dove
     * qualcuno può chiamare il robot da fuori e vedere dentro, sapere *quando è
     * successo e in che verso* non è un dettaglio da registro tecnico: è il modo
     * in cui chi ci vive può verificare cosa è stato fatto in casa sua.
     */
    private val eventi = object : OnTelepresenceEventChangedListener {
        override fun onTelepresenceEventChanged(callEventModel: CallEventModel) {
            val direzione = if (callEventModel.type == CallEventModel.TYPE_INCOMING) {
                "in entrata"
            } else {
                "in uscita"
            }
            val tipo = when (callEventModel.state) {
                CallEventModel.STATE_STARTED -> "call_started"
                CallEventModel.STATE_ENDED -> "call_ended"
                else -> return
            }
            log("  videochiamata $direzione: " +
                if (tipo == "call_started") "iniziata" else "finita")
            onEvento(tipo, direzione)
        }
    }

    fun attach() {
        robot.addOnTelepresenceStatusChangedListener(ascoltatore)
        robot.addOnTelepresenceEventChangedListener(eventi)
    }

    fun detach() {
        robot.removeOnTelepresenceStatusChangedListener(ascoltatore)
        robot.removeOnTelepresenceEventChangedListener(eventi)
    }

    /**
     * Chiama un contatto, cercandolo per nome fra quelli del robot.
     *
     * Il nome arriva dalla piattaforma perché è quello che sta nel manifest;
     * l'identificativo vero si ritrova qui, al momento di chiamare. È la stessa
     * ragione per cui le location si rileggono dalla mappa reale prima di
     * partire: fra quando il manifest è stato mandato e adesso la rubrica può
     * essere cambiata.
     */
    fun chiama(nome: String, azioneId: String) {
        val contatto = runCatching {
            robot.allContact.firstOrNull { it.name.equals(nome, ignoreCase = true) }
        }.getOrNull()

        if (contatto == null) {
            log("  ✗ contatto sconosciuto: $nome")
            onEsito(azioneId, Esito.FAILED, "contatto sconosciuto: $nome")
            return
        }

        azioneInCorso = azioneId
        val sessione = runCatching {
            robot.startTelepresence(contatto.name, contatto.userId)
        }.getOrElse { errore ->
            azioneInCorso = null
            log("  ✗ chiamata non partita: ${errore.message}")
            onEsito(azioneId, Esito.FAILED, "chiamata non partita: ${errore.message}")
            return
        }

        log("  chiamo ${contatto.name} (sessione $sessione)")
    }

    /**
     * Chiude la chiamata in corso.
     *
     * **A voce non ci si arriva**, ed è una cosa di temi, non nostra: durante
     * una videochiamata il launcher si prende schermo e microfono, e la wake
     * word non raggiunge più l'app — misurato, quaranta secondi di chiamata
     * senza che una sola frase ci arrivasse. Il battito però continua a
     * viaggiare, quindi questa capacità resta raggiungibile dalla piattaforma:
     * da «Esegui ora», da un compito o da una regola. Riattaccare da remoto è
     * l'uso vero, non un ripiego.
     */
    fun chiudi(azioneId: String) {
        if (!inChiamata) {
            log("  nessuna chiamata da chiudere")
            onEsito(azioneId, Esito.FAILED, "non c'è nessuna chiamata in corso")
            return
        }

        azioneInCorso = null
        inChiamata = false
        val esito = runCatching { robot.stopTelepresence() }.getOrElse { -1 }
        log("  videochiamata chiusa ($esito)")
        onEsito(azioneId, Esito.SUCCESS, "chiamata chiusa")
    }

    private fun descrivi(stato: CallState.State): String = when (stato) {
        CallState.State.DECLINED -> "la chiamata è stata rifiutata"
        CallState.State.NOT_ANSWERED -> "nessuno ha risposto"
        CallState.State.BUSY -> "la persona è occupata"
        CallState.State.CANT_JOIN -> "non è stato possibile collegarsi"
        CallState.State.ENDED -> "la chiamata è finita"
        else -> stato.name.lowercase()
    }

    private companion object {
        const val TAG = "DomusMind.Videochiamata"
    }
}
