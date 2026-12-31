package it.agentifisici.totem.config

import android.content.Context
import android.provider.Settings
import java.util.Locale

/**
 * Quel poco che il Totem deve ricordare fra un avvio e l'altro.
 *
 * **Minima di proposito.** L'app del robot ha una configurazione con quindici
 * chiavi, cresciuta un problema alla volta; qui ci sono le tre che servono a
 * esistere. Le altre arriveranno quando serviranno davvero, e non prima: una
 * preferenza che nessuno legge è una cosa che si può sbagliare gratis.
 */
class Impostazioni private constructor(private val contesto: Context) {

    private val archivio = contesto.getSharedPreferences(ARCHIVIO, Context.MODE_PRIVATE)

    /**
     * Dove sta la piattaforma.
     *
     * **Non è cablato, ed è importante che resti così.** Oggi la piattaforma
     * gira sul NUC, ma l'obiettivo dichiarato è farla girare un giorno su
     * questo stesso telefono: quel giorno qui ci sarà `127.0.0.1` e non dovrà
     * cambiare una riga di codice.
     */
    var endpoint: String
        get() = archivio.getString(CHIAVE_ENDPOINT, ENDPOINT_PREDEFINITO)!!
        set(valore) { archivio.edit().putString(CHIAVE_ENDPOINT, valore.trimEnd('/')).apply() }

    /** La chiave ricevuta all'accoppiamento. `null` = non ancora accoppiato. */
    var apiKey: String?
        get() = archivio.getString(CHIAVE_API_KEY, null)
        set(valore) { archivio.edit().putString(CHIAVE_API_KEY, valore).apply() }

    val accoppiato: Boolean get() = !apiKey.isNullOrBlank()

    /**
     * Timer e sveglie, come JSON, cosi` come `Sveglie` li scrive.
     *
     * Le tiene il Totem e non la piattaforma per la ragione gia` scritta
     * sull'app del robot: un timer da tre minuti consegnato sul battito
     * suonerebbe fra 3:00 e 3:20, e quello non e` un timer, e` un
     * suggerimento. Qui c'e` `AlarmManager`, che e` preciso e suona anche a
     * rete staccata.
     */
    var suonerie: String?
        get() = archivio.getString(CHIAVE_SUONERIE, null)
        set(valore) = archivio.edit().putString(CHIAVE_SUONERIE, valore).apply()

    /**
     * Se il Totem risponde al proprio nome.
     *
     * **Spegnerlo e` l'unico interruttore vero sul microfono.** Il tocco resta
     * e il Totem continua a funzionare; quello che smette e` l'ascolto
     * continuo. Chi ha ospiti, o semplicemente non vuole un microfono aperto
     * in cucina quella sera, deve poterlo fare **senza un cavo** — ed e` il
     * motivo per cui questa schermata esiste.
     */
    var ascoltoConRichiamo: Boolean
        get() = archivio.getBoolean(CHIAVE_RICHIAMO, true)
        set(valore) = archivio.edit().putBoolean(CHIAVE_RICHIAMO, valore).apply()

    /** Se toccare il volto mette il Totem in ascolto. */
    var ascoltoConTocco: Boolean
        get() = archivio.getBoolean(CHIAVE_TOCCO, true)
        set(valore) = archivio.edit().putBoolean(CHIAVE_TOCCO, valore).apply()

    /**
     * Il PIN che protegge la configurazione. `null` = non ancora scelto.
     *
     * **Non e` sicurezza, e` protezione dagli incidenti.** Il Totem sta a
     * portata di chiunque passi, e un indirizzo della piattaforma cambiato per
     * sbaglio produce un apparecchio che smette di funzionare senza che
     * nessuno sappia perche'.
     */
    var pin: String?
        get() = archivio.getString(CHIAVE_PIN, null)
        set(valore) = archivio.edit().putString(CHIAVE_PIN, valore).apply()

    val pinImpostato: Boolean get() = !pin.isNullOrBlank()

    /**
     * **In chiaro, e deliberatamente.** Cifrarlo con una chiave che sta nella
     * stessa app non proteggerebbe da nessuno: chi legge l'archivio legge
     * anche la chiave. Scriverlo cosi` dice la verita` su quanto vale — una
     * barriera contro gli incidenti, non contro un attaccante.
     *
     * **Non esiste una via di recupero.** PIN dimenticato significa azzerare i
     * dati dell'app (`adb shell pm clear it.agentifisici.totem`) e
     * riaccoppiare: mezzo minuto, e nessuna porta di servizio in un sistema
     * che vive in casa di qualcuno.
     */
    fun pinCorretto(tentativo: String): Boolean = pin == tentativo

    /**
     * Identificativo stabile, derivato dall'ANDROID_ID come sul robot.
     *
     * Stabile fra i riavvii e diverso su ogni telefono: due Totem in casa non
     * si contendono la stessa riga nella rubrica della piattaforma.
     */
    val deviceId: String by lazy {
        @Suppress("HardwareIds")
        val androidId = Settings.Secure.getString(contesto.contentResolver, Settings.Secure.ANDROID_ID)
        "totem-" + (androidId ?: "sconosciuto").take(8).lowercase(Locale.ROOT)
    }

    companion object {
        private const val ARCHIVIO = "domusmind-totem"
        private const val CHIAVE_ENDPOINT = "endpoint"
        private const val CHIAVE_API_KEY = "api_key"
        private const val CHIAVE_SUONERIE = "suonerie"
        private const val CHIAVE_RICHIAMO = "ascolto_richiamo"
        private const val CHIAVE_TOCCO = "ascolto_tocco"
        private const val CHIAVE_PIN = "pin"

        /** Il NUC di casa: è solo il valore iniziale, si cambia dalla schermata. */
        const val ENDPOINT_PREDEFINITO = "http://192.168.1.33:8000"

        @Volatile private var sola: Impostazioni? = null

        fun di(contesto: Context): Impostazioni = sola ?: synchronized(this) {
            sola ?: Impostazioni(contesto.applicationContext).also { sola = it }
        }
    }
}
