package it.agentifisici.temi.config

import android.app.Activity
import android.util.Log
import com.robotemi.sdk.Robot
import com.robotemi.sdk.permission.Permission

/**
 * I permessi che si chiedono a **temi**, non ad Android.
 *
 * Sono una categoria a parte e si comportano male: senza il permesso, la
 * chiamata corrispondente **non solleva niente e non fa niente**. Nessun
 * errore, nessun ritorno negativo — `setDetectionModeOn()` risponde «riuscito»
 * e `getMapData()` restituisce una lista vuota.
 *
 * È così che la rilevazione di presenza è stata creduta impossibile per mesi.
 *
 * Perché stanno qui e non in una sonda: fin qui i permessi li ho concessi io
 * da riga di comando. **Dopo un ripristino del robot nessuno saprebbe come
 * rifarlo**, e le funzioni che ne dipendono tornerebbero a tacere senza dire
 * perché. Un permesso che si può concedere solo da `adb` è una funzione che
 * non esiste.
 *
 * ⚠️ Perché `requestPermissions()` apra qualcosa, il permesso deve **anche**
 * essere dichiarato nel manifest sotto `com.robotemi.sdk.metadata.PERMISSIONS`.
 * Se manca, la chiamata torna senza errore e scrive solo in logcat «There is no
 * valid permission in metadata» — un messaggio che nessuno legge.
 */
object PermessiTemi {

    /**
     * Quelli che ci servono, con il perché — che è ciò che va detto a chi deve
     * decidere se concederli.
     */
    private val VOLUTI = listOf(
        Permission.SETTINGS to "rilevamento di presenza",
        Permission.MAP to "sapere in quale stanza si trova",
    )

    fun chiedi(activity: Activity) {
        val mancanti = VOLUTI.map { it.first }.filter { !concesso(it) }
        if (mancanti.isEmpty()) {
            Log.d(TAG, "tutti i permessi sono già concessi")
            return
        }
        Log.d(TAG, "chiedo ${mancanti.map { it.name }}")
        runCatching { Robot.getInstance().requestPermissions(mancanti, RICHIESTA) }
            .onFailure { Log.w(TAG, "requestPermissions ha fallito", it) }
    }

    /** Una riga per schermo, leggibile da chi non sa cosa sia un permesso. */
    fun descrivi(): String = VOLUTI.joinToString("\n") { (permesso, aCosaServe) ->
        val segno = if (concesso(permesso)) "✓" else "✗"
        "$segno  $aCosaServe"
    }

    fun tuttiConcessi(): Boolean = VOLUTI.all { concesso(it.first) }

    /**
     * Se il permesso sulla mappa c'è.
     *
     * Serve alla misura del traguardo 0 di OCIO: `getMapData()` legge dal
     * content provider di temi, e senza permesso **non fallisce — torna
     * vuoto**. Distinguere «non concesso» da «non c'è mappa» è l'unica ragione
     * per cui questa riga esiste.
     */
    fun mappaConcessa(): Boolean = concesso(Permission.MAP)

    private fun concesso(permesso: Permission): Boolean = runCatching {
        Robot.getInstance().checkSelfPermission(permesso) == Permission.GRANTED
    }.getOrDefault(false)

    private const val TAG = "DomusMind.Permessi"
    private const val RICHIESTA = 1
}
