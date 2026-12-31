package it.agentifisici.totem.platform

import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.util.Log
import org.json.JSONObject
import java.io.BufferedReader
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

/**
 * Un contenuto multimediale, risolto: dove sta e come si guarda.
 *
 * `autenticato` non si deduce dall'indirizzo. Guardare se comincia come
 * l'endpoint sembra furbo e sbaglia il giorno in cui la piattaforma cambia
 * porta: chi sa se serve la chiave è chi ha dato l'indirizzo.
 */
data class Contenuto(
    val nome: String,
    val tipo: String,
    val url: String,
    val autenticato: Boolean,
    val secondi: Int,
    /**
     * Vero se questo contenuto **non finisce**: una radio, una webcam.
     *
     * Non è «è lungo»: è di natura diversa. Un video è un'azione che comincia,
     * dura e finisce, e il passo di piano finisce con lui. Una radio è uno
     * stato, come una lampada accesa — parte, e resta accesa finché qualcuno
     * non la spegne.
     *
     * Lo dichiara chi l'ha aggiunto in piattaforma, e **non si deduce
     * dall'indirizzo**: lo stesso `.mp3` può essere una canzone di tre minuti
     * o una radio che trasmette da trent'anni.
     */
    val continuo: Boolean = false,
)

/** Ciò che la piattaforma risponde a un turno di conversazione (§6). */
data class RispostaPiattaforma(
    val sessionId: String?,
    val say: String?,
    val azione: JSONObject?,
    val endTurn: Boolean,
)

/**
 * Il collegamento con la piattaforma: accoppiamento, manifest, conversazione.
 *
 * Volutamente senza librerie: `HttpURLConnection` e `org.json` ci sono già in
 * Android, e su una LAN in chiaro fanno esattamente il lavoro. Una dipendenza
 * in meno è una cosa in meno che può rompersi su Android 6 — e una cosa in meno
 * da spiegare.
 *
 * Le chiamate girano su un thread separato, ma **l'esito torna sempre sul
 * thread principale**: chi passa una funzione a questi metodi può toccare lo
 * schermo senza pensarci.
 *
 * Prima il contratto era l'opposto — «riportatele voi sul principale» — ed era
 * scritto solo qui. Dei tre punti che eseguivano un'azione arrivata dalla
 * piattaforma, due lo facevano e uno no: il 26 agosto `apri_cassetto` è
 * arrivato in risposta a `/continue`, ha provato a costruire il tastierino dal
 * thread di rete ed è morto con «Can't create handler inside thread that has
 * not called Looper.prepare()». Una regola che deve valere sta nel codice, non
 * in un commento: adesso la consegna la fa [consegna], e non si può dimenticare.
 */
class PlatformClient(
    private val endpoint: () -> String,
    private val apiKey: () -> String?,
    private val deviceId: String,
) {

    private val esecutore = Executors.newSingleThreadExecutor()
    private val esecutoreSalute = Executors.newSingleThreadExecutor()
    private var sessionId: String? = null
    private val principale = Handler(Looper.getMainLooper())

    /**
     * Consegna un esito a chi ha chiamato, sul thread principale.
     *
     * Fa **due** cose, e la seconda è la meno ovvia: dato che la funzione parte
     * più tardi, dal Looper, non gira più dentro il `try` della chiamata. Prima
     * ci girava dentro, e un errore nel gestore veniva raccolto dalla stessa
     * `catch` degli errori di rete: il tastierino che non si costruiva ha fatto
     * dire al robot «Piattaforma non raggiungibile» mentre la piattaforma aveva
     * appena risposto. Un guasto qui non deve poter essere scambiato per un
     * guasto là.
     */
    private fun <T> consegna(callback: (T) -> Unit, valore: T) {
        principale.post { callback(valore) }
    }

    // ── accoppiamento (§5) ──────────────────────────────────────────────────

    fun accoppia(
        codice: String,
        onChiave: (String) -> Unit,
        onErrore: (String) -> Unit,
    ) = inBackground(onErrore) {
        val corpo = JSONObject().apply {
            put("device_id", deviceId)
            // La convenzione dei tipi sulla piattaforma e` `categoria.modello`:
            // robot.temi, camera.oakd, camera.ezviz, chat.telegram. La
            // piattaforma non li valida — e` una stringa libera — ma restare
            // nella convenzione e` cio` che rende leggibile la rubrica.
            put("kind", "totem.android")
            put("name", "Totem")
            put("pairing_code", codice)
        }
        val risposta = post("/api/v1/devices/pair", corpo, autenticata = false)
        consegna(onChiave, risposta.getString("api_key"))
    }

    fun inviaManifest(
        manifest: JSONObject,
        onEsito: (String) -> Unit,
        onErrore: (String) -> Unit,
    ) = inBackground(onErrore) {
        val risposta = post("/api/v1/devices/$deviceId/manifest", manifest, autenticata = true)
        consegna(
            onEsito,
            "manifest accettato: ${risposta.optInt("capabilities")} capability, " +
                "${risposta.optInt("locations")} location",
        )
    }

    // ── conversazione (§6) ──────────────────────────────────────────────────

    fun interagisci(
        frase: String,
        onRisposta: (RispostaPiattaforma) -> Unit,
        onErrore: (String) -> Unit,
    ) = inBackground(onErrore) {
        val corpo = JSONObject().apply {
            put("device_id", deviceId)
            put("utterance", frase)
            put("session_id", sessionId ?: JSONObject.NULL)
            put("device_state", JSONObject().put("busy", false))
        }

        val json = post("/api/v1/interact", corpo, autenticata = true)
        sessionId = testo(json, "session_id")
        consegna(onRisposta, leggiRisposta(json))
    }

    /**
     * Riferisce alla piattaforma com'è finita un'azione (§6).
     *
     * In fase 1 la piattaforma si limita a registrarlo. Serve da subito perché
     * è il meccanismo su cui poggeranno le sequenze di fase 2: un'azione alla
     * volta, esito, azione successiva. Chiuderlo ora costa poche righe;
     * aggiungerlo dopo vorrebbe dire cambiare il contratto a cose fatte.
     */
    fun riferisciEsito(
        azioneId: String,
        stato: String,
        dettaglio: String,
        risposta: String? = null,
        onRisposta: (RispostaPiattaforma) -> Unit,
        onErrore: (String) -> Unit,
    ) = inBackground(onErrore) {
        val corpo = JSONObject().apply {
            put("device_id", deviceId)
            put("session_id", sessionId ?: JSONObject.NULL)
            put("action_id", azioneId)
            put("status", stato)
            put("detail", dettaglio)
            // Solo `ask` la porta. Assente per tutte le altre azioni, invece che
            // presente e vuota: la piattaforma deve poter distinguere «non ha
            // risposto» da «questa azione non fa domande».
            risposta?.let { put("risposta", it) }
        }

        // **Questo è l'unico messaggio che, se si perde, ferma tutto.** La
        // piattaforma non spinge: consegna il passo successivo quando arriva
        // l'esito del precedente. Un esito perso vuol dire che lei aspetta un
        // esito e il robot aspetta un passo, per sempre — e il battito continua
        // a dire che va tutto bene, quindi non sembra niente di rotto.
        //
        // Il 10 novembre 2026, a casa: il robot arriva in reception, riferisce,
        // e in quel preciso istante la rete manca per **tre secondi**
        // (ENETUNREACH — il Wi-Fi passa da un access point all'altro proprio
        // perché il robot si è appena spostato). L'esito è andato perso e il
        // piano non è più ripartito. È il momento in cui succede che lo rende
        // grave: capita quando il robot cammina, cioè in ogni scenario.
        //
        // La riconsegna è sicura perché la piattaforma già scarta un esito che
        // non riguarda il passo in corso: se il primo invio era arrivato e si è
        // persa solo la risposta, il doppione viene ignorato invece di far
        // avanzare il piano due volte.
        val risultato = conInsistenza("esito $azioneId") {
            leggiRisposta(post("/api/v1/continue", corpo, autenticata = true))
        }
        consegna(onRisposta, risultato)
    }

    /**
     * Esegue [blocco], e se cade **per la rete** riprova, con attese crescenti.
     *
     * Solo per la rete: un `IOException` è il cavo, il Wi-Fi, la macchina che
     * non risponde — cose che passano da sole. Un errore HTTP vero arriva qui
     * come `IllegalStateException` e **non** viene riprovato: se la piattaforma
     * ha risposto «no», riprovare dà lo stesso «no» tre volte e basta.
     *
     * Le attese raddoppiano — 2, 4, 8 secondi — per coprire un cambio di access
     * point senza inchiodare la coda per un minuto se la piattaforma è spenta
     * davvero. Il totale è sotto i quindici secondi, e queste chiamate stanno
     * sul loro esecutore, non su quello del battito: il robot continua a dare
     * segni di vita mentre insiste.
     */
    private fun <T> conInsistenza(cosa: String, blocco: () -> T): T {
        var attesa = PRIMA_ATTESA_MS
        var tentativo = 1
        while (true) {
            try {
                return blocco()
            } catch (errore: java.io.IOException) {
                if (tentativo >= TENTATIVI_DI_CONSEGNA) {
                    Log.w(TAG, "$cosa: perso dopo $tentativo tentativi (${errore.message})")
                    throw errore
                }
                Log.w(TAG, "$cosa: tentativo $tentativo fallito (${errore.message}), " +
                           "riprovo fra $attesa ms")
                try {
                    Thread.sleep(attesa)
                } catch (_: InterruptedException) {
                    Thread.currentThread().interrupt()
                    throw errore
                }
                attesa *= 2
                tentativo++
            }
        }
    }

    /**
     * Manda una fotografia alla piattaforma, associata a questo dispositivo.
     *
     * JPEG grezzo nel corpo, non multipart: il contenuto è uno solo e i
     * metadati stanno negli header. Evita di scrivere un encoder multipart a
     * mano, che è l'unica alternativa senza aggiungere librerie.
     */
    fun inviaImmagine(
        jpeg: ByteArray,
        larghezza: Int,
        altezza: Int,
        azioneId: String?,
        onEsito: (immagineId: Int) -> Unit,
        onErrore: (String) -> Unit,
    ) = inBackground(onErrore) {
        Log.d(TAG, "POST immagine ${jpeg.size / 1024} KB")
        val id = try {
            provaAMandare(jpeg, larghezza, altezza, azioneId)
        } catch (primo: IOException) {
            // **Un tentativo solo non basta, e la ragione è sottile.**
            //
            // La connessione arriva da un pool, e il server la chiude dopo
            // pochi secondi di inattività: chi la ripesca scrive su una presa
            // già staccata e riceve «unexpected end of stream». Succede a
            // qualunque richiesta, ma le altre non se ne accorgono — hanno un
            // corpo piccolo, OkHttp lo tiene da parte e rispedisce da sé.
            //
            // La fotografia no: `setFixedLengthStreamingMode` la manda senza
            // bufferizzarla, e un corpo già uscito non si può rispedire. Ecco
            // perché il battito non fallisce mai e la foto sì.
            //
            // Ritentare è sicuro: se la connessione è morta scrivendo, il
            // server quella richiesta non l'ha mai vista.
            Log.w(TAG, "invio immagine fallito, ritento su una connessione nuova: "
                + primo.message)
            provaAMandare(jpeg, larghezza, altezza, azioneId)
        }
        consegna(onEsito, id)
    }

    private fun provaAMandare(
        jpeg: ByteArray,
        larghezza: Int,
        altezza: Int,
        azioneId: String?,
    ): Int {
        val url = URL("${endpoint()}/api/v1/devices/$deviceId/immagini")
        val connessione = (url.openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = TIMEOUT_CONNESSIONE_MS
            // Più generoso del solito: qui viaggiano centinaia di kilobyte, non
            // una frase.
            readTimeout = TIMEOUT_IMMAGINE_MS
            doOutput = true
            setFixedLengthStreamingMode(jpeg.size)
            setRequestProperty("Content-Type", "image/jpeg")
            setRequestProperty("X-Larghezza", larghezza.toString())
            setRequestProperty("X-Altezza", altezza.toString())
            azioneId?.let { setRequestProperty("X-Azione", it) }
            // Questa connessione non torna nel pool: è la più grossa e la più
            // rara, cioè quella che ha più probabilità di ritrovarsi scaduta la
            // volta dopo. Riaprirla costa un handshake ogni fotografia, che è
            // niente rispetto a una foto persa.
            setRequestProperty("Connection", "close")
            val chiave = apiKey() ?: throw IllegalStateException("dispositivo non accoppiato")
            setRequestProperty("Authorization", "Bearer $chiave")
        }

        try {
            connessione.outputStream.use { it.write(jpeg) }
            val codice = connessione.responseCode
            if (codice !in 200..299) {
                val dettaglio = connessione.errorStream?.bufferedReader()?.use(BufferedReader::readText)
                throw IllegalStateException("HTTP $codice ${estraiDettaglio(dettaglio)}")
            }
            val testo = connessione.inputStream.bufferedReader().use(BufferedReader::readText)
            Log.d(TAG, "← $testo")
            return JSONObject(testo).optInt("id")
        } finally {
            connessione.disconnect()
        }
    }

    /**
     * Il battito: dice come sta il robot e chiede se c'è qualcosa da fare.
     *
     * Una chiamata sola fa entrambe le cose (SPECIFICHE §3.1). Ha preso il
     * posto del canale persistente previsto in origine: il robot resta un
     * client puro, senza porte in ascolto dentro casa e senza una connessione
     * lunga da tenere viva su un Android del 2020.
     *
     * Gira su un thread suo, non su quello delle conversazioni: se la
     * piattaforma è spenta, ogni battito si prende i tre secondi del timeout di
     * connessione, e in coda davanti a una frase appena detta sarebbero tre
     * secondi di silenzio addossati a chi ha parlato.
     */
    fun battito(
        occupato: Boolean,
        batteria: Int?,
        inCarica: Boolean?,
        rilevamentoAcceso: Boolean,
        personaDavanti: Boolean,
        dove: String?,
        onRisposta: (RispostaPiattaforma) -> Unit,
        onErrore: (String) -> Unit,
    ) {
        esecutoreSalute.execute {
            try {
                val corpo = JSONObject().apply {
                    put("device_id", deviceId)
                    put("busy", occupato)
                    put("battery", batteria ?: JSONObject.NULL)
                    put("charging", inCarica ?: JSONObject.NULL)
                    // **La posizione viaggia anche qui, ma non viene
                    // ricalcolata**: è la ripetizione di quella già stabilita.
                    //
                    // Ricalcolarla a ogni battito era il difetto originale — la
                    // faceva oscillare fra una stanza e «sconosciuta» a robot
                    // fermo. Ripeterla no: il valore cambia sempre e solo nei
                    // quattro momenti noti (avvio, partenza, arrivo,
                    // fallimento), e resta uguale a se stesso nel frattempo.
                    //
                    // Serve perché la piattaforma tiene lo stato in memoria: un
                    // suo riavvio lo dimentica, e senza questa riga resterebbe
                    // a non sapere dov'è il robot finché il robot non si muove
                    // — cioè anche per ore, con il robot fermo alla base che lo
                    // sapeva benissimo.
                    put("location", dove ?: JSONObject.NULL)
                    // Dentro `state` e non come campo proprio: la piattaforma lo
                    // mostra già in cima alla pagina del dispositivo, perché
                    // «in questa casa c'è una telecamera che sta guardando» è
                    // una cosa che chi ci vive deve poter verificare da solo.
                    put(
                        "state",
                        JSONObject()
                            .put("detection_active", rilevamentoAcceso)
                            .put("person_in_front", personaDavanti),
                    )
                }
                val json = post("/api/v1/battito", corpo, autenticata = true)
                // La sessione arriva da qui come da `/interact`: senza, l'esito
                // di un compito programmato non troverebbe il suo piano.
                sessionId = testo(json, "session_id")
                consegna(onRisposta, leggiRisposta(json))
            } catch (errore: Exception) {
                consegna(onErrore, descrivi(errore))
            }
        }
    }

    /**
     * Segnala alla piattaforma che è successo qualcosa (§4.3).
     *
     * Un evento è una notizia che vale adesso: se non parte, si lascia perdere.
     * Ritrasmetterlo più tardi racconterebbe una casa che non esiste più.
     */
    fun segnalaEvento(tipo: String, dati: JSONObject) {
        esecutoreSalute.execute {
            runCatching {
                post(
                    "/api/v1/devices/$deviceId/eventi",
                    JSONObject()
                        .put("device_id", deviceId)
                        .put("type", tipo)
                        .put("data", dati),
                    autenticata = true,
                )
            }.onFailure { Log.w(TAG, "evento $tipo non riferito: ${it.message}") }
        }
    }

    /**
     * Da un nome all'indirizzo da cui riprodurre, chiedendolo alla piattaforma.
     *
     * **Il robot non tiene nessuna libreria.** Riceve «Compleanno di Anna» e
     * domanda dov'è: aggiungere un video, spostarlo su un altro disco o
     * rinominarlo non richiede di reinstallare niente qui sopra. La stessa
     * ragione per cui la mappa delle stanze sta sul robot e la conoscenza sta
     * sulla piattaforma — ognuno tiene quello che è suo.
     */
    fun risolviContenuto(
        nome: String,
        onTrovato: (Contenuto) -> Unit,
        onErrore: (String) -> Unit,
    ) = inBackground(onErrore) {
        val json = get("/api/v1/contenuti?nome=" + Uri.encode(nome))
        consegna(
            onTrovato,
            Contenuto(
                nome = json.optString("nome", nome),
                tipo = json.optString("tipo"),
                url = json.getString("url"),
                autenticato = json.optBoolean("autenticato", false),
                secondi = json.optInt("secondi", 20),
                // Predefinito falso: una piattaforma più vecchia di questo
                // robot non manda il campo, e il comportamento di prima —
                // aspetta la fine — è quello giusto per tutto ciò che una
                // fine ce l'ha.
                continuo = json.optBoolean("continuo", false),
            ),
        )
    }

    /**
     * Le intestazioni con cui scaricare un contenuto della piattaforma.
     *
     * Vuote per un collegamento esterno: al NAS di casa la nostra chiave non
     * dice niente, e mandargliela sarebbe consegnare una credenziale a un
     * estraneo per abitudine.
     */
    fun intestazioniPer(contenuto: Contenuto): Map<String, String> =
        if (contenuto.autenticato) mapOf("Authorization" to "Bearer ${apiKey().orEmpty()}")
        else emptyMap()

    private fun leggiRisposta(json: JSONObject) = RispostaPiattaforma(
        sessionId = testo(json, "session_id"),
        say = testo(json, "say"),
        azione = json.optJSONObject("action"),
        endTurn = json.optBoolean("end_turn", true),
    )

    /**
     * Legge una stringa che può essere `null` nel JSON.
     *
     * `optString` **non** restituisce stringa vuota per un null JSON:
     * restituisce la stringa `"null"`. Senza questo controllo il robot ha
     * pronunciato ad alta voce la parola «null» — successo davvero, alla prima
     * risposta di `/continue` senza testo.
     */
    private fun testo(json: JSONObject, chiave: String): String? =
        if (json.isNull(chiave)) null else json.optString(chiave).ifBlank { null }

    /** Da chiamare quando la conversazione finisce, così il turno dopo riparte pulito. */
    fun nuovaSessione() {
        sessionId = null
    }

    // ── meccanica ───────────────────────────────────────────────────────────

    private fun inBackground(onErrore: (String) -> Unit, blocco: () -> Unit) {
        esecutore.execute {
            try {
                blocco()
            } catch (errore: Exception) {
                Log.w(TAG, "chiamata fallita: ${errore.message}")
                consegna(onErrore, descrivi(errore))
            }
        }
    }

    private fun get(percorso: String): JSONObject {
        val url = URL("${endpoint()}$percorso")
        Log.d(TAG, "GET $url")

        val connessione = (url.openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = TIMEOUT_CONNESSIONE_MS
            readTimeout = TIMEOUT_LETTURA_MS
            val chiave = apiKey() ?: throw IllegalStateException("dispositivo non accoppiato")
            setRequestProperty("Authorization", "Bearer $chiave")
        }

        try {
            val codice = connessione.responseCode
            if (codice !in 200..299) {
                val dettaglio = connessione.errorStream?.bufferedReader()?.use(BufferedReader::readText)
                throw IllegalStateException("HTTP $codice ${estraiDettaglio(dettaglio)}")
            }
            val testo = connessione.inputStream.bufferedReader().use(BufferedReader::readText)
            Log.d(TAG, "← $testo")
            return JSONObject(testo)
        } finally {
            connessione.disconnect()
        }
    }

    /**
     * Manda alla piattaforma la mappa che il robot ha costruito.
     *
     * **Su richiesta, mai periodicamente.** La pianta di un edificio non cambia
     * abbastanza da giustificare un invio continuo, e sono un centinaio di
     * kilobyte: ripeterli ogni venti secondi sarebbe spreco su una rete che
     * serve ad altro.
     *
     * Quello che viaggia è **il sistema di riferimento più la griglia**, non un
     * disegno: scala, origine e punti con nome sono la parte che conta — i nomi
     * dei punti combaciano con le destinazioni di navigazione, quindi chi
     * riceve può trasformare un punto della pianta in un comando senza
     * tradurre niente. La griglia è lo sfondo.
     */
    fun inviaMappa(
        mappa: JSONObject,
        onEsito: (String) -> Unit,
        onErrore: (String) -> Unit,
    ) = inBackground(onErrore) {
        val risposta = post("/api/v1/devices/$deviceId/mappa", mappa, autenticata = true)
        consegna(onEsito, risposta.optString("esito", "accettata"))
    }

    private fun post(percorso: String, corpo: JSONObject, autenticata: Boolean): JSONObject {
        val url = URL("${endpoint()}$percorso")
        Log.d(TAG, "POST $url")

        val connessione = (url.openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = TIMEOUT_CONNESSIONE_MS
            readTimeout = TIMEOUT_LETTURA_MS
            doOutput = true
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            if (autenticata) {
                val chiave = apiKey()
                    ?: throw IllegalStateException("dispositivo non accoppiato")
                setRequestProperty("Authorization", "Bearer $chiave")
            }
        }

        try {
            connessione.outputStream.use { it.write(corpo.toString().toByteArray(Charsets.UTF_8)) }

            val codice = connessione.responseCode
            if (codice !in 200..299) {
                val dettaglio = connessione.errorStream?.bufferedReader()?.use(BufferedReader::readText)
                throw IllegalStateException("HTTP $codice ${estraiDettaglio(dettaglio)}")
            }

            val testo = connessione.inputStream.bufferedReader().use(BufferedReader::readText)
            Log.d(TAG, "← $testo")
            return JSONObject(testo)
        } finally {
            connessione.disconnect()
        }
    }

    /** FastAPI mette il messaggio utile in `detail`: vale la pena tirarlo fuori. */
    private fun estraiDettaglio(corpo: String?): String = try {
        JSONObject(corpo.orEmpty()).optString("detail").ifBlank { corpo.orEmpty() }
    } catch (_: Exception) {
        corpo.orEmpty()
    }.take(200)

    /**
     * Distingue l'irraggiungibile dal lento.
     *
     * Sono due guasti diversi e vanno detti in modo diverso: il robot ha
     * annunciato «non riesco a collegarmi» mentre la piattaforma stava
     * semplicemente ricaricando il modello in memoria. Dire il falso su cosa
     * non funziona costa più che tacere.
     */
    private fun descrivi(errore: Exception): String = when {
        // Android usa `SocketTimeoutException` **anche** quando la connessione
        // non si apre proprio: "failed to connect to /… after 3000ms". Trattarlo
        // come lentezza è dire una cosa falsa — è successo davvero, con il Mac
        // addormentato e il robot che rispondeva «ci sto mettendo troppo»
        // mentre in realtà non c'era nessuno dall'altra parte.
        errore.message?.startsWith("failed to connect") == true -> IRRAGGIUNGIBILE
        errore is java.net.SocketTimeoutException -> TROPPO_LENTA
        else -> errore.message ?: errore.javaClass.simpleName
    }

    companion object {
        /** Marcatore che il servizio riconosce per scegliere cosa dire a voce. */
        const val TROPPO_LENTA = "timeout"

        /** La piattaforma non risponde affatto: spenta, o il suo computer dorme. */
        const val IRRAGGIUNGIBILE = "irraggiungibile"

        /** Quante volte si prova a consegnare un esito prima di arrendersi. */
        private const val TENTATIVI_DI_CONSEGNA = 4

        /** La prima attesa fra un tentativo e il successivo; poi raddoppia. */
        private const val PRIMA_ATTESA_MS = 2_000L

        private const val TAG = "DomusMind.Piattaforma"

        /**
         * Timeout stretti di proposito: davanti a un robot, un'attesa muta di
         * più di qualche secondo si legge come "è rotto". Meglio ammettere in
         * fretta che la piattaforma non risponde.
         */
        private const val TIMEOUT_CONNESSIONE_MS = 3_000

        /**
         * Otto secondi bastavano quando la piattaforma faceva un solo giro dal
         * modello. Con uno strumento esterno di mezzo — chiama, leggi, rispondi
         * — misurati quattro secondi e mezzo, e un servizio più lento li
         * supererebbe. Allungare **questo** timeout è sicuro: la piattaforma
         * spenta si riconosce dai tre secondi di connessione, che non cambiano.
         * Qui si aspetta solo qualcuno che sta davvero pensando.
         */
        private const val TIMEOUT_LETTURA_MS = 20_000

        /** Le immagini pesano: qui l'attesa lunga è legittima. */
        private const val TIMEOUT_IMMAGINE_MS = 20_000
    }
}
