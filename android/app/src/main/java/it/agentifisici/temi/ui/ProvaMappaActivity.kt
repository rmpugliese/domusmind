package it.agentifisici.temi.ui

import android.app.Activity
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.util.Log
import android.view.Gravity
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.robotemi.sdk.Robot
import it.agentifisici.temi.config.PermessiTemi
import java.io.File

/**
 * Traguardo 0 di O.C.I.O.: **la mappa del robot esiste davvero?**
 *
 * Tutta la pagina «mappa» del cruscotto poggia su un'ipotesi mai verificata —
 * che `getMapData()` restituisca una griglia utilizzabile, con una scala
 * sensata e i punti con nome allineati alla pianta. Finora ne abbiamo letto le
 * firme nell'SDK, mai i dati.
 *
 * Se l'ipotesi è falsa la pianta va ridisegnata a mano, e cambia sia il piano
 * sia quello che si promette. Mezz'ora adesso invece che a metà lavoro: è lo
 * stesso ragionamento del traguardo 0 fatto sul telefono.
 *
 * **Non è una funzione, è uno strumento di misura.** Non dichiara niente al
 * manifest, non manda niente alla piattaforma, e non ha filtri di intent — la
 * lezione del pannello dei cassetti che si apriva da solo a ogni accensione
 * perché aveva dichiarato `USB_DEVICE_ATTACHED`.
 *
 * Le cinque domande, nell'ordine in cui contano:
 *
 * 1. la griglia arriva, e quanto pesa
 * 2. la scala è sensata — un corridoio misura quello che misura
 * 3. i punti con nome combaciano con le destinazioni di `goto_location`
 * 4. i piani esistono o è sempre uno solo
 * 5. com'è codificata la griglia, cioè cosa vuol dire un valore
 */
class ProvaMappaActivity : Activity() {

    private lateinit var rapporto: TextView

    override fun onCreate(stato: Bundle?) {
        super.onCreate(stato)

        rapporto = TextView(this).apply {
            setTextColor(Color.parseColor("#D0D0D0"))
            textSize = 13f
            typeface = Typeface.MONOSPACE
            setPadding(24, 16, 24, 48)
        }

        val colonna = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.BLACK)
            addView(TextView(this@ProvaMappaActivity).apply {
                text = "Traguardo 0 — la mappa"
                setTextColor(Color.parseColor("#40E0D0"))
                textSize = 24f
                gravity = Gravity.CENTER
                setPadding(0, 20, 0, 12)
            })
            addView(bottone("Rifai la misura") { misura() })
            addView(bottone("Chiedi i permessi a temi") { PermessiTemi.chiedi(this@ProvaMappaActivity) })
            addView(rapporto)
        }

        setContentView(ScrollView(this).apply {
            setBackgroundColor(Color.BLACK)
            addView(colonna, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        })

        misura()
    }

    private fun bottone(testo: String, azione: () -> Unit) =
        Button(this).apply {
            text = testo
            textSize = 17f
            setOnClickListener { azione() }
        }

    // ── la misura ───────────────────────────────────────────────────────────

    private fun misura() {
        rapporto.text = ""
        riga("Misura — ${java.text.SimpleDateFormat("dd/MM HH:mm:ss", java.util.Locale.ITALY).format(java.util.Date())}")

        val robot = Robot.getInstance()

        sezione("Permessi")
        val permesso = PermessiTemi.mappaConcessa()
        riga("  mappa concesso   $permesso")
        if (!permesso) {
            riga("")
            riga("  ⚠️  SENZA PERMESSO QUESTA MISURA NON VALE.")
            riga("  `getMapData()` tornerebbe vuoto, e vuoto per mancanza di")
            riga("  permesso è indistinguibile da vuoto per mancanza di mappa.")
            riga("  Premi «Chiedi i permessi a temi», accetta sul robot,")
            riga("  poi «Rifai la misura».")
            riga("")
            riga("→ NON CONCLUDO: la domanda non è ancora stata posta.")
            return
        }

        sezione("Mappe salvate")
        val mappe = runCatching { robot.getMapList() }.getOrNull()
        if (mappe == null) {
            riga("  getMapList() non risponde")
        } else {
            riga("  ${mappe.size} mappe")
            mappe.take(5).forEach { riga("    ${it}") }
        }

        sezione("Piani")
        riga("  multipiano abilitato  ${runCatching { robot.isMultiFloorEnabled() }.getOrNull()}")
        val piani = runCatching { robot.getAllFloors() }.getOrNull()
        riga("  getAllFloors()        ${piani?.size ?: "non risponde"}")
        piani?.forEach { p ->
            riga("    id=${p.id} «${p.name}» mapId=${p.mapId} location=${p.locations.size}")
        }
        riga("  piano corrente        ${runCatching { robot.getCurrentFloor()?.name }.getOrNull() ?: "non lo dice"}")

        // ── il cuore della misura ──
        sezione("getMapData()")
        val t = System.currentTimeMillis()
        val mappa = runCatching { robot.getMapData() }.getOrElse { errore ->
            riga("  ✗ ha sollevato ${errore.javaClass.simpleName}: ${errore.message}")
            riga("")
            riga("→ L'IPOTESI È FALSA: la pianta va disegnata a mano.")
            return
        }
        val durata = System.currentTimeMillis() - t

        if (mappa == null) {
            riga("  ✗ torna null dopo ${durata}ms")
            riga("")
            riga("→ L'IPOTESI È FALSA: la pianta va disegnata a mano.")
            return
        }
        riga("  risposta in ${durata}ms")
        riga("  mapId    ${mappa.mapId}")
        riga("  mapName  ${mappa.mapName}")

        sezione("Scala — la domanda che conta")
        val info = mappa.mapInfo
        if (info == null) {
            riga("  ✗ mapInfo assente: senza, i pixel non diventano metri")
        } else {
            riga("  width × height   ${info.width} × ${info.height} celle")
            riga("  resolution       ${info.resolution} m/cella")
            riga("  origine          ${info.originX}, ${info.originY}")
            val larghezzaM = info.width * info.resolution
            val altezzaM = info.height * info.resolution
            riga("")
            riga("  → l'area mappata misura ${"%.1f".format(larghezzaM)} × ${"%.1f".format(altezzaM)} metri")
            riga("     (se questo numero non somiglia alla casa, la scala è sbagliata)")
        }

        sezione("La griglia")
        val immagine = mappa.mapImage
        if (immagine == null) {
            riga("  ✗ mapImage assente")
        } else {
            riga("  rows × cols      ${immagine.rows} × ${immagine.cols}")
            riga("  typeId           ${immagine.typeId}   dt ${immagine.dt}")
            val base64 = runCatching { immagine.dataBase64 }.getOrNull()
            riga("  base64           ${base64?.length ?: "assente"} caratteri")

            val dati = runCatching { immagine.data }.getOrNull()
            if (dati == null) {
                riga("  ✗ data() non risponde")
            } else {
                riga("  celle            ${dati.size}")
                // **Come sono codificate le celle** è la domanda 5: senza saperlo
                // non si sa cosa disegnare. Un istogramma grezzo basta a capirlo.
                val distinti = dati.toHashSet()
                riga("  valori distinti  ${distinti.size}  min ${dati.minOrNull()}  max ${dati.maxOrNull()}")
                if (distinti.size <= 8) riga("  valori           ${distinti.sorted()}")
                salvaPgm(immagine.cols, immagine.rows, dati)
            }
        }

        sezione("Livelli")
        riga("  muri virtuali    ${mappa.virtualWalls?.size ?: 0}")
        riga("  percorsi verdi   ${mappa.greenPaths?.size ?: 0}")
        riga("  gomma            ${mappa.mapEraser?.size ?: 0}")

        // ── il controllo incrociato ──
        sezione("I punti con nome combaciano?")
        val nellaMappa = mappa.locations.orEmpty()
        val perNavigare = runCatching { robot.locations }.getOrElse { emptyList() }
        riga("  nella mappa      ${nellaMappa.size}")
        riga("  in goto_location ${perNavigare.size}")
        riga("")
        nellaMappa.take(20).forEach { strato ->
            val posa = strato.layerPoses?.firstOrNull()
            val nome = strato.layerId ?: "?"
            riga("    «$nome»  x=${posa?.x} y=${posa?.y} theta=${posa?.theta}")
        }
        riga("")
        riga("  destinazioni di navigazione:")
        perNavigare.take(20).forEach { riga("    «$it»") }
        riga("")
        riga("  → se i nomi combaciano, un punto toccato sulla pianta è già")
        riga("    un comando eseguibile, senza strato di traduzione.")

        sezione("Esito")
        val usabile = info != null && immagine != null && (immagine.rows > 0)
        riga(if (usabile) "→ L'IPOTESI REGGE: c'è una griglia con una scala."
             else "→ L'IPOTESI NON REGGE: manca la scala o la griglia.")
    }

    /**
     * Salva la griglia come PGM, il formato più stupido che esista: due righe
     * di intestazione e i byte.
     *
     * Serve per **guardarla**, che è l'unico modo di sapere se somiglia alla
     * casa. Un istogramma dice che i dati ci sono, non che sono una pianta.
     */
    private fun salvaPgm(cols: Int, rows: Int, dati: List<Int>) {
        if (cols <= 0 || rows <= 0 || dati.size < cols * rows) {
            riga("  ✗ griglia incoerente: non la salvo")
            return
        }
        val file = File(getExternalFilesDir(null), "mappa.pgm")
        runCatching {
            file.outputStream().buffered().use { uscita ->
                uscita.write("P5\n$cols $rows\n255\n".toByteArray())
                // **La codifica misurata, non supposta.** La griglia usa quattro
                // valori — `-1`, `0`, `70`, `100` — che sono la convenzione di
                // ROS: ignoto, libero, vicino a un ostacolo, occupato.
                //
                // Il primo tentativo li schiacciava con `coerceIn(0, 255)`, e
                // `-1` diventava `0`: **ignoto e libero finivano dello stesso
                // colore**. L'immagine si apriva, sembrava una pianta, e
                // dichiarava esplorato tutto ciò che non lo era.
                for (i in 0 until cols * rows) {
                    uscita.write(
                        when (dati[i]) {
                            -1 -> 128   // ignoto: grigio
                            0 -> 255    // libero: bianco
                            100 -> 0    // occupato: nero
                            else -> 60  // dintorni di un ostacolo
                        }
                    )
                }
            }
            riga("  salvata          ${file.absolutePath} (${file.length()} byte)")
        }.onFailure { riga("  ✗ salvataggio fallito: ${it.message}") }
    }

    // ── rapporto ────────────────────────────────────────────────────────────

    private fun sezione(titolo: String) {
        riga("")
        riga("── $titolo ${"─".repeat((44 - titolo.length).coerceAtLeast(2))}")
    }

    private fun riga(testo: String) {
        Log.i(TAG, testo)
        rapporto.append(testo + "\n")
    }

    private companion object {
        const val TAG = "DomusMind.Mappa"
    }
}
