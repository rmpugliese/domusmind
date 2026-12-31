package it.agentifisici.totem

import android.app.Activity
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import android.view.WindowManager
import it.agentifisici.totem.platform.Contenuto
import it.agentifisici.totem.config.Impostazioni
import it.agentifisici.totem.config.PinActivity
import it.agentifisici.totem.service.TotemService
import it.agentifisici.totem.ui.Schermata
import it.agentifisici.totem.ui.Stato

/**
 * La faccia del Totem.
 *
 * **Non fa niente da sola**, e questo è il punto: il cervello sta nel
 * servizio, che continua a lavorare quando lo schermo si spegne e riparte
 * dopo un blackout. Qui si guarda, e si fa l'unica cosa che richiede per
 * forza una persona — scrivere il codice di accoppiamento.
 *
 * La schermata è quella del robot, copiata intera: stesso volto, stessi
 * stati, stessa scena per i video. Un totem in cucina e un robot in corridoio
 * devono assomigliarsi, perché per chi ci passa davanti sono **la stessa
 * casa** che risponde da due punti diversi. Ed è anche il modo più economico
 * di arrivarci: 763 righe già limate su persone vere, non una riga riscritta.
 */
class MainActivity : Activity(), TotemService.Osservatore {

    private val impostazioni by lazy { Impostazioni.di(this) }

    private var servizio: TotemService? = null
    private var aSchermo = false

    private val schermata by lazy {
        Schermata(
            activity = this,
            conVolto = true,
            onContenutoFinito = { perche -> servizio?.contenutoFinito(perche) },
        )
    }

    private val collegamento = object : ServiceConnection {
        override fun onServiceConnected(nome: ComponentName?, legame: IBinder?) {
            servizio = (legame as? TotemService.Collegamento)?.servizio
            if (aSchermo) servizio?.osserva(this@MainActivity)
        }

        override fun onServiceDisconnected(nome: ComponentName?) {
            servizio?.osserva(null)
            servizio = null
        }
    }

    override fun onCreate(statoSalvato: Bundle?) {
        super.onCreate(statoSalvato)

        // **Si accende da sola e non si spegne.** Un totem appeso al muro deve
        // poter mostrare un video senza che nessuno lo sblocchi, e deve
        // restare acceso mentre lo mostra. È la differenza fra un apparecchio
        // e un'applicazione.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        }
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        setContentView(
            schermata.costruisci(
                onTocco = { if (impostazioni.ascoltoConTocco) servizio?.ascoltaOra() },
                onToccoLungo = { apriLaConfigurazione() },
                onAscolta = { if (impostazioni.ascoltoConTocco) servizio?.ascoltaOra() },
            )
        )
        schermata.mostra(Stato.ATTESA, "")

        chiediIPermessi()
        TotemService.avvia(this)
        bindService(Intent(this, TotemService::class.java), collegamento, Context.BIND_AUTO_CREATE)
    }

    /**
     * **La scena si offre solo mentre la finestra è davvero a schermo.**
     *
     * È la lezione del robot letta al contrario. Là il servizio restava
     * aggrappato a un'activity fermata e dichiarava «in riproduzione» a
     * schermo spento. Qui il danno sarebbe peggiore: il servizio accende lo
     * schermo **solo se non trova una scena**, quindi una registrazione che
     * sopravvive allo spegnimento vorrebbe dire un video mandato a una
     * finestra invisibile — riuscito secondo il registro, mai visto da
     * nessuno.
     */
    override fun onStart() {
        super.onStart()
        aSchermo = true
        servizio?.osserva(this)
    }

    override fun onStop() {
        aSchermo = false
        servizio?.osserva(null)
        super.onStop()
    }

    override fun onDestroy() {
        servizio?.osserva(null)
        runCatching { unbindService(collegamento) }
        super.onDestroy()
    }

    // ── ciò che il servizio chiede a questa finestra ─────────────────────────

    override fun stato(stato: Stato, testo: String, dettaglio: String?) =
        schermata.mostra(stato, testo, dettaglio)

    override fun annota(riga: String) = schermata.annota(riga)

    override fun collegata(raggiungibile: Boolean) = schermata.collegata(raggiungibile)

    override fun parla(attivo: Boolean) = schermata.parla(attivo)

    override fun riproduci(
        contenuto: Contenuto,
        intestazioni: Map<String, String>,
        onErrore: (String) -> Unit,
    ) = schermata.scena.riproduci(contenuto, intestazioni, onErrore)

    override fun fermaContenuto(): Boolean = schermata.scena.ferma()

    // ── accoppiamento ────────────────────────────────────────────────────────

    /**
     * Il codice si chiede **sotto un tocco prolungato**, non con un campo
     * sempre in vista.
     *
     * Si usa una volta sola nella vita dell'apparecchio: lasciarne la casella
     * in mezzo al volto per sempre vorrebbe dire sporcare ogni giorno la cosa
     * che si guarda, per un minuto d'installazione. Stessa scelta del robot
     * con il suo pannello nascosto.
     */
    /**
     * Apre l'amministrazione, passando dalla porta col PIN.
     *
     * **Il tocco lungo e` l'unica via.** Non c'e` un'icona nel menu del
     * telefono per questa schermata: il Totem e` un apparecchio, non
     * un'applicazione, e la sua configurazione sta dove uno la cerca —
     * tenendo premuto su di lui.
     */
    private fun apriLaConfigurazione() {
        startActivity(Intent(this, PinActivity::class.java))
    }

    /**
     * I permessi che vanno chiesti a voce alla persona.
     *
     * **Si chiedono qui e non nel servizio**, perché un servizio non ha una
     * finestra su cui mostrare la domanda: Android la mostra solo a
     * un'activity.
     *
     * Senza `CAMERA` concesso, `Camera.open()` non dice «manca il permesso»:
     * dice «Fail to connect to camera service», che manda a cercare un guasto
     * che non c'è.
     */
    private fun chiediIPermessi() {
        val mancanti = PERMESSI.filter {
            checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED
        }
        if (mancanti.isNotEmpty()) requestPermissions(mancanti.toTypedArray(), 1)
    }

    private companion object {
        val PERMESSI: Array<String>
            get() = buildList {
                add(android.Manifest.permission.CAMERA)
                add(android.Manifest.permission.RECORD_AUDIO)
                // Esiste solo da Android 13: chiederlo prima fa fallire la
                // richiesta intera, portandosi dietro anche gli altri due.
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    add(android.Manifest.permission.POST_NOTIFICATIONS)
                }
            }.toTypedArray()
    }
}
