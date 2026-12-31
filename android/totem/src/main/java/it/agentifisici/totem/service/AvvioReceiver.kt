package it.agentifisici.totem.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log

/**
 * Rimette in servizio il Totem dopo un riavvio del telefono.
 *
 * Non è un accessorio: è ciò che distingue un apparecchio da
 * un'applicazione. Dopo un blackout nessuno va in cucina a sbloccare un
 * telefono e toccare un'icona — e una casa che resta muta finché qualcuno non
 * se ne accorge non è una casa su cui si può contare.
 *
 * **Due limiti misurati il 30 dicembre 2026, e vanno letti insieme.**
 *
 * Il primo è di Android e non si aggira: `BOOT_COMPLETED` **non arriva finché
 * il telefono non viene sbloccato la prima volta**. Dopo un blackout il Totem
 * resta fermo finché una persona non va a sbloccarlo. Si è scelto di
 * accettarlo: le alternative erano togliere il blocco schermo, o spostare la
 * chiave della piattaforma in una memoria non protetta dal blocco.
 *
 * Il secondo era nostro: far partire il servizio **non** fa comparire il
 * volto, e il risultato era un Totem che parlava a schermo vuoto.
 */
class AvvioReceiver : BroadcastReceiver() {

    override fun onReceive(contesto: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        Log.i("Totem.Avvio", "telefono riavviato: rimetto in servizio il Totem")
        // `daAvvio` non e` un dettaglio: dice al servizio che **nessuno ha
        // toccato un'icona**, quindi non c'e` nessuna finestra in arrivo e il
        // volto va chiamato a mano.
        TotemService.avvia(contesto, daAvvio = true)
    }
}
