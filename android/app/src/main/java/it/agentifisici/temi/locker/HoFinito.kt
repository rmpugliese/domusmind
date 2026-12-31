package it.agentifisici.temi.locker

import android.app.Dialog
import android.content.Context
import android.graphics.Color
import android.os.Bundle
import android.os.CountDownTimer
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView

/**
 * Il cassetto è aperto: si aspetta che la persona dica di aver finito.
 *
 * **Esiste perché non c'è un sensore.** Il robot non ha nessun modo di
 * accorgersi che il cassetto è stato richiuso: il firmware sa soltanto cosa gli
 * è stato ordinato. Quindi o si aspetta un tempo a caso e si chiude sperando —
 * che è inventare — oppure lo dice la persona. Questo pulsante è la seconda.
 *
 * **Ma non si aspetta per sempre.** Chi carica i farmaci può essere chiamato
 * altrove, e un cassetto di medicine lasciato aperto tutta la notte è il danno
 * che questa funzione doveva evitare. Allo scadere il robot chiude da sé e lo
 * scrive nel registro, distinguendo le due cose: chiuso perché qualcuno ha
 * finito, o chiuso perché nessuno è tornato.
 *
 * Il conto alla rovescia è visibile: chi sta caricando deve sapere quanto tempo
 * ha, invece di trovarsi il cassetto che si richiude in mano.
 */
class HoFinito(
    context: Context,
    private val numero: Int,
    private val messaggio: String?,
    private val secondi: Int,
    private val onFine: (perTempo: Boolean) -> Unit,
) : Dialog(context) {

    private var conto: CountDownTimer? = null
    private lateinit var rimanente: TextView

    override fun onCreate(salvato: Bundle?) {
        super.onCreate(salvato)
        // Non si chiude toccando fuori: il cassetto è aperto, e uscire di qui
        // per sbaglio lo lascerebbe aperto senza che nessuno lo sappia.
        setCancelable(false)

        rimanente = TextView(context).apply {
            textSize = 16f
            setTextColor(Color.parseColor("#8A8A8A"))
            gravity = Gravity.CENTER
        }

        setContentView(
            LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(60, 50, 60, 50)
                setBackgroundColor(Color.parseColor("#141817"))
                addView(TextView(context).apply {
                    text = "Cassetto $numero aperto"
                    textSize = 26f
                    setTextColor(Color.parseColor("#40E0D0"))
                    gravity = Gravity.CENTER
                })
                if (!messaggio.isNullOrBlank()) {
                    addView(TextView(context).apply {
                        text = messaggio
                        textSize = 19f
                        setTextColor(Color.WHITE)
                        gravity = Gravity.CENTER
                        setPadding(0, 20, 0, 20)
                    })
                }
                addView(Button(context).apply {
                    text = "Ho finito — chiudi"
                    textSize = 24f
                    minHeight = 150
                    setOnClickListener { concludi(perTempo = true) }
                })
                addView(rimanente)
            }
        )

        conto = object : CountDownTimer(secondi * 1000L, 1000) {
            override fun onTick(quanto: Long) {
                rimanente.text = "Si richiude da solo fra ${quanto / 1000} secondi"
            }

            override fun onFinish() = concludi(perTempo = false)
        }.start()
    }

    private fun concludi(perTempo: Boolean) {
        conto?.cancel()
        conto = null
        runCatching { dismiss() }
        onFine(perTempo)
    }
}
