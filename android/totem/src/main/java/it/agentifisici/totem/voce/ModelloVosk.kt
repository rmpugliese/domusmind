package it.agentifisici.totem.voce

import android.content.Context
import android.util.Log
import java.io.File

/**
 * Tira fuori il modello di Vosk dall'APK e lo posa sul disco.
 *
 * **Perché serve un passaggio in più.** Vosk vuole dei file veri da aprire,
 * e dentro un APK i file non sono veri: sono voci di un archivio. Vanno
 * copiati una volta, al primo avvio.
 *
 * **Perché sta nell'APK e non accanto.** La via breve sarebbe stata copiarlo
 * con `adb` nella cartella dell'applicazione. Non si può: in
 * `Android/data/<pacchetto>/files` adb crea file ma **non sottocartelle**
 * — `secure_mkdirs failed` — e il modello ne ha quattro. Dentro l'APK il
 * problema non esiste, il modello sopravvive a una reinstallazione, e il
 * Totem resta un apparecchio che funziona senza che nessuno gli prepari
 * niente a mano.
 *
 * Il prezzo è un pacchetto di una quarantina di MB.
 */
object ModelloVosk {

    private const val TAG = "Totem.Modello"
    private const val NEGLI_ASSET = "modello-it"
    private const val SUL_DISCO = "modello-it"

    /** Scritto a copia finita. Senza, una copia interrotta sembrerebbe buona. */
    private const val FATTO = ".completo"

    /** Dove finisce, o null se la copia non riesce. */
    fun prepara(contesto: Context, log: (String) -> Unit): File? {
        val destinazione = File(contesto.filesDir, SUL_DISCO)
        if (File(destinazione, FATTO).exists()) return destinazione

        // Una copia lasciata a metà da un avvio precedente non si riusa.
        if (destinazione.exists()) destinazione.deleteRecursively()

        return try {
            val inizio = System.currentTimeMillis()
            val quanti = copia(contesto, NEGLI_ASSET, destinazione)
            File(destinazione, FATTO).writeText("")
            log("modello: $quanti file in ${System.currentTimeMillis() - inizio} ms")
            destinazione
        } catch (errore: Exception) {
            Log.e(TAG, "il modello non si copia", errore)
            log("modello: copia fallita — ${errore.message}")
            destinazione.deleteRecursively()
            null
        }
    }

    private fun copia(contesto: Context, da: String, a: File): Int {
        val figli = contesto.assets.list(da) ?: return 0
        // Una voce senza figli è un file; con figli, una cartella. L'AssetManager
        // non offre un modo diretto di distinguerli.
        if (figli.isEmpty()) {
            a.parentFile?.mkdirs()
            contesto.assets.open(da).use { sorgente ->
                a.outputStream().use { sorgente.copyTo(it) }
            }
            return 1
        }
        a.mkdirs()
        return figli.sumOf { copia(contesto, "$da/$it", File(a, it)) }
    }
}
