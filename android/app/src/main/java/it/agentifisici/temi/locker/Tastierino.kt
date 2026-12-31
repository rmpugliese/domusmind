package it.agentifisici.temi.locker

import android.app.Dialog
import android.content.Context
import android.graphics.Color
import android.os.Bundle
import android.os.SystemClock
import android.view.Gravity
import android.widget.Button
import android.widget.GridLayout
import android.widget.LinearLayout
import android.widget.TextView

/**
 * Il tastierino che protegge i farmaci.
 *
 * **Digitato, mai pronunciato.** Un codice detto ad alta voce in una stanza
 * dove c'è la persona da cui vuoi proteggere le medicine non è un codice: per
 * questo si passa di qui e non da `ask`, che è la via della voce.
 *
 * Il codice sta nelle preferenze del robot, accanto al PIN della
 * configurazione, e **non esce mai di lì**: non nel manifest, non nel battito,
 * non nelle note di casa. Se stesse nella conoscenza della piattaforma
 * finirebbe nel prompt del modello, e il robot potrebbe pronunciarlo
 * rispondendo a una domanda — una serratura con la chiave scritta sopra.
 *
 * **Senza codice configurato non si apre niente.** L'assenza vale come
 * chiusura, non come «nessuna protezione»: un armadietto di farmaci lasciato
 * libero da una configurazione dimenticata è il guasto peggiore che questa
 * schermata possa produrre.
 */
class Tastierino(
    context: Context,
    private val titolo: String,
    /** Verifica il codice **senza mai riceverlo**: qui dentro non c'è niente da leggere. */
    private val codiceCorretto: (String) -> Boolean,
    private val impostato: Boolean,
    private val log: (String) -> Unit,
    private val onEsito: (Boolean) -> Unit,
) : Dialog(context) {

    private var digitato = StringBuilder()
    private lateinit var puntini: TextView
    private lateinit var messaggio: TextView

    override fun onCreate(salvato: Bundle?) {
        super.onCreate(salvato)
        setCancelable(true)
        setOnCancelListener {
            log("[cassettiera] codice: annullato")
            onEsito(false)
        }

        puntini = TextView(context).apply {
            textSize = 40f
            setTextColor(Color.parseColor("#40E0D0"))
            gravity = Gravity.CENTER
            minHeight = 90
        }
        messaggio = TextView(context).apply {
            textSize = 16f
            setTextColor(Color.parseColor("#8E5A3E"))
            gravity = Gravity.CENTER
        }

        val tasti = GridLayout(context).apply {
            columnCount = 3
            for (n in 1..9) addView(tasto("$n") { premi("$n") })
            addView(tasto("←") { cancella() })
            addView(tasto("0") { premi("0") })
            addView(tasto("OK") { verifica() })
        }

        setContentView(
            LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(50, 40, 50, 40)
                setBackgroundColor(Color.parseColor("#141817"))
                addView(TextView(context).apply {
                    text = titolo
                    textSize = 20f
                    setTextColor(Color.WHITE)
                    gravity = Gravity.CENTER
                })
                addView(puntini)
                addView(messaggio)
                addView(tasti)
            }
        )
    }

    private fun tasto(testo: String, azione: () -> Unit) =
        Button(context).apply {
            text = testo
            textSize = 26f
            minWidth = 150
            minHeight = 120
            setOnClickListener { azione() }
        }

    private fun premi(cifra: String) {
        if (digitato.length >= MASSIME_CIFRE) return
        digitato.append(cifra)
        // **Pallini, non cifre.** Chi sta accanto al robot vede lo schermo.
        puntini.text = "●".repeat(digitato.length)
        messaggio.text = ""
    }

    private fun cancella() {
        if (digitato.isNotEmpty()) digitato.deleteCharAt(digitato.length - 1)
        puntini.text = "●".repeat(digitato.length)
    }

    private fun verifica() {
        val bloccatoPer = bloccoResiduoMs()
        if (bloccatoPer > 0) {
            messaggio.text = "Troppi tentativi. Riprova fra ${bloccatoPer / 1000 + 1} secondi."
            return
        }

        if (!impostato) {
            // Non è un rifiuto del codice: è che non ce n'è uno. Va detto in
            // modo diverso, se no chi ce l'ha giusto pensa di sbagliarlo.
            log("[cassettiera] codice non configurato: apertura rifiutata")
            messaggio.text = "Nessun codice impostato. Va messo in configurazione."
            return
        }

        if (codiceCorretto(digitato.toString())) {
            sbagliati = 0
            log("[cassettiera] codice corretto")
            dismiss()
            onEsito(true)
            return
        }

        sbagliati++
        digitato = StringBuilder()
        puntini.text = ""
        // **Ogni tentativo lascia una traccia**, anche quelli sbagliati: su un
        // armadietto di farmaci sapere che qualcuno ha provato tre volte vale
        // quanto sapere chi l'ha aperto.
        log("[cassettiera] codice errato (tentativo $sbagliati)")

        if (sbagliati >= TENTATIVI_PRIMA_DEL_BLOCCO) {
            bloccatoFinoA = SystemClock.elapsedRealtime() + BLOCCO_MS
            sbagliati = 0
            messaggio.text = "Troppi tentativi. Aspetta ${BLOCCO_MS / 1000} secondi."
            log("[cassettiera] bloccato per ${BLOCCO_MS / 1000} secondi")
        } else {
            messaggio.text = "Codice errato."
        }
    }

    private fun bloccoResiduoMs(): Long =
        (bloccatoFinoA - SystemClock.elapsedRealtime()).coerceAtLeast(0)

    companion object {
        /**
         * Il blocco è **condiviso e sopravvive alla finestra**: chiuderla e
         * riaprirla è la prima cosa che farebbe chi prova a indovinare, e un
         * contatore azzerato a ogni apertura non conterebbe niente.
         *
         * Senza pausa, quattro cifre sono diecimila tentativi e una persona
         * annoiata ci arriva. Con trenta secondi ogni tre errori diventano
         * ventotto ore, e non è più una strada.
         */
        private var sbagliati = 0
        private var bloccatoFinoA = 0L

        const val MASSIME_CIFRE = 8
        const val TENTATIVI_PRIMA_DEL_BLOCCO = 3
        const val BLOCCO_MS = 30_000L
    }
}
