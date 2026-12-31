package it.agentifisici.temi.ui

import android.app.Activity
import android.graphics.Color
import android.os.Bundle
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView

/**
 * Le espressioni del robot, una alla volta, per guardarle in faccia.
 *
 * Non è una prova temporanea come quelle che ogni tanto compaiono e spariscono:
 * il volto è l'unica parte di questo sistema che **si giudica a occhio**, e
 * l'unico modo di vedere «assonnato» sul robot vero sarebbe altrimenti
 * aspettare che la batteria scenda sotto il quindici per cento. Una schermata
 * che le mostra tutte in dieci secondi vale la trentina di righe che costa.
 *
 * Tocco: espressione successiva. Il pulsante in alto muove la bocca, per vedere
 * come parla senza dovergli far dire qualcosa.
 *
 * Si può anche aprire su una precisa, da riga di comando:
 *
 *     adb shell am start -n it.agentifisici.temi/.ui.ProvaVoltoActivity --ei quale 7
 *
 * Serve perché questa app **è la schermata iniziale del robot**: il launcher la
 * rimette in primo piano da solo dopo un secondo, e una prova fatta a tocchi
 * successivi finisce per fotografare la schermata principale invece del volto.
 */
class ProvaVoltoActivity : Activity() {

    private val espressioni = Espressione.values()
    private var indice = 0
    private var parla = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        indice = intent.getIntExtra("quale", 0).coerceIn(0, espressioni.size - 1)

        val volto = Volto(this).apply { mostra(espressioni[indice]) }

        val nome = TextView(this).apply {
            textSize = 30f
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            text = etichetta(espressioni[indice])
        }

        val bocca = Button(this).apply {
            text = "Muovi la bocca"
            textSize = 18f
            setOnClickListener {
                parla = !parla
                volto.parla(parla)
                text = if (parla) "Ferma la bocca" else "Muovi la bocca"
            }
        }

        setContentView(
            LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundColor(Color.BLACK)
                setPadding(40, 20, 40, 40)

                addView(
                    LinearLayout(this@ProvaVoltoActivity).apply {
                        orientation = LinearLayout.HORIZONTAL
                        addView(
                            Button(this@ProvaVoltoActivity).apply {
                                text = "◀  Indietro"
                                textSize = 18f
                                setOnClickListener { finish() }
                            },
                            LinearLayout.LayoutParams(0, -2, 1f),
                        )
                        addView(bocca, LinearLayout.LayoutParams(0, -2, 1f))
                    }
                )

                addView(volto, LinearLayout.LayoutParams(-1, 0, 1f))
                addView(nome)
                addView(
                    TextView(this@ProvaVoltoActivity).apply {
                        textSize = 18f
                        setTextColor(Color.parseColor("#777777"))
                        gravity = Gravity.CENTER
                        text = "Tocca il volto per l'espressione successiva"
                    }
                )

                isClickable = true
                setOnClickListener {
                    indice = (indice + 1) % espressioni.size
                    volto.mostra(espressioni[indice])
                    nome.text = etichetta(espressioni[indice])
                }
            }
        )
    }

    /** Il nome dell'espressione e **quando** il robot la fa: senza, è un catalogo. */
    private fun etichetta(espressione: Espressione): String = when (espressione) {
        Espressione.CALMA -> "CALMA — a riposo, in attesa"
        Espressione.ASCOLTO -> "ASCOLTO — microfono aperto"
        Espressione.PENSIERO -> "PENSIERO — sta interrogando la piattaforma"
        Espressione.PAROLA -> "PAROLA — sta rispondendo"
        Espressione.MOVIMENTO -> "MOVIMENTO — si sta spostando"
        Espressione.CONTENTO -> "CONTENTO — è arrivato a destinazione"
        Espressione.PERPLESSO -> "PERPLESSO — qualcosa non ha funzionato"
        Espressione.ASSONNATO -> "ASSONNATO — batteria sotto il 15%"
        Espressione.DORME -> "DORME — alla base, in carica"
    }
}
