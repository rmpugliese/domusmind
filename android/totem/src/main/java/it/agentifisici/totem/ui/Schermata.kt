package it.agentifisici.totem.ui

import android.app.Activity
import android.graphics.Color
import android.graphics.Typeface
import android.view.Gravity
import android.view.View
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/** In che momento della conversazione si trova il robot. */
enum class Stato { ATTESA, ASCOLTO, PENSIERO, PAROLA, MOVIMENTO, ARRIVO, GUASTO }

/**
 * Il volto dell'app.
 *
 * Da M6 questa è la schermata iniziale del robot: quello che una persona vede
 * tutto il giorno passandoci davanti. Tre criteri l'hanno disegnata.
 *
 * **Una cosa sola alla volta, grande.** Chi guarda può avere ottant'anni ed
 * essere a due metri di distanza. Una riga leggibile da lontano vale più di
 * cinque righe complete.
 *
 * **Dire sempre cosa sta succedendo.** Un robot che tace mentre pensa sembra
 * rotto, e chi non capisce se è stato sentito ripete la frase — rompendo
 * l'interazione. Ascolto, pensiero e movimento hanno ciascuno il proprio stato
 * visibile.
 *
 * **Il registro resta, ma dietro.** Serve ancora per sviluppare e servirà agli
 * studenti: si mostra toccando l'intestazione, non occupa la scena.
 *
 * Con [conVolto] la scena la prende un volto disegnato ([Volto]), e la riga di
 * testo si stringe sotto di lui. Il testo **non sparisce**: il volto dà il
 * tono, la frase dà il contenuto, e nessuna faccia dice in *quale* stanza il
 * robot sta andando.
 */
class Schermata(
    private val activity: Activity,
    private val conVolto: Boolean = false,
    /**
     * Il contenuto è finito da sé. Serve alla piattaforma, che deve sapere
     * quando il robot ha di nuovo lo schermo libero — e a chi ha scritto un
     * piano in cui dopo il video succede qualcos'altro.
     */
    onContenutoFinito: (String) -> Unit = {},
) {

    /** Il livello su cui vanno video e immagini, sopra tutto il resto. */
    val scena = Scena(activity, onContenutoFinito)

    private lateinit var titolo: TextView
    private lateinit var collegamento: TextView
    private lateinit var messaggio: TextView
    private lateinit var suggerimento: TextView
    private lateinit var registro: TextView
    private lateinit var contenitoreRegistro: ScrollView
    private var volto: Volto? = null

    /** In modalità volto il registro parte nascosto: la scena è del robot. */
    private var registroVisibile = !conVolto

    // Quel che si sa della batteria. Serve solo a scegliere il volto a riposo:
    // il testo non ne parla, perché nessuno vuole leggere «87%» tutto il giorno.
    private var batteria: Int? = null
    private var inCarica = false
    private var statoCorrente = Stato.ATTESA

    fun costruisci(
        onTocco: () -> Unit,
        onToccoLungo: () -> Unit,
        onAscolta: () -> Unit,
    ): View {
        titolo = TextView(activity).apply {
            text = "DomusMind"
            textSize = 22f
            setTextColor(Color.parseColor("#40E0D0"))
        }

        collegamento = TextView(activity).apply {
            textSize = 18f
            setTextColor(GRIGIO)
            gravity = Gravity.END
        }

        val intestazione = LinearLayout(activity).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            addView(titolo, LinearLayout.LayoutParams(0, -2, 1f))
            addView(collegamento)

            // **Tutta la striscia in alto è il bersaglio**, non la scritta.
            //
            // La prima versione metteva il tocco prolungato sul solo testo
            // "DomusMind": su uno schermo da 1920 punti è un bersaglio di pochi
            // millimetri, e infatti prenderlo si è rivelato difficile. Ora la
            // striscia occupa tutta la larghezza ed è alta abbastanza da
            // beccarla senza mirare.
            //
            // Tocco breve: mostra o nasconde il registro.
            // Tocco prolungato: configurazione. Né nascosta né a portata di
            // sfioramento accidentale.
            minimumHeight = ALTEZZA_INTESTAZIONE
            isClickable = true
            isLongClickable = true
            setOnClickListener { alternaRegistro(); onTocco() }
            setOnLongClickListener { onToccoLungo(); true }
        }

        messaggio = TextView(activity).apply {
            // Col volto a schermo la frase cede spazio senza sparire: resta
            // leggibile da due metri, che è il criterio con cui era nata.
            textSize = if (conVolto) 34f else 44f
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            setLineSpacing(0f, 1.15f)
        }

        suggerimento = TextView(activity).apply {
            textSize = 22f
            setTextColor(GRIGIO)
            gravity = Gravity.CENTER
        }

        val centro = LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(-1, 0, 1f)
            // Il volto sta **dentro** l'area che mette il robot in ascolto: chi
            // tocca la faccia si aspetta che il robot risponda, non che non
            // succeda niente perché ha mancato la riga di testo.
            if (conVolto) {
                volto = Volto(activity).also {
                    addView(it, LinearLayout.LayoutParams(-1, 0, 1f))
                }
            }
            addView(messaggio)
            addView(suggerimento)

            // **Tutta l'area centrale mette il robot in ascolto.**
            //
            // Il rilevatore di wake word di temi non sente sempre «Ehi temi», e
            // i tentativi mancati non arrivano nemmeno all'app. Un bersaglio
            // grande quanto mezzo schermo è la seconda via: chi ha già ripetuto
            // due volte tocca e basta.
            isClickable = true
            setOnClickListener { onAscolta() }
        }

        registro = TextView(activity).apply {
            textSize = 13f
            setTextColor(Color.parseColor("#5A5A5A"))
            typeface = Typeface.MONOSPACE
        }
        contenitoreRegistro = ScrollView(activity).apply {
            addView(registro)
            layoutParams = LinearLayout.LayoutParams(-1, ALTEZZA_REGISTRO)
            visibility = if (registroVisibile) View.VISIBLE else View.GONE
        }

        mostra(Stato.ATTESA, "In attesa del robot…")

        val schermata = LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(70, 40, 70, 30)
            setBackgroundColor(Color.BLACK)
            addView(intestazione)
            addView(centro)
            addView(contenitoreRegistro)
        }

        // La scena dei contenuti sta **sopra**, non al posto: quando il video
        // finisce, sotto c'è ancora il volto con l'espressione che aveva.
        return FrameLayout(activity).apply {
            addView(schermata, FrameLayout.LayoutParams(-1, -1))
            addView(scena.costruisci(), FrameLayout.LayoutParams(-1, -1))
        }
    }

    fun mostra(stato: Stato, testo: String, dettaglio: String? = null) = activity.runOnUiThread {
        statoCorrente = stato
        messaggio.text = testo
        messaggio.setTextColor(
            when (stato) {
                Stato.ASCOLTO, Stato.MOVIMENTO -> Color.parseColor("#40E0D0")
                Stato.PENSIERO -> GRIGIO_CHIARO
                Stato.GUASTO -> Color.parseColor("#E08040")
                else -> Color.WHITE
            }
        )
        suggerimento.text = dettaglio ?: when (stato) {
            // **Il Totem non ha una parola di richiamo**, e dirlo e` piu`
            // onesto che prometterla. Il robot ha il rilevatore di temi, che
            // sente «Ehi temi»; qui l'ascolto arrivera` con `ask` e Vosk, e
            // quel giorno questa riga tornera` a promettere qualcosa.
            Stato.ATTESA -> "Tocca lo schermo"
            else -> ""
        }
        volto?.mostra(espressione(stato))
    }

    /**
     * Quanta carica ha il robot. Cambia **solo il volto a riposo**.
     *
     * La regola sta tutta in [aRiposo]: batteria e attività non sono la stessa
     * cosa — una dura ore, l'altra secondi — e mescolarle sullo stesso volto
     * significa doverne scegliere una a caso la prima volta che il robot si
     * muove al dodici per cento.
     */
    fun batteria(livello: Int?, inCarica: Boolean) = activity.runOnUiThread {
        this.batteria = livello
        this.inCarica = inCarica
        if (statoCorrente == Stato.ATTESA) volto?.mostra(aRiposo())
    }

    fun parla(attivo: Boolean) = activity.runOnUiThread { volto?.parla(attivo) }

    private fun espressione(stato: Stato): Espressione = when (stato) {
        Stato.ATTESA -> aRiposo()
        Stato.ASCOLTO -> Espressione.ASCOLTO
        Stato.PENSIERO -> Espressione.PENSIERO
        Stato.PAROLA -> Espressione.PAROLA
        Stato.MOVIMENTO -> Espressione.MOVIMENTO
        Stato.ARRIVO -> Espressione.CONTENTO
        Stato.GUASTO -> Espressione.PERPLESSO
    }

    /**
     * Il volto di quando non sta facendo niente.
     *
     * **Solo qui** la batteria conta, e solo in due casi: alla base sta
     * dormendo, agli sgoccioli è assonnato. Fra il quindici e il cento per
     * cento non cambia nulla — un robot progressivamente più contento mentre si
     * ricarica sarebbe rumore, perché nessuno agisce sulla differenza fra
     * sessanta e ottanta.
     */
    private fun aRiposo(): Espressione = when {
        inCarica -> Espressione.DORME
        (batteria ?: 100) <= SOGLIA_BATTERIA -> Espressione.ASSONNATO
        else -> Espressione.CALMA
    }

    fun collegata(raggiungibile: Boolean) = activity.runOnUiThread {
        collegamento.text = if (raggiungibile) "● in linea" else "● non collegato"
        collegamento.setTextColor(
            if (raggiungibile) Color.parseColor("#3E8E6E") else Color.parseColor("#8E5A3E")
        )
    }

    fun annota(riga: String) = activity.runOnUiThread {
        registro.append("$riga\n")
        contenitoreRegistro.post { contenitoreRegistro.fullScroll(ScrollView.FOCUS_DOWN) }
    }

    /**
     * Da chiamare prima che il servizio ripeta la sua storia.
     *
     * Il registro non appartiene all'interfaccia ma al servizio: ogni volta che
     * l'activity si ricollega riceve di nuovo tutte le righe. Senza azzerare,
     * si sommano a quelle già a schermo — nella prima prova ogni riga compariva
     * due volte.
     */
    fun azzeraRegistro() = activity.runOnUiThread { registro.text = "" }

    private fun alternaRegistro() {
        registroVisibile = !registroVisibile
        contenitoreRegistro.visibility = if (registroVisibile) View.VISIBLE else View.GONE
    }

    private companion object {
        val GRIGIO: Int = Color.parseColor("#777777")
        val GRIGIO_CHIARO: Int = Color.parseColor("#BBBBBB")
        const val ALTEZZA_REGISTRO = 260

        /**
         * Sotto questa carica il volto a riposo diventa assonnato.
         *
         * Quindici per cento perché è la soglia oltre la quale conviene che
         * qualcuno se ne accorga: sopra, il robot torna alla base da solo
         * quando gli si dice; sotto, comincia a essere una cosa da fare adesso.
         */
        const val SOGLIA_BATTERIA = 15

        /** Striscia comoda da prendere con un dito, senza dover mirare. */
        const val ALTEZZA_INTESTAZIONE = 150
    }
}
