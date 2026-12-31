package it.agentifisici.totem.ui

import android.app.Activity
import android.graphics.BitmapFactory
import android.graphics.Color
import android.media.MediaPlayer
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.WebView
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.TextView
import android.widget.VideoView
import it.agentifisici.totem.platform.Contenuto
import java.io.ByteArrayOutputStream
import java.net.HttpURLConnection
import java.net.URL

/**
 * Il livello su cui il robot mette in scena un contenuto.
 *
 * Sta **sopra** la schermata invece che al suo posto: quando il contenuto
 * finisce, sotto c'è ancora tutto — il volto con l'espressione che aveva, la
 * frase che stava dicendo, il registro aperto o chiuso com'era. Ricostruire
 * quella scena da capo a ogni video vorrebbe dire perderla ogni volta, e un
 * robot che dopo un filmato torna «in attesa» sembra essersi riavviato.
 *
 * **L'audio non prende la scena.** Un brano non ha niente da far vedere, e
 * spegnere la faccia per riprodurlo lascerebbe uno schermo nero senza motivo:
 * chi entra in stanza vedrebbe un robot morto che canta. Video e immagine sì,
 * perché lì la scena è il contenuto.
 *
 * Tutto quello che comincia qui **finisce**: il video alla sua fine,
 * l'immagine allo scadere dei secondi, l'audio alla fine del brano, e tutti e
 * tre a un [ferma]. Un contenuto che resta in scena per sempre è uno schermo
 * che nessuno sa più come riprendersi.
 */
class Scena(
    private val activity: Activity,
    /** Chiamata quando il contenuto è finito da sé, non su richiesta. */
    private val onFinito: (String) -> Unit,
) {

    private lateinit var strato: FrameLayout
    private lateinit var video: VideoView
    private lateinit var web: WebView
    private lateinit var immagine: ImageView
    private lateinit var didascalia: TextView

    private var suono: MediaPlayer? = null
    private var inCorso: Contenuto? = null

    private val orologio = Handler(Looper.getMainLooper())
    private val scadenzaImmagine = Runnable { concludi("immagine esposta") }

    /** Cosa c'è in scena adesso, se c'è qualcosa. */
    val contenuto: Contenuto? get() = inCorso

    fun costruisci(): View {
        video = VideoView(activity).apply {
            visibility = View.GONE
            setOnCompletionListener { concludi("video finito") }
            setOnErrorListener { _, cosa, extra ->
                fallisci("il video non parte (errore $cosa/$extra)")
                true
            }
        }

        immagine = ImageView(activity).apply {
            visibility = View.GONE
            // `FIT_CENTER` e non `CENTER_CROP`: una fotografia di famiglia
            // tagliata ai bordi perde le persone in fondo, che sono spesso il
            // motivo per cui la si guarda.
            scaleType = ImageView.ScaleType.FIT_CENTER
        }

        web = WebView(activity).apply {
            visibility = View.GONE
            setBackgroundColor(Color.BLACK)
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            // **La riga che rende tutto questo utile mentre si cucina.**
            // Un browser mobile non fa partire un video senza che qualcuno
            // tocchi lo schermo: è una difesa contro le pagine che urlano
            // pubblicità da sole, ed è giusta sul web. Qui no: il video lo ha
            // chiesto una persona a voce, con le mani nell'impasto, e
            // pretendere un dito sarebbe chiedere proprio la cosa che non può
            // fare. In Chrome questa riga non esiste — ed è il motivo per cui
            // la prova nel browser si fermava sul pulsante di avvio.
            settings.mediaPlaybackRequiresUserGesture = false
            addJavascriptInterface(PonteJS(), "Robot")
        }

        didascalia = TextView(activity).apply {
            textSize = 20f
            setTextColor(Color.parseColor("#8A8A8A"))
            gravity = Gravity.CENTER
        }

        strato = FrameLayout(activity).apply {
            visibility = View.GONE
            setBackgroundColor(Color.BLACK)
            addView(video, FrameLayout.LayoutParams(-1, -1, Gravity.CENTER))
            addView(immagine, FrameLayout.LayoutParams(-1, -1, Gravity.CENTER))
            // La WebView **non arriva in fondo**: sotto resta una fascia di
            // schermo che appartiene ancora alla scena.
            //
            // Non è estetica. Tutto il resto si chiude toccandolo, ed è la via
            // d'uscita che non dipende dalla rete, dal microfono o dalla
            // piattaforma. Una WebView a schermo pieno si mangia i tocchi —
            // li userebbe il lettore YouTube per mettere in pausa — e quella
            // via d'uscita sparirebbe proprio per il contenuto che dura di
            // più. La fascia la tiene aperta: il dito trova sempre un posto
            // dove posarsi che vuol dire «basta».
            addView(web, FrameLayout.LayoutParams(-1, -1, Gravity.TOP)
                .apply { bottomMargin = FASCIA_PER_USCIRE_PX })
            addView(
                didascalia,
                FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL)
                    .apply { bottomMargin = 40 },
            )
            // Toccare la scena la chiude. È la via d'uscita che non dipende
            // dalla rete, dal microfono o dalla piattaforma: sullo schermo c'è
            // qualcosa che occupa tutto, e deve bastare un dito per toglierlo.
            isClickable = true
            setOnClickListener { concludi("chiusa con un tocco") }
        }
        return strato
    }

    /**
     * Mette in scena un contenuto. Se ce n'era un altro, quello finisce prima:
     * due cose che suonano insieme non sono mai quello che qualcuno voleva.
     */
    fun riproduci(
        contenuto: Contenuto,
        intestazioni: Map<String, String>,
        onErrore: (String) -> Unit,
    ) = activity.runOnUiThread {
        ferma()
        inCorso = contenuto
        errore = onErrore

        when (contenuto.tipo) {
            "video" -> avviaVideo(contenuto, intestazioni)
            "immagine" -> avviaImmagine(contenuto, intestazioni)
            "audio" -> avviaAudio(contenuto, intestazioni)
            "youtube" -> avviaYouTube(contenuto, intestazioni)
            else -> fallisci("tipo di contenuto sconosciuto: ${contenuto.tipo}")
        }
    }

    private var errore: (String) -> Unit = {}

    private fun avviaVideo(contenuto: Contenuto, intestazioni: Map<String, String>) {
        mostraStrato(true)
        video.visibility = View.VISIBLE
        didascalia.text = contenuto.nome
        video.setVideoURI(Uri.parse(contenuto.url), intestazioni)
        video.setOnPreparedListener { it.isLooping = false }
        video.start()
    }

    private fun avviaImmagine(contenuto: Contenuto, intestazioni: Map<String, String>) {
        mostraStrato(true)
        didascalia.text = contenuto.nome
        // **Si scarica a mano, in un thread.** `ImageView` non sa prendere un
        // indirizzo, e con la chiave del dispositivo da mettere in testa alla
        // richiesta serve comunque passare di qui.
        val atteso = contenuto
        Thread {
            val byte = runCatching { scarica(contenuto.url, intestazioni) }
            activity.runOnUiThread {
                if (inCorso !== atteso) return@runOnUiThread   // nel frattempo è cambiato
                val dati = byte.getOrNull()
                if (dati == null) {
                    fallisci("immagine non scaricata: ${byte.exceptionOrNull()?.message}")
                    return@runOnUiThread
                }
                val mappa = BitmapFactory.decodeByteArray(dati, 0, dati.size)
                if (mappa == null) {
                    fallisci("il file non è un'immagine leggibile")
                    return@runOnUiThread
                }
                immagine.setImageBitmap(mappa)
                immagine.visibility = View.VISIBLE
                orologio.postDelayed(scadenzaImmagine, contenuto.secondi * 1000L)
            }
        }.start()
    }

    private fun avviaAudio(contenuto: Contenuto, intestazioni: Map<String, String>) {
        // Niente strato: la faccia resta, e la frase sotto dice cosa sta suonando.
        val lettore = MediaPlayer()
        suono = lettore
        Thread {
            val esito = runCatching {
                lettore.setDataSource(activity, Uri.parse(contenuto.url), intestazioni)
                lettore.prepare()
            }
            activity.runOnUiThread {
                if (suono !== lettore) return@runOnUiThread
                if (esito.isFailure) {
                    fallisci("audio non riproducibile: ${esito.exceptionOrNull()?.message}")
                    return@runOnUiThread
                }
                lettore.setOnCompletionListener { concludi("audio finito") }
                lettore.start()
                schermoAcceso(true)
            }
        }.start()
    }

    private fun avviaYouTube(contenuto: Contenuto, intestazioni: Map<String, String>) {
        mostraStrato(true)
        web.visibility = View.VISIBLE
        didascalia.text = contenuto.nome
        // L'indirizzo non è quello di YouTube: è la pagina del lettore servita
        // dalla piattaforma. Il robot non sa — e non deve sapere — come si
        // incorpora un video; sa aprire una pagina e ascoltare cosa gli dice.
        web.loadUrl(contenuto.url, intestazioni)
    }

    /**
     * Quello che la pagina del lettore può dire al robot.
     *
     * Una WebView è l'unico posto del programma dove gira codice che non ho
     * scritto io — la IFrame API di YouTube — quindi questa superficie resta
     * **minima di proposito**: un metodo, che accetta una stringa e sa
     * riconoscerne due forme. Niente che tocchi il robot, la piattaforma o i
     * file. Se un giorno quella pagina venisse manomessa, il peggio che può
     * fare è dire «è finito» quando non è vero.
     */
    private inner class PonteJS {
        @JavascriptInterface
        fun evento(cosa: String) {
            // Arriva dal thread della WebView, non dal principale: toccare la
            // scena da qui senza rimbalzare è il modo di prendersi un
            // «Only the original thread that created a view hierarchy can
            // touch its views», che è già costato una sessione altrove.
            orologio.post {
                when {
                    cosa == "finito" -> concludi("video finito")
                    cosa.startsWith("errore:") ->
                        fallisci("il video non parte (${cosa.removePrefix("errore:")})")
                }
            }
        }
    }

    /**
     * Toglie di scena quello che c'è, senza dire che è finito.
     *
     * Vero se c'era davvero qualcosa: chi chiama deve poter distinguere «ho
     * fermato» da «non c'era niente da fermare», che sono due risposte diverse
     * a «basta».
     */
    fun ferma(): Boolean = fermaDentro()

    private fun fermaDentro(): Boolean {
        val cera = inCorso != null
        inCorso = null
        orologio.removeCallbacks(scadenzaImmagine)

        runCatching { video.stopPlayback() }
        video.visibility = View.GONE

        // `about:blank` e non solo nascondere: una WebView nascosta continua a
        // suonare. Lo schermo sarebbe pulito e la voce del video andrebbe
        // avanti dietro il volto del robot, che è il genere di guasto che fa
        // dubitare di tutto il resto.
        if (web.visibility != View.GONE) runCatching { web.loadUrl("about:blank") }
        web.visibility = View.GONE
        immagine.setImageDrawable(null)
        immagine.visibility = View.GONE

        suono?.let { lettore ->
            suono = null
            runCatching { lettore.stop() }
            runCatching { lettore.release() }
        }

        mostraStrato(false)
        schermoAcceso(false)
        return cera
    }

    /** Il contenuto è arrivato in fondo da solo. */
    private fun concludi(perché: String) {
        val nome = inCorso?.nome ?: return
        fermaDentro()
        Log.d(TAG, "$nome: $perché")
        onFinito(perché)
    }

    private fun fallisci(motivo: String) {
        fermaDentro()
        Log.w(TAG, motivo)
        errore(motivo)
    }

    private fun mostraStrato(visibile: Boolean) {
        strato.visibility = if (visibile) View.VISIBLE else View.GONE
        schermoAcceso(visibile)
    }

    /**
     * Mentre un contenuto è in scena lo schermo non si spegne.
     *
     * Un video di quattro minuti guardato senza toccare niente è esattamente il
     * caso in cui Android decide che l'utente se n'è andato.
     */
    private fun schermoAcceso(tienilo: Boolean) {
        val bandiera = WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
        if (tienilo) activity.window.addFlags(bandiera) else activity.window.clearFlags(bandiera)
    }

    private fun scarica(indirizzo: String, intestazioni: Map<String, String>): ByteArray {
        val connessione = (URL(indirizzo).openConnection() as HttpURLConnection).apply {
            connectTimeout = 5_000
            readTimeout = 15_000
            intestazioni.forEach { (chiave, valore) -> setRequestProperty(chiave, valore) }
        }
        try {
            if (connessione.responseCode !in 200..299) {
                throw IllegalStateException("HTTP ${connessione.responseCode}")
            }
            val fuori = ByteArrayOutputStream()
            connessione.inputStream.use { dentro ->
                val buffer = ByteArray(16 * 1024)
                while (true) {
                    val quanti = dentro.read(buffer)
                    if (quanti < 0) break
                    fuori.write(buffer, 0, quanti)
                    if (fuori.size() > LIMITE_IMMAGINE) {
                        throw IllegalStateException("immagine troppo grande")
                    }
                }
            }
            return fuori.toByteArray()
        } finally {
            connessione.disconnect()
        }
    }

    private companion object {
        const val TAG = "DomusMind.Scena"

        /** Una fotografia da guardare su uno schermo da tablet non pesa di più. */
        const val LIMITE_IMMAGINE = 20 * 1024 * 1024

        /**
         * La fascia in fondo che resta della scena, sotto la WebView.
         *
         * Grossa abbastanza da trovarla con un dito senza guardare, perché chi
         * la usa ha le mani sporche e sta guardando la pentola. In punti e non
         * in dp: questo robot ha uno schermo solo, e una conversione in più
         * sarebbe precisione finta.
         */
        const val FASCIA_PER_USCIRE_PX = 90
    }
}
