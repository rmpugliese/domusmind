package it.agentifisici.temi.locker

import android.app.Activity
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import it.agentifisici.temi.config.Impostazioni

/**
 * Sei pulsanti e un registro: la prova che **l'app** sa parlare all'Arduino.
 *
 * Non è una capacità, non tocca il manifest e non sa niente della piattaforma.
 * Esiste per rispondere a una domanda sola, prima di costruirci sopra qualunque
 * cosa: la shell di root del temi apre `/dev/ttyACM0` e muove i cassetti — ma
 * un'app normale quel nodo **non lo può aprire**, e deve passare dall'API USB
 * host chiedendo il permesso all'utente. Che la prima cosa funzioni non dice
 * niente sulla seconda, ed è il tipo di deduzione che in questo progetto è già
 * costato una mattinata.
 *
 * Si apre dalla **configurazione** — tocco prolungato sull'intestazione, PIN,
 * «Prova cassettiera» — e si torna indietro con il pulsante in alto: sul temi
 * non c'è un tasto indietro sotto lo schermo, e una schermata senza uscita su
 * un robot in kiosk si lascia solo riavviando l'applicazione.
 *
 * Resta raggiungibile anche da fuori, per provarla senza toccare il robot:
 *
 *     adb shell am start -n it.agentifisici.temi/.locker.ProvaCassettiActivity
 */
class ProvaCassettiActivity : Activity() {

    private lateinit var registro: TextView
    private lateinit var scorrimento: ScrollView
    private lateinit var cassettiera: Cassettiera
    private lateinit var impostazioni: Impostazioni

    override fun onCreate(salvato: Bundle?) {
        super.onCreate(salvato)

        registro = TextView(this).apply {
            textSize = 13f
            setTextColor(Color.parseColor("#B9B9B9"))
            typeface = Typeface.MONOSPACE
        }
        scorrimento = ScrollView(this).apply {
            addView(registro)
            layoutParams = LinearLayout.LayoutParams(-1, 0, 1f)
        }

        impostazioni = Impostazioni(this)
        val quanti = impostazioni.cassettiQuanti
        cassettiera = Cassettiera(this, ::annota, quanti)

        val pulsanti = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            addView(pulsante("Collega") {
                cassettiera.collega { pronta -> annota(if (pronta) "PRONTA" else "NON pronta") }
            })
            // Un paio di pulsanti per ogni cassetto che **esiste davvero**.
            for (n in 1..quanti) {
                // **Anche qui il codice.** Un pannello di prova che apre senza
                // chiederlo sarebbe una scorciatoia intorno alla serratura, e
                // le scorciatoie intorno alle serrature restano.
                addView(pulsante("Apri $n") { conCodice(n) { cassettiera.apri(n, ::annota) } })
                addView(pulsante("Chiudi $n") { cassettiera.chiudi(n, ::annota) })
            }
            addView(pulsante("Stato") {
                cassettiera.stato { stato ->
                    annota(
                        stato?.mapIndexed { i, aperto ->
                            "${i + 1}: ${if (aperto) "comandato aperto" else "chiuso"}"
                        }?.joinToString("   ")
                            ?: "stato non interpretabile"
                    )
                }
            })
        }

        setContentView(
            LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(40, 30, 40, 30)
                setBackgroundColor(Color.BLACK)
                // **Una via d'uscita che si vede.** Il temi non ha un tasto
                // «indietro» sotto lo schermo: senza un pulsante qui, l'unico
                // modo di tornare all'app sarebbe riavviarla — e chi apre una
                // schermata di prova su un robot in kiosk non deve restarci
                // dentro.
                addView(LinearLayout(this@ProvaCassettiActivity).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    addView(Button(this@ProvaCassettiActivity).apply {
                        text = "←  Indietro"
                        textSize = 16f
                        setOnClickListener { finish() }
                    })
                    addView(TextView(this@ProvaCassettiActivity).apply {
                        text = "   Prova cassettiera"
                        textSize = 22f
                        setTextColor(Color.parseColor("#40E0D0"))
                    })
                })
                addView(pulsanti, LinearLayout.LayoutParams(-1, -2))
                addView(scorrimento)
            }
        )

        // Si collega da sé all'apertura: se il permesso è già stato dato una
        // volta, la prova comincia senza toccare niente.
        cassettiera.collega { pronta -> annota(if (pronta) "PRONTA" else "NON pronta") }
    }

    override fun onDestroy() {
        super.onDestroy()
        cassettiera.scollega()
    }

    /** Il tastierino davanti a ogni apertura. La chiusura non lo chiede. */
    private fun conCodice(numero: Int, azione: () -> Unit) {
        Tastierino(
            this,
            "Codice per aprire il cassetto $numero",
            impostazioni::codiceCassettiCorretto,
            impostazioni.codiceCassettiImpostato,
            ::annota,
        ) { concesso -> if (concesso) azione() }.show()
    }

    private fun pulsante(testo: String, azione: () -> Unit) =
        Button(this).apply {
            text = testo
            textSize = 13f
            setOnClickListener { azione() }
        }

    /** Arriva da più thread: la vista si tocca solo da quello principale. */
    private fun annota(riga: String) = runOnUiThread {
        registro.append("$riga\n")
        scorrimento.post { scorrimento.fullScroll(ScrollView.FOCUS_DOWN) }
    }
}
