package it.agentifisici.temi.locker

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbManager
import android.util.Log
import com.hoho.android.usbserial.driver.CdcAcmSerialDriver
import com.hoho.android.usbserial.driver.ProbeTable
import com.hoho.android.usbserial.driver.UsbSerialPort
import com.hoho.android.usbserial.driver.UsbSerialProber
import java.util.concurrent.Executors

/**
 * La cassettiera dei farmaci: due serrature comandate da un Arduino via USB.
 *
 * L'Arduino monta lo sketch scritto con gli studenti ITS, e **non è stato
 * toccato**: fa una cosa sola e la fa. Il protocollo è di tre byte —
 *
 *     O1\n   apri il cassetto 1        C1\n   chiudi il cassetto 1
 *     O2\n   apri il cassetto 2        I0\n   stato di tutti → "0;1;0;0;"
 *
 * Tre caratteri esatti, perché il firmware controlla `cmd[2] == '\n'`: `I\n` da
 * solo non verrebbe riconosciuto, ed è la ragione per cui lo stato si chiede
 * con `I0\n`.
 *
 * **Un comando alla volta.** Il firmware legge con `Serial.readString()`, che
 * raccoglie tutto quello che è arrivato entro un secondo: due comandi spediti
 * insieme diventano una stringa sola, il primo viene eseguito e **il secondo
 * sparisce in silenzio**. Qui si serializza su un thread solo con una pausa
 * fra l'uno e l'altro.
 *
 * **Quello che torna è una convinzione, non una misura.** Il firmware scrive
 * «Cassetto 1: aperto» perché ha ricevuto l'ordine, non perché abbia
 * verificato che il cassetto si sia aperto: se il servo si inceppa la risposta
 * è identica. Finché non ci sarà un sensore su ogni cassetto, questo stato va
 * chiamato per quello che è.
 */
class Cassettiera(
    private val context: Context,
    private val log: (String) -> Unit,
    /** Quanti cassetti ha davvero il mobile: dal firmware non si può sapere. */
    private val quanti: Int = 2,
) {

    private val gestore = context.getSystemService(Context.USB_SERVICE) as UsbManager
    private val esecutore = Executors.newSingleThreadExecutor()
    private var porta: UsbSerialPort? = null

    /**
     * Se la porta è **aperta adesso**. Diverso da [presente].
     */
    val aperta: Boolean get() = porta != null

    /**
     * Se una cassettiera è attaccata alla USB, **senza aprirle la porta**.
     *
     * La distinzione fra questa e [aperta] non è pedanteria: aprire la porta
     * alza il DTR, e sulla Nano Every il DTR **resetta la scheda**. Lo sketch
     * riparte, il suo `setup()` riporta i servo a posizione, e i cassetti fanno
     * rumore. Va benissimo quando qualcuno ha chiesto di aprire un cassetto; è
     * insensato ogni volta che l'applicazione si avvia.
     *
     * Al manifest serve sapere *se ci sono*, non *se rispondono*, e questo lo
     * dice l'enumerazione USB — che non tocca la scheda.
     */
    val presente: Boolean get() = quanti > 0 && trovaDispositivo() != null

    private fun trovaDispositivo() = gestore.deviceList.values.firstOrNull {
        cercatore().probeDevice(it) != null
            || UsbSerialProber.getDefaultProber().probeDevice(it) != null
    }

    /**
     * La tabella dei dispositivi riconosciuti, **con la Nano Every aggiunta a
     * mano**.
     *
     * `2341:0058` è una scheda del 2019 e le tabelle predefinite delle
     * librerie sono più vecchie. Registrarla esplicitamente costa una riga e
     * toglie di mezzo la dipendenza da cosa la libreria sappia già: la Nano
     * Every espone un CDC-ACM standard, e quel driver lo sa guidare.
     */
    private fun cercatore(): UsbSerialProber {
        val tabella = ProbeTable()
        tabella.addProduct(VENDOR_ARDUINO, PRODOTTO_NANO_EVERY, CdcAcmSerialDriver::class.java)
        return UsbSerialProber(tabella)
    }

    /**
     * Cerca l'Arduino, chiede il permesso se serve, apre la porta.
     *
     * Il permesso USB è **dell'utente**, non dell'app: Android mostra una
     * finestra la prima volta. Su un robot in kiosk quella finestra va accettata
     * una volta sola, spuntando «usa sempre per questo dispositivo».
     */
    fun collega(onPronta: (Boolean) -> Unit) {
        if (porta != null) {
            onPronta(true)
            return
        }
        val dispositivo = trovaDispositivo()
        if (dispositivo == null) {
            log("[cassettiera] nessun Arduino collegato")
            onPronta(false)
            return
        }
        log("[cassettiera] trovata ${"%04x".format(dispositivo.vendorId)}:"
            + "%04x".format(dispositivo.productId))

        if (gestore.hasPermission(dispositivo)) {
            apriPorta(dispositivo, onPronta)
            return
        }

        log("[cassettiera] chiedo il permesso USB")
        context.registerReceiver(object : BroadcastReceiver() {
            override fun onReceive(contesto: Context, intento: Intent) {
                context.unregisterReceiver(this)
                if (intento.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)) {
                    apriPorta(dispositivo, onPronta)
                } else {
                    log("[cassettiera] permesso USB negato")
                    onPronta(false)
                }
            }
        }, IntentFilter(AZIONE_PERMESSO))

        gestore.requestPermission(
            dispositivo,
            PendingIntent.getBroadcast(
                context, 0, Intent(AZIONE_PERMESSO), PendingIntent.FLAG_IMMUTABLE
            ),
        )
    }

    private fun apriPorta(dispositivo: android.hardware.usb.UsbDevice, onPronta: (Boolean) -> Unit) {
        esecutore.execute {
            try {
                val guida = cercatore().probeDevice(dispositivo)
                    ?: UsbSerialProber.getDefaultProber().probeDevice(dispositivo)
                val connessione = gestore.openDevice(dispositivo)
                    ?: throw IllegalStateException("openDevice ha restituito null")
                val nuova = guida!!.ports[0]
                nuova.open(connessione)
                nuova.setParameters(BAUD, 8, UsbSerialPort.STOPBITS_1, UsbSerialPort.PARITY_NONE)
                // DTR alto: sulla Nano Every il ponte USB lo usa per il reset,
                // e senza il firmware non riceve niente.
                nuova.dtr = true
                porta = nuova
                log("[cassettiera] porta aperta a $BAUD")

                // L'apertura resetta la scheda: il banner che arriva subito
                // dopo è la prova che il firmware è vivo, e va tolto di mezzo
                // prima di leggere la risposta a un comando.
                Thread.sleep(ATTESA_RESET_MS)
                val banner = leggi(ATTESA_LETTURA_MS)
                if (banner.isNotBlank()) log("[cassettiera] $banner")
                onPronta(true)
            } catch (errore: Exception) {
                Log.e(TAG, "apertura fallita", errore)
                log("[cassettiera] non si apre: ${errore.message}")
                porta = null
                onPronta(false)
            }
        }
    }

    fun apri(numero: Int, onRisposta: (String) -> Unit) = seEsiste(numero, onRisposta) {
        quandoAperta(onRisposta) { comanda("O$numero") { onRisposta(riassumi(it)) } }
    }

    fun chiudi(numero: Int, onRisposta: (String) -> Unit) = seEsiste(numero, onRisposta) {
        quandoAperta(onRisposta) { comanda("C$numero") { onRisposta(riassumi(it)) } }
    }

    /**
     * Lo stato dei cassetti che esistono, interpretato.
     *
     * `null` se la risposta non si è capita — e **non una lista di chiusi**,
     * che è la scorciatoia comoda e sbagliata: «non lo so» e «sono tutti
     * chiusi» sono due cose diverse, e la seconda è quella che tranquillizza
     * chi legge.
     */
    fun stato(onStato: (List<Boolean>?) -> Unit) {
        quandoAperta({ onStato(null) }) {
            comanda("I0") { risposta -> onStato(interpreta(risposta)) }
        }
    }

    /**
     * Apre la porta se non è già aperta, poi fa la cosa.
     *
     * **È qui che i cassetti fanno rumore, ed è il posto giusto.** Aprire la
     * porta resetta la scheda e i servo si riposizionano: chi ha appena chiesto
     * di aprire un cassetto se lo aspetta, chi ha appena acceso il robot no.
     * Prima la porta si apriva all'avvio dell'applicazione, perché serviva a
     * sapere se una cassettiera c'era — ma quella domanda ha una risposta che
     * non tocca la scheda, ed è [presente].
     */
    private fun quandoAperta(onGuasto: (String) -> Unit, azione: () -> Unit) {
        if (porta != null) {
            azione()
            return
        }
        collega { pronta ->
            if (pronta) azione()
            else onGuasto("la cassettiera non risponde")
        }
    }

    /**
     * Rifiuta un cassetto che non c'è, **invece di lasciarlo provare**.
     *
     * Il firmware ne conosce quattro: `O3` su una cassettiera da due muove un
     * servo inesistente e risponde «Cassetto 3: aperto». Un comando riuscito su
     * un cassetto che non esiste è peggio di un errore.
     */
    private fun seEsiste(numero: Int, onRisposta: (String) -> Unit, azione: () -> Unit) {
        if (numero in 1..quanti) azione()
        else onRisposta("il cassetto $numero non esiste: ce ne sono $quanti")
    }

    /** Da `0;1;0;0;` alla lista dei cassetti che ci sono davvero. */
    private fun interpreta(risposta: String): List<Boolean>? {
        val cifre = Regex("[01](?=;)").findAll(risposta).map { it.value == "1" }.toList()
        return if (cifre.size >= quanti) cifre.take(quanti) else null
    }

    /**
     * La risposta a un'apertura, senza i cassetti che non esistono.
     *
     * Il firmware elenca sempre quattro righe. Mostrarle tutte fa credere che
     * il mobile ne abbia quattro, ed è già successo.
     */
    private fun riassumi(risposta: String): String =
        risposta.lineSequence()
            .filter { riga ->
                val numero = Regex("Cassetto (\\d)").find(riga)?.groupValues?.get(1)?.toIntOrNull()
                numero == null || numero <= quanti
            }
            .joinToString("\n") { it.trim() }
            .trim()

    private fun comanda(comando: String, onRisposta: (String) -> Unit) {
        esecutore.execute {
            val aperta = porta
            if (aperta == null) {
                onRisposta("porta non aperta")
                return@execute
            }
            try {
                aperta.write("$comando\n".toByteArray(), SCRITTURA_MS)
                Log.d(TAG, "→ $comando")
                val risposta = leggi(ATTESA_LETTURA_MS)
                Log.d(TAG, "← $risposta")
                onRisposta(risposta.ifBlank { "(nessuna risposta)" })
                // La pausa non è cortesia: il firmware impiega fino a un
                // secondo per tornare in ascolto, e due comandi ravvicinati
                // ne fanno sparire uno.
                Thread.sleep(PAUSA_FRA_COMANDI_MS)
            } catch (errore: Exception) {
                Log.e(TAG, "comando $comando fallito", errore)
                onRisposta("errore: ${errore.message}")
            }
        }
    }

    /**
     * Legge **finché la linea tace**, non per un tempo stabilito.
     *
     * La prima versione leggeva per un secondo e mezzo, e perdeva la risposta a
     * `O` e `C`: lo sketch muove il servo con novanta passi da dieci
     * millisecondi — **quasi un secondo** — e solo dopo stampa, mentre prima
     * ancora `Serial.readString()` può trattenere il firmware per un altro
     * secondo. La finestra si chiudeva un attimo prima, e nel registro
     * comparivano comandi eseguiti con risposta vuota.
     *
     * Allungare il numero sarebbe stata un'altra scommessa sulla stessa
     * ipotesi. Qui invece si aspetta il primo byte fino a [attesaMs], poi si
     * raccoglie finché passano [SILENZIO_MS] senza che arrivi nulla: la durata
     * la decide l'Arduino, che è l'unico che la sa.
     */
    private fun leggi(attesaMs: Long): String {
        val aperta = porta ?: return ""
        val buffer = ByteArray(512)
        val raccolto = StringBuilder()
        val scadenza = System.currentTimeMillis() + attesaMs
        var ultimoByte = 0L

        while (true) {
            val quanti = runCatching { aperta.read(buffer, LETTURA_MS) }.getOrDefault(0)
            if (quanti > 0) {
                raccolto.append(String(buffer, 0, quanti))
                ultimoByte = System.currentTimeMillis()
                continue
            }
            // Niente in questo giro: o non è ancora cominciato niente, e allora
            // si aspetta fino alla scadenza; o è finito, e allora basta il
            // silenzio a dirlo.
            val adesso = System.currentTimeMillis()
            if (ultimoByte == 0L && adesso > scadenza) break
            if (ultimoByte != 0L && adesso - ultimoByte > SILENZIO_MS) break
        }
        return raccolto.toString().trim()
    }

    fun scollega() {
        esecutore.execute {
            runCatching { porta?.close() }
            porta = null
            log("[cassettiera] porta chiusa")
        }
    }

    private companion object {
        const val TAG = "DomusMind.Cassettiera"
        const val AZIONE_PERMESSO = "it.agentifisici.temi.PERMESSO_USB"

        const val VENDOR_ARDUINO = 0x2341
        const val PRODOTTO_NANO_EVERY = 0x0058

        /** Come nello sketch: `Serial.begin(19200)`. */
        const val BAUD = 19200

        const val SCRITTURA_MS = 2_000
        const val ATTESA_RESET_MS = 2_000L

        /**
         * Quanto si aspetta il **primo** byte di una risposta. Generoso perché
         * un'apertura può metterci quasi due secondi fra la lettura del
         * comando e la fine della corsa del servo.
         */
        const val ATTESA_LETTURA_MS = 3_000L

        /** Silenzio dopo il quale la risposta si considera finita. */
        const val SILENZIO_MS = 250L

        /** Quanto blocca una singola `read`: breve, per accorgersi del silenzio. */
        const val LETTURA_MS = 120

        const val PAUSA_FRA_COMANDI_MS = 400L
    }
}
