package it.agentifisici.totem.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Binder
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.media.AudioManager
import android.os.Looper
import android.util.Log
import it.agentifisici.totem.MainActivity
import it.agentifisici.totem.R
import it.agentifisici.totem.azioni.Esito
import it.agentifisici.totem.azioni.Sveglie
import it.agentifisici.totem.config.Impostazioni
import it.agentifisici.totem.foto.Fotocamera
import it.agentifisici.totem.platform.Contenuto
import it.agentifisici.totem.platform.ManifestTotem
import it.agentifisici.totem.platform.RispostaPiattaforma
import it.agentifisici.totem.platform.PlatformClient
import it.agentifisici.totem.ui.Stato
import it.agentifisici.totem.voce.ModelloVosk
import it.agentifisici.totem.voce.Orecchio
import it.agentifisici.totem.voce.Richiamo
import it.agentifisici.totem.voce.Orecchio.Companion.ATTESA_PER_UNA_DOMANDA_MS
import it.agentifisici.totem.voce.Voce
import org.json.JSONObject

/**
 * Il Totem vive qui, non nella schermata.
 *
 * **La ragione è la stessa pagata sul robot, e stavolta la sappiamo prima.**
 * Finché il cervello sta in un'activity, dipende da una finestra che Android
 * può distruggere e ricreare quando vuole: sul temi questo produceva due
 * istanze agganciate agli stessi ascoltatori, e ogni frase veniva pronunciata
 * due volte. Ma per il Totem c'è un motivo ancora più semplice: un apparecchio
 * appeso al muro deve restare in servizio a schermo spento, e ripartire da
 * solo dopo un blackout. Nessuno va in cucina a toccare uno schermo per
 * riaccendere la casa.
 *
 * La schermata diventa quindi quello che deve essere: **una finestra su questo
 * servizio**, non il posto dove succedono le cose.
 */
class TotemService : Service() {

    private lateinit var impostazioni: Impostazioni
    private lateinit var piattaforma: PlatformClient
    private var voce: Voce? = null
    private val orecchio by lazy { Orecchio(this, ::annota) }

    /**
     * Chi aspetta «Ehi Domus».
     *
     * Costruito pigramente perche' il modello va prima tirato fuori dall'APK,
     * e quello vuole il disco: non e` lavoro da costruttore.
     */
    private val richiamo by lazy {
        Richiamo(
            cartellaDelModello = ModelloVosk.prepara(this, ::annota),
            log = ::annota,
            onChiamato = { orologio.post { ascoltaOra() } },
        )
    }
    private lateinit var sveglie: Sveglie
    private val fotocamera by lazy { Fotocamera(this, ::annota) }

    private val orologio = Handler(Looper.getMainLooper())
    private var inServizio = false

    // ── ciò che la schermata può guardare ───────────────────────────────────

    /** In una frase, come sta il Totem. */
    var stato: String = "Avvio…"
        private set

    /** Le ultime righe, perché senza un cavo attaccato è l'unico registro. */
    val righe: MutableList<String> = mutableListOf()

    /**
     * Chi vuole essere avvisato quando qualcosa cambia.
     *
     * Una sola, e si azzera quando la schermata se ne va: un servizio che
     * tiene un riferimento a una finestra morta è il modo più comune di
     * perdere memoria su Android.
     */
    var onCambiato: (() -> Unit)? = null

    /**
     * Cio` che il servizio puo` chiedere alla finestra, quando ce n'e` una.
     *
     * **Un video ha bisogno di una superficie su cui disegnare, e le
     * superfici appartengono all'activity.** Il servizio decide cosa
     * riprodurre, la finestra sa come. E` l'unica cosa che il cervello non
     * puo` fare da solo.
     */
    interface Osservatore {
        /** Cosa sta succedendo, in una parola e una frase. */
        fun stato(stato: Stato, testo: String, dettaglio: String? = null)

        /** Una riga per il registro a schermo. */
        fun annota(riga: String)

        /** Se la piattaforma risponde. */
        fun collegata(raggiungibile: Boolean)

        /** Se in questo istante c'e` una frase in bocca: la bocca si muove. */
        fun parla(attivo: Boolean)

        fun riproduci(
            contenuto: Contenuto,
            intestazioni: Map<String, String>,
            onErrore: (String) -> Unit,
        )

        /** Toglie di scena quello che c'e`. Vero se c'era qualcosa. */
        fun fermaContenuto(): Boolean
    }

    private var osservatore: Osservatore? = null

    /**
     * **Il congedo va registrato**, ed e` una lezione gia` pagata sul robot:
     * la` c'era `osservatore = nuovo ?: return`, che con `null` usciva senza
     * assegnare. Il servizio restava aggrappato a una finestra fermata, e
     * dichiarava «in riproduzione» mentre a schermo non c'era piu` niente,
     * perche` esisteva ancora qualcuno a cui chiederlo.
     */
    fun osserva(nuovo: Osservatore?) {
        osservatore = nuovo
        if (nuovo != null) orologio.post { nuovo.stato(statoCorrente, testoCorrente) }
    }

    inner class Collegamento : Binder() {
        val servizio: TotemService get() = this@TotemService
    }

    override fun onBind(intent: Intent?): IBinder = Collegamento()

    // ── vita ────────────────────────────────────────────────────────────────

    override fun onCreate() {
        super.onCreate()
        impostazioni = Impostazioni.di(this)
        piattaforma = PlatformClient(
            endpoint = { impostazioni.endpoint },
            apiKey = { impostazioni.apiKey },
            deviceId = impostazioni.deviceId,
        )
        inPrimoPiano()

        voce = Voce(
            contesto = this,
            onPronta = { pronta, dettaglio ->
                annota(if (pronta) "voce pronta: $dettaglio" else "VOCE NON PRONTA: $dettaglio")
            },
            onParla = { attivo ->
                orologio.post {
                    osservatore?.parla(attivo)
                    regolaIlRichiamo()
                }
            },
            // **Il riascolto parte quando la frase e` finita**, non quando e`
            // partita: aprire il microfono mentre il Totem parla vuol dire
            // trascrivere se stesso e mandare quella roba al modello.
            onFinita = { id, intera ->
                orologio.post {
                    val atteso = dopoLaFrase
                    if (atteso != null && atteso.first == id && intera) {
                        dopoLaFrase = null
                        atteso.second()
                    }
                }
            },
        )

        sveglie = Sveglie(
            contesto = this,
            leggiSalvate = { impostazioni.suonerie },
            salva = { impostazioni.suonerie = it },
            // **Il `PendingIntent` lo fabbrica il servizio, non il componente.**
            // `Sveglie` non sa che esiste questa classe: per questo le 504
            // righe sono arrivate dal robot senza toccarne una. Qui resta
            // l'unico punto che sa come si risveglia *questo* corpo.
            intentPerScatto = { id ->
                PendingIntent.getService(
                    this, id,
                    Intent(this, TotemService::class.java)
                        .setAction(AZIONE_SUONERIA)
                        .putExtra(EXTRA_SUONERIA, id),
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
                )
            },
            log = ::annota,
            onEsito = { azioneId, esito, dettaglio, risposta ->
                riferisci(azioneId, esito.name.lowercase(), dettaglio, risposta)
            },
            onEvento = { tipo, dati -> piattaforma.segnalaEvento(tipo, dati) },
            annuncia = { testo -> annota("← $testo"); voce?.di(testo) },
        )
        sveglie.riarmaDopoRiavvio()
        annota(
            if (orecchio.senzaRete()) "orecchio: riconosce anche senza rete"
            else "orecchio: ha bisogno della rete"
        )
        regolaIlRichiamo()

        annota("identificativo: ${impostazioni.deviceId}")
        annota("piattaforma: ${impostazioni.endpoint}")
        if (impostazioni.accoppiato) dichiaraEBatti() else cambiaStato("Non accoppiato")
    }

    /**
     * `START_STICKY`: se Android chiude il processo per fare spazio, lo
     * rimette in piedi da solo. Per un apparecchio che deve esserci sempre è
     * la differenza fra «si è spento una notte» e «non se n'è accorto
     * nessuno».
     */
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // Il controllo sull'azione viene prima di tutto: `START_STICKY` fa
        // ripartire il servizio con un intent **nullo**, e senza un'azione da
        // riconoscere ogni riavvio di sistema sembrerebbe una sveglia che suona.
        if (intent?.action == AZIONE_SUONERIA && ::sveglie.isInitialized) {
            sveglie.scattata(intent.getIntExtra(EXTRA_SUONERIA, -1))
        }

        // **Dopo un riavvio del telefono il volto non c'e`, e va chiamato.**
        //
        // Il ricevitore d'avvio fa partire il servizio, non la finestra, e da
        // Android 10 un'app in secondo piano non puo` aprirne una: non
        // fallisce, non succede. Il risultato misurato e` un Totem che parla,
        // batte e ascolta il proprio nome **a schermo vuoto** — vivo per la
        // piattaforma e assente per chi passa davanti.
        //
        // Si riusa la strada delle sveglie, l'unica che funziona: un avviso a
        // schermo pieno. E si aspetta qualche secondo prima, perche' subito
        // dopo l'avvio il sistema e` affollato e la finestra potrebbe
        // arrivare e sparire.
        if (intent?.getBooleanExtra(EXTRA_DA_AVVIO, false) == true) {
            annota("avvio: fra ${ATTESA_PRIMA_DEL_VOLTO_MS / 1000} s guardo se c'e` il volto")
            orologio.postDelayed({
                // **Il registro va scritto quando la cosa accade**, non
                // quando viene programmata. La riga qui sopra dice solo che
                // l'attesa e` partita: se fosse l'unica, un volto mai chiamato
                // e un volto gia` presente lascerebbero la stessa traccia.
                if (osservatore == null) {
                    annota("avvio: nessun volto, lo chiamo")
                    accendiLoSchermo("Totem in servizio")
                } else {
                    annota("avvio: il volto c'e` gia`")
                }
            }, ATTESA_PRIMA_DEL_VOLTO_MS)
        }
        return START_STICKY
    }

    override fun onDestroy() {
        orologio.removeCallbacksAndMessages(null)
        if (::sveglie.isInitialized) sveglie.detach()
        richiamo.chiudi()
        orecchio.chiudi()
        voce?.chiudi()
        voce = null
        onCambiato = null
        super.onDestroy()
    }

    // ── accoppiamento ───────────────────────────────────────────────────────

    fun accoppia(codice: String) {
        cambiaStato("Accoppiamento…")
        piattaforma.accoppia(
            codice = codice.trim(),
            onChiave = { chiave ->
                impostazioni.apiKey = chiave
                annota("accoppiato")
                dichiaraEBatti()
            },
            onErrore = { errore ->
                cambiaStato("Accoppiamento fallito")
                annota("errore: $errore")
            },
        )
    }

    // ── vita con la piattaforma ─────────────────────────────────────────────

    private fun dichiaraEBatti() {
        cambiaStato("Dichiaro cosa so fare…")
        piattaforma.inviaManifest(
            manifest = ManifestTotem.costruisci(),
            onEsito = { esito ->
                annota(esito)
                cambiaStato("In servizio")
                mostra(Stato.ATTESA, "")
                if (!inServizio) { inServizio = true; batti() }
            },
            onErrore = { errore ->
                cambiaStato("Manifest rifiutato")
                annota("errore: $errore")
                riarma()
            },
        )
    }

    /**
     * Il battito: dice che siamo vivi e riporta a casa il lavoro da fare.
     *
     * Il Totem non riferisce batteria — sta attaccato alla corrente — né
     * presenza, perché in quella stanza a guardare c'è già la OAK-D. Quei
     * campi viaggiano vuoti di proposito: il protocollo li prevede, questo
     * corpo non li ha.
     */
    private fun batti() {
        piattaforma.battito(
            occupato = false,
            batteria = null,
            inCarica = null,
            rilevamentoAcceso = false,
            personaDavanti = false,
            dove = null,
            onRisposta = { risposta ->
                if (stato != "In servizio") cambiaStato("In servizio")
                orologio.post { osservatore?.collegata(true) }
                risposta.say?.let { mostra(Stato.PAROLA, it); annota("← $it"); voce?.di(it) }
                risposta.azione?.let { esegui(it) }
                // **Un battito riuscito cancella il guasto.**
                //
                // Qui c'era solo `PENSIERO`, e il risultato era un Totem che
                // la piattaforma dava «in linea» mentre il volto restava
                // storto: il fallimento metteva `GUASTO` e nessuno lo
                // toglieva piu`. Due stati che si separano — quello
                // dichiarato e quello mostrato — sono peggio di uno sbagliato
                // da tutt'e due le parti, perche' chi guarda il muro e chi
                // guarda il cruscotto vedono due case diverse.
                //
                // Succede a ogni riavvio della piattaforma, che e` una cosa
                // normale, non un'avaria.
                if (risposta.say == null && risposta.azione == null &&
                    (statoCorrente == Stato.PENSIERO || statoCorrente == Stato.GUASTO)
                ) mostra(Stato.ATTESA, "")
                riarma()
            },
            onErrore = { errore ->
                cambiaStato("Piattaforma non raggiungibile")
                orologio.post { osservatore?.collegata(false) }
                mostra(Stato.GUASTO, "Non trovo la piattaforma")
                annota("battito: $errore")
                riarma()
            },
        )
    }

    /**
     * **`removeCallbacks` sul battito e basta.**
     *
     * Qui c'era `removeCallbacksAndMessages(null)`, che non toglie il battito:
     * toglie *tutto* quello che e` in attesa su questo orologio. Il battito
     * batte ogni tre secondi, quindi ogni tre secondi cancellava la `pausa` e
     * il timeout dei video — e una `pausa` che non riferisce mai l'esito
     * blocca la sequenza, con i passi successivi fermi dietro di lei. Si e`
     * visto alla prima prova: tre comandi in coda e nessun errore da nessuna
     * parte, perche` non c'era un errore, c'era un silenzio.
     *
     * Serve quindi un oggetto da nominare, e `::batti` non lo e`: ogni `::`
     * crea un'istanza nuova, quindi `removeCallbacks(::batti)` non toglierebbe
     * il battito che era stato messo in coda da un `::batti` precedente.
     */
    private val battito = Runnable { batti() }

    private fun riarma() {
        orologio.removeCallbacks(battito)
        orologio.postDelayed(battito, PAUSA_BATTITO_MS)
    }

    // ── le azioni ───────────────────────────────────────────────────────────

    private fun esegui(azione: JSONObject) {
        val id = azione.optString("action_id").ifBlank { "?" }
        val nome = azione.optString("name")
        val argomenti = azione.optJSONObject("arguments") ?: JSONObject()
        annota("azione $nome [$id]")
        if (nome != "say") mostra(Stato.PENSIERO, "Un momento…")

        when (nome) {
            "say" -> {
                // **Non detto e detto sono due esiti diversi**, e vanno
                // riferiti come tali: un piano che crede di aver parlato
                // mentre il Totem taceva è il difetto che l'app del robot ha
                // scoperto solo perché una persona era nella stanza.
                if (voce?.di(argomenti.optString("text")) != null) {
                    riferisci(id, "success", "detto")
                } else {
                    riferisci(id, "failed", "il testo non è pronunciabile, o la voce non è pronta")
                }
            }
            "capture_image" -> scattaFoto(id)

            "play_media" -> {
                val quale = argomenti.optString("nome").takeIf { it.isNotBlank() }
                if (quale == null) riferisci(id, "failed", "play_media senza nome")
                else riproduciContenuto(quale, id)
            }

            "stop_media" -> {
                val cera = chiudiLaScena("fermato dalla piattaforma")
                riferisci(
                    id, "success",
                    if (cera) "riproduzione interrotta" else "non c'era niente da fermare",
                )
            }

            "ask" -> {
                val testo = argomenti.optString("text").takeIf { it.isNotBlank() }
                if (testo == null) riferisci(id, "failed", "ask senza testo")
                else chiedi(testo, id)
            }

            "set_volume" -> volume(argomenti.optInt("level", -1), id)

            "pausa" -> {
                val secondi = argomenti.optInt("secondi", 0)
                if (secondi !in 1..300) {
                    riferisci(id, "failed", "pausa fuori scala: $secondi")
                } else {
                    // Non blocca il thread: il battito deve continuare a
                    // correre, o la piattaforma crederebbe il Totem morto
                    // proprio mentre sta facendo quello che gli e` stato
                    // chiesto.
                    orologio.postDelayed(
                        { riferisci(id, "success", "ferma di $secondi secondi") },
                        secondi * 1000L,
                    )
                }
            }

            "stop" -> {
                voce?.taci()
                sveglie.detach()
                chiudiLaScena("fermato da stop")
                riferisci(id, "success", "fermo")
            }

            "imposta_timer" -> sveglie.impostaTimer(
                argomenti.optInt("secondi", 0),
                argomenti.optString("nome").takeIf { it.isNotBlank() },
                id,
            )

            "imposta_sveglia" -> sveglie.impostaSveglia(
                argomenti.optInt("ora", -1),
                argomenti.optInt("minuti", 0),
                argomenti.optString("nome").takeIf { it.isNotBlank() },
                argomenti.optBoolean("ogni_giorno", false),
                id,
            )

            "annulla_suoneria" -> sveglie.annulla(
                argomenti.optString("nome").takeIf { it.isNotBlank() },
                id,
            )

            "suonerie_impostate" -> sveglie.elenco(id)

            // Il manifest dichiara solo ciò che c'è qui sopra, quindi questo
            // ramo non dovrebbe scattare mai. Resta perché un piano scritto
            // prima, o una pagina rimasta aperta, possono chiedere una cosa
            // che non c'è più — e un motivo scritto vale più di un silenzio.
            else -> {
                mostra(Stato.GUASTO, "Non so ancora come farlo")
                voce?.di("Non so ancora come farlo.")
                riferisci(id, "failed", "il Totem non sa fare «$nome»")
            }
        }
    }

    /**
     * Decide, da solo, se il richiamo deve stare acceso.
     *
     * **Una regola sola invece di accensioni sparse.** Due cose non si
     * spartiscono un microfono: se Vosk ascolta mentre il riconoscitore di
     * Android e` aperto, una delle due non riceve niente e **non lo dice**.
     * Qui la condizione e` scritta una volta — «taccio se sto parlando o se
     * sto gia` ascoltando sul serio» — e chiamata da ogni punto che cambia
     * quello stato, invece di ricordarsi uno spegnimento a ogni chiamata.
     */
    private fun regolaIlRichiamo() {
        // **Chi l'ha spento dalla configurazione non lo ritrova acceso.**
        // La regola sotto parla di contesa sul microfono; questa riga parla di
        // volonta`, ed e` diversa: va guardata per prima, perche' nessuna
        // condizione tecnica deve poter riaccendere un ascolto che una
        // persona ha chiesto di spegnere.
        if (!impostazioni.ascoltoConRichiamo) {
            richiamo.spegni()
            return
        }
        val contende = voce?.staParlando == true || orecchio.inAscolto
        if (contende) richiamo.spegni() else richiamo.accendi()
    }

    // ── conversazione ───────────────────────────────────────────────────────

    /**
     * Cosa fare quando una frase precisa e` stata pronunciata **per intero**.
     *
     * Serve a due cose che sembrano diverse e sono la stessa: riaprire il
     * microfono quando la conversazione continua, e aprirlo dopo una domanda
     * di `ask`. In entrambi i casi la condizione e` «la mia frase e` finita»,
     * e **l'identificativo va confrontato**: sul robot aspettare un
     * `COMPLETED` qualunque ha aperto il microfono su una domanda mai
     * pronunciata — era la fine dell'annuncio precedente.
     */
    private var dopoLaFrase: Pair<String, () -> Unit>? = null

    /**
     * Apre il microfono, manda alla piattaforma quello che ha sentito, e dice
     * la risposta.
     *
     * **Questo e` il giro che il robot fa dalla wake word**, qui fatto partire
     * da un tocco. Nel mezzo e` identico: la piattaforma mette davanti al
     * modello le capacita` del dispositivo e gli strumenti MCP della casa, e
     * quello che torna e` una frase da dire, un'azione da fare, o entrambe.
     */
    fun ascoltaOra() {
        if (!impostazioni.accoppiato) {
            annota("non accoppiato: non chiedo niente alla piattaforma")
            return
        }
        if (orecchio.inAscolto) return

        // Zitto prima di aprire: il microfono sente l'altoparlante.
        voce?.taci()
        richiamo.spegni()
        dopoLaFrase = null
        mostra(Stato.ASCOLTO, "Ti ascolto")

        orecchio.ascolta(
            onTesto = { frase ->
                annota("→ $frase")
                orologio.post { mostra(Stato.PENSIERO, frase); regolaIlRichiamo() }
                piattaforma.interagisci(
                    frase = frase,
                    onRisposta = ::rispondi,
                    onErrore = { errore ->
                        annota("la piattaforma non risponde: $errore")
                        orologio.post {
                            mostra(Stato.GUASTO, "Non riesco a chiedere")
                            voce?.di("Non riesco a chiedere alla piattaforma.")
                        }
                    },
                )
            },
            onErrore = { motivo ->
                annota("orecchio: $motivo")
                orologio.post {
                    regolaIlRichiamo()
                    mostra(Stato.GUASTO, motivo.replaceFirstChar { it.uppercase() })
                    // **Si dice a voce solo cio` che ha senso sentire.** «Non
                    // ho capito» e` una risposta; «il riconoscitore ha
                    // risposto con l'errore 7» e` un numero letto ad alta voce
                    // a qualcuno che voleva sapere che tempo fa.
                    if (motivo.startsWith("non ho") || motivo.startsWith("non ho sentito")) {
                        voce?.di("$motivo.")
                    }
                    orologio.postDelayed({ mostra(Stato.ATTESA, "") }, 3_000L)
                }
            },
        )
    }

    private fun rispondi(risposta: RispostaPiattaforma) = orologio.post {
        val detta = risposta.say?.let { testo ->
            annota("← $testo")
            mostra(Stato.PAROLA, testo)
            voce?.di(testo)
        }
        risposta.azione?.let { esegui(it) }

        // **La conversazione continua solo se la piattaforma lo dice.**
        // `end_turn` falso vuol dire che il modello si aspetta una replica:
        // riaprire il microfono di nostra iniziativa, invece, sarebbe un
        // apparecchio che resta in ascolto senza che nessuno glielo abbia
        // chiesto.
        if (!risposta.endTurn && detta != null) {
            dopoLaFrase = detta to { ascoltaOra() }
        } else if (risposta.azione == null) {
            orologio.postDelayed({
                if (statoCorrente == Stato.PAROLA) mostra(Stato.ATTESA, "")
            }, 4_000L)
        }
    }

    /**
     * Fa una domanda e riferisce quello che la persona ha risposto.
     *
     * **Qui il telefono costa un quarto del robot.** Su temi questa e` una
     * macchina a quattro tempi (`voice/Domanda.kt`), e ogni tempo nasce da un
     * guaio: il TTS che non accoda — una `speak()` sopra un'altra le rovina
     * tutte e due — e un ASR che **non scade mai**, cosi` il timeout se lo
     * deve fare in casa. Sul telefono `TextToSpeech` accoda da solo e
     * `SpeechRecognizer` scade da se'. Restano due tempi: dico, poi ascolto.
     *
     * Quello che **non** cambia e` che il silenzio e` un fallimento, e ferma
     * il piano. Se alla domanda «mi senti?» non risponde nessuno, tirare
     * dritto col passo successivo e` la cosa sbagliata. Interpretare un «no»
     * non spetta al Totem: quello lo fa la piattaforma, che vede la sequenza
     * intera.
     */
    private fun chiedi(testo: String, azioneId: String) {
        mostra(Stato.PAROLA, testo)
        val detta = voce?.di(testo)
        if (detta == null) {
            riferisci(azioneId, "failed", "la voce non e` pronta")
            return
        }
        // Il microfono si apre quando la domanda e` **finita**, non quando e`
        // partita: altrimenti il Totem trascrive se stesso.
        dopoLaFrase = detta to { apriPerLaRisposta(azioneId) }
    }

    private fun apriPerLaRisposta(azioneId: String) {
        richiamo.spegni()
        mostra(Stato.ASCOLTO, "")
        orecchio.ascolta(
            onTesto = { risposta ->
                annota("→ $risposta")
                riferisci(azioneId, "success", "ha risposto", risposta)
                orologio.post { mostra(Stato.ATTESA, ""); regolaIlRichiamo() }
            },
            onErrore = { motivo ->
                annota("nessuna risposta: $motivo")
                riferisci(azioneId, "failed", motivo)
                orologio.post { mostra(Stato.ATTESA, ""); regolaIlRichiamo() }
            },
            attesaMs = ATTESA_PER_UNA_DOMANDA_MS,
        )
    }

    // ── riproduzione ────────────────────────────────────────────────────────

    private var mediaInAttesa: String? = null

    private fun riproduciContenuto(nome: String, azioneId: String) {
        piattaforma.risolviContenuto(
            nome,
            onTrovato = { contenuto -> orologio.post { mettiInScena(contenuto, azioneId, 0) } },
            onErrore = { motivo ->
                orologio.post {
                    annota("  ✗ contenuto «$nome»: $motivo")
                    voce?.di("Non ho niente che si chiami $nome.")
                    riferisci(azioneId, "failed", "contenuto: $motivo")
                }
            },
        )
    }

    /**
     * Mette in scena, aspettando che una finestra ci sia.
     *
     * **Sul Totem questo e` il caso normale, non l'eccezione.** Sul robot la
     * finestra c'era quasi sempre, e mancava solo quando la standby di temi
     * passava davanti. Qui lo schermo e` spento quasi tutto il giorno: ogni
     * video comincia chiedendo all'activity di farsi viva.
     *
     * Ma si riprova per poco: se dopo qualche secondo la finestra ancora non
     * c'e`, l'azione fallisce e lo dice. Riprovare all'infinito produrrebbe un
     * video che parte da solo mezz'ora dopo, quando nella stanza e` cambiato
     * tutto.
     */
    private fun mettiInScena(contenuto: Contenuto, azioneId: String, tentativo: Int) {
        val vista = osservatore
        if (vista == null) {
            if (tentativo >= TENTATIVI_PER_LA_SCENA) {
                annota("  ✗ nessuna schermata su cui riprodurre")
                spegniLAvviso()
                riferisci(azioneId, "failed", "schermo non disponibile")
                return
            }
            if (tentativo == 0) {
                annota("  accendo lo schermo")
                accendiLoSchermo()
            }
            orologio.postDelayed(
                { mettiInScena(contenuto, azioneId, tentativo + 1) },
                ATTESA_PER_LA_SCENA_MS,
            )
            return
        }

        // Il passo si registra come «in attesa» **prima** di far partire la
        // riproduzione: se `riproduci` fallisce subito, `onErrore` deve
        // trovare qualcosa da annullare. Al contrario, l'errore riferirebbe
        // il fallimento e la riga sotto rimetterebbe il passo in attesa di
        // una fine che non arrivera` mai — due esiti per la stessa azione.
        spegniLAvviso()
        mostra(Stato.PAROLA, contenuto.nome)
        mediaInAttesa = azioneId
        vista.riproduci(
            contenuto,
            piattaforma.intestazioniPer(contenuto),
            onErrore = { motivo ->
                annota("  ✗ $motivo")
                mediaInAttesa = null
                orologio.removeCallbacks(mediaTroppoLungo)
                voce?.di("Non riesco a far partire ${contenuto.nome}.")
                riferisci(azioneId, "failed", motivo)
            },
        )
        annota("  ▶ ${contenuto.tipo}: ${contenuto.nome}")

        // **Un flusso continuo riesce quando parte.** Una radio non finisce:
        // aspettarne la fine vuol dire aspettare per sempre. `play_media` su
        // una radio e` come accendere una lampada — riesce nell'istante in
        // cui il suono c'e`, e si spegne quando qualcuno dice `stop_media`.
        if (contenuto.continuo) {
            mediaInAttesa = null
            orologio.removeCallbacks(mediaTroppoLungo)
            riferisci(azioneId, "success", "flusso continuo avviato")
            return
        }

        // Per tutto il resto l'esito arriva quando il contenuto **finisce**,
        // non quando parte: una tappa con un video deve durare quanto il video.
        orologio.removeCallbacks(mediaTroppoLungo)
        orologio.postDelayed(mediaTroppoLungo, MASSIMO_PER_UN_CONTENUTO_MS)
    }

    /**
     * Porta la finestra davanti anche a telefono addormentato.
     *
     * **`startActivity` da un servizio non funziona piu`**, e non lo dice:
     * da Android 10 un'applicazione in secondo piano non puo` aprire una
     * finestra, e l'eccezione per i servizi in primo piano e` stata tolta in
     * quella stessa versione. La chiamata torna senza errore e non succede
     * niente — il registro diceva «accendo lo schermo» e poi, trentasei
     * secondi dopo, «nessuna schermata su cui riprodurre».
     *
     * La strada prevista e` l'**intento a schermo pieno**: la stessa che usa
     * una sveglia per comparire su un telefono bloccato. Android la onora
     * accendendo lo schermo e mettendo davanti l'activity.
     */
    private fun accendiLoSchermo(testo: String = "In riproduzione") {
        val apri = PendingIntent.getActivity(
            this, 0,
            Intent(this, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager)
                .createNotificationChannel(
                    // Importanza alta: un canale «basso» non ottiene lo
                    // schermo pieno, e il meccanismo fallirebbe in silenzio
                    // esattamente come `startActivity`.
                    NotificationChannel(CANALE_SVEGLIA, "In scena",
                        NotificationManager.IMPORTANCE_HIGH)
                )
        }
        val avviso = Notification.Builder(this)
            .apply { if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) setChannelId(CANALE_SVEGLIA) }
            .setContentTitle(getString(R.string.app_name))
            .setContentText(testo)
            .setSmallIcon(android.R.drawable.ic_media_play)
            .setCategory(Notification.CATEGORY_ALARM)
            .setFullScreenIntent(apri, true)
            .setAutoCancel(true)
            .build()
        (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager)
            .notify(ID_SVEGLIA, avviso)
    }

    /** Toglie l'avviso: ha gia` fatto il suo lavoro, non deve restare in barra. */
    private fun spegniLAvviso() {
        (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).cancel(ID_SVEGLIA)
    }

    private val mediaTroppoLungo = Runnable {
        val id = mediaInAttesa ?: return@Runnable
        mediaInAttesa = null
        annota("  ✗ il contenuto non e` finito entro "
            + "${MASSIMO_PER_UN_CONTENUTO_MS / 60000} minuti")
        osservatore?.fermaContenuto()
        riferisci(id, "failed", "il contenuto non e` finito in tempo")
    }

    /**
     * La finestra riferisce che il contenuto e` arrivato in fondo.
     *
     * Diventa un **evento** e non un esito: l'azione era gia` conclusa quando
     * la riproduzione e` cominciata, e riaprirla adesso vorrebbe dire due
     * risposte per la stessa richiesta.
     */
    fun contenutoFinito(perche: String) {
        annota("  ■ $perche")
        piattaforma.segnalaEvento("media_finito", JSONObject().put("motivo", perche))
        val id = mediaInAttesa ?: return
        mediaInAttesa = null
        orologio.removeCallbacks(mediaTroppoLungo)
        // **Anche se l'ha fermato una persona.** Chi dice «basta» al video
        // vuole saltare il filmato, non annullare il piano: riferirlo come
        // fallimento punirebbe chi ha parlato.
        riferisci(id, "success", perche)
    }

    private fun chiudiLaScena(perche: String): Boolean {
        val cera = osservatore?.fermaContenuto() ?: false
        if (cera) contenutoFinito(perche) else annota("  non c'era niente in scena")
        return cera
    }

    /**
     * Scatta e manda alla piattaforma.
     *
     * **La frontale e non la posteriore**, al contrario del robot: un totem
     * ha lo schermo rivolto alla stanza, quindi e` l'obiettivo frontale che
     * guarda chi c'e`. Cambiare idea costa una parola.
     *
     * Sul thread principale per forza: i callback di `Camera` tornano sul
     * Looper del thread che ha chiamato `open()`, e il thread di rete da cui
     * arriva l'azione non ne ha uno. Aperta di la`, la foto non tornerebbe mai.
     */
    private fun scattaFoto(azioneId: String) {
        orologio.post {
            fotocamera.scatta(
                indice = Fotocamera.FRONTALE,
                onScatto = { jpeg, larghezza, altezza ->
                    piattaforma.inviaImmagine(
                        jpeg = jpeg,
                        larghezza = larghezza,
                        altezza = altezza,
                        azioneId = azioneId,
                        onEsito = { idImmagine ->
                            annota("  foto inviata: immagine #$idImmagine")
                            riferisci(azioneId, "success", "immagine $idImmagine inviata")
                        },
                        onErrore = { errore ->
                            annota("  foto non inviata: $errore")
                            riferisci(azioneId, "failed", "invio immagine: $errore")
                        },
                    )
                },
                onErrore = { errore -> riferisci(azioneId, "failed", "fotocamera: $errore") },
            )
        }
    }

    /**
     * Il volume, da 0 a 10.
     *
     * **Questa e` l'unica delle dieci che non si copia.** Sul robot e`
     * `robot.volume`, cioe` SDK di temi, e la scala 0..10 e` sua. Qui sotto
     * c'e` `AudioManager`, la cui scala dipende dal telefono — sull'A34 il
     * massimo e` 15, su un altro modello e` un altro numero. Quindi la scala
     * la si riporta a mano: il modello continua a parlare in decimi, come fa
     * col robot, e il telefono traduce.
     *
     * Il flusso e` quello della musica e non delle notifiche, perche` e` da
     * li` che esce il sintetizzatore vocale.
     */
    private fun volume(livello: Int, azioneId: String) {
        if (livello !in 0..10) {
            riferisci(azioneId, "failed", "volume fuori scala: $livello")
            return
        }
        runCatching {
            val audio = getSystemService(Context.AUDIO_SERVICE) as AudioManager
            val massimo = audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
            audio.setStreamVolume(
                AudioManager.STREAM_MUSIC,
                Math.round(livello * massimo / 10f),
                0,
            )
            annota("  volume → $livello (di $massimo sul telefono)")
        }.onSuccess { riferisci(azioneId, "success", "volume a $livello") }
            .onFailure { riferisci(azioneId, "failed", "volume: ${it.message}") }
    }

    private fun riferisci(
        azioneId: String,
        esito: String,
        dettaglio: String,
        risposta: String? = null,
    ) {
        piattaforma.riferisciEsito(
            azioneId = azioneId,
            stato = esito,
            dettaglio = dettaglio,
            risposta = risposta,
            onRisposta = { risposta ->
                risposta.say?.let { annota("← $it"); voce?.di(it) }
                risposta.azione?.let { esegui(it) }
            },
            onErrore = { annota("esito non riferito: $it") },
        )
    }

    /**
     * Fa dire una frase di prova, senza passare dalla piattaforma.
     *
     * Serve a separare due guasti che da fuori si somigliano: «il Totem non
     * parla» perche` la voce non va, e «il Totem non parla» perche` la
     * piattaforma non gli ha detto niente.
     */
    fun provaLaVoce(): Boolean =
        voce?.di("Ciao, sono il Totem. Funziono.") != null

    // ── servizio in primo piano ─────────────────────────────────────────────

    /**
     * La notifica non serve a nessuno da guardare: è il prezzo che Android
     * chiede per non chiudere il processo quando l'app non è a schermo. Ed è
     * esattamente quello che vogliamo.
     */
    private fun inPrimoPiano() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val gestore = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            gestore.createNotificationChannel(
                NotificationChannel(CANALE, "Totem", NotificationManager.IMPORTANCE_LOW)
            )
        }
        val notifica = Notification.Builder(this)
            .apply { if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) setChannelId(CANALE) }
            .setContentTitle(getString(R.string.app_name))
            .setContentText("In servizio")
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .build()
        startForeground(ID_NOTIFICA, notifica)
    }

    // ── registro ────────────────────────────────────────────────────────────

    private var statoCorrente = Stato.ATTESA
    private var testoCorrente = ""

    /**
     * Mette in faccia al Totem cosa sta succedendo.
     *
     * **Un apparecchio che tace mentre lavora sembra rotto**, ed e` il
     * criterio con cui e` stata disegnata la schermata del robot: chi guarda
     * deve capire da due metri se e` stato sentito. Vale identico qui.
     */
    private fun mostra(stato: Stato, testo: String, dettaglio: String? = null) {
        statoCorrente = stato
        testoCorrente = testo
        orologio.post { osservatore?.stato(stato, testo, dettaglio) }
    }

    private fun cambiaStato(nuovo: String) {
        stato = nuovo
        orologio.post { onCambiato?.invoke() }
    }

    private fun annota(riga: String) {
        Log.i(TAG, riga)
        orologio.post {
            righe.add(riga)
            while (righe.size > RIGHE_TENUTE) righe.removeAt(0)
            osservatore?.annota(riga)
            onCambiato?.invoke()
        }
    }

    companion object {
        private const val TAG = "Totem"
        const val AZIONE_SUONERIA = "it.agentifisici.totem.SUONERIA"
        const val EXTRA_SUONERIA = "suoneria"

        /** Segna che a far partire il servizio e` stato il riavvio del telefono. */
        const val EXTRA_DA_AVVIO = "da_avvio"

        private const val CANALE = "totem"
        private const val CANALE_SVEGLIA = "totem-scena"
        private const val ID_NOTIFICA = 1
        private const val ID_SVEGLIA = 2
        private const val PAUSA_BATTITO_MS = 3_000L
        // **Dieci secondi, non quattro.** Sei tentativi da 700 ms sono i
        // numeri del robot, e la` bastavano: la finestra era gia` viva, serviva
        // solo che la standby di temi si togliesse. Qui il telefono dorme per
        // davvero — schermo spento, activity fermata — e accenderlo, sbloccarlo
        // e rimetterla a schermo ha preso piu` di 4,2 secondi alla prima prova.
        // Meglio dieci secondi di attesa che un video che non parte mai.
        private const val TENTATIVI_PER_LA_SCENA = 14
        private const val ATTESA_PER_LA_SCENA_MS = 700L

        /** Subito dopo l'avvio il sistema e` affollato: la finestra aspetta. */
        private const val ATTESA_PRIMA_DEL_VOLTO_MS = 6_000L
        private const val MASSIMO_PER_UN_CONTENUTO_MS = 30 * 60 * 1000L
        private const val RIGHE_TENUTE = 40

        fun avvia(contesto: Context, daAvvio: Boolean = false) {
            contesto.startService(
                Intent(contesto, TotemService::class.java)
                    .putExtra(EXTRA_DA_AVVIO, daAvvio)
            )
        }
    }
}
