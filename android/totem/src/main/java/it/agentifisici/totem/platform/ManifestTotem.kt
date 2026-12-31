package it.agentifisici.totem.platform

import org.json.JSONArray
import org.json.JSONObject

/**
 * Cosa il Totem dichiara di saper fare.
 *
 * **Qui dentro c'è solo ciò che funziona davvero**, e questa non è prudenza:
 * è il contratto su cui si regge tutto il sistema. La piattaforma non sa cosa
 * sia un temi né cosa sia un telefono — mette davanti al modello le capacità
 * che un dispositivo dichiara, e basta. Un manifest che promette più di
 * quanto il corpo mantiene si traduce in un modello che chiama azioni
 * inesistenti.
 *
 * Delle ventisette del robot, nove muoiono col corpo (tutto ciò che si
 * muove), due col cloud di temi (le videochiamate), e quattro non servono in
 * questa casa perché la stanza ha già la OAK-D a guardare.
 *
 * **Le descrizioni sono copiate dal robot, non riscritte.** Sono state
 * limate sul campo contro un modello che sbagliava, e riformularle per far
 * dire «Totem» dove diceva «robot» significherebbe buttare quel lavoro. Si
 * cambia solo dove il soggetto cambia davvero.
 */
object ManifestTotem {

    fun costruisci(): JSONObject = JSONObject().apply {
        put("capabilities", capacita())
        put("context", contesto())
        put("state", JSONArray())
        put("events", eventi())
    }

    private fun capacita(): JSONArray = JSONArray().apply {

        // ── voce ────────────────────────────────────────────────────────────

        put(
            una(
                nome = "say",
                descrizione = "Fa pronunciare al Totem una frase precisa. Serve per dire "
                    + "qualcosa in un momento stabilito, non per rispondere a una domanda.",
                categoria = "speech",
                parametri = oggetto(
                    obbligatori = listOf("text"),
                    "text" to stringa("La frase da pronunciare, in italiano"),
                ),
            )
        )
        put(
            una(
                nome = "ask",
                descrizione = "Fa una domanda alla persona e **aspetta la risposta**, "
                    + "che torna alla piattaforma insieme all'esito. Serve dentro un "
                    + "piano — per accertarsi che qualcuno sia li`, o per chiedere se "
                    + "vuole sapere di piu`. Non usarlo per rispondere a una domanda "
                    + "che ti e` appena stata fatta: per quello si risponde a parole. "
                    + "Se nessuno risponde il passo fallisce e il piano si ferma.",
                categoria = "speech",
                parametri = oggetto(
                    obbligatori = listOf("text"),
                    "text" to stringa("La domanda da fare, in italiano"),
                ),
            )
        )
        put(
            una(
                nome = "set_volume",
                descrizione = "Cambia il volume della voce del Totem, da 0 a 10. "
                    + "Usalo quando ti dicono che non ti sentono o che parli troppo forte.",
                categoria = "speech",
                parametri = oggetto(
                    obbligatori = listOf("level"),
                    "level" to numero("Il volume, da 0 (muto) a 10 (massimo)"),
                ),
            )
        )

        // ── occhi ───────────────────────────────────────────────────────────

        put(
            una(
                nome = "capture_image",
                descrizione = "Scatta una fotografia di quello che il Totem ha davanti "
                    + "e la manda. Usalo quando ti chiedono di guardare, di "
                    + "fare una foto, o di dire cosa c'è nella stanza.",
                categoria = "perception",
                parametri = senzaParametri(),
            )
        )

        // ── timer e sveglie ─────────────────────────────────────────────────
        //
        // **Due strumenti e non uno.** Un solo `imposta` che accettasse o una
        // durata o un'ora costringerebbe il modello a scegliere fra due forme
        // dentro lo stesso oggetto, che è esattamente ciò che i modelli
        // piccoli sbagliano. «Fra tre minuti» e «alle sette» sono due frasi
        // diverse: che siano due strumenti diversi costa uno slot e toglie
        // una classe intera di errori.

        put(
            una(
                nome = "imposta_timer",
                descrizione = "Mette un timer che suona fra un po'. Usalo per «fra "
                    + "tre minuti», «fra mezz'ora», «quando sono passati dieci "
                    + "minuti». Converti tu in secondi: tre minuti sono 180. "
                    + "Se la persona dice a cosa serve — la pasta, il forno — "
                    + "passalo come nome, perché è così che potrà annullarlo.",
                categoria = "system",
                parametri = oggetto(
                    obbligatori = listOf("secondi"),
                    "secondi" to numero("Fra quanti secondi deve suonare, da 1 a 86400"),
                    "nome" to stringa(
                        "A cosa serve, se l'ha detto: «la pasta», «il forno». "
                            + "Lascialo vuoto se non l'ha detto."
                    ),
                ),
            )
        )
        put(
            una(
                nome = "imposta_sveglia",
                descrizione = "Mette una sveglia a un'ora precisa. Usalo per «alle "
                    + "sette», «domani mattina alle sei e mezza». Se quell'ora di "
                    + "oggi è già passata suonerà domani. Ora in formato 24 ore: "
                    + "le sette di sera sono 19. Suona una volta sola, a meno che "
                    + "la persona non chieda che si ripeta.",
                categoria = "system",
                parametri = oggetto(
                    obbligatori = listOf("ora", "minuti"),
                    "ora" to numero("L'ora, da 0 a 23"),
                    "minuti" to numero("I minuti, da 0 a 59. Zero se non li dice."),
                    "nome" to stringa("A cosa serve, se l'ha detto. Lascialo vuoto se no."),
                    // **Si dice, non si deduce.** «Sveglia alle sette» è una
                    // volta sola; «alle sette tutti i giorni» è tutti i giorni.
                    // Dedurlo dal tono vorrebbe dire una sveglia che a volte
                    // suona domani e a volte no, e su cui tocca ricordarsi
                    // quale delle due si è presa.
                    "ogni_giorno" to JSONObject()
                        .put("type", "boolean")
                        .put("description",
                            "Vero SOLO se la persona ha detto che deve ripetersi: "
                                + "«tutti i giorni», «ogni mattina», «sempre alla "
                                + "stessa ora». Se ha detto solo «la sveglia alle "
                                + "sette», è falso: suona una volta sola."),
                ),
            )
        )
        put(
            una(
                nome = "annulla_suoneria",
                descrizione = "Toglie un timer o una sveglia impostata. Passa il nome "
                    + "se la persona dice quale — «annulla il timer della pasta». "
                    + "Senza nome funziona solo se ce n'è una sola.",
                categoria = "system",
                parametri = oggetto(
                    obbligatori = emptyList(),
                    "nome" to stringa("Quale annullare. Vuoto se non l'ha detto."),
                ),
            )
        )
        put(
            una(
                nome = "suonerie_impostate",
                descrizione = "Dice quali timer e sveglie sono impostati adesso. "
                    + "Usalo per «che timer ho?», «a che ora suona la sveglia?».",
                categoria = "system",
                parametri = senzaParametri(),
            )
        )

        // ── riproduzione ────────────────────────────────────────────────────

        put(
            una(
                nome = "play_media",
                descrizione = "Mette in scena un contenuto multimediale che sta nella "
                    + "libreria: un video, una radio, un'immagine. Passa il nome "
                    + "esattamente come lo dice la persona.",
                categoria = "media",
                parametri = oggetto(
                    obbligatori = listOf("nome"),
                    "nome" to stringa("Il nome del contenuto da riprodurre"),
                ),
            )
        )
        put(
            una(
                nome = "stop_media",
                descrizione = "Toglie di scena quello che sta andando: ferma il video "
                    + "o spegne la radio. Usalo per «basta», «spegni», «fermalo».",
                categoria = "media",
                parametri = senzaParametri(),
            )
        )

        // ── sistema ─────────────────────────────────────────────────────────

        put(
            una(
                nome = "pausa",
                descrizione = "Sta fermo e zitto per qualche secondo, poi prosegue. "
                    + "Serve a dare a chi ascolta il tempo di capire una frase "
                    + "prima della successiva.",
                categoria = "system",
                parametri = oggetto(
                    obbligatori = listOf("secondi"),
                    "secondi" to numero("Quanti secondi stare fermo, da 1 a 300"),
                ),
            )
        )
        put(
            una(
                // **Sul robot `stop` ferma le ruote; qui non ci sono ruote.**
                // Il nome resta perché è quello che gli altri dispositivi già
                // usano, ma la descrizione dice la verità su cosa fa *questo*
                // corpo — ed è la descrizione, non il nome, che il modello
                // legge per decidere.
                nome = "stop",
                descrizione = "Fa smettere subito il Totem: zittisce la voce a metà "
                    + "frase e spegne una suoneria che sta suonando.",
                categoria = "system",
                parametri = senzaParametri(),
            )
        )
    }

    /**
     * Cosa il Totem racconta di sua iniziativa.
     *
     * **`play_media` si conclude quando la riproduzione comincia**, non
     * quando finisce: per un video di quattro minuti l'azione sarebbe ancora
     * aperta a meta` filmato. La fine arriva quindi come evento — serve a una
     * regola che voglia reagirci, e a chi guarda il registro e vuole sapere
     * quanto e` durato.
     *
     * `timer_finito` lo emette `Sveglie` da se`, quando suona.
     */
    private fun eventi(): JSONArray = JSONArray().apply {
        put(JSONObject()
            .put("name", "media_finito")
            .put("description", "Un contenuto multimediale e` arrivato in fondo, "
                + "o qualcuno l'ha fermato."))
        put(JSONObject()
            .put("name", "timer_finito")
            .put("description", "Un timer o una sveglia del Totem ha suonato."))
    }

    /**
     * **Il Totem non ha location, e dirlo è un'informazione.**
     *
     * Sul robot il contesto porta le stanze della mappa e i contatti della
     * rubrica: sono gli elenchi chiusi dei valori ammessi, e servono a
     * impedire al modello di inventarsi una stanza dove andare. Un apparecchio
     * appeso al muro non va da nessuna parte, quindi quegli elenchi sono vuoti
     * — e vuoti significa «non chiedermelo», che è esattamente ciò che si
     * vuole che il modello capisca.
     */
    private fun contesto(): JSONObject = JSONObject().apply {
        put("locations", JSONArray())
        put("aliases", JSONObject())
        put("contacts", JSONArray())
        put("media", JSONArray())
        put("apps", JSONArray())
    }

    // ── piccoli aiuti ───────────────────────────────────────────────────────

    private fun una(nome: String, descrizione: String, categoria: String, parametri: JSONObject) =
        JSONObject().apply {
            put("name", nome)
            put("description", descrizione)
            put("category", categoria)
            put("parameters", parametri)
        }

    private fun oggetto(
        obbligatori: List<String>,
        vararg proprieta: Pair<String, JSONObject>,
    ) = JSONObject().apply {
        put("type", "object")
        put("properties", JSONObject().apply { proprieta.forEach { put(it.first, it.second) } })
        if (obbligatori.isNotEmpty()) {
            put("required", JSONArray().apply { obbligatori.forEach { put(it) } })
        }
    }

    private fun senzaParametri() =
        JSONObject().put("type", "object").put("properties", JSONObject())

    private fun stringa(descrizione: String) =
        JSONObject().put("type", "string").put("description", descrizione)

    private fun numero(descrizione: String) =
        JSONObject().put("type", "integer").put("description", descrizione)
}
