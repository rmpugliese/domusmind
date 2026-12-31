package it.agentifisici.totem.ui

import android.animation.ArgbEvaluator
import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.view.View
import android.view.animation.AccelerateDecelerateInterpolator
import java.util.Random
import kotlin.math.abs
import kotlin.math.min
import kotlin.math.sin

/**
 * Le espressioni che il robot sa fare.
 *
 * Sono poche e miti di proposito. Con una persona anziana una faccia
 * palesemente triste non si legge «devo ricaricarmi»: si legge come un
 * rimprovero, oppure chiede accudimento — «cosa ho fatto di male?». Per la
 * batteria c'è quindi [ASSONNATO] e non un muso lungo, e per gli errori
 * [PERPLESSO] e non un volto mortificato.
 *
 * L'altro criterio è che **ogni espressione corrisponda a qualcosa di vero**.
 * Un volto che sorride comunque è la stessa bugia che abbiamo tolto dalla
 * posizione: sembra gentile e non lo è, perché toglie a chi guarda l'unico
 * modo che ha di accorgersi di qualcosa.
 */
enum class Espressione { CALMA, ASCOLTO, PENSIERO, PAROLA, MOVIMENTO, CONTENTO, PERPLESSO, ASSONNATO, DORME }

/**
 * Il volto del robot: due occhi e una bocca, disegnati.
 *
 * **Disegnati e non emoji**, per una ragione concreta: il temi è Android 6.0.1
 * e il suo font emoji è quello del 2015 — le *blob*, le faccine a goccia. Ogni
 * emoji introdotta dopo esce come quadratino vuoto, e il repertorio che
 * potremmo usare sarebbe quello di undici anni fa, senza speranza di
 * aggiornarlo.
 *
 * Il guadagno vero però non è il repertorio: è che così **l'umore è un
 * numero**. La curvatura della bocca va da -1 a +1, l'apertura degli occhi da
 * 0 a 1, e il passaggio fra due espressioni diventa un'interpolazione invece
 * di una sostituzione di immagini. È la differenza fra un volto che cambia e
 * uno che scatta.
 *
 * Sulla rk3288 conviene non animare per sport: a riposo il disegno è fermo, e
 * si muove solo nelle transizioni, nel battito di ciglia e mentre il robot
 * parla.
 */
class Volto(context: Context) : View(context) {

    // ── ciò che il resto dell'applicazione chiede al volto ──────────────────

    fun mostra(nuova: Espressione) {
        if (nuova == espressione) return
        espressione = nuova

        partenza = corrente
        bersaglio = tratti(nuova)
        transizione?.cancel()
        transizione = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = DURATA_TRANSIZIONE_MS
            interpolator = AccelerateDecelerateInterpolator()
            addUpdateListener { animazione ->
                corrente = fondi(partenza, bersaglio, animazione.animatedValue as Float)
                invalidate()
            }
            start()
        }

        // Il respiro appartiene al sonno e a nient'altro: un volto sveglio che
        // ondeggia sembrerebbe fuori fuoco.
        if (nuova == Espressione.DORME) avviaRespiro() else fermaRespiro()
    }

    /**
     * La bocca si muove mentre il robot parla davvero.
     *
     * Non è decorazione: è l'unico segnale che distingue «sta pronunciando una
     * frase lunga» da «si è bloccato». Arriva dal TTS vero — la stessa
     * informazione che regge `ask` — e non da un timer, perché la durata di una
     * frase non si indovina.
     */
    fun parla(attivo: Boolean) {
        if (attivo == parlando) return
        parlando = attivo
        if (attivo) avviaParlato() else fermaParlato()
    }

    // ── stato interno ───────────────────────────────────────────────────────

    private var espressione = Espressione.CALMA
    private var corrente = tratti(Espressione.CALMA)
    private var partenza = corrente
    private var bersaglio = corrente

    private var transizione: ValueAnimator? = null
    private var animazioneParlato: ValueAnimator? = null
    private var animazioneRespiro: ValueAnimator? = null
    private var animazionePalpebre: ValueAnimator? = null

    /** Quanto sono chiuse le palpebre adesso: 0 aperte, 1 chiuse. */
    private var chiusura = 0f

    /** Apertura della bocca dovuta al parlato, e quanto pesa mentre sfuma. */
    private var parlando = false
    private var aperturaParlato = 0f
    private var pesoParlato = 0f

    /** Oscillazione lenta del sonno, in frazione dell'unità. */
    private var respiro = 0f

    private val caso = Random()
    private val pennello = Paint(Paint.ANTI_ALIAS_FLAG)
    private val bocca = Path()
    private val riquadro = RectF()
    private val sfumaColore = ArgbEvaluator()

    // ── disegno ─────────────────────────────────────────────────────────────

    override fun onDraw(canvas: Canvas) {
        val larghezza = width.toFloat()
        val altezza = height.toFloat()
        if (larghezza <= 0f || altezza <= 0f) return

        // Il volto è dimensionato sull'altezza, ma se la striscia disponibile è
        // più stretta di quanto gli serve si rimpicciolisce invece di uscire dai
        // bordi: sullo schermo del temi in verticale succede davvero.
        val unita = altezza * min(1f, larghezza / (altezza * LARGHEZZA_RICHIESTA))
        val cx = larghezza / 2f
        val cy = altezza / 2f + respiro * unita * RESPIRO

        pennello.color = corrente.colore

        // ── occhi ──
        val occhiY = cy - unita * 0.20f + corrente.altezzaSguardo * unita * 0.055f
        val occhiX = corrente.lateralitaSguardo * unita * 0.055f
        val rx = unita * 0.105f
        // **Chi parla apre gli occhi.** Visto sul robot: alla base, in carica,
        // il volto dorme — ed è giusto — ma al saluto d'avvio muoveva la bocca
        // restando a occhi chiusi. Non somiglia a nessuno. Il peso del parlato
        // serve anche qui, così l'apertura sfuma insieme alla bocca invece di
        // scattare.
        val apertiAlmeno = corrente.aperturaOcchi +
            (OCCHI_PARLANDO - corrente.aperturaOcchi).coerceAtLeast(0f) * pesoParlato
        val ry = unita * 0.145f * apertiAlmeno * (1f - chiusura)

        pennello.style = Paint.Style.FILL
        occhio(canvas, cx - unita * 0.29f + occhiX, occhiY, rx, ry * corrente.asimmetria)
        occhio(canvas, cx + unita * 0.29f + occhiX, occhiY, rx, ry)

        // ── bocca ──
        //
        // Un percorso solo per tutte e due le cose che la bocca sa fare. Il
        // bordo superiore è una curva quadratica, quello inferiore la stessa
        // curva più in basso di `apertura`: a bocca chiusa i due bordi
        // coincidono e resta il tratto disegnato dal pennello, a bocca aperta
        // diventa una forma piena. Senza questo, servirebbero due disegni
        // diversi e una transizione che scatta nel passaggio.
        val boccaY = cy + unita * 0.19f
        val quantoAperta = corrente.aperturaBocca * (1f - pesoParlato) + aperturaParlato * pesoParlato
        // **Una bocca che si apre si stringe.** Tenendo la larghezza piena, a
        // bocca spalancata restava una lastra rettangolare larga come tutta la
        // bocca chiusa: leggibile come «schermo acceso», non come «sta
        // parlando». Restringendola, la stessa forma passa da riga a ovale
        // senza che serva un secondo disegno.
        val semi = unita * 0.24f * corrente.larghezzaBocca * (1f - STRETTA_APRENDO * quantoAperta)
        val apertura = unita * APERTURA_BOCCA * quantoAperta
        // **La bocca si apre attorno alla sua linea, non solo verso il basso.**
        //
        // Prima il bordo di sopra restava fermo e scendeva solo quello di
        // sotto: tutta l'apertura era mandibola, e parlando la bocca scivolava
        // verso il mento allontanandosi dagli occhi. Il volto si sfasciava
        // proprio nel momento in cui lo si guarda di più.
        //
        // Un terzo sopra e due terzi sotto perché è quello che fa una faccia:
        // il labbro superiore si alza un po', la mandibola scende di più. Il
        // baricentro resta dov'è e il viso tiene insieme.
        val sopra = apertura * QUOTA_VERSO_L_ALTO
        val sotto = apertura - sopra
        // Più la bocca è aperta, meno è curva: una bocca spalancata non è un
        // sorriso, e tenere la curvatura piena mentre parla dava una specie di
        // ghigno fisso che non somigliava a nessuno che stia dicendo qualcosa.
        val curva = boccaY + corrente.curvaBocca * unita * 0.34f * (1f - 0.45f * quantoAperta)

        // **Gli angoli restano uniti.** Prima i due bordi correvano paralleli
        // per tutta la larghezza e si chiudevano con un segmento verticale: a
        // bocca aperta veniva un rettangolo con i lati dritti, che è la ragione
        // per cui non sembrava una bocca. Le commessure delle labbra non si
        // separano — si apre il mezzo. Due curve che partono e arrivano nello
        // stesso punto danno una mandorla, e a bocca chiusa tornano a
        // coincidere da sole, quindi le espressioni ferme non cambiano.
        //
        // Il doppio sui punti di controllo perché una quadratica al centro
        // arriva a metà del controllo: senza, l'apertura visibile sarebbe la
        // metà di quella chiesta.
        bocca.reset()
        bocca.moveTo(cx - semi, boccaY)
        bocca.quadTo(cx, curva - 2f * sopra, cx + semi, boccaY)
        bocca.quadTo(cx, curva + 2f * sotto, cx - semi, boccaY)
        bocca.close()

        pennello.style = Paint.Style.FILL_AND_STROKE
        pennello.strokeWidth = unita * 0.06f
        pennello.strokeJoin = Paint.Join.ROUND
        pennello.strokeCap = Paint.Cap.ROUND
        canvas.drawPath(bocca, pennello)
    }

    /**
     * Un occhio è una capsula: rettangolo con raggio pari al lato corto.
     *
     * Così la stessa forma serve per l'occhio aperto e per quello chiuso —
     * schiacciata a zero diventa una linea con le punte tonde, che è
     * esattamente come si disegna una palpebra abbassata. Il minimo di
     * mezzo punto è perché un occhio chiuso deve restare **visibile**: se
     * sparisse, il robot sembrerebbe spento invece che addormentato.
     */
    private fun occhio(canvas: Canvas, cx: Float, cy: Float, rx: Float, ry: Float) {
        val alto = ry.coerceAtLeast(rx * 0.16f)
        riquadro.set(cx - rx, cy - alto, cx + rx, cy + alto)
        canvas.drawRoundRect(riquadro, min(rx, alto), min(rx, alto), pennello)
    }

    // ── animazioni ──────────────────────────────────────────────────────────

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        programmaPalpebre()
        if (espressione == Espressione.DORME) avviaRespiro()
    }

    override fun onDetachedFromWindow() {
        super.onDetachedFromWindow()
        removeCallbacks(palpebre)
        transizione?.cancel()
        animazioneParlato?.cancel()
        animazioneRespiro?.cancel()
        animazionePalpebre?.cancel()
    }

    /**
     * Il battito di ciglia.
     *
     * È la cosa che fa sembrare vivo un volto molto più della forma della
     * bocca, e costa un'animazione di un sesto di secondo ogni pochi secondi.
     * L'intervallo è irregolare di proposito: a cadenza fissa si legge come un
     * indicatore che lampeggia, non come un occhio.
     */
    private val palpebre = Runnable { sbatti() }

    private fun programmaPalpebre() {
        removeCallbacks(palpebre)
        postDelayed(palpebre, PAUSA_MINIMA_MS + caso.nextInt(VARIAZIONE_MS.toInt()).toLong())
    }

    private fun sbatti() {
        // A occhi già chiusi non c'è niente da sbattere.
        if (corrente.aperturaOcchi > 0.05f) {
            animazionePalpebre?.cancel()
            animazionePalpebre = ValueAnimator.ofFloat(0f, 1f, 0f).apply {
                duration = DURATA_BATTITO_MS
                addUpdateListener {
                    chiusura = it.animatedValue as Float
                    invalidate()
                }
                start()
            }
        }
        programmaPalpebre()
    }

    /**
     * L'apertura della bocca mentre parla.
     *
     * Due sinusoidi di periodo diverso sommate: una sola darebbe un movimento
     * meccanico e regolare, che è precisamente quello che nel parlato non c'è.
     */
    private fun avviaParlato() {
        animazioneParlato?.cancel()
        animazioneParlato = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = CICLO_PARLATO_MS
            repeatCount = ValueAnimator.INFINITE
            interpolator = null
            addUpdateListener {
                val t = (it.animatedValue as Float) * CICLO_PARLATO_MS
                val onda = (sin(t * 0.024f) + 0.6f * sin(t * 0.041f + 1.3f)) / 1.6f
                aperturaParlato = 0.15f + 0.85f * abs(onda)
                pesoParlato = min(1f, pesoParlato + 0.12f)
                invalidate()
            }
            start()
        }
    }

    private fun fermaParlato() {
        animazioneParlato?.cancel()
        // La bocca non si richiude di scatto: sfuma verso quella
        // dell'espressione in corso, che di solito è appena diversa.
        animazioneParlato = ValueAnimator.ofFloat(pesoParlato, 0f).apply {
            duration = CHIUSURA_BOCCA_MS
            addUpdateListener {
                pesoParlato = it.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    private fun avviaRespiro() {
        if (animazioneRespiro?.isRunning == true) return
        animazioneRespiro = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = CICLO_RESPIRO_MS
            repeatCount = ValueAnimator.INFINITE
            interpolator = null
            addUpdateListener {
                respiro = sin((it.animatedValue as Float) * 2f * Math.PI.toFloat())
                invalidate()
            }
            start()
        }
    }

    private fun fermaRespiro() {
        animazioneRespiro?.cancel()
        animazioneRespiro = null
        respiro = 0f
    }

    // ── i tratti di ciascuna espressione ────────────────────────────────────

    /**
     * Un'espressione è un pugno di numeri, non un disegno.
     *
     * Ed è la ragione per cui aggiungerne una costa una riga: se domani serve
     * «sorpreso», sono occhi larghi e bocca tonda, e la transizione da
     * qualunque altra espressione esiste già.
     */
    private data class Tratti(
        /** -1 bocca all'ingiù, 0 diritta, +1 sorriso pieno. */
        val curvaBocca: Float,
        /** 1 apertura normale, oltre spalancati, 0 chiusi. */
        val aperturaOcchi: Float,
        /** Quanto è più piccolo l'occhio sinistro: 1 uguale all'altro. */
        val asimmetria: Float = 1f,
        /** Negativo guarda in alto, positivo in basso. */
        val altezzaSguardo: Float = 0f,
        val lateralitaSguardo: Float = 0f,
        val aperturaBocca: Float = 0f,
        val larghezzaBocca: Float = 1f,
        val colore: Int,
    )

    private fun tratti(espressione: Espressione): Tratti = when (espressione) {
        Espressione.CALMA ->
            Tratti(curvaBocca = 0.35f, aperturaOcchi = 1f, colore = TURCHESE)

        Espressione.ASCOLTO ->
            Tratti(
                curvaBocca = 0.15f, aperturaOcchi = 1.3f,
                aperturaBocca = 0.35f, larghezzaBocca = 0.45f, colore = TURCHESE,
            )

        // Lo sguardo che va in alto e di lato è il gesto universale di chi sta
        // cercando qualcosa nella memoria. Serve a rendere leggibile l'attesa,
        // che è il momento in cui un robot fermo sembra più facilmente rotto.
        Espressione.PENSIERO ->
            Tratti(
                curvaBocca = 0f, aperturaOcchi = 0.85f,
                altezzaSguardo = -0.6f, lateralitaSguardo = 0.5f,
                larghezzaBocca = 0.7f, colore = GRIGIO_CHIARO,
            )

        Espressione.PAROLA ->
            Tratti(curvaBocca = 0.3f, aperturaOcchi = 1f, colore = TURCHESE)

        Espressione.MOVIMENTO ->
            Tratti(curvaBocca = 0.15f, aperturaOcchi = 0.65f, colore = TURCHESE)

        Espressione.CONTENTO ->
            Tratti(
                curvaBocca = 1f, aperturaOcchi = 0.4f,
                larghezzaBocca = 1.2f, aperturaBocca = 0.25f, colore = TURCHESE,
            )

        // Perplesso, non mortificato: un occhio più stretto dell'altro e la
        // bocca appena storta. Dice «non ho capito», non «ho sbagliato».
        Espressione.PERPLESSO ->
            Tratti(
                curvaBocca = -0.3f, aperturaOcchi = 1f, asimmetria = 0.55f,
                lateralitaSguardo = 0.4f, larghezzaBocca = 0.75f, colore = ARANCIO,
            )

        // Batteria agli sgoccioli: occhi socchiusi e sguardo basso. Chiede la
        // base di ricarica senza chiedere compassione.
        Espressione.ASSONNATO ->
            Tratti(
                curvaBocca = 0f, aperturaOcchi = 0.3f, altezzaSguardo = 0.5f,
                larghezzaBocca = 0.7f, colore = AMBRA,
            )

        Espressione.DORME ->
            Tratti(
                curvaBocca = 0.2f, aperturaOcchi = 0f,
                larghezzaBocca = 0.5f, colore = TURCHESE_SPENTO,
            )
    }

    private fun fondi(da: Tratti, a: Tratti, t: Float) = Tratti(
        curvaBocca = fra(da.curvaBocca, a.curvaBocca, t),
        aperturaOcchi = fra(da.aperturaOcchi, a.aperturaOcchi, t),
        asimmetria = fra(da.asimmetria, a.asimmetria, t),
        altezzaSguardo = fra(da.altezzaSguardo, a.altezzaSguardo, t),
        lateralitaSguardo = fra(da.lateralitaSguardo, a.lateralitaSguardo, t),
        aperturaBocca = fra(da.aperturaBocca, a.aperturaBocca, t),
        larghezzaBocca = fra(da.larghezzaBocca, a.larghezzaBocca, t),
        colore = sfumaColore.evaluate(t, da.colore, a.colore) as Int,
    )

    private fun fra(da: Float, a: Float, t: Float) = da + (a - da) * t

    private companion object {
        /** Quanta larghezza chiede il volto, in multipli della propria altezza. */
        const val LARGHEZZA_RICHIESTA = 0.95f

        const val DURATA_TRANSIZIONE_MS = 320L
        const val DURATA_BATTITO_MS = 170L
        const val PAUSA_MINIMA_MS = 2_600L
        const val VARIAZIONE_MS = 4_500L
        const val CICLO_PARLATO_MS = 1_000L
        const val CHIUSURA_BOCCA_MS = 220L
        const val CICLO_RESPIRO_MS = 3_800L

        /** Ampiezza del respiro, in frazione dell'unità di disegno. */
        const val RESPIRO = 0.012f

        /** Quanto sono aperti gli occhi, come minimo, mentre il robot parla. */
        const val OCCHI_PARLANDO = 0.6f

        /**
         * Quanto si apre la bocca al massimo, in frazione dell'unità di disegno.
         *
         * Era 0,26 e tutto verso il basso. Sommato a `boccaY` a 0,19 dal
         * centro, a bocca spalancata il bordo inferiore arrivava a 0,45: la
         * bocca finiva più lontano dagli occhi di quanto gli occhi siano
         * lontani fra loro. Ora è meno, e per due terzi (vedi
         * [QUOTA_VERSO_L_ALTO]), quindi in giù ne fa 0,14 invece di 0,26 —
         * poco più della metà.
         */
        const val APERTURA_BOCCA = 0.17f

        /** La parte dell'apertura che va in su invece che in giù. */
        const val QUOTA_VERSO_L_ALTO = 0.35f

        /** Quanto si restringe la bocca quando è tutta aperta. */
        const val STRETTA_APRENDO = 0.15f

        val TURCHESE: Int = Color.parseColor("#40E0D0")
        val GRIGIO_CHIARO: Int = Color.parseColor("#BBBBBB")
        val ARANCIO: Int = Color.parseColor("#E08040")

        /** Ambra solo per la batteria: è l'unico stato su cui si può agire. */
        val AMBRA: Int = Color.parseColor("#E8B45C")

        /**
         * Il sonno resta turchese, appena spento.
         *
         * Prima era ambra come la batteria bassa, e sullo schermo si vedeva
         * subito che era sbagliato: il colore d'attenzione su un robot che sta
         * semplicemente caricando chiede di fare qualcosa che non c'è da fare.
         * Attaccato alla base non c'è niente di storto — è la stessa faccia di
         * sempre, con gli occhi chiusi.
         */
        val TURCHESE_SPENTO: Int = Color.parseColor("#2F8078")
    }
}
