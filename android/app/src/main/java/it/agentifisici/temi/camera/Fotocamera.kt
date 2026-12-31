package it.agentifisici.temi.camera

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.graphics.SurfaceTexture
import android.hardware.Camera
import android.util.Log
import java.io.ByteArrayOutputStream

/**
 * Scatta una fotografia, senza interfaccia.
 *
 * L'SDK del temi **non espone la telecamera** (§4.5): c'è `getMapImage()`, che
 * è la mappa, e la telepresenza. Le immagini si prendono con la normale API
 * Camera di Android, verificata sul robot vero — due telecamere, 4208×3120,
 * circa quattro secondi per scatto.
 *
 * Si usa `android.hardware.Camera`, deprecata ma presente su Android 6 e molto
 * più breve di camera2. Funziona senza schermo: basta una `SurfaceTexture`
 * fittizia, ed è ciò che permette di scattare da un servizio.
 *
 * **L'immagine viene rimpicciolita prima di uscire dal robot.** Tredici
 * megapixel sono un'enormità rispetto a quello che serve per capire cosa c'è in
 * una stanza: pesano sulla rete, sul disco della piattaforma e sulla memoria di
 * un tablet del 2020, senza dare niente in più a un modello di visione.
 */
class Fotocamera(
    private val context: Context,
    private val log: (String) -> Unit,
) {

    /**
     * @param indice quale telecamera: 0 posteriore, 1 frontale.
     * @param onScatto riceve il JPEG già ridimensionato.
     */
    fun scatta(
        indice: Int = POSTERIORE,
        onScatto: (jpeg: ByteArray, larghezza: Int, altezza: Int) -> Unit,
        onErrore: (String) -> Unit,
    ) {
        // **Il permesso si controlla prima, o l'errore mente.**
        //
        // Senza `CAMERA` concesso, `Camera.open()` non dice «manca il
        // permesso»: dice *«Fail to connect to camera service»*, che suona
        // come un guasto hardware e manda a cercare un cavo. È successo il 9
        // settembre — la fotocamera era libera, il servizio funzionava, e il
        // permesso era stato revocato da Android.
        if (context.checkSelfPermission(Manifest.permission.CAMERA)
            != PackageManager.PERMISSION_GRANTED
        ) {
            onErrore("manca il permesso fotocamera: va concesso all'app")
            return
        }

        var camera: Camera? = null
        try {
            camera = Camera.open(indice)

            // Il driver consegna il JPEG come lo vede il sensore, e sul temi il
            // sensore è capovolto: la prima foto vera è uscita sotto sopra.
            //
            // `CameraInfo.orientation` **non** dà la risposta giusta: dichiara
            // 90°, ma il driver ha già applicato la sua parte, e ruotando di 90
            // la foto è finita di traverso. Il valore che raddrizza davvero è
            // 180, misurato sul robot. Resta il ripiego su `CameraInfo` per
            // telecamere che non abbiamo provato — meglio un'ipotesi ragionata
            // che nessuna rotazione.
            val info = Camera.CameraInfo().also { Camera.getCameraInfo(indice, it) }
            val gradi = ROTAZIONE_MISURATA[indice] ?: info.orientation
            Log.i(TAG, "telecamera $indice: CameraInfo ${info.orientation}°, applico $gradi°")

            val parametri = camera.parameters
            parametri.supportedPictureSizes
                .maxByOrNull { it.width * it.height }
                ?.let { parametri.setPictureSize(it.width, it.height) }
            camera.parameters = parametri

            // Anche senza nessuno che la guardi, Android pretende una
            // destinazione per l'anteprima prima di poter scattare.
            camera.setPreviewTexture(SurfaceTexture(0))
            camera.startPreview()

            camera.takePicture(null, null) { dati, macchina ->
                runCatching {
                    macchina.stopPreview()
                    macchina.release()
                }
                rimpicciolisci(dati, gradi, onScatto, onErrore)
            }
        } catch (errore: Exception) {
            Log.e(TAG, "scatto fallito", errore)
            runCatching { camera?.release() }
            // Il caso più probabile è la telecamera occupata da una
            // videochiamata: vale la pena dirlo, non è un guasto.
            onErrore(errore.message ?: errore.javaClass.simpleName)
        }
    }

    /**
     * Ridimensiona senza mai caricare in memoria l'immagine intera.
     *
     * Un JPEG da 4208×3120 decodificato diventa **oltre cinquanta megabyte** di
     * bitmap: su un tablet del 2020 con la memoria che ha, è il modo più rapido
     * per far chiudere l'app. `inSampleSize` fa decodificare direttamente
     * ridotto, senza passare dall'originale.
     */
    private fun rimpicciolisci(
        dati: ByteArray,
        gradi: Int,
        onScatto: (ByteArray, Int, Int) -> Unit,
        onErrore: (String) -> Unit,
    ) {
        try {
            val misura = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(dati, 0, dati.size, misura)

            var fattore = 1
            while (maxOf(misura.outWidth, misura.outHeight) / (fattore * 2) >= LATO_MASSIMO) {
                fattore *= 2
            }

            val grezza: Bitmap = BitmapFactory.decodeByteArray(
                dati, 0, dati.size,
                BitmapFactory.Options().apply { inSampleSize = fattore },
            ) ?: return onErrore("immagine non decodificabile")

            // `inSampleSize` dimezza e basta: da 4208 px si arriva a 2104, che è
            // ancora il doppio del necessario (la prima foto pesava 394 KB
            // invece dei ~100 previsti). L'ultimo tratto va fatto a mano.
            val bitmap = raddrizzaERiduci(grezza, gradi)

            val uscita = ByteArrayOutputStream()
            bitmap.compress(Bitmap.CompressFormat.JPEG, QUALITA, uscita)
            val jpeg = uscita.toByteArray()

            log("  foto ${bitmap.width}×${bitmap.height}, ${jpeg.size / 1024} KB " +
                "(originale ${misura.outWidth}×${misura.outHeight}, ${dati.size / 1024} KB, " +
                "ruotata $gradi°)")

            val larghezza = bitmap.width
            val altezza = bitmap.height
            bitmap.recycle()
            onScatto(jpeg, larghezza, altezza)
        } catch (errore: OutOfMemoryError) {
            onErrore("memoria insufficiente per elaborare l'immagine")
        } catch (errore: Exception) {
            onErrore(errore.message ?: errore.javaClass.simpleName)
        }
    }

    /**
     * Rotazione e scala in un colpo solo.
     *
     * Sono la stessa operazione — una matrice — e farne due vorrebbe dire
     * tenere in memoria un bitmap intermedio in più, che su questo tablet è
     * proprio ciò che si cerca di evitare.
     */
    private fun raddrizzaERiduci(grezza: Bitmap, gradi: Int): Bitmap {
        val scala = LATO_MASSIMO.toFloat() / maxOf(grezza.width, grezza.height)
        if (gradi == 0 && scala >= 1f) return grezza

        val matrice = Matrix().apply {
            if (scala < 1f) postScale(scala, scala)
            if (gradi != 0) postRotate(gradi.toFloat())
        }
        val finita = Bitmap.createBitmap(grezza, 0, 0, grezza.width, grezza.height, matrice, true)
        if (finita !== grezza) grezza.recycle()
        return finita
    }

    companion object {
        private const val TAG = "DomusMind.Fotocamera"

        const val POSTERIORE = 0
        const val FRONTALE = 1

        /**
         * Di quanto va ruotato il JPEG, per telecamera, **misurato guardando la
         * foto** e non chiesto al sistema.
         *
         * La frontale non è ancora stata verificata: finché non lo è, non sta
         * qui dentro e si ricade su `CameraInfo`.
         */
        private val ROTAZIONE_MISURATA = mapOf(POSTERIORE to 180)

        /**
         * Lato lungo dell'immagine inviata.
         *
         * Abbondante per capire cosa c'è in una stanza e per qualunque modello
         * di visione, e circa un ventesimo del peso dell'originale.
         */
        private const val LATO_MASSIMO = 1280

        private const val QUALITA = 80
    }
}
