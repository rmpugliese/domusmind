package it.agentifisici.temi.voice

import android.os.SystemClock
import android.util.Log
import com.robotemi.sdk.Robot
import com.robotemi.sdk.listeners.OnDetectionDataChangedListener
import com.robotemi.sdk.listeners.OnDetectionStateChangedListener
import com.robotemi.sdk.model.DetectionData

/**
 * Il robot si accorge di chi gli si avvicina.
 *
 * Questo file era già esistito ed **era stato cancellato**, sulla conclusione
 * che il launcher 16405 non avesse la people detection. Era sbagliata: la
 * chiamata non faceva niente per tre ragioni impilate — la distanza a zero, il
 * permesso `SETTINGS` negato, e il metadata che permette di chiederlo assente
 * dal manifest dell'app. Tutte e tre rispondevano «riuscito».
 *
 * Misurato dopo la correzione: `DETECTED`, poi la distanza che scende da 1,29 m
 * a 0,54 m mentre una persona si avvicina, poi `LOST` → `IDLE`.
 *
 * **Spenta di default, e non è prudenza formale.** Una telecamera che comincia a
 * guardare appena si accende il robot è una cosa che nessuno vuole in casa. Si
 * accende con `start_detection` — a mano, da un piano o da una regola — e lo
 * stato «sta guardando» viaggia nel battito, così chi vive lì lo può verificare
 * dalla piattaforma senza chiedere a nessuno.
 *
 * **Due usi indipendenti**, che si spengono separatamente:
 *
 * - **l'innesco d'ascolto**: qualcuno si avvicina e il microfono si apre, senza
 *   wake word e senza mani. È il terzo innesco previsto dalle specifiche, e
 *   l'unico che non chiede niente alla persona;
 * - **l'evento** `person_detected` verso la piattaforma, con la stessa forma
 *   che ha già sulla OAK-D — così le regole scritte per la telecamera valgono
 *   sul robot senza cambiare una riga.
 */
class Presenza(
    private val robot: Robot,
    private val log: (String) -> Unit,
    /** Qualcuno è comparso davanti al robot. */
    private val onPersona: (distanza: Double, angolo: Double) -> Unit,
    /** Non c'è più nessuno. */
    private val onNessuno: () -> Unit,
) {

    var accesa: Boolean = false
        private set

    /**
     * Se c'è qualcuno davanti **adesso**, per il battito.
     *
     * Distinto da `accesa`: la telecamera può guardare e non vedere nessuno.
     */
    var qualcunoDavanti: Boolean = false
        private set

    private val statoListener = object : OnDetectionStateChangedListener {
        override fun onDetectionStateChanged(state: Int) {
            when (state) {
                OnDetectionStateChangedListener.DETECTED -> {
                    if (!qualcunoDavanti) {
                        qualcunoDavanti = true
                        log("[presenza] qualcuno è arrivato")
                    }
                }
                OnDetectionStateChangedListener.LOST,
                OnDetectionStateChangedListener.IDLE -> {
                    if (qualcunoDavanti) {
                        qualcunoDavanti = false
                        giaAnnunciato = false
                        log("[presenza] non c'è più nessuno")
                        onNessuno()
                    }
                }
            }
            Log.d(TAG, "stato → $state")
        }
    }

    /**
     * I dati grezzi arrivano **molte volte al secondo** finché qualcuno resta
     * davanti. L'innesco d'ascolto deve scattare al primo, non a tutti: senza
     * questo filtro il robot riaprirebbe il microfono di continuo addosso a chi
     * gli sta parlando.
     */
    private val datiListener = object : OnDetectionDataChangedListener {
        override fun onDetectionDataChanged(dati: DetectionData) {
            if (!dati.isDetected) return

            // **Ogni fotogramma aggiorna dove sta la persona**, anche quando non
            // c'è niente da annunciare. Prima il dato veniva scartato subito
            // dopo il primo annuncio, e con esso l'unica cosa che dice *dove*
            // guardare: chi arriva a chiedere «girati verso di me» trova
            // l'angolo di quando la persona è comparsa, che dopo mezzo minuto
            // non è più il suo.
            ultima = Rilevazione(dati.distance, dati.angle, SystemClock.elapsedRealtime())

            if (giaAnnunciato) return
            giaAnnunciato = true
            log("[presenza] a ${"%.1f".format(dati.distance)}m, ${"%.0f".format(dati.angle)}°")
            onPersona(dati.distance, dati.angle)
        }
    }

    /** Dove è stata vista una persona, e quando. */
    data class Rilevazione(val distanza: Double, val angolo: Double, val quando: Long) {
        fun vecchiaDi(): Long = SystemClock.elapsedRealtime() - quando
    }

    /**
     * L'ultima posizione osservata, se c'è.
     *
     * `null` finché non si è visto nessuno. **Non si azzera quando la persona
     * sparisce**, di proposito: la presenza del temi tremola — misurato, una
     * dozzina di comparse e sparizioni in due minuti con qualcuno fermo a un
     * metro e mezzo — e cancellare il dato a ogni sparizione lo renderebbe
     * inservibile proprio nel caso normale. Chi lo usa guarda quanto è vecchio.
     */
    var ultima: Rilevazione? = null
        private set

    /**
     * Vero fra la comparsa di una persona e la sua scomparsa: impedisce che
     * l'innesco d'ascolto scatti a ogni fotogramma. Si azzera quando la persona
     * se ne va, non a tempo — chi resta lì fermo è sempre la stessa persona.
     */
    private var giaAnnunciato = false

    fun accendi(): Boolean {
        if (accesa) return true
        return try {
            robot.addOnDetectionStateChangedListener(statoListener)
            robot.addOnDetectionDataChangedListener(datiListener)
            // **La distanza non può essere zero.** Con `0f` la chiamata riesce e
            // non fa niente: `detectionModeOn` resta falso. È l'anello che ha
            // tenuto ferma questa funzione per mesi.
            robot.setDetectionModeOn(true, DISTANZA_METRI)

            // **`detectionModeOn` non è vero subito.** Rileggerlo sulla riga
            // successiva è una domanda fatta troppo presto: il launcher ci mette
            // un attimo ad applicare la modifica, e la prima lettura torna falsa
            // anche quando è andato tutto bene.
            //
            // Misurato il 28 agosto: la stessa chiamata ha detto «non si
            // accende» alle 10:17:02 e «acceso» alle 10:17:42, con lo stesso
            // permesso e lo stesso robot. Il primo lancio della visita guidata è
            // fallito per questo, e il messaggio incolpava il permesso SETTINGS
            // — una causa vera in passato e falsa quel giorno, che manda chi
            // legge a controllare la cosa giusta nel posto sbagliato.
            accesa = attendiChePrenda()
            if (accesa) {
                log("[presenza] rilevamento acceso (${DISTANZA_METRI}m)")
            } else {
                // **Si dice cosa si è visto, non cosa si suppone.** Il permesso
                // resta la causa più probabile, ma è una fra le altre, e
                // dichiararla per certa è come dire «non si accende perché» e
                // poi indovinare.
                log("[presenza] chiesto di accendere, ma dopo ${ATTESE * PAUSA_MS} ms " +
                    "detectionModeOn è ancora falso. Da guardare: il permesso " +
                    "SETTINGS di temi.")
                stacca()
            }
            accesa
        } catch (errore: Exception) {
            Log.e(TAG, "accensione fallita", errore)
            log("[presenza] accensione fallita: ${errore.message}")
            stacca()
            false
        }
    }

    /**
     * Rilegge `detectionModeOn` qualche volta prima di arrendersi.
     *
     * Un secondo scarso in tutto, e su un robot che sta per mettersi ad
     * aspettare una persona per un minuto non si nota. Blocca il thread
     * chiamante di proposito: `accendi()` restituisce un booleano su cui chi
     * chiama decide subito, e renderlo asincrono vorrebbe dire cambiare tre
     * punti per risparmiare mezzo secondo che nessuno stava usando.
     */
    private fun attendiChePrenda(): Boolean {
        repeat(ATTESE) {
            if (robot.detectionModeOn) return true
            try {
                Thread.sleep(PAUSA_MS)
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
                return robot.detectionModeOn
            }
        }
        return robot.detectionModeOn
    }

    fun spegni() {
        if (!accesa) return
        runCatching { robot.setDetectionModeOn(false, DISTANZA_METRI) }
        stacca()
        accesa = false
        if (qualcunoDavanti) {
            qualcunoDavanti = false
            onNessuno()
        }
        log("[presenza] rilevamento spento")
    }

    private fun stacca() {
        runCatching { robot.removeOnDetectionStateChangedListener(statoListener) }
        runCatching { robot.removeOnDetectionDataChangedListener(datiListener) }
        giaAnnunciato = false
    }

    private companion object {
        const val TAG = "DomusMind.Presenza"

        /**
         * Entro quanti metri considerare qualcuno «davanti».
         *
         * Due metri: abbastanza da accorgersi di chi entra in una stanza
         * piccola, non tanto da svegliarsi per chi passa in corridoio. E
         * soprattutto **diverso da zero**, che è un no-op silenzioso.
         */
        const val DISTANZA_METRI = 2.0f

        /** Quante volte rileggere `detectionModeOn`, e ogni quanto. */
        const val ATTESE = 8
        const val PAUSA_MS = 120L
    }
}
