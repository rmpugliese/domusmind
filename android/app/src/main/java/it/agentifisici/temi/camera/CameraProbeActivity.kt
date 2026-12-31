package it.agentifisici.temi.camera

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.SurfaceTexture
import android.hardware.Camera
import android.os.Bundle
import android.util.Log
import android.widget.Button
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView

/**
 * Prova di acquisizione immagini (§4.5 delle specifiche).
 *
 * L'SDK del temi **non espone la telecamera**: c'è `getMapImage()`, che è la
 * mappa, e la gestione dei media, ma nessuna API per scattare. La telecamera è
 * esposta solo per la telepresenza.
 *
 * Android però ne dichiara due e le vede libere, quindi la strada è l'API
 * Camera standard. Questa schermata serve a scoprire, sul robot vero:
 *
 * - quante telecamere ci sono e come sono orientate
 * - se si aprono davvero, o se il launcher se le tiene
 * - che risoluzione producono
 *
 * Si usa `android.hardware.Camera`, deprecata ma presente e molto più breve di
 * camera2: per una prova che deve dare una risposta, non per il codice finale.
 *
 * **L'immagine resta sul robot.** Viene mostrata a schermo e mai inviata da
 * nessuna parte: è casa di qualcuno, e una prova tecnica non è una buona
 * ragione per far uscire una fotografia.
 */
class CameraProbeActivity : Activity() {

    private lateinit var esito: TextView
    private lateinit var anteprima: ImageView
    private var indiceCorrente = 0

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(costruisciSchermata())

        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.CAMERA), 1)
            scrivi("Chiedo il permesso di usare la telecamera…")
        } else {
            descriviTelecamere()
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) {
            descriviTelecamere()
        } else {
            scrivi("Permesso negato: senza, non si può provare niente.")
        }
    }

    private fun descriviTelecamere() {
        val quante = Camera.getNumberOfCameras()
        scrivi("Telecamere dichiarate: $quante")
        for (i in 0 until quante) {
            val info = Camera.CameraInfo()
            Camera.getCameraInfo(i, info)
            val posizione =
                if (info.facing == Camera.CameraInfo.CAMERA_FACING_FRONT) "frontale" else "posteriore"
            scrivi("  $i · $posizione, orientamento ${info.orientation}°")
        }
    }

    /**
     * Apre, scatta, mostra. Ogni passo è separato perché è il punto in cui può
     * fallire che ci interessa: aprire, ottenere l'anteprima, o lo scatto.
     */
    private fun scatta(indice: Int) {
        scrivi("── telecamera $indice ──")
        var camera: Camera? = null
        try {
            camera = Camera.open(indice)
            scrivi("  aperta")

            val parametri = camera.parameters
            val dimensione = parametri.supportedPictureSizes.maxByOrNull { it.width * it.height }
            if (dimensione != null) {
                parametri.setPictureSize(dimensione.width, dimensione.height)
                camera.parameters = parametri
                scrivi("  risoluzione massima: ${dimensione.width}×${dimensione.height}")
            }

            // Su Android serve una destinazione per l'anteprima prima di poter
            // scattare, anche se l'anteprima non la guarda nessuno.
            camera.setPreviewTexture(SurfaceTexture(0))
            camera.startPreview()
            scrivi("  anteprima avviata")

            camera.takePicture(null, null) { dati, macchina ->
                macchina.stopPreview()
                macchina.release()
                mostra(dati)
            }
        } catch (errore: Exception) {
            Log.e(TAG, "telecamera $indice", errore)
            scrivi("  FALLITA: ${errore.javaClass.simpleName}: ${errore.message}")
            camera?.release()
        }
    }

    private fun mostra(dati: ByteArray) {
        val bitmap = BitmapFactory.decodeByteArray(dati, 0, dati.size)
        if (bitmap == null) {
            scrivi("  scatto ottenuto ma non decodificabile (${dati.size} byte)")
            return
        }
        scrivi("  SCATTO RIUSCITO: ${bitmap.width}×${bitmap.height}, ${dati.size / 1024} KB")
        runOnUiThread { anteprima.setImageBitmap(bitmap) }
    }

    // ── interfaccia ─────────────────────────────────────────────────────────

    private fun costruisciSchermata(): LinearLayout {
        esito = TextView(this).apply {
            textSize = 17f
            setTextColor(Color.WHITE)
        }
        anteprima = ImageView(this).apply {
            layoutParams = LinearLayout.LayoutParams(-1, 0, 1f)
            adjustViewBounds = true
        }

        val pulsanti = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            for (i in 0 until maxOf(Camera.getNumberOfCameras(), 1)) {
                addView(
                    Button(this@CameraProbeActivity).apply {
                        text = "Scatta con $i"
                        textSize = 17f
                        setOnClickListener { indiceCorrente = i; scatta(i) }
                    }
                )
            }
        }

        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(50, 40, 50, 40)
            setBackgroundColor(Color.BLACK)

            // In cima, prima di tutto il resto: in kiosk mode non c'è il tasto
            // indietro di sistema. L'avevo messo in PIN e Configurazione e
            // dimenticato qui — con il risultato che da questa schermata non si
            // usciva più.
            addView(
                Button(this@CameraProbeActivity).apply {
                    text = "◀  Torna alla configurazione"
                    textSize = 19f
                    setOnClickListener { finish() }
                }
            )

            addView(
                TextView(this@CameraProbeActivity).apply {
                    text = "Prova telecamera"
                    textSize = 26f
                    setTextColor(Color.parseColor("#40E0D0"))
                }
            )
            addView(pulsanti)
            addView(esito)
            addView(anteprima)
        }
    }

    private fun scrivi(riga: String) = runOnUiThread {
        Log.d(TAG, riga)
        esito.append("$riga\n")
    }

    private companion object {
        const val TAG = "DomusMind.Telecamera"
    }
}
