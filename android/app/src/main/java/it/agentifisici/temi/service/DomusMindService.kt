package it.agentifisici.temi.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Binder
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import kotlin.math.roundToInt
import kotlin.math.max
import kotlin.math.abs
import kotlin.math.atan2
import android.util.Log
import com.robotemi.sdk.Robot
import com.robotemi.sdk.TtsRequest
import com.robotemi.sdk.navigation.model.SpeedLevel
import it.agentifisici.temi.MainActivity
import it.agentifisici.temi.R
import it.agentifisici.temi.actions.ComandoLocale
import it.agentifisici.temi.actions.Dove
import it.agentifisici.temi.actions.Esito
import it.agentifisici.temi.actions.LocalFastPath
import it.agentifisici.temi.actions.RobotExecutor
import it.agentifisici.temi.actions.Sveglie
import it.agentifisici.temi.actions.Verdetto
import it.agentifisici.temi.actions.Videochiamata
import it.agentifisici.temi.actions.leggiVerdetto
import it.agentifisici.temi.camera.Fotocamera
import it.agentifisici.temi.config.Impostazioni
import it.agentifisici.temi.config.PermessiTemi
import it.agentifisici.temi.locker.Cassettiera
import it.agentifisici.temi.platform.Contenuto
import it.agentifisici.temi.platform.ManifestBuilder
import it.agentifisici.temi.platform.PlatformClient
import it.agentifisici.temi.ui.Stato
import it.agentifisici.temi.voice.Domanda
import it.agentifisici.temi.voice.Presenza
import it.agentifisici.temi.voice.VoiceGateway
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Il robot vive qui, non nell'activity.
 *
 * È la sistemazione strutturale di due difetti che in M5 erano stati rattoppati
 * dove si erano manifestati:
 *
 * - i listener dell'SDK legati alla visibilità dell'activity, che si
 *   staccavano quando il launcher si prendeva il primo piano (§7.1.2) e
 *   facevano perdere l'arrivo a destinazione;
 * - una seconda istanza dell'activity che si agganciava a sua volta, con ogni
 *   comando eseguito due volte.
 *
 * Con il servizio la domanda "chi ascolta il robot" ha una risposta sola e
 * indipendente da cosa c'è a schermo. L'interfaccia diventa una finestra su
 * quello che il servizio sta già facendo: può aprirsi, chiudersi, essere
 * distrutta e ricreata senza che il robot se ne accorga.
 *
 * Sarà anche il posto giusto per il canale persistente di fase 2, quando la
 * piattaforma dovrà spingere compiti senza che nessuno abbia parlato.
 */
class DomusMindService : Service() {

    /** Come l'interfaccia guarda dentro al servizio. */
    interface Osservatore {
        fun stato(stato: Stato, testo: String, dettaglio: String? = null)
        fun annota(riga: String)
        fun collegata(raggiungibile: Boolean)

        /** Quanta carica ha il robot: serve al volto, non al testo. */
        fun batteria(livello: Int?, inCarica: Boolean) = Unit

        /** Se in questo istante c'è una frase in bocca al robot. */
        fun parla(attivo: Boolean) = Unit

        /**
         * Mette in scena un contenuto multimediale.
         *
         * Passa da qui e non dal servizio perché **la scena è una finestra**:
         * un video ha bisogno di una superficie su cui disegnare, e le
         * superfici appartengono all'activity. Il servizio decide cosa
         * riprodurre, l'activity sa come.
         */
        fun riproduci(
            contenuto: Contenuto,
            intestazioni: Map<String, String>,
            onErrore: (String) -> Unit,
        ) = Unit

        /** Toglie di scena quello che c'è. Vero se c'era qualcosa. */
        fun fermaContenuto(): Boolean = false

        /** Se in questo momento c'è un contenuto in riproduzione. */
        fun contenutoInScena(): Boolean = false

        /**
         * Chiede il codice dei cassetti sul tastierino a schermo.
         *
         * Passa dall'activity per la stessa ragione dei video: **serve una
         * finestra**, e le finestre appartengono all'activity. Il servizio
         * decide che va chiesto, l'interfaccia sa come chiederlo.
         */
        fun chiediCodice(
            numero: Int,
            messaggio: String?,
            onEsito: (Boolean) -> Unit,
        ) = onEsito(false)

        /**
         * Il cassetto è aperto: aspetta che la persona dica di aver finito.
         * `perTempo` è falso quando è scaduto il tempo e nessuno ha risposto.
         */
        fun attendiFine(
            numero: Int,
            messaggio: String?,
            secondi: Int,
            onFine: (perTempo: Boolean) -> Unit,
        ) = onFine(false)
    }

    inner class Collegamento : Binder() {
        val servizio: DomusMindService get() = this@DomusMindService
    }

    private lateinit var robot: Robot
    private lateinit var voce: VoiceGateway
    private lateinit var esecutore: RobotExecutor
    private lateinit var impostazioni: Impostazioni
    private lateinit var piattaforma: PlatformClient
    private val fastPath = LocalFastPath()
    private val fotocamera = Fotocamera(this, ::annota)
    private lateinit var videochiamata: Videochiamata

    /** La domanda in corso, quando ce n'è una: `ask` è l'unica azione che aspetta. */
    private lateinit var domanda: Domanda

    /** Il rilevamento di presenza: spento finché non lo si accende. */
    private lateinit var presenza: Presenza

    /** Timer e sveglie. Suonano dal robot, non dalla piattaforma: vedi [Sveglie]. */
    private lateinit var sveglie: Sveglie

    /**
     * La cassettiera dei farmaci, se c'è un Arduino collegato.
     *
     * Si collega alla prima richiesta e non all'avvio: su un robot senza
     * cassettiera non ha senso cercare una porta seriale a ogni accensione, e
     * il permesso USB è già stato dato una volta per tutte.
     */
    private lateinit var cassettiera: Cassettiera

    /**
     * I cassetti che sono stati **comandati aperti**. Non «aperti»: senza
     * sensore il robot non lo può sapere, e la parola giusta è quella che
     * dice cosa sa davvero.
     */
    private val comandatiAperti = mutableSetOf<Int>()

    private val orario = SimpleDateFormat("HH:mm:ss", Locale.ITALY)
    private var osservatore: Osservatore? = null

    // Lo stato e le ultime righe vengono conservati qui: un'interfaccia che si
    // apre a metà conversazione deve poter mostrare cosa sta succedendo, non
    // una schermata vuota.
    private var ultimoStato = Triple(Stato.ATTESA, "In attesa del robot…", null as String?)
    private var ultimaCollegata = false
    private var ultimaBatteria: Int? = null
    private var ultimaInCarica = false
    private var ultimoParlato = false
    private val righe = ArrayDeque<String>()

    override fun onCreate() {
        super.onCreate()
        inPrimoPiano()

        robot = Robot.getInstance()
        impostazioni = Impostazioni(this)

        piattaforma = PlatformClient(
            endpoint = { impostazioni.endpoint },
            apiKey = { impostazioni.apiKey },
            deviceId = impostazioni.deviceId,
        )

        esecutore = RobotExecutor(
            robot = robot,
            di = { testo -> voce.di(testo) },
            log = ::annota,
            onEsito = ::riferisciEsito,
            onDove = ::comunicaPosizione,
            onSeguimento = { attivo ->
                inSeguimento = attivo
                // Lo stato a riposo cambia: mentre segue, "a riposo" vuol dire
                // che sta seguendo. Senza, la schermata tornerebbe a "Dimmi
                // pure" con il robot che ti cammina dietro.
                attesa()
            },
        )

        voce = VoiceGateway(
            robot = robot,
            onPronto = ::quandoRobotPronto,
            onWakeWord = { direzione ->
                annota("« Ehi temi » (direzione $direzione)")
                mostra(Stato.ASCOLTO, "Ti ascolto…")
                // Chiamare il robot e poi non dire niente è normalissimo: ci si
                // ripensa, o l'ASR non capisce e non ci consegna nulla. Senza
                // questo ritorno automatico la schermata resta su "Ti ascolto…"
                // **per sempre**, e il robot sembra bloccato pur funzionando.
                attesaFraPoco(TIMEOUT_ASCOLTO_MS)
                esecutore.segnalaWakeWord()
            },
            onFrase = ::quandoSenteUnaFrase,
            // Il ritorno a riposo aspetta che il robot abbia **finito di
            // parlare**, invece di scommettere su sei secondi. La schermata
            // resta poi qualche istante sull'ultima frase, perché si possa
            // leggere anche dopo che è stata detta.
            //
            // Se c'è una domanda in corso, è invece il momento di **aprire il
            // microfono**, e il ritorno a riposo va saltato: chiuderebbe la
            // conversazione di temi, e con essa il microfono appena aperto.
            onFineParlato = { richiesta ->
                // Un `say` di un piano aspetta la propria frase, e si riconosce
                // dall'identificativo: con più frasi in fila, «è finita una
                // frase» non dice **quale**, ed è l'ambiguità che una volta ha
                // già fatto aprire il microfono su una domanda mai pronunciata.
                val passo = fraseInAttesa.remove(richiesta.id)
                val poi = dopoLaFrase.remove(richiesta.id)
                if (passo != null) {
                    // **Una frase troncata non è una frase detta.** `CANCELED`
                    // arriva qui insieme a `COMPLETED`, e deve: la fila va fatta
                    // avanzare in tutti e due i casi, altrimenti nessuno parla
                    // più. Ma riferire «detto» per una frase interrotta cancella
                    // l'unica traccia che resterebbe: nel registro il passo
                    // risulta riuscito, e chi guarda il cruscotto non ha modo di
                    // sapere che il robot si è zittito a metà. Il 30 ottobre
                    // 2026 il difetto si è scoperto solo perché qualcuno era
                    // nella stanza e l'ha **sentito** con le orecchie.
                    //
                    // L'esito resta `SUCCESS` di proposito: il passo è stato
                    // eseguito, e far fallire un piano perché una parola è stata
                    // coperta da un rumore sarebbe un rimedio peggiore del male.
                    // Cambia il dettaglio, che è quello che una persona legge.
                    val intera = richiesta.status == TtsRequest.Status.COMPLETED
                    if (!intera) {
                        annota("  la frase è stata interrotta (${richiesta.status})")
                    }
                    riferisciEsito(
                        passo,
                        Esito.SUCCESS,
                        if (intera) "detto" else "detto a metà: interrotto",
                    )
                } else if (poi != null) {
                    poi()
                } else if (!domanda.parlatoFinito(richiesta) && !inSeguimento) {
                    attesaFraPoco(PAUSA_DOPO_LA_VOCE_MS)
                }
            },
            // La bocca del volto segue il TTS vero e non lo stato della
            // schermata: fra la fine della frase e il ritorno a riposo passano
            // quattro secondi, e per tutti e quattro il robot continuerebbe a
            // muovere le labbra in silenzio.
            onParla = { attivo ->
                ultimoParlato = attivo
                principale.post { osservatore?.parla(attivo) }
            },
        )

        videochiamata = Videochiamata(
            robot = robot,
            log = ::annota,
            onEsito = ::riferisciEsito,
            onEvento = { tipo, direzione ->
                piattaforma.segnalaEvento(tipo, JSONObject().put("direzione", direzione))
            },
        )

        domanda = Domanda(
            orologio = principale,
            di = { testo -> stoParlando(); voce.di(testo) },
            staParlando = { voce.staParlando },
            ascolta = { voce.ascoltaPerDomanda() },
            dimenticaAscolto = { voce.dimenticaAscoltoPerDomanda() },
            chiudiConversazione = { voce.terminaConversazione(); attesa() },
            log = ::annota,
            onEsito = ::riferisciEsito,
        )

        sveglie = Sveglie(
            contesto = this,
            leggiSalvate = { impostazioni.suonerie },
            salva = { impostazioni.suonerie = it },
            // **Il `PendingIntent` lo fabbrica il servizio, non il componente.**
            // `Sveglie` non deve sapere che esiste questa classe: così la
            // stessa logica vale tale e quale su un altro apparecchio, e qui
            // resta l'unico punto che conosce come si risveglia *questo*.
            intentPerScatto = { id ->
                android.app.PendingIntent.getService(
                    this, id,
                    Intent(this, DomusMindService::class.java)
                        .setAction(AZIONE_SUONERIA)
                        .putExtra(EXTRA_SUONERIA, id),
                    android.app.PendingIntent.FLAG_UPDATE_CURRENT or
                        android.app.PendingIntent.FLAG_IMMUTABLE,
                )
            },
            log = ::annota,
            onEsito = ::riferisciEsito,
            onEvento = { tipo, dati -> piattaforma.segnalaEvento(tipo, dati) },
            annuncia = { testo ->
                annota("  ← \"$testo\"")
                mostra(Stato.PAROLA, testo)
                stoParlando()
                voce.di(testo)
            },
        )
        sveglie.riarmaDopoRiavvio()

        presenza = Presenza(
            robot = robot,
            log = ::annota,
            onPersona = { distanza, angolo ->
                piattaforma.segnalaEvento(
                    "person_detected",
                    JSONObject().put("distanza", distanza).put("angolo", angolo),
                )
                // L'innesco d'ascolto è **un'altra cosa** dall'evento, e si
                // spegne separatamente: qualcuno può volere che la piattaforma
                // sappia chi passa senza che il robot attacchi bottone.
                // **Ogni ramo lascia una riga**, anche quello che non fa
                // niente. Prima c'era solo il caso positivo: se il microfono
                // non si apriva — perché l'innesco è spento, o perché il robot
                // stava ancora dicendo qualcosa — non veniva scritto da nessuna
                // parte, e da fuori «non si è accorto di me» e «se n'è accorto
                // e ha deciso di tacere» erano indistinguibili.
                when {
                    !impostazioni.ascoltoConPresenza ->
                        annota("presenza: innesco d'ascolto spento nella configurazione")
                    occupato() ->
                        annota("presenza: non apro il microfono, il robot è in "
                            + "${ultimoStato.first.name.lowercase()}"
                            + if (inSeguimento) " e sta seguendo" else "")
                    else -> {
                        annota("presenza: apro il microfono")
                        ascoltaOra()
                    }
                }
            },
            onNessuno = { piattaforma.segnalaEvento("person_lost", JSONObject()) },
        )
        cassettiera = Cassettiera(
            this, ::annota, impostazioni.cassettiQuanti,
        )
        // **Si guarda, non si tocca.** Al manifest serve sapere se una
        // cassettiera c'è, e l'enumerazione USB lo dice senza aprire la porta.
        //
        // Aprirla all'avvio era la versione precedente, e aveva una ragione —
        // dichiarare i cassetti solo se l'Arduino risponde — con un prezzo che
        // si è visto solo usando il robot: aprire la porta alza il DTR, sulla
        // Nano Every il DTR **resetta la scheda**, lo sketch riparte e i servo
        // si riposizionano. Cioè i cassetti si muovono rumorosamente **a ogni
        // avvio dell'applicazione**, senza che nessuno abbia chiesto niente.
        //
        // Il prezzo di questa versione, dichiarato: si annuncia una cassettiera
        // attaccata di cui non si è ancora sentita la voce. Se il firmware
        // fosse morto, il primo `apri_cassetto` fallirebbe dicendolo — che è un
        // guasto raro e visibile, contro un fastidio quotidiano e certo.
        if (cassettiera.presente) {
            annota("Cassettiera collegata: ${impostazioni.cassettiQuanti} cassetti")
        } else {
            annota("Nessuna cassettiera collegata")
        }

        posizioneAllAvvio()

        voce.attach()
        esecutore.attach()
        videochiamata.attach()
        principale.post(battito)

        annota("Piattaforma: ${impostazioni.endpoint}")
        annota("Dispositivo: ${impostazioni.deviceId}")
    }

    /**
     * `START_STICKY`: se Android dovesse chiudere il processo per fare spazio,
     * il servizio viene ricreato. Su un robot che deve restare in ascolto tutto
     * il giorno è la differenza fra un assistente e un programma che a un certo
     * punto smette di rispondere senza che nessuno sappia perché.
     */
    /**
     * Il servizio gira già; qui arrivano solo le sveglie che scattano.
     *
     * `AlarmManager` ci risveglia con questo intent anche se il robot stava
     * dormendo — è la ragione per cui un timer non è un `postDelayed`, che
     * misura il tempo di attività e non quello dell'orologio.
     *
     * **`START_STICKY` resta**, e non è una riga di contorno: se Android
     * uccide il servizio per memoria, lo fa ripartire. Con un intent nullo,
     * ed è per questo che il controllo sull'azione viene prima di tutto.
     */
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == AZIONE_SUONERIA && ::sveglie.isInitialized) {
            sveglie.scattata(intent.getIntExtra(EXTRA_SUONERIA, -1))
        }
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder = Collegamento()

    override fun onDestroy() {
        super.onDestroy()
        principale.removeCallbacks(battito)
        domanda.annulla()
        presenza.spegni()
        // **Le sveglie programmate restano**: vivono in `AlarmManager`, non
        // qui dentro, ed è il motivo per cui sopravvivono all'app che muore.
        // Quello che si spegne è solo la campanella, se stava suonando adesso.
        if (::sveglie.isInitialized) sveglie.detach()
        voce.detach()
        esecutore.detach()
        videochiamata.detach()
    }

    // ── interfaccia verso la UI ─────────────────────────────────────────────

    fun osserva(nuovo: Osservatore?) {
        // **Il congedo va registrato.** Prima qui c'era `osservatore = nuovo ?:
        // return`, che con `null` usciva senza assegnare: il servizio restava
        // aggrappato a un'activity fermata. Per una riga di testo non si vedeva
        // — scrivere in una finestra che non c'è più non fa danno — ma il primo
        // contenuto multimediale l'ha scoperto subito: il robot ha dichiarato
        // «in riproduzione» mentre a schermo c'era la standby di temi, perché
        // esisteva ancora qualcuno a cui chiederlo.
        osservatore = nuovo
        if (nuovo == null) return
        // Il launcher rimette la propria barra ogni volta che l'app torna a
        // schermo: va rinascosta a ogni ricollegamento, non solo all'avvio.
        voce.nascondiBarraDiTemi()
        // Chi si affaccia adesso riceve subito il quadro completo. **Su una
        // copia**: `annota` arriva anche da thread di rete, e scorrere la
        // struttura viva mentre qualcuno ci scrive fa cadere l'applicazione.
        synchronized(righe) { righe.toList() }.forEach(nuovo::annota)
        nuovo.collegata(ultimaCollegata)
        nuovo.batteria(ultimaBatteria, ultimaInCarica)
        nuovo.parla(ultimoParlato)
        nuovo.stato(ultimoStato.first, ultimoStato.second, ultimoStato.third)
    }

    /**
     * Mette il robot in ascolto perché qualcuno ha toccato lo schermo, invece
     * di aspettare la wake word. Da qui in poi il percorso è identico.
     */
    /** Vero se almeno un innesco è acceso: serve alla schermata per il suggerimento. */
    val toccoAbilitato: Boolean get() = impostazioni.ascoltoConTocco

    fun ascoltaOra() {
        annota("ascolto richiesto dallo schermo")
        mostra(Stato.ASCOLTO, "Ti ascolto…")
        attesaFraPoco(TIMEOUT_ASCOLTO_MS)
        voce.ascoltaOra()
    }

    val locationNote: List<String> get() = voce.locationNote

    /**
     * I contatti temi con cui il robot potrebbe fare una videochiamata.
     *
     * Elencarli è il primo passo di M11 e serve a rispondere a una domanda che
     * non è di codice: la telepresenza di temi va verso **account temi**, non
     * verso numeri di telefono. Se qui non c'è nessuno, l'ostacolo è
     * amministrativo e nessuna riga di Kotlin lo supera.
     */
    private val contattiTemi: List<String>
        get() = runCatching { robot.allContact.mapNotNull { it.name } }.getOrElse {
            annota("Contatti non leggibili: ${it.message}")
            emptyList()
        }
    val appKioskSelezionata: Boolean get() = voce.appKioskSelezionata

    // ── il giro di una frase ────────────────────────────────────────────────

    private var giaAnnunciato = false

    private fun quandoRobotPronto(pronto: Boolean) {
        if (!pronto) {
            mostra(Stato.GUASTO, "Robot non pronto")
            return
        }

        voce.nascondiBarraDiTemi()

        val locations = voce.locationNote
        annota("Collegato. ${locations.size} posizioni: ${locations.joinToString(", ")}")
        val contatti = contattiTemi
        annota(
            if (contatti.isEmpty()) "Contatti temi: nessuno — la videochiamata non ha destinatari"
            else "Contatti temi: ${contatti.size} — ${contatti.joinToString(", ")}"
        )
        annota(
            if (voce.appKioskSelezionata) "Kiosk: sì — il NLU nativo è zittito"
            else "Kiosk: NO — il NLU nativo risponderà ancora"
        )
        // Gli inneschi si applicano qui, quando il robot è pronto e sappiamo
        // se abbiamo la kiosk mode. Non competono fra loro: ciascuno è acceso o
        // spento per conto proprio (§ configurazione sul dispositivo).
        voce.wakeWordAttiva = impostazioni.ascoltoConWakeWord
        annota(
            "Ascolto: " + listOfNotNull(
                if (impostazioni.ascoltoConWakeWord) "wake word" else null,
                if (impostazioni.ascoltoConTocco) "tocco" else null,
                // **Il terzo innesco mancava da questa riga.** Chi lo accendeva
                // nella configurazione leggeva poi «Ascolto: wake word, tocco»
                // e concludeva che l'opzione non avesse preso. Ed è scritto per
                // intero, con la sua condizione: la presenza non basta
                // accenderla qui, serve anche che il rilevamento stia guardando
                // — sono due interruttori, e questa riga deve dirlo.
                if (impostazioni.ascoltoConPresenza)
                    "presenza (solo col rilevamento acceso)" else null,
            ).joinToString(", ").ifEmpty { "nessun innesco attivo" }
        )

        inviaManifestSeAccoppiato()
        attesa()

        if (giaAnnunciato) return
        giaAnnunciato = true

        // Il saluto si ripeteva perché il servizio è `START_STICKY`: quando il
        // processo muore — dopo un aggiornamento dell'app, o se Android fa
        // spazio — Android lo ricrea, e il robot ricominciava da capo. Due
        // «sono pronto» a un secondo di distanza si sentono come una balbuzie.
        //
        // Il timestamp sta su disco proprio perché deve sopravvivere al
        // processo: è la sua morte, non l'accensione del robot, il momento da
        // riconoscere.
        val adesso = System.currentTimeMillis()
        val trascorso = adesso - impostazioni.ultimoSalutoMs
        if (trascorso in 0 until PAUSA_FRA_SALUTI_MS) {
            annota("Riavvio del servizio: salto il saluto")
            return
        }
        impostazioni.ultimoSalutoMs = adesso
        voce.di("Sono pronto. Dimmi pure.")
    }

    private var manifestInviato = false

    private fun inviaManifestSeAccoppiato() {
        if (manifestInviato || !impostazioni.accoppiato) return
        val locations = voce.locationNote
        if (locations.isEmpty()) return

        manifestInviato = true
        piattaforma.inviaManifest(
            // I cassetti si dichiarano **solo se l'Arduino risponde**: un robot
            // senza cassettiera che promettesse di aprirne farebbe fallire i
            // piani all'ora sbagliata invece che mentre qualcuno li scrive.
            manifest = ManifestBuilder.costruisci(
                locations, contattiTemi,
                cassetti = if (cassettiera.presente) impostazioni.cassettiQuanti else 0,
            ),
            onEsito = { esito -> annota("Piattaforma: $esito"); collegata(true) },
            onErrore = { errore ->
                manifestInviato = false
                annota("Manifest non inviato: $errore")
                collegata(false)
            },
        )
    }

    /** Ordine non negoziabile: prima lo stop, poi tutto il resto. */
    private fun quandoSenteUnaFrase(frase: String) {
        // **Mentre un contenuto è in scena l'orecchio resta aperto, ma quasi
        // chiuso.**
        //
        // Aperto perché «basta» detto a voce è il modo naturale di spegnere un
        // video, e chiudere il microfono per tutta la durata renderebbe il
        // robot sordo per i quattro minuti in cui è più probabile che qualcuno
        // gli parli. Quasi chiuso perché **il robot sente anche il video**: le
        // parole di un film arriverebbero alla piattaforma come richieste, e
        // basterebbe un attore che nomina una stanza per mettere in moto il
        // robot in mezzo al salotto. Qui passa una cosa sola, ed è quella che
        // restituisce lo schermo a chi lo guarda.
        //
        // Sta **prima** dell'arresto generale, e la differenza è tutta qui: chi
        // durante una visita dice «basta» al filmato vuole saltare il filmato,
        // non annullare la visita. Il passo `play_media` si conclude come
        // riuscito e il piano prosegue dalla tappa dopo.
        if (osservatore?.contenutoInScena() == true) {
            voce.terminaConversazione()
            if (fastPath.interpreta(frase, voce.locationNote) is ComandoLocale.Stop) {
                annota("Ho sentito: \"$frase\" — chiudo la scena")
                chiudiLaScena("fermato a voce")
            } else {
                annota("c'è un contenuto in scena: ignoro \"$frase\"")
            }
            return
        }

        // **«Fermati» non è mai la risposta a una domanda: è un ordine.**
        //
        // Questo controllo sta prima di tutto il resto, compresa la domanda in
        // corso, e ci sta per una ragione misurata. Il 28 agosto, con la visita
        // guidata che chiedeva «vuoi fare un giro della casa?», sono state dette
        // in fila «ferma il piano», «vai alla base», «voglio che fermi il piano»
        // e «stop»: **tutte e quattro sono finite dentro la domanda come
        // risposte**, tutte incomprensibili, e il robot ha reagito ripetendo la
        // domanda. Fermarlo è riuscito solo uscendo dal suo campo visivo, dove
        // non c'era nessuna domanda aperta ad assorbire le parole.
        //
        // Una parola d'arresto che viene inghiottita da una domanda è il
        // difetto peggiore che questo sistema possa avere: chi vuole fermare un
        // robot lo dice, e se il robot risponde «scusa, non ho capito» ha
        // ancora l'iniziativa lui.
        //
        // Il prezzo è che a una domanda non si può rispondere «basta»
        // intendendo «no». È un prezzo giusto: sbagliare verso il fermarsi è
        // l'unico verso in cui si può sbagliare.
        if (fastPath.interpreta(frase, voce.locationNote) is ComandoLocale.Stop) {
            annota("Ho sentito: \"$frase\" — mi fermo")
            domanda.annulla()
            // **Qui zittire è il punto.** Ovunque altro la chiusura del turno
            // aspetta che la frase finisca, perché un rumore non deve
            // interrompere il robot. Chi dice «ferma» vuole l'opposto, e lo
            // vuole subito: un robot che finisce la frase prima di obbedire a
            // una parola d'arresto è un robot che non obbedisce.
            voce.terminaConversazione(subito = true)
            mostra(Stato.PAROLA, "Mi fermo")
            esecutore.stop()
            attesaInCorso = null
            piattaforma.segnalaEvento("ferma_piano", JSONObject().put("da", "voce"))
            return
        }

        // **Mentre la domanda esce dall'altoparlante, fuori non c'è ancora
        // nessuno che possa rispondere — né comandare.**
        //
        // Il 10 novembre 2026, a casa: il robot stava pronunciando «Vuole fare
        // un giro della struttura?», qualcuno parlava nella stanza, e l'ASR ha
        // consegnato «vai alla base di ricarica». Il fast-path l'ha presa per
        // un ordine e il robot è partito, abbandonando la domanda a metà. Poi
        // non è nemmeno riuscito ad arrivare alla base, e la domanda è stata
        // rifatta due volte.
        //
        // Il buco sta fra i tempi 2 e 3 di [Domanda]: il microfono per la
        // risposta si apre solo sul `COMPLETED` della domanda, quindi in quei
        // secondi `domanda.frase()` dice di no e tutto scivola al fast-path.
        // Chi parla in quella finestra non ha ancora sentito la domanda: non
        // sta rispondendo e non sta comandando. È rumore, e si butta.
        //
        // Sta **dopo** l'arresto, che resta la prima cosa guardata sempre: chi
        // vuole fermare il robot lo ferma anche mentre fa una domanda.
        if (domanda.siStaPronunciando) {
            annota("sto ancora facendo la domanda: ignoro \"$frase\"")
            // Rimandata, perché la domanda è in volo: chiude quando ha finito.
            voce.terminaConversazione()
            return
        }

        // Se c'è una domanda in corso, questa frase è la sua risposta e non una
        // richiesta nuova: guarda per prima, e **prima del controllo sul
        // vuoto**, perché una risposta vuota a una domanda va trattata come una
        // risposta mancata, non come una frase da ignorare in silenzio.
        if (domanda.frase(frase)) return

        // L'ASR consegna anche stringhe vuote — succede quando si chiama il
        // robot e poi non si dice niente. Mandarle alla piattaforma costa un
        // giro dal modello e produce una risposta di cortesia a una domanda
        // che nessuno ha fatto: il robot parla da solo.
        if (frase.isBlank()) {
            annota("frase vuota: non la mando a nessuno")
            voce.terminaConversazione()
            attesa()
            return
        }

        annota("Ho sentito: \"$frase\"")

        // Il fast-path risponde da sé: la conversazione con temi si chiude
        // subito. Per la piattaforma si aspetta la risposta, altrimenti temi
        // resterebbe in attesa mentre noi siamo in attesa di lei.
        when (val comando = fastPath.interpreta(frase, voce.locationNote)) {
            // Lo stop **non è qui**: è la prima cosa che si guarda in cima a
            // questa funzione, prima ancora di una domanda in corso. Averlo in
            // due posti vorrebbe dire due comportamenti che possono divergere,
            // e su un comando d'arresto la divergenza si paga cara. Il ramo
            // resta per completezza del `when` e non può essere raggiunto.
            is ComandoLocale.Stop -> Unit

            is ComandoLocale.VaiA -> {
                voce.terminaConversazione()
                mostra(Stato.MOVIMENTO, "Vado in ${comando.location}")
                esecutore.vaiA(comando.location)
            }

            is ComandoLocale.Seguimi -> {
                voce.terminaConversazione()
                mostra(Stato.MOVIMENTO, "Ti seguo")
                voce.di("Ti seguo. Dimmi «fermati» quando vuoi che smetta.")
                esecutore.seguimi()
            }

            is ComandoLocale.Riposa -> {
                voce.terminaConversazione()
                vaiAlRiposo()
            }

            is ComandoLocale.Spegniti -> {
                voce.terminaConversazione()
                chiediSeSpegnersi()
            }

            is ComandoLocale.Nessuno -> chiediAllaPiattaforma(frase)
        }
    }

    // ── riposo e spegnimento ────────────────────────────────────────────────

    /**
     * «Riposati»: il robot va in standby e **si sveglia da solo**.
     *
     * È la risposta giusta a quasi tutte le frasi con cui si congeda un
     * assistente. Non chiede conferma e non ha un interruttore in
     * configurazione, perché non c'è niente da proteggere: da qui si torna
     * dicendo «Ehi temi», esattamente come da qualunque altro momento.
     *
     * **Il codice di ritorno di `startStandBy()` non è documentato**, e il
     * robot potrebbe ignorare la richiesta senza dirlo. Per questo non si
     * annuncia il riposo come riuscito: si chiede, si aspetta, e si scrive nel
     * registro quello che [Robot.isStandByOn] risponde davvero dopo. Una
     * capacità che dichiara sempre successo è indistinguibile da una che non
     * fa niente.
     */
    private fun vaiAlRiposo() {
        mostra(Stato.PAROLA, "Vado a riposare")
        val richiesta = voce.di("Va bene, vado a riposare. Chiamami quando vuoi.")
        // Il riposo **dopo** il congedo, non sopra: lo standby prende lo
        // schermo e può zittire la frase a metà.
        if (richiesta == null) mettiAlRiposo() else dopoLaFrase[richiesta.id] = ::mettiAlRiposo
    }

    private fun mettiAlRiposo() {
        val codice = runCatching {
            // **`startStandBy()` da solo non basta.** Misurato l'11 settembre:
            // torna `0`, cioè accettata, e tre secondi dopo `isStandByOn()`
            // risponde `false`. Il codice di ritorno dice che la richiesta è
            // arrivata, non che sia successo qualcosa — la distinzione che
            // rende obbligatoria la verifica qui sotto.
            //
            // Lo standby è una funzione del robot che va **abilitata** prima di
            // poterci entrare, e l'SDK tiene le due cose separate. La password
            // vuota è voluta: `stopStandBy("")` deve poter uscire senza che
            // nessuno debba ricordarsi niente.
            annota("  enableStandBy(true) → ${robot.enableStandBy(true, "")}")
            robot.startStandBy()
        }.getOrElse { errore ->
            annota("  ✗ riposo rifiutato: ${errore.message}")
            mostra(Stato.GUASTO, "Non riesco a mettermi a riposo")
            voce.di("Non riesco a mettermi a riposo.")
            attesaFraPoco()
            return
        }
        annota("  startStandBy() → $codice")

        principale.postDelayed(
            {
                val acceso = runCatching { robot.isStandByOn() }.getOrNull()
                annota("  isStandByOn() → ${acceso ?: "non lo dice"}")
                if (acceso != true) {
                    annota("  ✗ ho chiesto il riposo ma il robot non ci è andato")
                    attesaFraPoco()
                }
            },
            VERIFICA_RIPOSO_MS,
        )
    }

    /**
     * «Spegniti»: prima si chiede conferma, e senza un sì non si spegne.
     *
     * **La domanda non è cortesia, è l'unica protezione che conta.** Lo
     * spegnimento è l'unica azione di tutto il sistema da cui non si torna via
     * software: niente battito, niente piattaforma, niente `adb`. Qualcuno deve
     * andare fisicamente dal robot e premere il pulsante — e in una casa dove
     * vive una persona sola, «qualcuno» può voler dire domani.
     *
     * Per questo la frase non passa dal modello linguistico e la capacità non
     * compare nel manifest: la stessa regola di `apri_cassetto` e di
     * `send_email`. Un piano non può spegnere il robot, una risposta generata
     * nemmeno. Può farlo solo una persona che glielo dice in faccia e poi
     * conferma.
     */
    private fun chiediSeSpegnersi() {
        if (!impostazioni.spegnimentoAVoce) {
            annota("spegnimento a voce: disattivato nella configurazione")
            mostra(Stato.PAROLA, "Non posso spegnermi")
            voce.di("Lo spegnimento a voce è disattivato. Posso mettermi a riposo, se vuoi.")
            attesaFraPoco()
            return
        }

        mostra(Stato.ASCOLTO, "Vuoi che mi spenga?")
        domanda.chiediQui(
            "Vuoi che mi spenga? Dopo non potrò riaccendermi da solo: "
                + "dovrà farlo qualcuno premendo il pulsante."
        ) { risposta -> valutaLoSpegnimento(risposta) }
    }

    /**
     * **Solo un sì esplicito spegne.** Silenzio, frase incomprensibile, «no» e
     * «fermati» detto nel frattempo finiscono tutti allo stesso posto: il robot
     * resta acceso. È l'unico verso in cui questa decisione può sbagliare senza
     * fare danno.
     */
    private fun valutaLoSpegnimento(risposta: String?) {
        val verdetto = if (risposta == null) Verdetto.NON_CAPITO else leggiVerdetto(risposta)
        when (verdetto) {
            Verdetto.SI -> spegniOra()

            Verdetto.NO -> {
                annota("  spegnimento annullato: ha detto di no")
                mostra(Stato.PAROLA, "Resto acceso")
                voce.di("Va bene, resto acceso.")
                attesaFraPoco()
            }

            Verdetto.NON_CAPITO -> {
                annota("  spegnimento annullato: nessun sì (${risposta ?: "nessuna risposta"})")
                mostra(Stato.PAROLA, "Resto acceso")
                voce.di("Non ho capito, quindi resto acceso.")
                attesaFraPoco()
            }
        }
    }

    private fun spegniOra() {
        annota("mi spengo su richiesta a voce")
        mostra(Stato.PAROLA, "Mi spengo")

        // **L'evento parte prima della frase**, e il congedo gli fa da tempo di
        // volo: qualche secondo di TTS è molto più di quanto serva a una POST
        // sulla rete di casa. Senza, la piattaforma vedrebbe solo un battito
        // che smette — cioè «dispositivo non raggiungibile», che è la stessa
        // cosa che direbbe se il Wi-Fi fosse caduto. Quello che si toglie si
        // dichiara, e uno spegnimento voluto non deve somigliare a un guasto.
        piattaforma.segnalaEvento("spegnimento", JSONObject().put("da", "voce"))

        val richiesta = voce.di("Va bene. Mi spengo, a presto.")
        if (richiesta == null) {
            spegniDavvero()
            return
        }
        dopoLaFrase[richiesta.id] = ::spegniDavvero
        // Se il congedo non finisse mai, il robot resterebbe acceso aspettando
        // una frase — dopo aver detto a tutti che si stava spegnendo.
        principale.postDelayed(spegnimentoTardivo, MASSIMO_PER_IL_CONGEDO_MS)
    }

    private var spegnimentoChiesto = false

    private val spegnimentoTardivo = Runnable {
        annota("  il congedo non è finito in tempo: spengo lo stesso")
        spegniDavvero()
    }

    /**
     * `Robot.shutdown()` **non dice se ha funzionato**: non torna un codice,
     * non lancia niente, e se il launcher rifiutasse si limiterebbe a scrivere
     * una riga nel proprio log. L'unica misura disponibile è la più semplice:
     * fra qualche secondo, siamo ancora qui?
     */
    private fun spegniDavvero() {
        if (spegnimentoChiesto) return
        spegnimentoChiesto = true
        principale.removeCallbacks(spegnimentoTardivo)

        annota("  robot.shutdown()")
        runCatching { robot.shutdown() }.onFailure {
            annota("  ✗ spegnimento rifiutato: ${it.message}")
        }

        principale.postDelayed(
            {
                spegnimentoChiesto = false
                annota("  ✗ ho chiesto di spegnermi, ma sono ancora acceso")
                // **Solo schermo e registro, niente voce.** La prima versione
                // qui diceva «ho chiesto di spegnermi ma non è successo
                // niente», e l'11 settembre l'ha detto mentre si stava
                // spegnendo davvero: il robot si è smentito da solo e poi è
                // andato via. Chi assiste a uno spegnimento non ha bisogno di
                // sentirsi dire che non sta succedendo.
                //
                // Una riga a schermo invece serve, e non costa niente: se il
                // launcher rifiutasse davvero, la persona è lì davanti e la
                // legge.
                mostra(Stato.GUASTO, "Non riesco a spegnermi", "Usa il pulsante sul robot")
                attesaFraPoco()
            },
            VERIFICA_SPEGNIMENTO_MS,
        )
    }

    private fun chiediAllaPiattaforma(frase: String) {
        annota("  → piattaforma…")
        mostra(Stato.PENSIERO, "Un momento…")

        piattaforma.interagisci(
            frase = frase,
            onRisposta = { risposta ->
                voce.terminaConversazione()
                collegata(true)
                // La piattaforma è tornata raggiungibile: se il manifest non
                // era mai partito, questo è il momento buono per riprovare.
                inviaManifestSeAccoppiato()
                risposta.say?.let {
                    annota("  ← \"$it\""); mostra(Stato.PAROLA, it); stoParlando(); voce.di(it)
                }
                risposta.azione?.let { esegui(it) }
                if (risposta.azione == null) {
                    if (risposta.endTurn) piattaforma.nuovaSessione()
                    // Se non c'era niente da dire nessuno chiuderà il turno al
                    // posto nostro: il ritorno a riposo serve ancora.
                    if (risposta.say == null) attesaFraPoco()
                }
            },
            onErrore = { errore ->
                voce.terminaConversazione()
                annota("  ✗ piattaforma irraggiungibile: $errore")
                collegata(false)
                if (errore == PlatformClient.IRRAGGIUNGIBILE) {
                    mostra(Stato.GUASTO, "Non trovo la piattaforma", "Controlla che il computer sia acceso")
                    voce.di("Non riesco a raggiungere la piattaforma.")
                } else if (errore == PlatformClient.TROPPO_LENTA) {
                    // La piattaforma c'è, ci sta solo mettendo troppo — di
                    // solito perché LM Studio ha scaricato il modello dalla
                    // memoria. Dire "non riesco a collegarmi" sarebbe falso.
                    mostra(Stato.GUASTO, "Ci sto mettendo troppo", "Riprova fra qualche secondo")
                    voce.di("Ci sto mettendo troppo. Riprova fra qualche secondo.")
                } else {
                    mostra(Stato.GUASTO, "Non riesco a collegarmi", "Posso ancora spostarmi tra le stanze")
                    voce.di("Non riesco a collegarmi. Posso solo spostarmi tra le stanze.")
                }
                attesaFraPoco()
            },
        )
    }

    /**
     * **Terza e ultima barriera** (§4): la piattaforma ha già validato nome,
     * parametri e intenzione di movimento; qui si verifica che l'azione sia una
     * di quelle davvero implementate, e `RobotExecutor` riconfronterà la
     * location con la mappa reale.
     */
    private fun esegui(azione: JSONObject) {
        val id = azione.optString("action_id").ifBlank { "?" }
        val nome = azione.optString("name")
        val argomenti = azione.optJSONObject("arguments") ?: JSONObject()
        annota("  ⚙ $nome($argomenti)  [$id]")

        when (nome) {
            "goto_location" -> {
                val dove = argomenti.optString("location")
                mostra(Stato.MOVIMENTO, "Vado in $dove")
                esecutore.vaiA(dove, id)
            }

            "goto_home" -> {
                mostra(Stato.MOVIMENTO, "Torno alla base")
                esecutore.vaiA("home base", id)
            }

            "follow_me" -> {
                mostra(Stato.MOVIMENTO, "Ti seguo")
                esecutore.seguimi(id)
            }

            "say" -> {
                val frase = argomenti.optString("text").takeIf { it.isNotBlank() }
                if (frase == null) {
                    riferisciEsito(id, Esito.FAILED, "say senza testo")
                } else {
                    annota("  dico: \"$frase\"")
                    mostra(Stato.PAROLA, frase)
                    // **Il passo dura quanto la frase.** Riferire «detto» al
                    // momento di cominciare faceva partire il passo successivo
                    // mentre il robot stava ancora parlando: all'ultima tappa
                    // della visita guidata il `goto_location` è partito nello
                    // stesso millisecondo del congedo, e il robot se n'è andato
                    // a metà saluto.
                    val richiesta = voce.di(frase)
                    if (richiesta == null) {
                        riferisciEsito(id, Esito.FAILED, "il testo non è pronunciabile")
                    } else {
                        fraseInAttesa[richiesta.id] = id
                    }
                }
            }

            "ask" -> {
                val testo = argomenti.optString("text").takeIf { it.isNotBlank() }
                if (testo == null) {
                    riferisciEsito(id, Esito.FAILED, "ask senza testo")
                } else {
                    mostra(Stato.ASCOLTO, testo)
                    domanda.chiedi(testo, id)
                }
            }

            "video_call" -> {
                val chi = argomenti.optString("contact")
                mostra(Stato.PAROLA, "Chiamo $chi")
                voce.di("Chiamo $chi.")
                videochiamata.chiama(chi, id)
            }

            "end_call" -> {
                mostra(Stato.PAROLA, "Chiudo la chiamata")
                videochiamata.chiudi(id)
            }

            "set_volume" -> {
                val livello = argomenti.optInt("level", -1)
                if (livello !in 0..10) {
                    riferisciEsito(id, Esito.FAILED, "volume fuori scala: $livello")
                } else {
                    annota("  volume → $livello")
                    runCatching { robot.volume = livello }
                        .onSuccess { riferisciEsito(id, Esito.SUCCESS, "volume a $livello") }
                        .onFailure { riferisciEsito(id, Esito.FAILED, "volume: ${it.message}") }
                }
            }

            "tilt_head" -> {
                mostra(Stato.MOVIMENTO, "Guardo")
                esecutore.inclinaTesta(argomenti.optInt("degrees", 0), id)
            }

            "turn_by" -> {
                mostra(Stato.MOVIMENTO, "Mi giro")
                esecutore.giraDi(argomenti.optInt("degrees", 0), id)
            }

            "set_speed" -> {
                // I nomi italiani non arrivano fin dentro l'SDK: qui si
                // traducono una volta sola, e uno sconosciuto è un errore
                // dichiarato invece di un valore predefinito messo in silenzio.
                val livello = when (argomenti.optString("speed").lowercase()) {
                    "piano", "lento", "lentamente" -> SpeedLevel.SLOW
                    "normale", "media", "medio" -> SpeedLevel.MEDIUM
                    "veloce", "rapido", "alta" -> SpeedLevel.HIGH
                    else -> null
                }
                if (livello == null) {
                    riferisciEsito(id, Esito.FAILED,
                        "velocità sconosciuta: ${argomenti.optString("speed")}")
                } else {
                    mostra(Stato.PAROLA, "Vado ${argomenti.optString("speed")}")
                    esecutore.cambiaVelocita(livello, id)
                }
            }

            "start_detection" -> {
                val acceso = presenza.accendi()
                mostra(Stato.PAROLA, if (acceso) "Sto guardando" else "Non riesco a guardare")
                if (acceso) riferisciEsito(id, Esito.SUCCESS, "rilevamento acceso")
                else riferisciEsito(
                    id, Esito.FAILED,
                    "chiesto di accendere, ma il rilevamento risulta ancora spento",
                )
            }

            "stop_detection" -> {
                presenza.spegni()
                riferisciEsito(id, Esito.SUCCESS, "rilevamento spento")
            }

            "manda_mappa" -> mandaLaMappa(id)

            "capture_image" -> scattaFoto(id)

            "attendi_persona" -> attendiPersona(argomenti.optInt("secondi", 0), id)

            "pausa" -> pausa(argomenti.optInt("secondi", 0), id)

            // **Non passano da `attesaInCorso`**, di proposito. `pausa` e
            // `attendi_persona` la condividono perché «fermati» deve poterle
            // annullare entrambe; un timer no. «Fermati» vuol dire smetti di
            // muoverti, e se spegnesse in silenzio il timer della pasta
            // sarebbe il difetto peggiore che un robot possa avere: fare una
            // cosa e raccontarne un'altra.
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
                argomenti.optString("nome").takeIf { it.isNotBlank() }, id)

            "suonerie_impostate" -> sveglie.elenco(id)

            "fotografa_persona" -> inquadraEScatta(id)

            "apri_cassetto" -> apriCassetto(argomenti.optInt("numero", 0), id)

            "chiudi_cassetto" -> {
                val numero = argomenti.optInt("numero", 0)
                cassettiera.chiudi(numero) { risposta ->
                    principale.post {
                        comandatiAperti.remove(numero)
                        aggiornaGuardiaCassetti()
                        segnalaCassetto(numero, aperto = false, perche = "chiuso dalla piattaforma")
                        riferisciEsito(id, Esito.SUCCESS, risposta)
                    }
                }
            }

            "play_media" -> {
                val quale = argomenti.optString("nome").takeIf { it.isNotBlank() }
                if (quale == null) riferisciEsito(id, Esito.FAILED, "play_media senza nome")
                else riproduciContenuto(quale, id)
            }

            "stop_media" -> {
                val cera = chiudiLaScena("fermato dalla piattaforma")
                riferisciEsito(
                    id, Esito.SUCCESS,
                    if (cera) "riproduzione interrotta" else "non c'era niente da fermare",
                )
            }

            "stop" -> {
                mostra(Stato.PAROLA, "Mi fermo")
                esecutore.stop(id)
            }

            else -> {
                annota("  ✗ azione non implementata sul robot: $nome")
                mostra(Stato.GUASTO, "Non so ancora come farlo")
                voce.di("Non so ancora come farlo.")
                riferisciEsito(id, Esito.FAILED, "azione non implementata sul robot: $nome")
            }
        }
    }

    /**
     * Manda alla piattaforma la mappa costruita dal robot.
     *
     * **Quello che viaggia è il sistema di riferimento, non un disegno.**
     * Misurato il 16 ottobre sul robot dell'istituto: della griglia solo il
     * 2,7% delle celle è un ostacolo confermato — il contorno che si vede è
     * quasi tutto il limite dell'esplorazione, non un muro. La parte preziosa
     * sono scala, origine e punti con nome, perché **i nomi dei punti
     * combaciano esattamente con le destinazioni di navigazione**: chi riceve
     * può trasformare un punto della pianta in un comando senza tradurre
     * niente.
     *
     * **Il permesso si controlla prima, e il suo mancare si dichiara.** Senza
     * `MAP` la chiamata non fallisce: torna vuota. E vuoto per mancanza di
     * permesso è indistinguibile da vuoto per mancanza di mappa — è il difetto
     * che ha fatto sbagliare la prima misura.
     */
    private fun mandaLaMappa(azioneId: String) {
        if (!PermessiTemi.mappaConcessa()) {
            annota("  ✗ manca il permesso mappa: va concesso sullo schermo del robot")
            riferisciEsito(azioneId, Esito.FAILED,
                "manca il permesso MAP di temi: si concede dalla configurazione")
            return
        }

        val mappa = runCatching { robot.getMapData() }.getOrElse { errore ->
            riferisciEsito(azioneId, Esito.FAILED, "mappa non leggibile: ${errore.message}")
            return
        }
        val info = mappa?.mapInfo
        val immagine = mappa?.mapImage
        val celle = runCatching { immagine?.data }.getOrNull()
        if (info == null || immagine == null || celle == null || immagine.rows <= 0) {
            annota("  ✗ il robot non ha una mappa utilizzabile")
            riferisciEsito(azioneId, Esito.FAILED, "nessuna mappa: griglia o scala assenti")
            return
        }

        // Una cella per byte. `-1` significa *ignoto* e non ha un byte senza
        // segno: diventa 255, e la convenzione viaggia insieme ai dati invece
        // di restare un sottinteso fra due programmi.
        val attese = immagine.cols * immagine.rows
        if (celle.size < attese) {
            riferisciEsito(azioneId, Esito.FAILED,
                "griglia incoerente: ${celle.size} celle su $attese")
            return
        }
        val byte = ByteArray(attese) { i ->
            val v = celle[i]
            (if (v < 0) 255 else v.coerceAtMost(255)).toByte()
        }

        val punti = org.json.JSONArray()
        mappa.locations.orEmpty().forEach { strato ->
            val posa = strato.layerPoses?.firstOrNull() ?: return@forEach
            punti.put(JSONObject()
                .put("nome", strato.layerId ?: "")
                .put("x", posa.x.toDouble())
                .put("y", posa.y.toDouble())
                .put("theta", posa.theta.toDouble()))
        }

        // **I muri virtuali sono dati, non decorazione.** Sono i confini che
        // qualcuno ha disegnato a mano e che il robot non attraversa: senza, una
        // pianta non sa spiegare perché non va da qualche parte. Ogni muro è una
        // spezzata, cioè un elenco di punti.
        val muri = org.json.JSONArray()
        mappa.virtualWalls.orEmpty().forEach { strato ->
            val punti2 = org.json.JSONArray()
            strato.layerPoses.orEmpty().forEach { posa ->
                punti2.put(JSONObject().put("x", posa.x.toDouble()).put("y", posa.y.toDouble()))
            }
            if (punti2.length() >= 2) muri.put(punti2)
        }

        val corpo = JSONObject()
            .put("muri", muri)
            .put("map_id", mappa.mapId ?: "")
            .put("nome", mappa.mapName ?: "")
            .put("piano", runCatching { robot.getCurrentFloor()?.name }.getOrNull() ?: "")
            .put("larghezza", immagine.cols)
            .put("altezza", immagine.rows)
            .put("risoluzione", info.resolution.toDouble())
            .put("origine_x", info.originX.toDouble())
            .put("origine_y", info.originY.toDouble())
            .put("codifica", "255=ignoto, 0=libero, 70=dintorni, 100=occupato")
            .put("griglia", android.util.Base64.encodeToString(byte, android.util.Base64.NO_WRAP))
            .put("punti", punti)

        annota("  mappa ${immagine.cols}×${immagine.rows} a ${info.resolution} m, "
            + "${punti.length()} punti, ${muri.length()} muri virtuali — invio")

        piattaforma.inviaMappa(
            mappa = corpo,
            onEsito = { esito ->
                annota("  ← mappa: $esito")
                collegata(true)
                riferisciEsito(azioneId, Esito.SUCCESS,
                    "mappa inviata: ${immagine.cols}×${immagine.rows} celle, "
                        + "${punti.length()} punti con nome")
            },
            onErrore = { errore ->
                annota("  ✗ invio mappa fallito: $errore")
                riferisciEsito(azioneId, Esito.FAILED, "invio fallito: $errore")
            },
        )
    }

    /**
     * Scatta e invia. Due passi che possono fallire per ragioni diverse, e la
     * differenza conta: la telecamera occupata da una videochiamata non è la
     * stessa cosa della piattaforma irraggiungibile, e chi ascolta ha diritto
     * di sapere quale delle due è successa.
     */
    private fun scattaFoto(azioneId: String) {
        mostra(Stato.PAROLA, "Sto guardando…")

        // Sul thread principale per forza: i callback di `Camera` tornano sul
        // Looper del thread che ha chiamato `open()`, e il thread di rete da
        // cui arriva l'azione non ne ha uno. Aperta di là, la foto non tornerebbe mai.
        principale.post { fotocamera.scatta(
            indice = Fotocamera.POSTERIORE,
            onScatto = { jpeg, larghezza, altezza ->
                piattaforma.inviaImmagine(
                    jpeg = jpeg,
                    larghezza = larghezza,
                    altezza = altezza,
                    azioneId = azioneId,
                    onEsito = { idImmagine ->
                        annota("  foto inviata: immagine #$idImmagine")
                        collegata(true)
                        voce.di("Fatto.")
                        riferisciEsito(azioneId, Esito.SUCCESS, "immagine $idImmagine inviata")
                    },
                    onErrore = { errore ->
                        annota("  ✗ invio foto fallito: $errore")
                        voce.di("Ho scattato ma non riesco a inviarla.")
                        riferisciEsito(azioneId, Esito.FAILED, "invio fallito: $errore")
                    },
                )
            },
            onErrore = { errore ->
                annota("  ✗ scatto fallito: $errore")
                mostra(Stato.GUASTO, "Non riesco a scattare")
                voce.di("Non riesco a usare la telecamera in questo momento.")
                riferisciEsito(azioneId, Esito.FAILED, "scatto fallito: $errore")
            },
        ) }
    }

    /**
     * `risposta` c'è solo per `ask`, ed è la prima volta che un esito porta con
     * sé un dato invece del solo riuscito/fallito. Sta in un campo suo e non
     * dentro `dettaglio` perché `dettaglio` è una riga per gli umani: la
     * piattaforma deve poter usare la risposta senza doverla estrarre da una
     * frase.
     */
    private fun riferisciEsito(
        azioneId: String,
        esito: Esito,
        dettaglio: String,
        risposta: String? = null,
    ) {
        annota("  → esito $azioneId: ${esito.name.lowercase()}")
        attesaFraPoco()

        piattaforma.riferisciEsito(
            azioneId = azioneId,
            stato = esito.name.lowercase(),
            dettaglio = dettaglio,
            risposta = risposta,
            onRisposta = { risposta ->
                collegata(true)
                risposta.say?.let {
                    annota("  ← \"$it\""); mostra(Stato.PAROLA, it); stoParlando(); voce.di(it)
                }
                risposta.azione?.let { esegui(it) }
                if (risposta.endTurn && risposta.azione == null) piattaforma.nuovaSessione()
            },
            onErrore = { errore -> annota("  ✗ esito non riferito: $errore"); collegata(false) },
        )
    }

    // ── stato ───────────────────────────────────────────────────────────────

    /**
     * Lo stato a riposo non è sempre lo stesso: mentre il robot segue qualcuno,
     * "a riposo" significa che **sta seguendo**. Mostrare "Dimmi pure" con il
     * robot che ti cammina dietro sarebbe l'ennesima schermata che racconta una
     * cosa diversa da quella che sta succedendo.
     */
    private var inSeguimento = false

    private fun attesa() {
        if (inSeguimento) {
            mostra(Stato.MOVIMENTO, "Ti seguo", "Di' « fermati » per smettere")
            return
        }
        // Il suggerimento dice solo ciò che è davvero acceso: promettere un
        // modo che è stato disattivato sarebbe l'ennesima schermata che
        // racconta una cosa diversa da come stanno le cose.
        val modi = listOfNotNull(
            if (impostazioni.ascoltoConWakeWord) "di' « Ehi temi »" else null,
            if (impostazioni.ascoltoConTocco) "tocca lo schermo" else null,
        )
        mostra(
            Stato.ATTESA,
            "Ciao. Dimmi pure.",
            modi.joinToString(", ").replaceFirstChar { it.uppercase() }.ifEmpty { null },
        )
    }

    private val principale by lazy { android.os.Handler(mainLooper) }
    private val ritornoInAttesa = Runnable {
        // Se ci si arriva dopo una wake word senza frase, temi è ancora in
        // ascolto: va chiusa anche quella conversazione, non solo la schermata.
        voce.terminaConversazione()
        attesa()
    }

    /**
     * Riporta la schermata a riposo dopo un po'.
     *
     * Due usi con tempi diversi: qualche secondo perché l'ultima frase resti
     * leggibile, e un'attesa più lunga dopo la wake word per il caso in cui non
     * arrivi nessuna frase.
     */
    private fun attesaFraPoco(ritardo: Long = PAUSA_LETTURA_MS) {
        principale.removeCallbacks(ritornoInAttesa)
        principale.postDelayed(ritornoInAttesa, ritardo)
    }

    /**
     * Il robot sta parlando: qualunque ritorno a riposo programmato va tolto.
     *
     * È la seconda metà della correzione. Non basta ripartire quando ha finito:
     * se un timer da sei secondi è già in coda mentre comincia una risposta
     * lunga, scatta a metà frase e la tronca — che era esattamente il difetto.
     */
    private fun stoParlando() = principale.removeCallbacks(ritornoInAttesa)

    /**
     * Riproduce un contenuto chiamato per nome.
     *
     * Due passi che falliscono per ragioni diverse — la piattaforma non
     * conosce quel nome, oppure il file non si apre — e la differenza conta
     * per chi ha chiesto: «non ce l'ho» e «non riesco a farlo partire» sono
     * risposte opposte.
     *
     * Se l'app non è in primo piano **non si rinuncia**: la si porta davanti.
     * Un contenuto ordinato da un piano delle nove di mattina non può
     * dipendere da chi ha toccato lo schermo per ultimo.
     */
    private fun riproduciContenuto(nome: String, azioneId: String?) {
        piattaforma.risolviContenuto(
            nome,
            onTrovato = { contenuto -> principale.post { mettiInScena(contenuto, azioneId, 0) } },
            onErrore = { motivo ->
                principale.post {
                    annota("  ✗ contenuto «$nome»: $motivo")
                    voce.di("Non ho niente che si chiami $nome.")
                    azioneId?.let { riferisciEsito(it, Esito.FAILED, "contenuto: $motivo") }
                }
            },
        )
    }

    /**
     * Mette in scena il contenuto, aspettando che una finestra ci sia.
     *
     * Quando il robot sta fermo in carica, davanti c'è la standby di temi e la
     * nostra activity è ferma: nessuna superficie su cui disegnare. Si chiede
     * di tornare davanti e si riprova, perché un video delle nove di mattina
     * **non può dipendere da chi ha toccato lo schermo per ultimo**.
     *
     * Ma si riprova per poco: se dopo qualche secondo la finestra ancora non
     * c'è, l'azione fallisce e lo dice. Riprovare all'infinito produrrebbe un
     * video che parte da solo mezz'ora dopo, quando in salotto è cambiato
     * tutto.
     */
    private fun mettiInScena(contenuto: Contenuto, azioneId: String?, tentativo: Int) {
        val vista = osservatore
        if (vista == null) {
            if (tentativo >= TENTATIVI_PER_LA_SCENA) {
                annota("  ✗ nessuna schermata su cui riprodurre")
                azioneId?.let { riferisciEsito(it, Esito.FAILED, "schermo non disponibile") }
                return
            }
            if (tentativo == 0) {
                annota("  porto l'app in primo piano")
                startActivity(
                    Intent(this, MainActivity::class.java).addFlags(
                        Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT
                    )
                )
            }
            principale.postDelayed(
                { mettiInScena(contenuto, azioneId, tentativo + 1) },
                ATTESA_PER_LA_SCENA_MS,
            )
            return
        }

        // Il volto e la riga di testo restano quello che sono: per l'audio è
        // tutto ciò che si vede, e per il video è quello che si ritrova sotto
        // quando finisce.
        mostra(Stato.PAROLA, contenuto.nome)
        // Il passo si registra come «in attesa» **prima** di far partire la
        // riproduzione: se `riproduci` fallisce subito, `onErrore` deve trovare
        // qualcosa da annullare. Al contrario, l'errore riferirebbe il
        // fallimento e la riga sotto rimetterebbe il passo in attesa di una
        // fine che non arriverà mai — due esiti per la stessa azione.
        mediaInAttesa = azioneId
        vista.riproduci(
            contenuto,
            piattaforma.intestazioniPer(contenuto),
            onErrore = { motivo ->
                annota("  ✗ $motivo")
                mediaInAttesa = null
                principale.removeCallbacks(mediaTroppoLungo)
                voce.di("Non riesco a far partire ${contenuto.nome}.")
                azioneId?.let { riferisciEsito(it, Esito.FAILED, motivo) }
            },
        )
        annota("  ▶ ${contenuto.tipo}: ${contenuto.nome}")

        // **Un flusso continuo riesce quando parte.**
        //
        // Una radio non finisce: aspettarne la fine vuol dire aspettare per
        // sempre, e il codice qui sotto — scritto per i video — dopo otto
        // minuti dichiarava fallimento e **spegneva**. Una radio moriva ogni
        // otto minuti senza che nessuno l'avesse chiesta spenta.
        //
        // La correzione non è allungare l'attesa: è riconoscere che questa è
        // un'altra cosa. `play_media` su una radio è come accendere una
        // lampada — riesce nell'istante in cui la luce c'è, e si spegne
        // quando qualcuno dice `stop_media`. Il passo di piano che l'ha
        // chiesta può andare avanti: la radio resta accesa dietro di lui,
        // esattamente come ci si aspetta da uno stato e non da un'azione.
        if (contenuto.continuo) {
            mediaInAttesa = null
            principale.removeCallbacks(mediaTroppoLungo)
            azioneId?.let { riferisciEsito(it, Esito.SUCCESS, "flusso continuo avviato") }
            return
        }

        // **L'esito arriva quando il contenuto finisce, non quando parte.**
        //
        // Prima si riferiva subito, e la ragione scritta qui era che «un video
        // di quattro minuti terrebbe in sospeso un piano, e la piattaforma lo
        // darebbe per scaduto molto prima». Era vera quando è stata scritta ed
        // è falsa adesso: la piattaforma dimentica un piano dopo dieci minuti
        // **senza progressi**, non dieci minuti in tutto, e quattro ci stanno.
        //
        // La differenza si è vista alla prima visita guidata vera: il robot ha
        // fatto partire il video in cucina e ha chiesto «vuoi informazioni?»
        // nello stesso secondo, parlando sopra al filmato che aveva appena
        // avviato. Una tappa con un contenuto deve durare quanto il contenuto,
        // come `apri_cassetto` dura quanto la persona.
        if (mediaInAttesa != null) {
            principale.removeCallbacks(mediaTroppoLungo)
            principale.postDelayed(mediaTroppoLungo, MASSIMO_PER_UN_CONTENUTO_MS)
        }
    }

    /** L'azione `play_media` che sta aspettando la fine della riproduzione. */
    private var mediaInAttesa: String? = null

    /**
     * I `say` di un piano che aspettano la propria frase: id del TTS → id
     * dell'azione.
     *
     * Una mappa e non una variabile sola perché le frasi si accodano, e due
     * passi consecutivi possono essere in attesa insieme.
     */
    private val fraseInAttesa = mutableMapOf<java.util.UUID, String>()

    /**
     * Cosa fare **quando una certa frase è stata davvero pronunciata**.
     *
     * Serve all'unica cosa che non si può fare mentre il robot parla: togliere
     * la corrente. «Ti saluto, buonanotte» seguito da uno spegnimento immediato
     * è un robot che si tronca a metà saluto — lo stesso difetto già pagato con
     * i `say` dei piani, in una versione senza rimedio, perché dopo non c'è
     * nessun secondo tentativo.
     */
    private val dopoLaFrase = mutableMapOf<java.util.UUID, () -> Unit>()

    /**
     * La rete di sicurezza: un contenuto che non finisce mai.
     *
     * Un flusso che si pianta non manda nessun «finito», e senza questo il
     * piano resterebbe fermo lì fino a farsi dimenticare dalla piattaforma —
     * dieci minuti in cui non succede niente e nessuno dice perché. Il limite
     * sta **sotto** quella scadenza di proposito: meglio un passo che fallisce
     * dicendolo che una sessione che sparisce in silenzio.
     */
    private val mediaTroppoLungo = Runnable {
        val id = mediaInAttesa ?: return@Runnable
        mediaInAttesa = null
        annota("  ✗ il contenuto non è finito entro " +
               "${MASSIMO_PER_UN_CONTENUTO_MS / 60000} minuti")
        osservatore?.fermaContenuto()
        riferisciEsito(id, Esito.FAILED, "il contenuto non è finito in tempo")
    }

    /**
     * Toglie di scena il contenuto **e lo dice**. Vero se c'era qualcosa.
     *
     * L'evento parte da qui e non dalla [ui.Scena] perché la scena, quando la
     * si chiude da fuori, non ha nessuna notizia da dare: chi l'ha chiusa sa
     * già di averlo fatto. Ma la piattaforma no — e per lei «il video è
     * finito» e «qualcuno l'ha spento» sono la stessa cosa che conta: lo
     * schermo è di nuovo libero.
     */
    private fun chiudiLaScena(perché: String): Boolean {
        val cera = osservatore?.fermaContenuto() ?: false
        if (cera) contenutoFinito(perché) else annota("  non c'era niente in scena")
        return cera
    }

    /**
     * L'activity riferisce che il contenuto è arrivato in fondo.
     *
     * Diventa un evento invece di un esito: l'azione era già conclusa quando
     * la riproduzione è **cominciata**, e riaprirla adesso vorrebbe dire due
     * risposte per la stessa richiesta. Come evento invece serve — a una
     * regola, e a chi guarda il registro e vuole sapere quanto è durato.
     */
    fun contenutoFinito(perché: String) {
        annota("  ■ $perché")
        piattaforma.segnalaEvento(
            "media_finito", JSONObject().put("motivo", perché)
        )

        // Se un passo del piano stava aspettando questo contenuto, adesso è
        // concluso. **Anche se l'ha fermato una persona**, e non è una
        // sfumatura: chi durante una visita dice «basta» al video vuole saltare
        // il filmato, non annullare la visita. Riferirlo come fallimento
        // farebbe finire il giro e ricominciare da capo — cioè punirebbe chi ha
        // chiesto di andare avanti.
        val id = mediaInAttesa
        mediaInAttesa = null
        principale.removeCallbacks(mediaTroppoLungo)
        if (id != null) {
            riferisciEsito(id, Esito.SUCCESS, perché)
            return
        }
        attesa()
    }

    /**
     * Apre un cassetto: codice, apertura, attesa che la persona finisca, chiusura.
     *
     * **È una transazione umana, non un comando.** L'apertura da sola non
     * esiste: fra il `O1` e il `C1` c'è qualcuno che carica dei farmaci, e i
     * due pezzi vanno insieme o il cassetto resta aperto quando il piano
     * finisce. Per questo il passo dura quanto la persona, e non quanto il
     * servo.
     *
     * Il messaggio è **l'ultima frase che il robot ha detto**: nel piano è un
     * `say` che viene prima, e resta sotto il tastierino mentre si compone il
     * codice. Chi arriva a metà, e ha sentito solo la fine, ce l'ha davanti.
     */
    private fun apriCassetto(numero: Int, azioneId: String?) {
        val vista = osservatore
        if (vista == null) {
            annota("  ✗ nessuna schermata per il tastierino")
            azioneId?.let { riferisciEsito(it, Esito.FAILED, "schermo non disponibile") }
            return
        }
        if (numero !in 1..impostazioni.cassettiQuanti) {
            azioneId?.let {
                riferisciEsito(it, Esito.FAILED, "il cassetto $numero non esiste")
            }
            return
        }

        val messaggio = ultimoStato.second.takeIf { ultimoStato.first == Stato.PAROLA }

        vista.chiediCodice(numero, messaggio) { concesso ->
            if (!concesso) {
                annota("  cassetto $numero: codice non dato")
                segnalaCassetto(numero, aperto = false, perche = "codice non dato")
                azioneId?.let {
                    riferisciEsito(it, Esito.FAILED, "codice non inserito o errato")
                }
                return@chiediCodice
            }

            cassettiera.apri(numero) { risposta ->
                principale.post {
                    comandatiAperti.add(numero)
                    aggiornaGuardiaCassetti()
                    annota("  cassetto $numero comandato aperto — $risposta")
                    segnalaCassetto(numero, aperto = true, perche = "aperto col codice")

                    vista.attendiFine(numero, messaggio, SECONDI_PER_FINIRE) { perTempo ->
                        cassettiera.chiudi(numero) { chiusura ->
                            principale.post {
                                comandatiAperti.remove(numero)
                                aggiornaGuardiaCassetti()
                                val perche = if (perTempo) "chiuso: la persona ha finito"
                                    else "chiuso da solo: nessuno ha risposto in tempo"
                                annota("  $perche")
                                segnalaCassetto(numero, aperto = false, perche = perche)
                                azioneId?.let { riferisciEsito(it, Esito.SUCCESS, perche) }
                                Log.d(TAG_REGISTRO, chiusura)
                            }
                        }
                    }
                }
            }
        }
    }

    /**
     * Aspetta che qualcuno si presenti davanti al robot.
     *
     * **È l'unico passo che può durare minuti, ed è per questo che ha un
     * limite.** Un'attesa senza fondo tiene occupata la sessione del piano
     * sulla piattaforma, e finché quella è occupata nient'altro parte: l'abbiamo
     * già pagato una volta, con dieci minuti di battiti vuoti in cui premere
     * «esegui subito» non faceva niente e il registro taceva.
     *
     * Scaduto il tempo **non fallisce**: riferisce `nessuno`, che è un verdetto
     * come gli altri. Un piano `sempre:` a quel punto finisce il giro e
     * ricomincia — il robot torna al suo posto e si rimette in attesa — invece
     * di morire perché non è passato nessuno.
     *
     * Il rilevamento si accende da sé se è spento: chiedere di aspettare una
     * persona a occhi chiusi non vuol dire niente, e pretendere che chi scrive
     * il piano si ricordi di `start_detection` è il tipo di regola che si
     * dimentica una volta e non si capisce mai più perché il piano non parte.
     */
    private fun attendiPersona(secondi: Int, azioneId: String?) {
        val limite = if (secondi > 0) secondi else SECONDI_ATTESA_PREDEFINITI
        if (!presenza.accesa && !presenza.accendi()) {
            annota("  ✗ non posso aspettare nessuno: rilevamento non disponibile")
            azioneId?.let { riferisciEsito(it, Esito.FAILED, "rilevamento non disponibile") }
            return
        }

        mostra(Stato.ATTESA, "Aspetto qualcuno")
        annota("  aspetto una persona, al massimo $limite s")

        val scadenza = SystemClock.elapsedRealtime() + limite * 1000L
        // Un controllo al secondo, non un ascoltatore: la presenza è già una
        // variabile che qualcun altro aggiorna, e appendersi un secondo
        // ascoltatore vorrebbe dire due strade per la stessa verità.
        val guarda = object : Runnable {
            override fun run() {
                if (attesaInCorso !== this) return          // un altro passo l'ha sostituita
                if (presenza.qualcunoDavanti) {
                    attesaInCorso = null
                    annota("  è arrivato qualcuno")
                    azioneId?.let { riferisciEsito(it, Esito.SUCCESS, "qualcuno", "qualcuno") }
                    return
                }
                if (SystemClock.elapsedRealtime() >= scadenza) {
                    attesaInCorso = null
                    annota("  non è arrivato nessuno in $limite s")
                    azioneId?.let { riferisciEsito(it, Esito.SUCCESS, "nessuno", "nessuno") }
                    return
                }
                principale.postDelayed(this, 1000L)
            }
        }
        attesaInCorso = guarda
        principale.post(guarda)
    }

    /** L'attesa in corso, se c'è: serve a poterla annullare. */
    private var attesaInCorso: Runnable? = null

    /**
     * Punta la telecamera sulla faccia di chi ha davanti.
     *
     * **Non gira il robot, e la rotazione non è compito nostro.**
     *
     * Il launcher di temi si gira da sé verso chi dice «ehi temi», e lo fa
     * bene: misurato il 10 settembre, con la direzione `247` si è girato
     * esattamente sulla persona. Le prime due versioni di questa capacità
     * ruotavano *in più*, e tutte e due portavano il robot via da chi aveva
     * parlato.
     *
     * Sembrava intermittente — «certe volte si gira, certe no» — e la causa
     * non è un meccanismo che si spegne: **è un dato che manca**. La direzione
     * della wake word vale `555` in circa metà delle chiamate, che è come
     * questo launcher dice «non so da dove viene la voce», e verso una
     * direzione sconosciuta non si gira nessuno. Con un valore valido si gira
     * sempre; con `0` non si gira perché la persona è già davanti.
     *
     * ⚠️ **Tre segnali provati, due morti.** Vale la pena averlo scritto, o si
     * ricomincia da capo la prossima volta:
     *
     * | segnale | stato su questo launcher |
     * |---|---|
     * | `DetectionData.angle` | sempre `0`, mentre `distance` è vera |
     * | `getPosition().yaw` | costante `0.0` anche mentre il robot ruota |
     * | direzione della wake word | valida circa metà delle volte |
     *
     * I primi due sono la stessa trappola: un campo che restituisce sempre lo
     * stesso valore, indistinguibile da una misura legittima finché non si
     * guardano i valori grezzi accanto al fenomeno.
     *
     * Quello che il launcher **non** fa è alzare la testa, e senza quella la
     * fotografia è una panoramica della stanza con una persona tagliata: la
     * telecamera sta a circa un metro da terra e guarda l'orizzonte.
     *
     * L'inclinazione si calcola dalla **distanza**, che è l'unico dato che
     * questo launcher riporta davvero — `DetectionData.angle` è sempre zero,
     * `distance` no. Metà del dato è buona, e conviene usare quella metà invece
     * di fidarsi dell'insieme. Non la può indovinare il modello al posto
     * nostro: la distanza non ce l'ha.
     *
     * **Alza la testa e scatta, in un passo solo.** Era una capacità a sé e si
     * chiamava `guardami`: due promesse sbagliate in un nome — girarsi, che
     * non fa e non deve fare, e lasciare a chi parla il compito di ricordarsi
     * due passi per una cosa sola. Chi vuole la fotografia di una persona
     * vuole la fotografia di una persona.
     *
     * `capture_image` resta com'è, e non è un doppione: fotografa una stanza o
     * un pavimento, dove alzare la testa all'altezza di un viso sarebbe
     * esattamente l'inquadratura sbagliata.
     */
    private fun inquadraEScatta(azioneId: String?) {
        if (!presenza.accesa && !presenza.accendi()) {
            azioneId?.let { riferisciEsito(it, Esito.FAILED, "rilevamento non disponibile") }
            return
        }

        mostra(Stato.MOVIMENTO, "Ti guardo")
        val scadenza = SystemClock.elapsedRealtime() + ATTESA_PER_GUARDARE_MS
        val cerca = object : Runnable {
            override fun run() {
                if (attesaInCorso !== this) return
                val visto = presenza.ultima
                if (visto != null && visto.vecchiaDi() <= FRESCHEZZA_DISTANZA_MS) {
                    attesaInCorso = null
                    alzaLaTestaVerso(visto.distanza, azioneId)
                    return
                }
                if (SystemClock.elapsedRealtime() >= scadenza) {
                    attesaInCorso = null
                    // **Si alza la testa lo stesso, e si dice che è a occhio.**
                    // Diverso da inventare un fatto: non sapere quanto è
                    // lontana una persona non impedisce di guardare all'altezza
                    // giusta per una persona qualsiasi, e la fotografia con la
                    // testa dritta è comunque sbagliata.
                    annota("  non ti misuro: alzo la testa a occhio")
                    alzaLaTestaVerso(DISTANZA_TIPICA_M, azioneId)
                    return
                }
                principale.postDelayed(this, 200L)
            }
        }
        attesaInCorso = cerca
        principale.post(cerca)
    }

    /**
     * Da quanto è lontana una persona a quanto va alzata la testa.
     *
     * Trigonometria, non una tabella: la telecamera sta a [ALTEZZA_TELECAMERA_M]
     * e la faccia di chi è in piedi a [ALTEZZA_VISO_M], quindi l'angolo è
     * l'arcotangente del dislivello sulla distanza. Da vicino serve alzarla
     * molto, da lontano quasi niente — che è precisamente quello che una
     * tabella di due valori non saprebbe fare.
     */
    private fun alzaLaTestaVerso(distanza: Double, azioneId: String?) {
        val dislivello = ALTEZZA_VISO_M - ALTEZZA_TELECAMERA_M
        val gradi = Math.toDegrees(atan2(dislivello, max(distanza, 0.3))).roundToInt()
        annota("  a ${"%.1f".format(distanza)}m: testa a ${gradi}°")
        // La testa si muove **senza riferire l'esito**: l'azione non è finita,
        // è appena cominciata. Quello che il piano — o chi ha parlato — sta
        // aspettando è la fotografia.
        esecutore.inclinaTesta(gradi)

        // Un istante perché il servo arrivi: scattare mentre la testa è in
        // movimento darebbe un'inquadratura a metà strada, cioè proprio
        // l'inquadratura sbagliata che si voleva correggere.
        principale.postDelayed(
            { azioneId?.let { scattaFoto(it) } },
            ATTESA_MOVIMENTO_TESTA_MS,
        )
    }

    /**
     * Non fa niente per qualche secondo, e poi va avanti.
     *
     * Sembra il passo più inutile del catalogo ed è quello che rende
     * guardabile una visita guidata: fra «questo è il soggiorno» e la partenza
     * verso la stanza dopo ci vuole il tempo di guardarsi intorno, e fra due
     * frasi il tempo di capire la prima. Senza, il robot fa le cose giuste una
     * attaccata all'altra e sembra che scappi.
     *
     * **Lo schermo non si tocca.** Una pausa dopo una frase deve lasciare quella
     * frase lì: se rimettesse il volto a riposo cancellerebbe proprio la cosa
     * che si voleva dare il tempo di leggere.
     */
    private fun pausa(secondi: Int, azioneId: String?) {
        val quanto = secondi.coerceIn(1, SECONDI_MASSIMI_DI_PAUSA)
        if (secondi != quanto) {
            annota("  pausa di $secondi s riportata a $quanto")
        }
        annota("  pausa di $quanto s")
        val questa = object : Runnable {
            override fun run() {
                if (attesaInCorso !== this) return   // annullata, o sostituita
                attesaInCorso = null
                azioneId?.let { riferisciEsito(it, Esito.SUCCESS, "pausa di $quanto s") }
            }
        }
        // La stessa variabile di `attendi_persona`, di proposito: sono due modi
        // di stare fermi ad aspettare, e «fermati» deve poterli annullare
        // entrambi senza doversi ricordare quale dei due era in corso.
        attesaInCorso = questa
        principale.postDelayed(questa, quanto * 1000L)
    }

    /**
     * Il robot non cammina con un cassetto comandato aperto.
     *
     * Si impiglia negli stipiti e le medicine cadono. La guardia sta in
     * [RobotExecutor], che è «l'unico punto del programma che muove il robot»:
     * metterla altrove vorrebbe dire una seconda porta senza lucchetto.
     */
    private fun aggiornaGuardiaCassetti() {
        esecutore.cassettiAperti = comandatiAperti.toSortedSet().toList()
    }

    private fun segnalaCassetto(numero: Int, aperto: Boolean, perche: String) {
        piattaforma.segnalaEvento(
            if (aperto) "cassetto_comandato_aperto" else "cassetto_chiuso",
            JSONObject().put("cassetto", numero).put("motivo", perche),
        )
    }

    private fun mostra(stato: Stato, testo: String, dettaglio: String? = null) {
        // Qualcosa sta succedendo: il ritorno a riposo programmato non serve più.
        if (stato != Stato.ATTESA) principale.removeCallbacks(ritornoInAttesa)
        ultimoStato = Triple(stato, testo, dettaglio)
        osservatore?.stato(stato, testo, dettaglio)
    }

    /**
     * Il battito: chiede ogni tanto alla piattaforma se c'è.
     *
     * Senza, il ricollegamento avveniva **solo parlando**. Tecnicamente il
     * sistema si riprendeva da sé — ogni chiamata è indipendente — ma la
     * schermata continuava a dire "non collegato" finché qualcuno non provava
     * a parlare, e la persona davanti al robot non aveva modo di sapere se era
     * tornato a funzionare se non tentando. È successo davvero, con il Mac che
     * si era addormentato.
     *
     * Serve anche a un'altra cosa: se la piattaforma è ripartita da zero, il
     * manifest se n'è andato con lei. Al primo battito riuscito il robot lo
     * rimanda, senza che nessuno debba accorgersene.
     */
    /**
     * In quale stanza si trova il robot, o `null` se **nessuno lo sa**.
     *
     * Tre fonti, in ordine di attendibilità decrescente, e un caso in cui la
     * risposta giusta è tacere.
     *
     * 1. **In viaggio → non lo sa.** Un robot fra due stanze non è in nessuna
     *    stanza. Sembra ovvio e non lo era: la versione precedente, appena il
     *    ricordo si azzerava, ripiegava sulla misura — proprio nel momento in
     *    cui la misura è sbagliata.
     * 2. **L'arrivo è un fatto.** `onGoToLocationStatusChanged(COMPLETE)` porta
     *    il nome della stanza dal robot stesso.
     * 3. **Se si è già mosso in questa sessione → non lo sa.** Dopo un viaggio
     *    interrotto a metà, né il ricordo né la misura sanno rispondere: il
     *    ricordo è stato azzerato alla partenza, e `getPosition()` resta
     *    incollato alla destinazione.
     * 4. **Solo se non si è mai mosso, misura.** È il caso dell'app appena
     *    riavviata con il robot fermo alla base — l'unico in cui la lettura
     *    sulla mappa è stata verificata (`home base a 0,2m`), e l'unico in cui
     *    serve, perché il ricordo non è ancora nato.
     *
     * Il difetto che ha portato a questa forma: «torna a ricaricarti» alle
     * 21:04:56, la piattaforma informata di essere «in home base» alle
     * 21:05:07, **arrivo vero alle 21:06:27**. Alla domanda «dove sei adesso»
     * il robot ha risposto con la stanza in cui sarebbe arrivato un minuto e
     * venti dopo.
     */
    /**
     * Dice alla piattaforma dove si trova, **nell'istante in cui cambia**.
     *
     * Non passa dal battito, di proposito. Il battito ricalcolava la posizione
     * ogni venti secondi e la faceva oscillare fra una stanza e «sconosciuta»
     * a robot immobile; qui il valore viene scritto in quattro momenti soli e
     * spedito quando succedono.
     */
    private var doveDetto: Dove = Dove.Sconosciuta

    private fun comunicaPosizione(dove: Dove) {
        // **Arrivare è l'unica cosa che al robot riesce visibilmente**, e fino
        // a ora la schermata non lo diceva: restava su «Vado in cucina» finché
        // non tornava a riposo. Il passaggio da «in movimento» a una stanza è
        // il momento esatto in cui è successo, ed è lo stesso da cui la
        // piattaforma lo apprende — una fonte sola, come per tutto il resto.
        if (doveDetto is Dove.InMovimento && dove is Dove.In) {
            mostra(Stato.ARRIVO, "Siamo arrivati in ${dove.stanza}")
        }
        doveDetto = dove

        piattaforma.segnalaEvento(
            "posizione",
            JSONObject().put("stanza", dove.comeTesto() ?: JSONObject.NULL),
        )
    }

    /**
     * All'avvio: **in carica vuol dire alla base.**
     *
     * È l'unica cosa che si sa senza essersi mossi, e non è una deduzione: su
     * temi non ci si ricarica altrove. Acceso in mezzo a una stanza, il robot
     * dice onestamente di non sapere dove si trova finché non lo si manda da
     * qualche parte.
     */
    private fun posizioneAllAvvio() {
        val inCarica = runCatching { robot.batteryData?.isCharging }.getOrNull() == true
        val dove = if (inCarica) Dove.In(BASE) else Dove.Sconosciuta
        annota("posizione all'avvio: ${dove.comeTesto() ?: "sconosciuta"}")
        comunicaPosizione(dove)
    }

    private val battito = object : Runnable {
        override fun run() {
            val batteria = runCatching { robot.batteryData }.getOrNull()
            // Anche all'interfaccia, e **prima** di chiamare la piattaforma: il
            // volto a riposo dipende dalla carica, e non c'è ragione che smetta
            // di saperla quando il server è spento.
            ultimaBatteria = batteria?.level
            ultimaInCarica = batteria?.isCharging == true
            osservatore?.batteria(ultimaBatteria, ultimaInCarica)

            piattaforma.battito(
                occupato = occupato(),
                batteria = batteria?.level,
                inCarica = batteria?.isCharging,
                rilevamentoAcceso = presenza.accesa,
                personaDavanti = presenza.qualcunoDavanti,
                // Il valore già stabilito, ripetuto. **Non ricalcolato**: qui
                // non c'è nessuna lettura della mappa, solo la variabile che
                // `cambiaDove()` aggiorna nei quattro momenti noti.
                dove = doveDetto.comeTesto(),
                onRisposta = { risposta ->
                    collegata(true)
                    inviaManifestSeAccoppiato()
                    // Un compito programmato arriva esattamente come un'azione
                    // decisa da una frase, e da qui in poi il percorso è lo
                    // stesso: eseguire, riferire, ricevere il passo successivo.
                    risposta.azione?.let {
                        annota("Compito programmato dalla piattaforma")
                        esegui(it)
                    }
                },
                onErrore = { collegata(false) },
            )
            principale.postDelayed(this, INTERVALLO_BATTITO_MS)
        }
    }

    /**
     * Vero quando il robot ha già qualcosa per le mani.
     *
     * Lo dichiara e basta: **è la piattaforma a decidere** se consegnargli un
     * compito o rimandarlo al battito dopo. La regola di precedenza sta in un
     * posto solo, dove c'è il contesto per applicarla (§7.3).
     */
    private fun occupato(): Boolean =
        ultimoStato.first != Stato.ATTESA || inSeguimento

    private fun collegata(raggiungibile: Boolean) {
        // Solo i cambi di stato finiscono nel registro: un battito ogni venti
        // secondi riempirebbe la schermata di righe che non dicono niente.
        if (raggiungibile != ultimaCollegata) {
            annota(if (raggiungibile) "Piattaforma raggiungibile" else "Piattaforma non raggiungibile")
        }
        ultimaCollegata = raggiungibile
        osservatore?.collegata(raggiungibile)
    }

    /**
     * `annota` viene chiamata **da più thread**: dal thread principale, dai
     * callback di rete di `PlatformClient`, dai listener dell'SDK. Il registro
     * va quindi protetto, e `osserva()` deve iterarne una copia.
     *
     * Senza, il difetto è quello che ha fatto cadere l'app all'avvio con una
     * `ConcurrentModificationException`: l'interfaccia si agganciava e scorreva
     * le righe mentre il primo battito ne aggiungeva una da un altro thread.
     * Era latente da sempre e si vedeva solo quando i due istanti coincidevano
     * — cioè raramente, e sempre all'avvio, dove è più facile darne la colpa a
     * qualunque cosa si sia toccata per ultima.
     */
    private fun annota(riga: String) {
        // **Anche in Logcat**, non solo sullo schermo del robot.
        //
        // Questo registro è la cronaca di quello che il robot sta facendo, ed
        // era leggibile solo andando davanti al temi e toccando l'intestazione
        // per scoprire il pannello. Per provare una funzione che si innesca
        // *avvicinandosi al robot* — la presenza — vuol dire non poterla
        // guardare mentre la si prova. Da qui si segue con `adb logcat`.
        Log.i(TAG_REGISTRO, riga)
        val completa = "${orario.format(Date())}  $riga"
        synchronized(righe) {
            righe.addLast(completa)
            while (righe.size > RIGHE_CONSERVATE) righe.removeFirst()
        }
        osservatore?.annota(completa)
    }

    // ── servizio in primo piano ─────────────────────────────────────────────

    /**
     * La notifica non serve a nessuno da guardare — sul temi la barra è del
     * launcher — ma è il prezzo che Android chiede per non chiudere il
     * processo quando l'app non è a schermo. È esattamente quello che vogliamo.
     */
    private fun inPrimoPiano() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val gestore = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            gestore.createNotificationChannel(
                NotificationChannel(CANALE, "Assistente", NotificationManager.IMPORTANCE_LOW)
            )
        }

        val notifica = Notification.Builder(this)
            .apply { if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) setChannelId(CANALE) }
            .setContentTitle(getString(R.string.app_name))
            .setContentText("In ascolto")
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .build()

        startForeground(ID_NOTIFICA, notifica)
    }

    companion object {
        private const val CANALE = "domusmind"
        private const val ID_NOTIFICA = 1
        private const val PAUSA_LETTURA_MS = 6_000L

        /** Il nome della base, dalla costante dell'SDK e non scritto a mano. */
        private val BASE = com.robotemi.sdk.constants.SdkConstants.LOCATION_HOME_BASE

        /** Quanto l'ultima frase resta a schermo dopo essere stata detta. */
        private const val PAUSA_DOPO_LA_VOCE_MS = 4_000L

        /**
         * Quanto si resta in ascolto senza sentire niente prima di tornare a
         * riposo. Misurato sul campo: fra wake word e risultato ASR passano
         * circa 3 secondi; dodici lasciano margine a chi parla lentamente
         * senza lasciare la schermata bloccata.
         */
        /**
         * Sotto questo intervallo un «sono pronto» è un riavvio, non
         * un'accensione. Generoso di proposito: Android può prendersi qualche
         * decina di secondi per ricreare un servizio, e un saluto mancato è
         * molto meno fastidioso di uno ripetuto.
         */
        private const val PAUSA_FRA_SALUTI_MS = 120_000L

        /**
         * Ogni quanto chiedere alla piattaforma se è viva.
         *
         * Una GET su rete locale non costa nulla, e venti secondi sono il tempo
         * massimo in cui la schermata può raccontare una cosa non più vera.
         */
        private const val INTERVALLO_BATTITO_MS = 20_000L

        /** Con cui seguire da fuori quello che il robot scrive nel suo registro. */
        private const val TAG_REGISTRO = "DomusMind.Registro"

        private const val TIMEOUT_ASCOLTO_MS = 12_000L
        private const val RIGHE_CONSERVATE = 200

        /**
         * Quanto si aspetta che l'activity torni davanti prima di riprodurre.
         *
         * Misurato sul temi in carica, con la standby del launcher a schermo:
         * dal `startActivity` al `bindService` passano poche centinaia di
         * millisecondi. Dieci tentativi da trecento coprono tre secondi, che
         * bastano con abbondanza e non lasciano un video a partire tardi.
         */
        /**
         * Quanto si aspetta che qualcuno dica «ho finito» prima di richiudere.
         *
         * Due minuti: il tempo di andare a prendere i farmaci in un armadio e
         * tornare. Oltre, il cassetto si richiude — un armadietto di medicine
         * aperto perché l'infermiere è stato chiamato altrove è precisamente
         * il danno che questa funzione doveva evitare.
         */
        private const val SECONDI_PER_FINIRE = 120

        /**
         * Quanto aspetta `attendi_persona` se il piano non lo dice.
         *
         * Cinque minuti, e il numero è vincolato da un'altra parte: la
         * piattaforma dimentica un piano dopo dieci minuti **senza progressi**,
         * e un'attesa più lunga di quelli farebbe sparire la sessione mentre il
         * robot è ancora lì che guarda la porta.
         */
        private const val SECONDI_ATTESA_PREDEFINITI = 300

        /**
         * Il tetto di una `pausa`.
         *
         * Cinque minuti, e sotto i dieci della piattaforma per la stessa
         * ragione di sempre: un passo più lungo della scadenza del piano non
         * sarebbe una pausa, sarebbe un piano dimenticato. Chi vuole aspettare
         * di più non vuole una pausa — vuole `attendi_persona`, o un compito
         * a un'altra ora.
         */
        private const val SECONDI_MASSIMI_DI_PAUSA = 300

        /** Quanto si concede al servo della testa prima di scattare. */
        private const val ATTESA_MOVIMENTO_TESTA_MS = 1_200L

        /** Quanto si aspetta una misura della distanza prima di andare a occhio. */
        private const val ATTESA_PER_GUARDARE_MS = 3_000L
        private const val FRESCHEZZA_DISTANZA_MS = 3_000L

        /**
         * Le due altezze da cui nasce l'inclinazione della testa, in metri.
         *
         * La telecamera del temi sta poco sotto il metro; il viso di una
         * persona in piedi poco sopra il metro e mezzo. Sono medie, e vanno
         * bene: sbagliare di dieci centimetri sposta l'inquadratura di pochi
         * gradi, mentre non alzare la testa affatto taglia la testa alla
         * persona.
         */
        private const val ALTEZZA_TELECAMERA_M = 0.95
        private const val ALTEZZA_VISO_M = 1.55

        /** A quanto si suppone stia una persona, quando non la si misura. */
        private const val DISTANZA_TIPICA_M = 1.5


        /**
         * Oltre quanto un contenuto che non finisce viene dichiarato guasto.
         *
         * Otto minuti, e il numero è legato a un altro: la piattaforma
         * dimentica un piano dopo **dieci** minuti senza progressi. Restare
         * sotto vuol dire che un flusso piantato produce un passo fallito —
         * che si vede nel registro e fa finire il giro — invece di una
         * sessione che sparisce senza che nessuno dica niente.
         */
        /**
         * Quanto si aspetta la fine di un contenuto **che una fine ce l'ha**.
         *
         * Era otto minuti, scelti quando in libreria c'erano video di famiglia.
         * Non è una soglia tecnica: è una scommessa su quanto duri la roba che
         * si riproduce, e la scommessa è cambiata. Un video di ricette — il
         * motivo per cui tutto questo esiste — sta spesso fra i cinque e i
         * quindici minuti, e a otto sarebbe stato spento a metà, proprio
         * mentre uno ha le mani nell'impasto e non può rimetterlo.
         *
         * Mezz'ora, quindi. Non serve essere precisi: questa guardia non misura
         * niente, impedisce solo che un passo di piano resti appeso per sempre
         * se il lettore muore senza dirlo. Per i flussi che non finiscono **non
         * si applica affatto** — quelli non sono lunghi, sono di un'altra
         * specie, e li tratta il ramo `continuo` più sopra.
         */
        private const val MASSIMO_PER_UN_CONTENUTO_MS = 30 * 60 * 1000L

        private const val ATTESA_PER_LA_SCENA_MS = 300L
        private const val TENTATIVI_PER_LA_SCENA = 10

        /**
         * Quanto si concede al congedo prima di spegnere lo stesso.
         *
         * Dieci secondi sono il doppio abbondante di «Va bene. Mi spengo, a
         * presto» — misurato su questo robot: circa 4,4 s per otto parole. Il
         * limite esiste per il caso in cui il TTS non finisca mai, che
         * lascerebbe il robot acceso dopo aver annunciato di spegnersi.
         */
        private const val MASSIMO_PER_IL_CONGEDO_MS = 10_000L

        /**
         * Dopo quanto si controlla se una richiesta di spegnimento o di riposo
         * ha avuto effetto.
         *
         * Nessuna delle due API lo dice: `shutdown()` non torna niente,
         * `startStandBy()` torna un intero non documentato. L'unica verifica
         * possibile è guardare cosa è successo dopo — e scriverlo, perché la
         * prima volta che una di queste due non funziona nessuno deve dover
         * indovinare se l'app ha anche solo provato.
         *
         * **Quarantacinque secondi, e il numero viene da una misura.** Il primo
         * tentativo aveva otto secondi, scelti a occhio, e l'11 settembre lo
         * spegnimento vero è arrivato **poco dopo l'ottavo**: `shutdown()` alle
         * 09:26:25, «sono ancora acceso» alle 09:26:33, corrente via nello
         * stesso istante. La verifica ha dichiarato un guasto in mezzo a una
         * cosa che stava riuscendo.
         *
         * È il difetto tipico di una guardia troppo stretta: non segnala che
         * qualcosa non funziona, segnala che è lenta. Meglio scoprire tardi un
         * rifiuto vero — che è raro — che raccontare un fallimento a ogni
         * spegnimento riuscito.
         */
        /**
         * Come `AlarmManager` ci richiama quando una suoneria scatta.
         *
         * L'azione **deve** esserci: `START_STICKY` fa ripartire il servizio
         * con un intent nullo, e senza un'azione da riconoscere ogni riavvio
         * di sistema sembrerebbe una sveglia che suona.
         */
        const val AZIONE_SUONERIA = "it.agentifisici.temi.SUONERIA"
        const val EXTRA_SUONERIA = "suoneria"

        private const val VERIFICA_SPEGNIMENTO_MS = 45_000L
        private const val VERIFICA_RIPOSO_MS = 3_000L

        fun avvia(context: Context) {
            context.startService(Intent(context, DomusMindService::class.java))
        }
    }
}
