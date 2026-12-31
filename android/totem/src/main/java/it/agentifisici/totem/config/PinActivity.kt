package it.agentifisici.totem.config

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView

/**
 * Porta d'ingresso della configurazione.
 *
 * Due modi a seconda dello stato:
 *
 * - **PIN non ancora impostato** → lo si crea. Succede una volta.
 * - **PIN impostato** → lo si chiede.
 *
 * **Non è sicurezza, è protezione dagli incidenti.** Il Totem sta appeso dove
 * passa gente, e la configurazione è a portata di chiunque tenga il dito
 * premuto sullo schermo. Qualcuno che cambia per sbaglio l'indirizzo della
 * piattaforma produce un apparecchio che smette di funzionare senza che
 * nessuno sappia perché — e qui non c'è un terminale con cui cavarsela.
 */
class PinActivity : Activity() {

    private lateinit var impostazioni: Impostazioni
    private lateinit var messaggio: TextView
    private lateinit var campo: EditText

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        impostazioni = Impostazioni.di(this)

        // Niente PIN e niente accoppiamento: non c'è ancora niente da
        // proteggere, e sbarrare la strada renderebbe impossibile il primo
        // accoppiamento. Si passa.
        if (!impostazioni.pinImpostato && !impostazioni.accoppiato) {
            apriConfigurazione()
            return
        }
        setContentView(costruisci())
    }

    private fun costruisci(): LinearLayout {
        val creazione = !impostazioni.pinImpostato

        messaggio = TextView(this).apply {
            text = if (creazione) {
                "Scegli un PIN per proteggere la configurazione.\n" +
                    "Se lo dimentichi non c'è modo di recuperarlo: si azzerano i dati " +
                    "dell'app e si riaccoppia il Totem."
            } else {
                "Inserisci il PIN."
            }
            textSize = 20f
            setTextColor(Color.parseColor("#AAAAAA"))
            gravity = Gravity.CENTER
        }

        campo = EditText(this).apply {
            hint = "PIN"
            textSize = 30f
            gravity = Gravity.CENTER
            // Nero su chiaro: il campo di Android ha lo sfondo chiaro, e il
            // bianco lo renderebbe invisibile.
            setTextColor(Color.BLACK)
            setHintTextColor(Color.parseColor("#8A8A8A"))
            // **Il PIN si vede mentre lo si digita.** Il mascheramento
            // protegge da chi guarda alle spalle; qui il rischio vero è
            // sbagliare cifra su un touchscreen e non potersene accorgere. Lo
            // si inserisce in casa propria, poche volte l'anno.
            inputType = InputType.TYPE_CLASS_NUMBER
            setSingleLine()
            // Il tasto ✓ della tastiera vale il pulsante: la tastiera numerica
            // copre metà schermo e quello che sta sotto al campo diventa
            // irraggiungibile.
            imeOptions = EditorInfo.IME_ACTION_DONE
            setOnEditorActionListener { _, azione, _ ->
                if (azione == EditorInfo.IME_ACTION_DONE) { conferma(); true } else false
            }
        }

        val pulsante = Button(this).apply {
            text = if (creazione) "Imposta PIN" else "Conferma"
            textSize = 20f
            setOnClickListener { conferma() }
        }

        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(120, 60, 120, 40)
            setBackgroundColor(Color.BLACK)
            // La via d'uscita in cima, prima di qualunque campo.
            addView(
                Button(this@PinActivity).apply {
                    text = "◀  Annulla"
                    textSize = 20f
                    setOnClickListener { finish() }
                }
            )
            addView(
                TextView(this@PinActivity).apply {
                    text = "Configurazione"
                    textSize = 30f
                    setTextColor(Color.parseColor("#40E0D0"))
                    gravity = Gravity.CENTER
                }
            )
            addView(messaggio)
            addView(campo)
            addView(pulsante)
        }
    }

    private fun conferma() = if (impostazioni.pinImpostato) verifica() else crea()

    private fun crea() {
        val nuovo = campo.text.toString().trim()
        if (nuovo.length < LUNGHEZZA_MINIMA) {
            errore("Servono almeno $LUNGHEZZA_MINIMA cifre.")
            return
        }
        impostazioni.pin = nuovo
        apriConfigurazione()
    }

    private fun verifica() {
        if (impostazioni.pinCorretto(campo.text.toString().trim())) {
            apriConfigurazione()
        } else {
            campo.setText("")
            errore("PIN errato.")
        }
    }

    private fun errore(testo: String) {
        messaggio.text = testo
        messaggio.setTextColor(Color.parseColor("#E08040"))
    }

    private fun apriConfigurazione() {
        startActivity(Intent(this, ConfigActivity::class.java))
        finish()
    }

    private companion object {
        /**
         * Quattro cifre. Non è una gran difesa, ma la minaccia qui non è un
         * attaccante: è chi tocca lo schermo senza sapere cosa sta facendo.
         */
        const val LUNGHEZZA_MINIMA = 4
    }
}
