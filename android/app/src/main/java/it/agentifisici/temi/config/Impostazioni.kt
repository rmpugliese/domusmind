package it.agentifisici.temi.config

import android.content.Context
import android.provider.Settings
import android.util.Log
import java.util.Locale

/**
 * Configurazione persistente dell'app.
 *
 * Poca roba, ma è l'unico stato che sopravvive al riavvio del robot: qui
 * finiranno anche la API key e il codice di pairing quando arriverà M3.
 */
class Impostazioni(context: Context) {

    private val prefs = context.getSharedPreferences(ARCHIVIO, Context.MODE_PRIVATE)
    private val appContext = context.applicationContext

    init {
        migraDalNomeVecchio(context)
    }

    /**
     * Recupera le impostazioni salvate quando il sistema si chiamava RoboBrain.
     *
     * Il nome dell'archivio delle preferenze **fa parte dello stato**, non del
     * testo: cambiarlo insieme al resto della rinomina ha fatto ripartire l'app
     * con un archivio nuovo e vuoto — indirizzo, chiave di accesso e PIN
     * rimasti nel vecchio file, e il robot che diceva «non collegato» pur
     * essendo perfettamente accoppiato.
     *
     * È il rischio proprio delle rinomine estese: la maggior parte delle
     * occorrenze è testo, e poi ce n'è una che è una **chiave di archiviazione**
     * — un nome di file, di tabella, di preferenza. Quelle non si sostituiscono:
     * si migrano.
     *
     * Il vecchio archivio **non viene cancellato**. Trecento byte non danno
     * fastidio a nessuno, e finché restano lì c'è una via di ritorno.
     */
    private fun migraDalNomeVecchio(context: Context) {
        if (prefs.contains(CHIAVE_API_KEY) || prefs.contains(CHIAVE_ENDPOINT)) return

        val vecchio = context.getSharedPreferences(ARCHIVIO_PRECEDENTE, Context.MODE_PRIVATE)
        if (vecchio.all.isEmpty()) return

        val modifica = prefs.edit()
        for ((chiave, valore) in vecchio.all) {
            when (valore) {
                is String -> modifica.putString(chiave, valore)
                is Boolean -> modifica.putBoolean(chiave, valore)
                is Long -> modifica.putLong(chiave, valore)
                is Int -> modifica.putInt(chiave, valore)
                is Float -> modifica.putFloat(chiave, valore)
            }
        }
        modifica.apply()
        Log.i(TAG, "impostazioni recuperate da «$ARCHIVIO_PRECEDENTE»: ${vecchio.all.keys}")
    }

    /**
     * Indirizzo della piattaforma. **Deve restare modificabile in qualsiasi
     * momento**, anche a dispositivo già accoppiato (§5.2 delle specifiche):
     * se il server cambia indirizzo, l'unico posto da cui rimediare è lo
     * schermo del robot.
     */
    var endpoint: String
        get() = prefs.getString(CHIAVE_ENDPOINT, ENDPOINT_PREDEFINITO) ?: ENDPOINT_PREDEFINITO
        set(valore) = prefs.edit().putString(CHIAVE_ENDPOINT, valore.trim().trimEnd('/')).apply()

    /**
     * La chiave ricevuta all'accoppiamento. `null` = non ancora accoppiato.
     *
     * Sopravvive al riavvio: il robot si riaccoppia solo se la piattaforma
     * revoca la chiave, non a ogni accensione.
     */
    var apiKey: String?
        get() = prefs.getString(CHIAVE_API_KEY, null)
        set(valore) = prefs.edit().putString(CHIAVE_API_KEY, valore).apply()

    val accoppiato: Boolean
        get() = !apiKey.isNullOrBlank()

    /**
     * I tre modi di mettere il robot in ascolto.
     *
     * **Non sono in ordine di preferenza**: non competono. Sono tre inneschi
     * indipendenti della stessa cosa — aprire il microfono — e arriva prima chi
     * arriva prima. Una gerarchia sarebbe una complicazione senza scopo.
     *
     * Hanno però costi diversi, e per questo si accendono e si spengono
     * separatamente:
     *
     * - **wake word**: non richiede niente, ma il rilevatore di temi non sente
     *   sempre. Acceso di default.
     * - **tocco**: certo come un interruttore, ma richiede le mani e la
     *   vicinanza — tradisce lo scopo di un assistente vocale. Utile per chi non
     *   sa che esiste una wake word.
     *
     * - **presenza**: qualcuno si avvicina e il microfono si apre, senza wake
     *   word e senza mani. È l'unico che non chiede niente alla persona, ed è
     *   anche il più invadente — per questo è **spento di default**, due volte:
     *   serve che il rilevamento sia acceso (`start_detection`, che a sua volta
     *   parte spento) *e* che questo interruttore sia alzato.
     *
     * Questo terzo innesco era stato **rimosso** dall'app, sulla conclusione che
     * il launcher 16405 non rispondesse a `setDetectionModeOn()`. Era sbagliata:
     * mancavano una distanza diversa da zero, il permesso `SETTINGS` e il
     * metadata che permette di chiederlo. Misurato dopo la correzione: funziona,
     * con distanza e angolo.
     */
    var ascoltoConWakeWord: Boolean
        get() = prefs.getBoolean(CHIAVE_WAKE_WORD, true)
        set(v) = prefs.edit().putBoolean(CHIAVE_WAKE_WORD, v).apply()

    var ascoltoConTocco: Boolean
        get() = prefs.getBoolean(CHIAVE_TOCCO, true)
        set(v) = prefs.edit().putBoolean(CHIAVE_TOCCO, v).apply()

    /**
     * **Spento di default.** Un robot che apre il microfono da solo perché
     * qualcuno gli è passato davanti va acceso da chi vive in quella casa, non
     * trovato già acceso.
     */
    var ascoltoConPresenza: Boolean
        get() = prefs.getBoolean(CHIAVE_PRESENZA, false)
        set(v) = prefs.edit().putBoolean(CHIAVE_PRESENZA, v).apply()

    /**
     * Se «spegniti» detto a voce spegne davvero il robot.
     *
     * **Acceso di default, e la protezione non è questo interruttore**: è la
     * conferma parlata che il robot chiede prima di eseguire, e il fatto che
     * la frase non passi da nessun modello linguistico. L'interruttore serve
     * al caso che nessuna delle due copre — una casa in cui la persona che
     * vive col robot non può raggiungerlo fisicamente per riaccenderlo, o in
     * cui passa gente che la direbbe per gioco.
     *
     * **Chi lo lascia acceso sappia cosa compra**: dopo lo spegnimento non
     * c'è più né battito, né piattaforma, né `adb`. Qualcuno deve andare dal
     * robot e premere il pulsante. Il riposo (`riposati`) non passa di qui,
     * perché da lì si torna dicendo «ehi temi».
     */
    var spegnimentoAVoce: Boolean
        get() = prefs.getBoolean(CHIAVE_SPEGNIMENTO, true)
        set(v) = prefs.edit().putBoolean(CHIAVE_SPEGNIMENTO, v).apply()

    /**
     * Se la schermata principale mostra il volto disegnato invece del solo
     * testo.
     *
     * **Acceso di default**: il volto è la forma pensata per la casa, quella
     * spartana per lo sviluppo. Chi sviluppa sa dove spegnerlo; chi vive con il
     * robot non deve accorgersi che esiste un'opzione.
     *
     * Il registro non se ne va: resta a un tocco sull'intestazione, come prima.
     */
    var voltoAttivo: Boolean
        get() = prefs.getBoolean(CHIAVE_VOLTO, true)
        set(v) = prefs.edit().putBoolean(CHIAVE_VOLTO, v).apply()

    /**
     * Timer e sveglie impostati, in JSON.
     *
     * Stanno qui e non in memoria per una ragione sola: **`AlarmManager`
     * sopravvive all'app che muore, ma non al robot che si riavvia**. Una
     * sveglia messa la sera e un riavvio notturno farebbero una mattina in cui
     * non suona niente, senza che da nessuna parte risulti che c'era.
     *
     * JSON in una preferenza invece che un archivio vero perché sono tre
     * campi e durano ore: una tabella per questo sarebbe mobilio.
     */
    var suonerie: String?
        get() = prefs.getString(CHIAVE_SUONERIE, null)
        set(v) = prefs.edit().putString(CHIAVE_SUONERIE, v).apply()

    /**
     * Quanti cassetti ha la cassettiera collegata.
     *
     * **Il firmware ne gestisce quattro, la cassettiera ne ha due**, e la
     * differenza non è un dettaglio grafico: se il robot dichiarasse quattro
     * capacità, `apri_cassetto 3` verrebbe accettato, il servo inesistente non
     * si muoverebbe e l'Arduino risponderebbe «Cassetto 3: aperto». Un comando
     * riuscito su un cassetto che non c'è.
     *
     * Il numero è una proprietà di *questo* mobile, non dello sketch: sta qui e
     * non nel firmware, che resta generico.
     */
    /**
     * Il codice che apre i cassetti dei farmaci, **salvato come impronta**.
     *
     * Sul disco non ci sono le cifre ma un SHA-256 con un sale casuale per
     * installazione. La verifica funziona identica e chi apre il file non
     * trova il codice.
     *
     * Onestà su cosa compra: contro chi ha root e `adb` — che su questo robot
     * sono aperti — quattro cifre si provano tutte contro un'impronta in un
     * secondo, quindi è un dosso, non un muro. Serve contro chi guarda lo
     * schermo, contro una copia del file, contro chi sa usare un telefono ma
     * non un debugger. La protezione vera resta l'altra: **tre tentativi e
     * trenta secondi di pausa** sul tastierino, che rende impraticabile
     * provare le cifre dove si aprono davvero i cassetti.
     *
     * **Vuoto significa chiuso**, non «nessuna protezione»: un armadietto di
     * farmaci lasciato libero da una configurazione dimenticata sarebbe il
     * guasto peggiore di tutta questa funzione.
     */
    val codiceCassettiImpostato: Boolean
        get() = !prefs.getString(CHIAVE_CODICE_CASSETTI, "").isNullOrBlank()

    fun impostaCodiceCassetti(codice: String) {
        val pulito = codice.trim()
        if (pulito.isEmpty()) {
            prefs.edit().remove(CHIAVE_CODICE_CASSETTI).apply()
            Log.i(TAG, "codice dei cassetti rimosso: i cassetti non si aprono")
            return
        }
        prefs.edit().putString(CHIAVE_CODICE_CASSETTI, impronta(pulito)).apply()
        Log.i(TAG, "codice dei cassetti impostato")
    }

    fun codiceCassettiCorretto(digitato: String): Boolean {
        val salvata = prefs.getString(CHIAVE_CODICE_CASSETTI, "").orEmpty()
        if (salvata.isBlank() || digitato.isBlank()) return false
        return impronta(digitato) == salvata
    }

    /**
     * Il sale nasce alla prima impostazione e resta.
     *
     * Senza, due robot con lo stesso codice avrebbero la stessa impronta, e da
     * un'impronta nota si riconoscerebbe il codice senza calcolare niente.
     */
    private fun sale(): String {
        prefs.getString(CHIAVE_SALE_CASSETTI, null)?.let { return it }
        val nuovo = java.util.UUID.randomUUID().toString()
        prefs.edit().putString(CHIAVE_SALE_CASSETTI, nuovo).apply()
        return nuovo
    }

    private fun impronta(codice: String): String =
        java.security.MessageDigest.getInstance("SHA-256")
            .digest("${sale()}:$codice".toByteArray())
            .joinToString("") { "%02x".format(it) }

    var cassettiQuanti: Int
        get() = prefs.getInt(CHIAVE_CASSETTI, 2).coerceIn(1, 4)
        set(v) = prefs.edit().putInt(CHIAVE_CASSETTI, v.coerceIn(1, 4)).apply()

    /**
     * Quando il robot ha salutato l'ultima volta.
     *
     * Sta nelle preferenze e non in memoria perché serve proprio a sopravvivere
     * alla morte del processo: è quella, non l'accensione, a far ripetere il
     * saluto.
     */
    var ultimoSalutoMs: Long
        get() = prefs.getLong(CHIAVE_SALUTO, 0L)
        set(v) = prefs.edit().putLong(CHIAVE_SALUTO, v).apply()

    /**
     * PIN che protegge la configurazione (§5.3).
     *
     * **Non esiste un valore predefinito**, di proposito: una password
     * distribuita insieme all'app è pubblica per definizione — la conosce
     * chiunque legga il codice o possieda un altro dispositivo. Finché non è
     * impostato la configurazione resta aperta, come è necessario per poter
     * fare il primo accoppiamento.
     *
     * **Non esiste una via di recupero.** PIN dimenticato significa azzerare i
     * dati dell'app (`adb shell pm clear it.agentifisici.temi`) e riaccoppiare.
     * Mezzo minuto, e nessuna porta di servizio in un sistema che vive in casa
     * di qualcuno.
     */
    var pin: String?
        get() = prefs.getString(CHIAVE_PIN, null)
        set(valore) = prefs.edit().putString(CHIAVE_PIN, valore).apply()

    val pinImpostato: Boolean
        get() = !pin.isNullOrBlank()

    fun pinCorretto(tentativo: String): Boolean = pin == tentativo

    /**
     * Identificativo stabile del dispositivo, derivato dall'ANDROID_ID.
     *
     * Sopravvive alla reinstallazione dell'app e cambia solo con un reset di
     * fabbrica. In M3 sarà la chiave con cui il robot si presenta alla
     * piattaforma per l'accoppiamento.
     */
    val deviceId: String by lazy {
        @Suppress("HardwareIds")
        val androidId = Settings.Secure.getString(appContext.contentResolver, Settings.Secure.ANDROID_ID)
            ?: "sconosciuto"
        "temi-" + androidId.take(8).lowercase(Locale.ROOT)
    }

    private companion object {
        const val TAG = "DomusMind.Impostazioni"

        /**
         * Il nome dell'archivio delle preferenze. **Non è testo, è una chiave**:
         * cambiarlo perde tutto quello che c'era. Se dovesse cambiare ancora,
         * il vecchio nome va aggiunto alla migrazione qui sopra.
         */
        const val ARCHIVIO = "domusmind"
        const val ARCHIVIO_PRECEDENTE = "robobrain"

        const val CHIAVE_ENDPOINT = "endpoint"
        const val CHIAVE_API_KEY = "api_key"
        const val CHIAVE_SUONERIE = "suonerie"
        const val CHIAVE_PIN = "pin"
        const val CHIAVE_WAKE_WORD = "ascolto_wake_word"
        const val CHIAVE_TOCCO = "ascolto_tocco"
        const val CHIAVE_PRESENZA = "ascolto_presenza"
        const val CHIAVE_CASSETTI = "cassetti_quanti"
        const val CHIAVE_CODICE_CASSETTI = "cassetti_codice_impronta"
        const val CHIAVE_SALE_CASSETTI = "cassetti_sale"
        const val CHIAVE_VOLTO = "volto"
        const val CHIAVE_SPEGNIMENTO = "spegnimento_a_voce"
        const val CHIAVE_SALUTO = "ultimo_saluto"

        /** Il Mac di sviluppo. Si cambia dalla schermata di configurazione. */
        const val ENDPOINT_PREDEFINITO = "http://192.168.1.33:8000"
    }
}
