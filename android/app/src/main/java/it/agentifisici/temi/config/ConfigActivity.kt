package it.agentifisici.temi.config

import android.app.Activity
import android.app.AlarmManager
import android.app.PendingIntent
import android.graphics.Color
import android.content.Intent
import android.os.Bundle
import android.text.InputType
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import it.agentifisici.temi.camera.CameraProbeActivity
import it.agentifisici.temi.locker.ProvaCassettiActivity
import it.agentifisici.temi.platform.PlatformClient
import it.agentifisici.temi.ui.ProvaMappaActivity
import it.agentifisici.temi.ui.ProvaVoltoActivity

/**
 * Schermata di configurazione: indirizzo della piattaforma e accoppiamento.
 *
 * Raggiungibile **sempre**, non solo al primo avvio e non solo a dispositivo
 * non accoppiato: è l'unico posto da cui rimediare se la piattaforma cambia
 * indirizzo, e su un robot non c'è un terminale con cui cavarsela in altro
 * modo (§5.2 delle specifiche).
 */
class ConfigActivity : Activity() {

    private lateinit var impostazioni: Impostazioni
    private lateinit var piattaforma: PlatformClient
    private lateinit var campoCodiceCassetti: EditText
    private lateinit var stato: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        impostazioni = Impostazioni(this)
        piattaforma = PlatformClient(
            endpoint = { impostazioni.endpoint },
            apiKey = { impostazioni.apiKey },
            deviceId = impostazioni.deviceId,
        )

        val campoEndpoint = EditText(this).apply {
            setText(impostazioni.endpoint)
            textSize = 22f
            // Nero: lo sfondo del campo è chiaro (vedi PinActivity).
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

        // Il codice dei cassetti: numerico e mascherato, perché la
        // configurazione si apre davanti al robot e qualcuno può guardare.
        // **Non si precompila.** Una schermata di configurazione non ha
        // bisogno di mostrare un segreto che possiede già — nemmeno in
        // pallini, che ne rivelano comunque la lunghezza. Qui si dice soltanto
        // *se* un codice c'è, e il campo resta vuoto per cambiarlo.
        campoCodiceCassetti = EditText(this).apply {
            hint = if (impostazioni.codiceCassettiImpostato)
                "codice impostato — scrivine uno nuovo per cambiarlo"
            else "nessun codice: i cassetti non si aprono"
            textSize = 22f
            setTextColor(Color.BLACK)
            setHintTextColor(Color.parseColor("#8A8A8A"))
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
            setSingleLine()
        }

        stato = TextView(this).apply {
            textSize = 20f
            setTextColor(Color.parseColor("#40E0D0"))
            setPadding(0, 30, 0, 0)
            text = descriviStato()
        }

        val permessi = TextView(this).apply {
            textSize = 18f
            setTextColor(Color.parseColor("#CCCCCC"))
            text = PermessiTemi.descrivi()
        }

        val salva = Button(this).apply {
            text = "Salva indirizzo"
            textSize = 18f
            setOnClickListener {
                impostazioni.endpoint = campoEndpoint.text.toString()
                mostra("Piattaforma: ${impostazioni.endpoint}")
            }
        }

        val accoppia = Button(this).apply {
            text = "Accoppia"
            textSize = 18f
            setOnClickListener {
                impostazioni.endpoint = campoEndpoint.text.toString()
                val codice = campoCodice.text.toString().trim()
                if (codice.length != 6) {
                    mostra("Serve un codice di 6 cifre.")
                    return@setOnClickListener
                }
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
                    onErrore = { errore -> runOnUiThread { mostra("Accoppiamento fallito: $errore") } },
                )
            }
        }

        // Incapsulata in uno ScrollView: la tastiera del temi occupa metà
        // schermo e senza scorrimento i comandi in fondo sono irraggiungibili.
        setContentView(
            ScrollView(this).apply { addView(
            LinearLayout(this@ConfigActivity).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(80, 50, 80, 50)
                setBackgroundColor(Color.BLACK)

                // **Prima di tutto il resto: la via d'uscita.**
                //
                // In kiosk mode non esiste il tasto indietro di sistema: senza
                // questo pulsante si resta chiusi qui dentro, con la tastiera
                // aperta e nessun modo di tornare alla schermata principale. È
                // successo davvero, ed è il tipo di difetto che rende
                // inservibile tutto quello che c'è intorno.
                addView(
                    Button(this@ConfigActivity).apply {
                        text = "◀  Torna alla schermata principale"
                        textSize = 20f
                        setOnClickListener { finish() }
                    }
                )

                addView(etichetta("Configurazione", 30f, "#40E0D0"))

                addView(etichetta("Indirizzo della piattaforma", 18f, "#AAAAAA"))
                addView(campoEndpoint)
                addView(salva)

                addView(etichetta("Codice di accoppiamento", 18f, "#AAAAAA"))
                addView(campoCodice)
                addView(accoppia)

                addView(etichetta("Come mettere il robot in ascolto", 18f, "#AAAAAA"))
                addView(etichetta(
                    "Due inneschi indipendenti: non c'è un ordine, arriva prima chi arriva prima. "
                        + "Le modifiche valgono al prossimo avvio dell'app.",
                    15f, "#7A7A7A"))
                addView(interruttore("Wake word — di' « Ehi temi »",
                    impostazioni.ascoltoConWakeWord) { impostazioni.ascoltoConWakeWord = it })
                addView(interruttore("Tocco sullo schermo",
                    impostazioni.ascoltoConTocco) { impostazioni.ascoltoConTocco = it })
                addView(interruttore("Presenza — qualcuno si avvicina",
                    impostazioni.ascoltoConPresenza) { impostazioni.ascoltoConPresenza = it })
                addView(etichetta(
                    "La presenza richiede anche che il rilevamento sia acceso dalla "
                        + "piattaforma: qui si dice solo se, quando è acceso, il robot "
                        + "debba anche mettersi in ascolto.",
                    15f, "#7A7A7A"))

                addView(etichetta("Riposo e spegnimento", 18f, "#AAAAAA"))
                addView(interruttore("« Spegniti » spegne davvero il robot",
                    impostazioni.spegnimentoAVoce) { impostazioni.spegnimentoAVoce = it })
                addView(etichetta(
                    "Il robot chiede sempre conferma prima di spegnersi, e la frase non "
                        + "passa dal modello linguistico: nessuna risposta generata può "
                        + "arrivare a spegnerlo. Ma dopo lo spegnimento non c'è più modo di "
                        + "riaccenderlo da remoto — serve premere il pulsante sul robot. "
                        + "Spento questo interruttore, « spegniti » si limita a dirlo.\n\n"
                        + "« Riposati » non passa di qui e resta sempre disponibile: da lì "
                        + "si torna dicendo « Ehi temi ».",
                    15f, "#7A7A7A"))

                addView(etichetta("Aspetto della schermata", 18f, "#AAAAAA"))
                addView(interruttore("Volto — la faccia del robot al posto del testo grande",
                    impostazioni.voltoAttivo) { impostazioni.voltoAttivo = it })
                addView(etichetta(
                    "Con il volto acceso la schermata mostra due occhi e una bocca che "
                        + "cambiano con quello che il robot sta facendo, e il registro parte "
                        + "nascosto — resta a un tocco sull'intestazione. Spento, si torna "
                        + "alla schermata di sviluppo. Cambia alla prossima apertura della "
                        + "schermata principale.",
                    15f, "#7A7A7A"))
                addView(
                    Button(this@ConfigActivity).apply {
                        text = "Guarda le espressioni"
                        textSize = 18f
                        setOnClickListener {
                            startActivity(
                                Intent(this@ConfigActivity, ProvaVoltoActivity::class.java)
                            )
                        }
                    }
                )

                addView(
                    Button(this@ConfigActivity).apply {
                        text = "Misura la mappa (O.C.I.O. — traguardo 0)"
                        textSize = 18f
                        setOnClickListener {
                            startActivity(
                                Intent(this@ConfigActivity,
                                    ProvaMappaActivity::class.java)
                            )
                        }
                    }
                )

                addView(etichetta("Permessi di temi", 18f, "#AAAAAA"))
                addView(etichetta(
                    "Alcune funzioni non chiedono un permesso di Android ma uno di temi, "
                        + "che si concede toccando una finestra su questo schermo. Senza, "
                        + "non danno errore: semplicemente non fanno niente.",
                    15f, "#7A7A7A"))
                addView(permessi)
                addView(
                    Button(this@ConfigActivity).apply {
                        text = "Chiedi i permessi a temi"
                        textSize = 18f
                        setOnClickListener {
                            PermessiTemi.chiedi(this@ConfigActivity)
                            permessi.text = PermessiTemi.descrivi()
                        }
                    }
                )

                addView(etichetta("Identificativo dispositivo", 18f, "#AAAAAA"))
                addView(etichetta(impostazioni.deviceId, 20f, "#FFFFFF"))

                addView(
                    Button(this@ConfigActivity).apply {
                        text = "Prova telecamera"
                        textSize = 18f
                        setOnClickListener {
                            startActivity(
                                Intent(this@ConfigActivity, CameraProbeActivity::class.java)
                            )
                        }
                    }
                )

                addView(etichetta("Cassettiera dei farmaci", 18f, "#AAAAAA"))
                addView(etichetta(
                    "Il codice apre i cassetti dal tastierino sullo schermo. "
                        + "Va detto solo a chi deve poterli aprire. "
                        + "Finché è vuoto i cassetti non si aprono: nessun codice "
                        + "vale come serratura chiusa, non come porta libera.",
                    15f, "#7A7A7A"))
                addView(campoCodiceCassetti)
                addView(
                    Button(this@ConfigActivity).apply {
                        text = "Salva codice"
                        textSize = 18f
                        setOnClickListener {
                            val nuovo = campoCodiceCassetti.text.toString()
                            if (nuovo.isBlank()) {
                                mostra("Scrivi le cifre, oppure usa «Togli il codice».")
                            } else {
                                impostazioni.impostaCodiceCassetti(nuovo)
                                campoCodiceCassetti.setText("")
                                campoCodiceCassetti.hint =
                                    "codice impostato — scrivine uno nuovo per cambiarlo"
                                mostra("Codice salvato.")
                            }
                        }
                    }
                )
                addView(
                    Button(this@ConfigActivity).apply {
                        text = "Togli il codice"
                        textSize = 18f
                        setOnClickListener {
                            // Svuotare il campo poteva essere una distrazione;
                            // premere un pulsante che dice «togli» no.
                            impostazioni.impostaCodiceCassetti("")
                            campoCodiceCassetti.setText("")
                            campoCodiceCassetti.hint = "nessun codice: i cassetti non si aprono"
                            mostra("Codice rimosso: i cassetti non si aprono più.")
                        }
                    }
                )
                addView(
                    Button(this@ConfigActivity).apply {
                        text = "Prova cassettiera"
                        textSize = 18f
                        setOnClickListener {
                            startActivity(
                                Intent(this@ConfigActivity, ProvaCassettiActivity::class.java)
                            )
                        }
                    }
                )

                addView(etichetta("Manutenzione", 18f, "#AAAAAA"))
                addView(etichetta(
                    "Riavviare l'applicazione è il primo rimedio quando qualcosa si "
                        + "comporta in modo strano. Senza questo pulsante l'unico modo è "
                        + "togliere corrente al robot.",
                    15f, "#7A7A7A"))
                addView(
                    Button(this@ConfigActivity).apply {
                        text = "↻  Riavvia l'applicazione"
                        textSize = 18f
                        setOnClickListener { riavvia() }
                    }
                )

                addView(stato)
            }
            ) }
        )
    }

    /**
     * Chiude e riapre l'applicazione.
     *
     * Serve un giro dalla sveglia di sistema: un processo non può riavviare se
     * stesso: si programma l'apertura dell'activity fra mezzo secondo e **poi**
     * si muore. Il servizio va fermato per primo, altrimenti Android — che lo
     * tiene in vita apposta con `START_STICKY` — lo farebbe risorgere per conto
     * suo, e ne avremmo due.
     *
     * Mezzo secondo è il margine perché il processo faccia in tempo a chiudersi
     * davvero prima che l'intent arrivi.
     */
    private fun riavvia() {
        val apertura = packageManager.getLaunchIntentForPackage(packageName)
            ?.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_NEW_TASK)
            ?: return
        val fraPoco = PendingIntent.getActivity(
            this, 0, apertura, PendingIntent.FLAG_CANCEL_CURRENT,
        )
        (getSystemService(ALARM_SERVICE) as AlarmManager)
            .set(AlarmManager.RTC, System.currentTimeMillis() + 500, fraPoco)

        stopService(Intent(this, it.agentifisici.temi.service.DomusMindService::class.java))
        finish()
        System.exit(0)
    }

    private fun descriviStato(): String =
        if (impostazioni.accoppiato) "Stato: accoppiato" else "Stato: non accoppiato"

    private fun mostra(testo: String) {
        stato.text = testo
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
