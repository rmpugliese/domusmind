package it.agentifisici.totem.config

import android.app.Activity
import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Intent
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import it.agentifisici.totem.BuildConfig
import it.agentifisici.totem.platform.PlatformClient
import it.agentifisici.totem.service.TotemService
import it.agentifisici.totem.voce.Orecchio
import it.agentifisici.totem.voce.Richiamo
import java.io.File

/**
 * Amministrazione del Totem: indirizzo, accoppiamento, ascolto, manutenzione.
 *
 * **Raggiungibile sempre**, non solo al primo avvio e non solo a dispositivo
 * non accoppiato: è l'unico posto da cui rimediare se la piattaforma cambia
 * indirizzo. Sul robot questo commento diceva «non c'è un terminale con cui
 * cavarsela»; qui vale di più, perché il telefono sta appeso al muro e
 * `adb` non sopravvive nemmeno a un riavvio.
 *
 * Rispetto a quella del robot mancano le prove che riguardano un corpo che
 * qui non c'è — mappa, cassettiera, permessi di temi — e c'è in più lo stato
 * del modello della parola di richiamo: è la cosa che su questo apparecchio
 * si può rompere **senza che si veda da fuori**, perché un Totem senza
 * modello funziona ancora, solo non risponde più al proprio nome.
 */
class ConfigActivity : Activity() {

    private lateinit var impostazioni: Impostazioni
    private lateinit var piattaforma: PlatformClient
    private lateinit var stato: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        impostazioni = Impostazioni.di(this)
        piattaforma = PlatformClient(
            endpoint = { impostazioni.endpoint },
            apiKey = { impostazioni.apiKey },
            deviceId = impostazioni.deviceId,
        )

        val campoEndpoint = EditText(this).apply {
            setText(impostazioni.endpoint)
            textSize = 22f
            setTextColor(Color.BLACK)
            inputType = InputType.TYPE_TEXT_VARIATION_URI
            setSingleLine()
        }

        val campoCodice = EditText(this).apply {
            hint = "6 cifre"
            textSize = 22f
            setTextColor(Color.BLACK)
            setHintTextColor(Color.parseColor("#8A8A8A"))
            inputType = InputType.TYPE_CLASS_NUMBER
            setSingleLine()
        }

        stato = TextView(this).apply {
            textSize = 20f
            setTextColor(Color.parseColor("#40E0D0"))
            setPadding(0, 30, 0, 0)
            text = descriviStato()
        }

        setContentView(
            // Incapsulata in uno ScrollView: la tastiera occupa metà schermo e
            // senza scorrimento i comandi in fondo sono irraggiungibili.
            ScrollView(this).apply { addView(
                LinearLayout(this@ConfigActivity).apply {
                    orientation = LinearLayout.VERTICAL
                    setPadding(60, 50, 60, 60)
                    setBackgroundColor(Color.BLACK)

                    // **Prima di tutto il resto: la via d'uscita.**
                    addView(bottone("◀  Torna alla schermata principale") { finish() })

                    addView(etichetta("Configurazione", 30f, "#40E0D0"))

                    addView(etichetta("Indirizzo della piattaforma", 18f, "#AAAAAA"))
                    addView(etichetta(
                        "Dove gira DomusMind. Oggi il NUC; il giorno in cui girerà su "
                            + "questo stesso telefono qui ci sarà 127.0.0.1.",
                        15f, "#7A7A7A"))
                    addView(campoEndpoint)
                    addView(bottone("Salva indirizzo") {
                        impostazioni.endpoint = campoEndpoint.text.toString()
                        mostra("Piattaforma: ${impostazioni.endpoint}")
                    })

                    addView(etichetta("Codice di accoppiamento", 18f, "#AAAAAA"))
                    addView(campoCodice)
                    addView(bottone("Accoppia") {
                        impostazioni.endpoint = campoEndpoint.text.toString()
                        val codice = campoCodice.text.toString().trim()
                        if (codice.length != 6) {
                            mostra("Serve un codice di 6 cifre.")
                        } else {
                            mostra("Accoppiamento in corso…")
                            piattaforma.accoppia(
                                codice = codice,
                                onChiave = { chiave ->
                                    impostazioni.apiKey = chiave
                                    runOnUiThread {
                                        campoCodice.setText("")
                                        mostra("Accoppiato.\n${descriviStato()}")
                                    }
                                },
                                onErrore = { errore ->
                                    runOnUiThread { mostra("Accoppiamento fallito: $errore") }
                                },
                            )
                        }
                    })

                    addView(etichetta("Come mettere il Totem in ascolto", 18f, "#AAAAAA"))
                    addView(etichetta(
                        "Due inneschi indipendenti. Le modifiche valgono al prossimo "
                            + "avvio dell'applicazione.",
                        15f, "#7A7A7A"))
                    addView(interruttore("Parola di richiamo — di' « ${Richiamo.PAROLA} »",
                        impostazioni.ascoltoConRichiamo) { impostazioni.ascoltoConRichiamo = it })
                    addView(etichetta(
                        "**Questo è l'unico interruttore vero sul microfono.** Spento, il "
                            + "Totem smette di ascoltare in continuo e si usa solo toccandolo: "
                            + "serve quando ci sono ospiti, o semplicemente quando non si vuole "
                            + "un microfono aperto in cucina.",
                        15f, "#7A7A7A"))
                    addView(interruttore("Tocco sul volto",
                        impostazioni.ascoltoConTocco) { impostazioni.ascoltoConTocco = it })
                    addView(etichetta(
                        "Spegnere tutti e due lascia un Totem che parla e obbedisce alla "
                            + "piattaforma ma non ascolta più nessuno.",
                        15f, "#7A7A7A"))

                    addView(etichetta("Riconoscimento vocale", 18f, "#AAAAAA"))
                    addView(etichetta(descriviLOrecchio(), 17f, "#FFFFFF"))

                    addView(etichetta("Identificativo e versione", 18f, "#AAAAAA"))
                    addView(etichetta(
                        "${impostazioni.deviceId}\nversione ${BuildConfig.VERSION_NAME}"
                            + "\nAndroid ${Build.VERSION.RELEASE} su ${Build.MODEL}",
                        18f, "#FFFFFF"))

                    addView(etichetta("Manutenzione", 18f, "#AAAAAA"))
                    addView(etichetta(
                        "Riavviare l'applicazione è il primo rimedio quando qualcosa si "
                            + "comporta in modo strano. Senza questo pulsante l'unico modo "
                            + "è riavviare il telefono — e dopo un riavvio il Totem resta "
                            + "fermo finché qualcuno non lo sblocca.",
                        15f, "#7A7A7A"))
                    addView(bottone("↻  Riavvia l'applicazione") { riavvia() })

                    addView(stato)
                }
            ) }
        )
    }

    /**
     * Cosa sa fare l'orecchio, **misurato adesso e non dedotto**.
     *
     * Un Totem senza il modello della parola di richiamo funziona ancora: si
     * tocca e risponde. Non risponde più al nome, e da fuori la differenza
     * sembra un guasto del microfono. Questa riga esiste per distinguerle in
     * tre secondi invece che con un cavo.
     */
    private fun descriviLOrecchio(): String {
        val cartella = File(filesDir, "modello-it")
        val quanti = cartella.listFiles()?.size ?: 0
        val modello = if (File(cartella, ".completo").exists())
            "modello della parola di richiamo: presente ($quanti voci)"
        else
            "modello della parola di richiamo: ASSENTE — il Totem non risponde al nome"
        val rete = if (Orecchio(this) {}.senzaRete())
            "trascrizione: funziona anche senza rete"
        else
            "trascrizione: ha bisogno della rete"
        return "$modello\n$rete"
    }

    /**
     * Chiude e riapre l'applicazione.
     *
     * Un processo non può riavviare se stesso: si programma l'apertura fra
     * mezzo secondo con la sveglia di sistema e **poi** si muore. Il servizio
     * va fermato per primo, altrimenti Android — che lo tiene in vita apposta
     * con `START_STICKY` — lo farebbe risorgere per conto suo, e ne avremmo
     * due che si contendono il microfono.
     */
    private fun riavvia() {
        val apertura = packageManager.getLaunchIntentForPackage(packageName)
            ?.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_NEW_TASK)
            ?: return
        val fraPoco = PendingIntent.getActivity(
            this, 0, apertura,
            PendingIntent.FLAG_CANCEL_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        (getSystemService(ALARM_SERVICE) as AlarmManager)
            .set(AlarmManager.RTC, System.currentTimeMillis() + 500, fraPoco)

        stopService(Intent(this, TotemService::class.java))
        finish()
        System.exit(0)
    }

    private fun descriviStato(): String =
        if (impostazioni.accoppiato) "Stato: accoppiato" else "Stato: non accoppiato"

    private fun mostra(testo: String) { stato.text = testo }

    private fun bottone(testo: String, onClick: () -> Unit) = Button(this).apply {
        text = testo
        textSize = 19f
        setOnClickListener { onClick() }
    }

    private fun interruttore(testo: String, acceso: Boolean, onCambio: (Boolean) -> Unit) =
        CheckBox(this).apply {
            text = testo
            textSize = 19f
            setTextColor(Color.WHITE)
            isChecked = acceso
            setPadding(12, 14, 0, 14)
            setOnCheckedChangeListener { _, valore -> onCambio(valore) }
        }

    private fun etichetta(testo: String, dimensione: Float, colore: String) =
        TextView(this).apply {
            text = testo
            textSize = dimensione
            setTextColor(Color.parseColor(colore))
            setPadding(0, 24, 0, 6)
        }
}
