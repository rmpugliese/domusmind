package it.agentifisici.totem.azioni

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.MediaPlayer
import it.agentifisici.totem.R
import org.json.JSONArray
import org.json.JSONObject
import java.util.Calendar
import java.util.Locale

/**
 * I timer e le sveglie del robot.
 *
 * **Perché stanno sul robot e non sulla piattaforma.** La voce ce l'ha lui, e
 * deve suonare anche a rete staccata. Ma la ragione che chiude la questione è
 * la precisione: la piattaforma consegna le azioni sul battito, ogni venti
 * secondi, e un timer da tre minuti che suona fra 3:00 e 3:20 non è un timer,
 * è un suggerimento.
 *
 * C'è anche una ragione di architettura, ed è il motivo per cui questa
 * funzione costa poco: le capacità di un **dispositivo** il modello le chiama
 * già dalla voce, quelle della **piattaforma** no, mai, per la regola scritta
 * in testa a `capacita.py`. Un timer qui funziona a voce il giorno in cui lo
 * si dichiara, senza toccare quella regola.
 *
 * **Un meccanismo solo per timer e sveglie**, perché sono la stessa cosa detta
 * in due modi: un istante futuro e una frase da dire quando arriva. Cambia
 * come lo si calcola — fra N secondi, oppure alle 7:30 — e nient'altro.
 */
class Sveglie(
    private val contesto: Context,
    private val leggiSalvate: () -> String?,
    private val salva: (String) -> Unit,
    private val intentPerScatto: (Int) -> PendingIntent,
    private val log: (String) -> Unit,
    private val onEsito: (String, Esito, String, String?) -> Unit,
    private val onEvento: (String, JSONObject) -> Unit,
    private val annuncia: (String) -> Unit,
) {

    enum class Tipo { TIMER, SVEGLIA }

    data class Suoneria(
        val id: Int,
        val nome: String,
        val quando: Long,
        val tipo: Tipo,
        /**
         * Se vera, quando scatta non sparisce: si riarma a domani.
         *
         * **Si dice, non si deduce.** «Sveglia alle sette» è una volta sola;
         * «alle sette tutti i giorni» è tutti i giorni. Indovinarlo dal tono
         * della frase vorrebbe dire che a volte suona domani e a volte no, e
         * una sveglia su cui devi ricordarti quale delle due hai preso non
         * serve a niente.
         */
        val ogniGiorno: Boolean = false,
    )

    private val allarmi = contesto.getSystemService(Context.ALARM_SERVICE) as AlarmManager
    private val suonerie = mutableListOf<Suoneria>()
    private var lettore: MediaPlayer? = null

    // ── impostare ───────────────────────────────────────────────────────────

    /**
     * «Fra tre minuti».
     *
     * Il limite basso è un secondo e quello alto ventiquattro ore: un timer
     * negativo è un errore di conversione del modello, e vale la pena dirlo
     * invece di farlo suonare subito come se niente fosse.
     */
    fun impostaTimer(secondi: Int, nome: String?, azioneId: String?) {
        if (secondi !in 1..SECONDI_MASSIMI) {
            rispondi(azioneId, Esito.FAILED,
                "durata fuori limite: $secondi s", "Non ho capito quanto deve durare.")
            return
        }
        arma(
            nome = nome?.trim()?.takeIf { it.isNotBlank() } ?: nomeDaDurata(secondi),
            quando = System.currentTimeMillis() + secondi * 1000L,
            tipo = Tipo.TIMER,
            azioneId = azioneId,
        )
    }

    /**
     * «Alle sette e mezza».
     *
     * **Ora e minuti come due interi, non come stringa.** Un modello piccolo
     * scrive «7:30», «07.30» o «le sette e mezza» a seconda del vento; due
     * numeri si validano prima di farci qualcosa.
     *
     * Se quell'ora di oggi è già passata, è **domani**: è l'unica lettura
     * sensata di «mettimi la sveglia alle sette» detto di sera, ed è quello
     * che fa qualunque sveglia.
     */
    fun impostaSveglia(ora: Int, minuti: Int, nome: String?, ogniGiorno: Boolean,
                       azioneId: String?) {
        if (ora !in 0..23 || minuti !in 0..59) {
            rispondi(azioneId, Esito.FAILED,
                "ora non valida: $ora:$minuti", "Quell'ora non esiste.")
            return
        }
        val quando = Calendar.getInstance().apply {
            set(Calendar.HOUR_OF_DAY, ora)
            set(Calendar.MINUTE, minuti)
            set(Calendar.SECOND, 0)
            set(Calendar.MILLISECOND, 0)
            if (timeInMillis <= System.currentTimeMillis()) add(Calendar.DAY_OF_YEAR, 1)
        }.timeInMillis

        arma(
            nome = nome?.trim()?.takeIf { it.isNotBlank() }
                ?: nomeDaOra(ora, minuti, ogniGiorno),
            quando = quando,
            tipo = Tipo.SVEGLIA,
            azioneId = azioneId,
            ogniGiorno = ogniGiorno,
        )
    }

    private fun arma(nome: String, quando: Long, tipo: Tipo, azioneId: String?,
                     ogniGiorno: Boolean = false) {
        // **Uno stesso nome sostituisce, non si affianca.** Due timer chiamati
        // «la pasta» sono due cose che non si possono più distinguere a voce,
        // ed è esattamente quello che serve per annullarne uno.
        val precedente = trovaEsatta(nome)
        if (precedente != null) {
            disarma(precedente)
            log("  sostituisco «$nome»")
        }

        val suoneria = Suoneria(prossimoId(), nome, quando, tipo, ogniGiorno)
        suonerie += suoneria
        programma(suoneria)
        registra()

        val frase = when (tipo) {
            Tipo.TIMER -> "Va bene: $nome."
            Tipo.SVEGLIA -> "Va bene: $nome."
        }
        log("  ⏰ $nome fra ${(quando - System.currentTimeMillis()) / 1000} s")
        rispondi(azioneId, Esito.SUCCESS, "$nome impostato", frase)
    }

    private fun programma(s: Suoneria) {
        val scatto = intentPerScatto(s.id)
        // **`setAlarmClock` e non `setExact`**: è l'unico che il risparmio
        // energetico non rimanda mai, perché è quello che Android riserva alle
        // sveglie vere. Con `targetSdk = 30` non serve nemmeno il permesso che
        // Android 12 ha introdotto, che vale solo per chi punta a 31 o oltre.
        allarmi.setAlarmClock(AlarmManager.AlarmClockInfo(s.quando, scatto), scatto)
    }

    private fun disarma(s: Suoneria) {
        allarmi.cancel(intentPerScatto(s.id))
        suonerie.remove(s)
    }

    // ── annullare ed elencare ───────────────────────────────────────────────

    /**
     * Annulla per nome, e **non indovina mai**.
     *
     * Senza nome: se ce n'è una sola la toglie, se ce ne sono di più le elenca
     * e non tocca niente. Spegnere la sveglia sbagliata è peggio che chiedere.
     */
    fun annulla(nome: String?, azioneId: String?) {
        pulisciScadute()

        if (suonerie.isEmpty()) {
            rispondi(azioneId, Esito.FAILED, "niente da annullare",
                "Non hai niente impostato.")
            return
        }

        val cercato = nome?.trim()?.takeIf { it.isNotBlank() }
        if (cercato == null) {
            if (suonerie.size == 1) {
                val sola = suonerie.first()
                disarma(sola); registra()
                rispondi(azioneId, Esito.SUCCESS, "annullato ${sola.nome}",
                    "Ho annullato ${sola.nome}.")
            } else {
                rispondi(azioneId, Esito.FAILED, "più di una, serve il nome",
                    "Ne hai più di uno: ${elencoParlato()}. Quale annullo?")
            }
            return
        }

        // Prima il nome esatto, poi — e solo se ne trova **una sola** — quello
        // che lo contiene: «annulla la pasta» deve trovare «timer della pasta»,
        // ma se ci sono anche «pasta al forno» non si sceglie a caso.
        val esatta = trovaEsatta(cercato)
        val bersaglio = esatta ?: suonerie.filter {
            normalizza(it.nome).contains(normalizza(cercato))
        }.singleOrNull()

        if (bersaglio == null) {
            rispondi(azioneId, Esito.FAILED, "nessuna corrispondenza per «$cercato»",
                "Non trovo «$cercato». Hai ${elencoParlato()}.")
            return
        }

        disarma(bersaglio); registra()
        rispondi(azioneId, Esito.SUCCESS, "annullato ${bersaglio.nome}",
            "Ho annullato ${bersaglio.nome}.")
    }

    fun elenco(azioneId: String?) {
        pulisciScadute()
        val frase = if (suonerie.isEmpty()) "Non hai niente impostato."
        else "Hai ${elencoParlato()}."
        rispondi(azioneId, Esito.SUCCESS, "${suonerie.size} impostate", frase)
    }

    // ── suonare ─────────────────────────────────────────────────────────────

    /**
     * È scattata: campanella, poi la frase.
     *
     * **Suona e finisce.** Non c'è modo di zittirla perché non serve: dura
     * una decina di secondi e poi tace da sola. Una sveglia che insiste
     * richiederebbe un modo di fermarla, e l'unico che funzionerebbe davvero —
     * aprire il microfono fra un rintocco e l'altro, perché temi ascolta solo
     * dopo la wake word e non si sente mentre strilla — è molto più
     * meccanismo di quanto valga un contaminuti da cucina.
     */
    fun scattata(id: Int) {
        val s = suonerie.firstOrNull { it.id == id }
        if (s == null) {
            log("  ⏰ scatto $id sconosciuto: ignoro")
            return
        }
        // **Ricorrente: non si toglie, si risposta a domani.** E si riarma
        // *prima* di suonare: fra la campanella e la frase passano dieci
        // secondi, e se in mezzo il processo morisse, una sveglia tolta e non
        // ancora rimessa sarebbe una sveglia persa per sempre.
        if (s.ogniGiorno) {
            val domani = s.copy(quando = prossimaOccorrenza(s.quando))
            suonerie[suonerie.indexOf(s)] = domani
            programma(domani)
        } else {
            suonerie.remove(s)
        }
        registra()

        log("  ⏰ suona: ${s.nome}${if (s.ogniGiorno) " (e si riarma)" else ""}")
        onEvento("timer_finito", JSONObject()
            .put("nome", s.nome)
            .put("tipo", s.tipo.name.lowercase(Locale.ITALIAN))
            .put("ogni_giorno", s.ogniGiorno))

        val frase = when (s.tipo) {
            Tipo.TIMER -> "${s.nome.replaceFirstChar { it.uppercase() }}: è ora."
            Tipo.SVEGLIA -> "Sveglia. ${s.nome.replaceFirstChar { it.uppercase() }}."
        }
        suona(RINTOCCHI) { annuncia(frase) }
    }

    /**
     * La campanella, `quante` volte, e poi `poi`.
     *
     * **Sul canale della musica, non su quello della sveglia.** Sembrerebbe il
     * contrario, ma su temi il volume della sveglia è una manopola che nessuno
     * ha mai toccato e può benissimo essere a zero: se è a zero, il robot
     * suona in silenzio e nessuno capisce perché. Sul canale della musica è lo
     * stesso volume con cui il robot parla — **se lo senti parlare, lo senti
     * suonare**, e non c'è un secondo posto dove il suono può sparire.
     */
    private fun suona(quante: Int, poi: () -> Unit) {
        fermaSuono()
        var rimasti = quante

        // `USAGE_MEDIA` è il canale della musica detto come lo dice Android
        // oggi; `SONIFICATION` dice che è un suono con un significato e non
        // un brano, che è quello che serve a chi gestisce il volume.
        val attributi = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_MEDIA)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
            .build()

        val lettore = MediaPlayer.create(
            contesto, R.raw.campanella, attributi, AudioManager.AUDIO_SESSION_ID_GENERATE)
        if (lettore == null) {
            // **La frase si dice lo stesso.** Un timer che non suona *e* non
            // parla è un timer che non è scattato, per chi lo aspettava.
            log("  ✗ campanella non riproducibile: dico solo la frase")
            poi()
            return
        }
        this.lettore = lettore
        lettore.setOnCompletionListener {
            rimasti -= 1
            if (rimasti > 0) {
                it.seekTo(0); it.start()
            } else {
                fermaSuono()
                poi()
            }
        }
        lettore.start()
    }

    /** Il servizio se ne va: la campanella non deve restare accesa da sola. */
    fun detach() = fermaSuono()

    private fun fermaSuono() {
        lettore?.runCatching { stop() }
        lettore?.runCatching { release() }
        lettore = null
    }

    // ── sopravvivere al riavvio ─────────────────────────────────────────────

    /**
     * Ripesca le suonerie dalle preferenze e le riarma.
     *
     * `AlarmManager` sopravvive all'app che muore, **ma non al robot che si
     * riavvia**. Senza questo, una sveglia messa la sera e un riavvio notturno
     * fanno una mattina in cui non suona niente e nessuno sa perché.
     *
     * Quelle già scadute mentre il robot era spento **si dicono**, non si
     * cancellano in silenzio: sapere che la sveglia c'era ed è passata è
     * un'informazione, non un fastidio.
     */
    fun riarmaDopoRiavvio() {
        val salvate = leggiSalvate() ?: return
        val adesso = System.currentTimeMillis()
        val perse = mutableListOf<Suoneria>()

        runCatching {
            val array = JSONArray(salvate)
            for (i in 0 until array.length()) {
                val o = array.getJSONObject(i)
                val s = Suoneria(
                    id = o.getInt("id"),
                    nome = o.getString("nome"),
                    quando = o.getLong("quando"),
                    tipo = Tipo.valueOf(o.getString("tipo")),
                    ogniGiorno = o.optBoolean("ogni_giorno", false),
                )
                when {
                    s.quando > adesso -> { suonerie += s; programma(s) }
                    // **Una sveglia di tutti i giorni non si perde mai.**
                    // Scaduta mentre il robot era spento vuol dire soltanto
                    // che quel giorno è passato: si rimette al prossimo, in
                    // silenzio. Annunciarla come persa, com'è giusto fare con
                    // un timer, qui sarebbe una bugia — e per di più ogni
                    // riavvio notturno comincerebbe con un annuncio.
                    s.ogniGiorno -> {
                        val prossima = s.copy(quando = prossimaOccorrenza(s.quando))
                        suonerie += prossima
                        programma(prossima)
                    }
                    else -> perse += s
                }
            }
        }.onFailure { log("  ✗ suonerie salvate illeggibili: ${it.message}") }

        registra()
        if (suonerie.isNotEmpty()) log("  ⏰ riarmate ${suonerie.size} suonerie")
        if (perse.isNotEmpty()) {
            val quali = perse.joinToString(", ") { it.nome }
            log("  ⏰ scadute mentre era spento: $quali")
            annuncia("Mentre ero spento è scaduto: $quali.")
        }
    }

    private fun registra() {
        val array = JSONArray()
        suonerie.forEach {
            array.put(JSONObject()
                .put("id", it.id)
                .put("nome", it.nome)
                .put("quando", it.quando)
                .put("tipo", it.tipo.name)
                .put("ogni_giorno", it.ogniGiorno))
        }
        salva(array.toString())
    }

    // ── minuzie ─────────────────────────────────────────────────────────────

    private fun pulisciScadute() {
        val adesso = System.currentTimeMillis()
        if (suonerie.removeAll { it.quando <= adesso }) registra()
    }

    private fun trovaEsatta(nome: String) =
        suonerie.firstOrNull { normalizza(it.nome) == normalizza(nome) }

    /** Minuscolo, senza accenti e senza articoli: «la Pasta» trova «pasta». */
    private fun normalizza(testo: String) = testo
        .lowercase(Locale.ITALIAN)
        .replace(Regex("[àá]"), "a").replace(Regex("[èé]"), "e")
        .replace(Regex("[ìí]"), "i").replace(Regex("[òó]"), "o")
        .replace(Regex("[ùú]"), "u")
        .replace(Regex("\\b(il|lo|la|i|gli|le|del|della|dei|delle|di|da|l)\\b"), " ")
        .replace(Regex("\\s+"), " ")
        .trim()

    private fun prossimoId(): Int {
        // Gli id vanno a giro invece di crescere: sono la chiave del
        // PendingIntent, e un contatore che cresce per sempre nelle preferenze
        // è un numero che un giorno trabocca per niente.
        val usati = suonerie.map { it.id }.toSet()
        for (candidato in 0 until ID_MASSIMI) if (candidato !in usati) return candidato
        return 0
    }

    private fun nomeDaDurata(secondi: Int): String = when {
        secondi < 60 -> "timer da $secondi secondi"
        secondi % 60 == 0 && secondi / 60 == 1 -> "timer da un minuto"
        secondi % 60 == 0 -> "timer da ${secondi / 60} minuti"
        else -> "timer da ${secondi / 60} minuti e ${secondi % 60}"
    }

    private fun nomeDaOra(ora: Int, minuti: Int, ogniGiorno: Boolean) =
        "sveglia delle %d:%02d%s".format(
            ora, minuti, if (ogniGiorno) " tutti i giorni" else "")

    /**
     * L'elenco detto ad alta voce.
     *
     * **La ricorrenza si sente anche quando il nome non la dice.** Il nome
     * automatico la porta già dentro, ma se la persona ne ha scelto uno suo —
     * «la sveglia del lavoro» — senza questa aggiunta «una volta sola» e
     * «tutti i giorni» si raccontano identiche, e chiedere che sveglie hai
     * non risponderebbe alla domanda che conta davvero.
     */
    private fun elencoParlato() = suonerie
        .sortedBy { it.quando }
        .joinToString(", ") {
            if (it.ogniGiorno && "tutti i giorni" !in it.nome.lowercase(Locale.ITALIAN))
                "${it.nome}, tutti i giorni"
            else it.nome
        }

    /**
     * Lo stesso orario del giorno dopo — **a giorni, non a ventiquattro ore**.
     *
     * Sembrano la stessa cosa e due volte l'anno non lo sono: la notte in cui
     * cambia l'ora legale dura ventitré o venticinque ore, e una sveglia
     * riarmata sommando 86.400 secondi suonerebbe alle sei o alle otto. Con
     * `Calendar` si somma un *giorno*, e l'ora del muro resta quella.
     *
     * Il ciclo serve per il robot rimasto spento più di una notte: si va
     * avanti finché non si arriva a un momento che deve ancora venire.
     */
    private fun prossimaOccorrenza(da: Long): Long {
        val quando = Calendar.getInstance().apply { timeInMillis = da }
        val adesso = System.currentTimeMillis()
        do {
            quando.add(Calendar.DAY_OF_YEAR, 1)
        } while (quando.timeInMillis <= adesso)
        return quando.timeInMillis
    }

    /**
     * **La frase la dice il robot, sempre.** L'esito è un'altra cosa.
     *
     * Qui c'era `if (azioneId != null) onEsito(…, frase) else annuncia(frase)`,
     * cioè: se l'azione veniva dalla piattaforma, la conferma viaggiava come
     * `risposta` dentro l'esito. **E là dentro non la pronuncia nessuno.**
     * Quel campo nella piattaforma ha un solo consumatore, `ricorda_risposta`,
     * che serve a far ramificare un piano dopo il «sì» o il «no» di una
     * persona: non viene mai detto e non torna mai al modello.
     *
     * Misurato il 23 dicembre 2026 sul robot vero: «metti un timer da tre
     * minuti» → il modello converte giusto, chiama `imposta_timer(180)`, il
     * robot lo arma, l'esito torna `success`, il timer suona dopo 180,009
     * secondi. **Tutto corretto, e in silenzio**, perché il modello aveva
     * chiuso il turno con `say: null` — aveva già fatto il suo lavoro
     * chiamando lo strumento, e non c'era nessun altro a parlare.
     *
     * È il difetto di sempre girato al contrario: non racconta una cosa per
     * un'altra, non racconta affatto. E la lezione è che **una conferma non
     * può dipendere dal fatto che il modello decida di commentare**: questa
     * frase è la risposta a una persona, e la bocca ce l'ha il robot.
     *
     * L'esito continua a partire, perché un piano deve sapere com'è andata —
     * ma con `risposta = null`, che è la verità: nessuna persona ha risposto
     * niente.
     */
    private fun rispondi(azioneId: String?, esito: Esito, dettaglio: String, frase: String) {
        annuncia(frase)
        if (azioneId != null) onEsito(azioneId, esito, dettaglio, null)
    }

    companion object {
        const val SECONDI_MASSIMI = 24 * 60 * 60

        /** Quante volte suona la campanella prima della frase. */
        const val RINTOCCHI = 2

        private const val ID_MASSIMI = 100
    }
}
