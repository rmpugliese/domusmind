package it.agentifisici.temi.service

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log

/**
 * Riavvia il servizio dopo un riavvio del robot.
 *
 * Con la kiosk mode attiva l'app viene comunque aperta dal launcher come
 * schermata iniziale, quindi in condizioni normali questo è ridondante. Serve
 * per i casi in cui non lo è: kiosk mode disattivata, oppure un avvio in cui
 * il launcher ci mette molto ad arrivare alla home. Un robot di assistenza che
 * dopo un blackout resta muto finché qualcuno non tocca lo schermo è un robot
 * su cui non si può contare.
 */
class BootReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        Log.d("DomusMind.Avvio", "riavvio del robot: avvio il servizio")
        DomusMindService.avvia(context)
    }
}
