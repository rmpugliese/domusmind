package it.agentifisici.temi

import android.Manifest
import android.app.Activity
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.IBinder
import android.util.Log
import it.agentifisici.temi.config.Impostazioni
import it.agentifisici.temi.locker.HoFinito
import it.agentifisici.temi.locker.Tastierino
import it.agentifisici.temi.platform.Contenuto
import it.agentifisici.temi.config.PinActivity
import it.agentifisici.temi.service.DomusMindService
import it.agentifisici.temi.ui.Schermata
import it.agentifisici.temi.ui.Stato

/**
 * La finestra sul servizio.
 *
 * Da M7 questa classe **non parla con il robot**: si limita a mostrare quello
 * che [DomusMindService] sta già facendo. Può aprirsi, chiudersi, essere
 * distrutta e ricreata senza che il robot smetta di ascoltare — che è
 * esattamente il difetto costato due bugie del robot in M5, quando i listener
 * dell'SDK vivevano qui dentro.
 *
 * Tutto ciò che c'era prima — voce, fast-path, esecutore, piattaforma — sta nel
 * servizio. Qui restano solo il volto e il modo di raggiungere la
 * configurazione.
 */
class MainActivity : Activity(), DomusMindService.Osservatore {

    private lateinit var schermata: Schermata
    private var servizio: DomusMindService? = null

    /**
     * Con quale aspetto la schermata è stata costruita.
     *
     * Serve perché l'interruttore del volto si tocca nella configurazione, che
     * è un'altra activity: tornando indietro questa non viene ricreata, e senza
     * il confronto in [onStart] la modifica sembrerebbe non aver avuto alcun
     * effetto — il modo più sicuro di far credere che un'opzione sia rotta.
     */
    private var costruitaConVolto = false

    private val collegamento = object : ServiceConnection {
        override fun onServiceConnected(nome: ComponentName?, binder: IBinder?) {
            servizio = (binder as DomusMindService.Collegamento).servizio
            // Il servizio ci ripete subito stato e registro: chi apre l'app a
            // metà conversazione deve vedere cosa sta succedendo, non una
            // schermata vuota. Il registro va azzerato prima, altrimenti la
            // ripetizione si somma a quello che c'è già.
            schermata.azzeraRegistro()
            servizio?.osserva(this@MainActivity)
        }

        override fun onServiceDisconnected(nome: ComponentName?) {
            servizio = null
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        costruitaConVolto = Impostazioni(this).voltoAttivo
        schermata = Schermata(
            this,
            conVolto = costruitaConVolto,
            // Un contenuto finito è una notizia del robot, non dell'interfaccia:
            // la piattaforma deve sapere che lo schermo è di nuovo libero.
            onContenutoFinito = { perché -> servizio?.contenutoFinito(perché) },
        )
        setContentView(
            schermata.costruisci(
                onTocco = {},
                onToccoLungo = { startActivity(Intent(this, PinActivity::class.java)) },
                onAscolta = { servizio?.let { if (it.toccoAbilitato) it.ascoltaOra() } },
            )
        )

        chiediLaFotocamera()

        // Avviato **e** legato: `startService` lo fa vivere per conto suo anche
        // quando l'interfaccia sparisce, `bindService` ci dà il filo per
        // guardarci dentro.
        DomusMindService.avvia(this)
    }

    /**
     * Chiede il permesso della fotocamera se manca.
     *
     * **L'app dipendeva da un permesso che non chiedeva mai.** Lo chiedeva solo
     * `CameraProbeActivity`, che è una schermata di diagnostica: bastava
     * aprirla una volta durante lo sviluppo e tutto funzionava, finché il
     * permesso restava. Android 11 però **revoca da sé i permessi delle app
     * inutilizzate**, e il 9 settembre il robot ha smesso di scattare senza che
     * nessuno avesse toccato niente.
     *
     * Il guasto era anche difficile da leggere: `Camera.open()` senza permesso
     * dice *«Fail to connect to camera service»*, che suona come un cavo
     * staccato. Adesso il permesso si chiede qui, e la prima apertura
     * dell'applicazione rimette a posto una revoca. Chiederlo a ogni avvio non
     * dà fastidio: se c'è già, Android non mostra niente.
     */
    private fun chiediLaFotocamera() {
        if (checkSelfPermission(Manifest.permission.CAMERA)
            != PackageManager.PERMISSION_GRANTED
        ) {
            Log.i(TAG, "permesso fotocamera mancante: lo chiedo")
            requestPermissions(arrayOf(Manifest.permission.CAMERA), RICHIESTA_FOTOCAMERA)
        }
    }

    override fun onStart() {
        super.onStart()
        if (costruitaConVolto != Impostazioni(this).voltoAttivo) {
            recreate()
            return
        }
        bindService(
            Intent(this, DomusMindService::class.java),
            collegamento,
            Context.BIND_AUTO_CREATE,
        )
    }

    override fun onStop() {
        super.onStop()
        servizio?.osserva(null)
        runCatching { unbindService(collegamento) }
        servizio = null
    }

    // ── ciò che il servizio ci racconta ─────────────────────────────────────

    override fun stato(stato: Stato, testo: String, dettaglio: String?) =
        schermata.mostra(stato, testo, dettaglio)

    override fun annota(riga: String) = schermata.annota(riga)

    override fun collegata(raggiungibile: Boolean) = schermata.collegata(raggiungibile)

    override fun batteria(livello: Int?, inCarica: Boolean) =
        schermata.batteria(livello, inCarica)

    override fun parla(attivo: Boolean) = schermata.parla(attivo)

    override fun riproduci(
        contenuto: Contenuto,
        intestazioni: Map<String, String>,
        onErrore: (String) -> Unit,
    ) = schermata.scena.riproduci(contenuto, intestazioni, onErrore)

    override fun fermaContenuto(): Boolean = schermata.scena.ferma()

    override fun contenutoInScena(): Boolean = schermata.scena.contenuto != null

    override fun chiediCodice(numero: Int, messaggio: String?, onEsito: (Boolean) -> Unit) {
        val impostazioni = Impostazioni(this)
        Tastierino(
            this,
            "Codice per aprire il cassetto $numero",
            impostazioni::codiceCassettiCorretto,
            impostazioni.codiceCassettiImpostato,
            { riga -> schermata.annota(riga) },
            onEsito,
        ).show()
    }

    override fun attendiFine(
        numero: Int,
        messaggio: String?,
        secondi: Int,
        onFine: (Boolean) -> Unit,
    ) {
        HoFinito(this, numero, messaggio, secondi, onFine).show()
    }

    private companion object {
        const val TAG = "DomusMind.MainActivity"
        const val RICHIESTA_FOTOCAMERA = 42
    }
}
