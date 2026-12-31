package it.agentifisici.temi.platform

import it.agentifisici.temi.actions.LocalFastPath
import org.json.JSONArray
import org.json.JSONObject

/**
 * Costruisce il manifest che il robot invia alla piattaforma (SPECIFICHE.md §4).
 *
 * **Qui si dichiara solo ciò che l'esecutore sa davvero fare.** È una tentazione
 * elencare tutte le capability del catalogo, ma un manifest che promette più di
 * quanto il robot mantiene si traduce, a M5, in un LLM che chiama azioni che
 * non esistono. Il catalogo cresce insieme all'esecutore, non prima.
 *
 * Gli alias vengono dalla stessa tabella che usa il fast-path locale: una sola
 * fonte di verità, così una stanza rinominata si aggiorna in un posto solo.
 */
object ManifestBuilder {

    fun costruisci(
        locationNote: List<String>,
        contatti: List<String>,
        cassetti: Int = 0,
    ): JSONObject = JSONObject().apply {
        put("capabilities", capability(cassetti))
        put("context", contesto(locationNote, contatti))
        put("state", JSONArray())
        // Il campo `events` del robot, dichiarato e vuoto dal primo giorno, si
        // riempie qui. Non con la presenza — quella il launcher 16405 non la sa
        // fare — ma con le videochiamate, che sono l'altra cosa che succede in
        // casa senza che nessuno l'abbia chiesta all'app.
        put(
            "events",
            JSONArray()
                .put(
                    JSONObject()
                        .put("name", "call_started")
                        .put("description", "È iniziata una videochiamata, in entrata o in uscita.")
                )
                .put(
                    JSONObject()
                        .put("name", "call_ended")
                        .put("description", "La videochiamata è finita.")
                )
                // Un contenuto finito è una notizia, non l'esito di
                // un'azione: `play_media` si conclude quando la riproduzione
                // **comincia**, se no un video di quattro minuti terrebbe in
                // sospeso un piano per quattro minuti. Che sia arrivato in
                // fondo si dice così.
                .put(
                    JSONObject()
                        .put("name", "media_finito")
                        .put("description", "Il contenuto in riproduzione è arrivato alla "
                            + "fine, o è stato chiuso.")
                )
                // Una suoneria che scatta è una notizia, e **costa due righe
                // darla**: finisce nel registro, e una regola ci si può
                // agganciare — mandare una mail, o far venire il robot nella
                // stanza dove sei, se la campanella da lì non la senti.
                .put(
                    JSONObject()
                        .put("name", "timer_finito")
                        .put("description", "Un timer o una sveglia è scattata. Porta "
                            + "il nome e se era un timer o una sveglia.")
                )
                .put(
                    JSONObject()
                        .put("name", "cassetto_comandato_aperto")
                        .put("description", "Un cassetto è stato comandato aperto dopo "
                            + "che qualcuno ha inserito il codice. **Comandato**, non "
                            + "aperto: senza sensore il robot non lo può verificare.")
                )
                .put(
                    JSONObject()
                        .put("name", "cassetto_chiuso")
                        .put("description", "Un cassetto è stato richiuso, perché la "
                            + "persona ha finito o perché è scaduto il tempo.")
                )
                // **Stesso nome che usa la OAK-D**, di proposito: una regola
                // scritta per la telecamera vale sul robot senza cambiare una
                // riga. È il senso di avere dei dispositivi intercambiabili
                // dietro un manifest.
                .put(
                    JSONObject()
                        .put("name", "person_detected")
                        .put("description", "Qualcuno si è avvicinato al robot. "
                            + "Arriva solo se il rilevamento è acceso.")
                )
                .put(
                    JSONObject()
                        .put("name", "person_lost")
                        .put("description", "Chi era davanti al robot se n'è andato.")
                )
                .put(
                    JSONObject()
                        .put("name", "arrivato")
                        .put("description", "Il robot è arrivato in una stanza nota.")
                )
        )
    }

    private fun capability(cassetti: Int): JSONArray = JSONArray().apply {
        put(
            capacita(
                nome = "goto_location",
                descrizione = "Porta il robot in una location nota della casa.",
                categoria = "movement",
                parametri = JSONObject().apply {
                    put("type", "object")
                    put(
                        "properties",
                        JSONObject().put(
                            "location",
                            JSONObject()
                                .put("type", "string")
                                .put("description", "Nome esatto della location")
                                // La piattaforma espande l'enum con le location
                                // reali prese dal contesto, così il modello non
                                // può inventarsi una stanza (§4).
                                .put("enum_from_context", "locations"),
                        ),
                    )
                    put("required", JSONArray().put("location"))
                },
            )
        )
        put(
            capacita(
                nome = "goto_home",
                descrizione = "Riporta il robot alla base di ricarica.",
                categoria = "movement",
                parametri = JSONObject().put("type", "object").put("properties", JSONObject()),
            )
        )
        put(
            capacita(
                nome = "follow_me",
                descrizione = "Il robot segue la persona che sta parlando, finché non gli si dice di fermarsi.",
                categoria = "movement",
                parametri = JSONObject().put("type", "object").put("properties", JSONObject()),
            )
        )
        put(
            capacita(
                nome = "say",
                descrizione = "Fa pronunciare al robot una frase precisa. Serve per dire "
                    + "qualcosa in un momento stabilito — per esempio all'arrivo in una "
                    + "stanza — non per rispondere a una domanda.",
                categoria = "speech",
                parametri = JSONObject().apply {
                    put("type", "object")
                    put(
                        "properties",
                        JSONObject().put(
                            "text",
                            JSONObject()
                                .put("type", "string")
                                .put("description", "La frase da pronunciare, in italiano"),
                        ),
                    )
                    put("required", JSONArray().put("text"))
                },
            )
        )
        put(
            capacita(
                nome = "ask",
                descrizione = "Fa una domanda alla persona e **aspetta la risposta**, "
                    + "che torna alla piattaforma insieme all'esito. Serve dentro un "
                    + "piano — per esempio per accertarsi che qualcuno stia seguendo "
                    + "il robot, o per chiedere se vuole sapere di più. Non usarlo "
                    + "per rispondere a una domanda che ti è appena stata fatta: per "
                    + "quello si risponde a parole. Se nessuno risponde entro venti "
                    + "secondi il passo fallisce e il piano si ferma.",
                categoria = "speech",
                parametri = JSONObject().apply {
                    put("type", "object")
                    put(
                        "properties",
                        JSONObject().put(
                            "text",
                            JSONObject()
                                .put("type", "string")
                                .put("description", "La domanda da fare, in italiano"),
                        ),
                    )
                    put("required", JSONArray().put("text"))
                },
            )
        )
        put(
            capacita(
                nome = "video_call",
                descrizione = "Avvia una videochiamata verso una persona fra i contatti "
                    + "del robot. Usalo solo se la persona è stata nominata. "
                    // Misurato, appena nata `play_media`: «fai partire la prova
                    // video» finiva qui, e il robot rispondeva «con chi vuoi
                    // parlare?». La parola «video» tira, e con due capacità che
                    // se la contendono va detto a quale non appartiene.
                    + "Non serve a far vedere un video: una videochiamata mette in "
                    + "contatto con una persona. Per riprodurre un filmato usa play_media.",
                categoria = "communication",
                parametri = JSONObject().apply {
                    put("type", "object")
                    put(
                        "properties",
                        JSONObject().put(
                            "contact",
                            JSONObject()
                                .put("type", "string")
                                .put("description", "Nome esatto della persona da chiamare")
                                .put("enum_from_context", "contacts"),
                        ),
                    )
                    put("required", JSONArray().put("contact"))
                },
            )
        )
        put(
            capacita(
                nome = "end_call",
                descrizione = "Chiude la videochiamata in corso.",
                categoria = "communication",
                parametri = JSONObject().put("type", "object").put("properties", JSONObject()),
            )
        )
        put(
            capacita(
                nome = "manda_mappa",
                descrizione = "Manda alla piattaforma la mappa che il robot ha "
                    + "costruito girando per l'edificio: la griglia, la scala, "
                    + "l'origine e i punti con nome. Serve a disegnare una pianta "
                    + "dove si veda dove sono i dispositivi e dove sta il robot. "
                    + "Va fatto una volta, e di nuovo se qualcuno rimappa.",
                categoria = "sistema",
                parametri = JSONObject().put("type", "object").put("properties", JSONObject()),
            )
        )
        put(
            capacita(
                nome = "capture_image",
                descrizione = "Scatta una fotografia di quello che il robot ha davanti "
                    + "e la invia alla piattaforma.",
                categoria = "media",
                parametri = JSONObject().put("type", "object").put("properties", JSONObject()),
            )
        )
        put(
            capacita(
                nome = "play_media",
                descrizione = "Mette in scena un contenuto multimediale che sta nella "
                    + "libreria della piattaforma: un video, una fotografia o un brano "
                    + "musicale. Si chiama per nome. Video e immagini prendono lo schermo "
                    + "al posto del volto; la musica no, si sente e basta. "
                    + "**Dura quanto il contenuto**: in un piano, il passo successivo "
                    + "parte quando la riproduzione è finita, non quando comincia.",
                categoria = "media",
                // **L'elenco dei nomi non è qui, e non può esserlo.** La
                // libreria sta sulla piattaforma, e il robot ne verrebbe a
                // sapere solo al prossimo manifest — cioè al prossimo riavvio.
                // `enum_from_context` è il meccanismo con cui la piattaforma
                // riempie l'elenco al momento di parlare col modello: lo stesso
                // che usa per le stanze, e per la stessa ragione.
                parametri = JSONObject()
                    .put("type", "object")
                    .put(
                        "properties",
                        JSONObject().put(
                            "nome",
                            JSONObject()
                                .put("type", "string")
                                .put("description", "Il nome del contenuto in libreria")
                                .put("enum_from_context", "media"),
                        ),
                    )
                    .put("required", org.json.JSONArray().put("nome")),
            )
        )
        put(
            capacita(
                nome = "stop_media",
                descrizione = "Interrompe il contenuto in riproduzione e restituisce lo "
                    + "schermo al robot. Usalo quando ti dicono basta, spegni, togli "
                    + "questo, oppure di smettere di far vedere o sentire qualcosa.",
                categoria = "media",
                parametri = JSONObject().put("type", "object").put("properties", JSONObject()),
            )
        )
        // **Solo se una cassettiera c'è davvero.** Un robot senza Arduino
        // collegato non deve dichiarare di saper aprire cassetti: la
        // piattaforma glieli offrirebbe nei piani, e fallirebbero all'ora
        // sbagliata invece che mentre qualcuno li scrive.
        if (cassetti > 0) {
            val numeri = JSONArray().apply { for (n in 1..cassetti) put(n) }
            put(
                capacita(
                    nome = "apri_cassetto",
                    descrizione = "Apre un cassetto della cassettiera dei farmaci. "
                        + "**Chiede prima il codice sul tastierino a schermo**, poi "
                        + "aspetta che la persona dica di aver finito e lo richiude. "
                        + "Fai dire prima con `say` cosa va messo dentro o preso: "
                        + "quella frase resta visibile mentre si compone il codice.",
                    categoria = "locker",
                    parametri = JSONObject()
                        .put("type", "object")
                        .put(
                            "properties",
                            JSONObject().put(
                                "numero",
                                JSONObject()
                                    .put("type", "integer")
                                    .put("description", "Quale cassetto")
                                    .put("enum", numeri),
                            ),
                        )
                        .put("required", JSONArray().put("numero")),
                )
            )
            put(
                capacita(
                    nome = "chiudi_cassetto",
                    descrizione = "Richiude un cassetto rimasto aperto. Non chiede il "
                        + "codice: chiudere è sempre sicuro.",
                    categoria = "locker",
                    parametri = JSONObject()
                        .put("type", "object")
                        .put(
                            "properties",
                            JSONObject().put(
                                "numero",
                                JSONObject()
                                    .put("type", "integer")
                                    .put("description", "Quale cassetto")
                                    .put("enum", JSONArray().apply { for (n in 1..cassetti) put(n) }),
                            ),
                        )
                        .put("required", JSONArray().put("numero")),
                )
            )
        }
        put(
            capacita(
                nome = "set_volume",
                descrizione = "Cambia il volume della voce del robot, da 0 a 10. "
                    + "Usalo quando ti dicono che non ti sentono o che parli troppo forte.",
                categoria = "speech",
                parametri = numeroObbligatorio(
                    "level", "Il volume, da 0 (muto) a 10 (massimo)",
                ),
            )
        )
        put(
            capacita(
                nome = "tilt_head",
                descrizione = "Inclina la testa del robot, e con essa la telecamera. "
                    + "Per guardare IN BASSO, verso il pavimento, usa un numero "
                    + "NEGATIVO, per esempio -30. Per guardare IN ALTO, verso il "
                    + "viso di una persona in piedi, usa un numero POSITIVO, per "
                    + "esempio 40. Lo zero è l'orizzonte. Serve prima di una "
                    + "fotografia: la telecamera è a un metro da terra e senza "
                    + "inclinarla non inquadra né il pavimento né una faccia.",
                categoria = "movement",
                parametri = numeroObbligatorio(
                    "degrees",
                    "Gradi: negativi per guardare in basso (minimo -30), "
                        + "positivi per guardare in alto (massimo 55)",
                ),
            )
        )
        put(
            capacita(
                nome = "turn_by",
                descrizione = "Fa girare il robot su se stesso, senza spostarlo. "
                    + "Gradi positivi verso sinistra, negativi verso destra. "
                    + "Serve per voltarsi verso chi parla o per guardarsi intorno "
                    + "alternando rotazioni e fotografie.",
                categoria = "movement",
                parametri = numeroObbligatorio(
                    "degrees", "Gradi di rotazione, positivi a sinistra",
                ),
            )
        )
        put(
            capacita(
                nome = "set_speed",
                descrizione = "Cambia quanto veloce il robot si sposta per casa. "
                    + "Vale sia quando va in una stanza sia quando segue una "
                    + "persona. Usalo quando ti dicono che vai troppo veloce, "
                    + "che non riescono a starti dietro, o che sei troppo lento. "
                    + "Resta così finché qualcuno non lo cambia di nuovo.",
                // **`system`, non `movement`**, anche se parla di spostamenti:
                // la categoria decide se scatta la guardia sull'intenzione di
                // movimento, e questa capacità non muove niente — cambia
                // un'impostazione. Con `movement` venivano scartate le frasi
                // che la chiedono davvero: «rallenta» e «non riesco a starti
                // dietro» non contengono nessun verbo di spostamento.
                categoria = "system",
                parametri = JSONObject().apply {
                    put("type", "object")
                    put(
                        "properties",
                        JSONObject().put(
                            "speed",
                            JSONObject()
                                .put("type", "string")
                                .put("description", "piano, normale oppure veloce")
                                .put("enum", JSONArray().put("piano").put("normale").put("veloce")),
                        ),
                    )
                    put("required", JSONArray().put("speed"))
                },
            )
        )
        put(
            capacita(
                nome = "start_detection",
                descrizione = "Accende il rilevamento di presenza: da quel momento il "
                    + "robot segnala quando qualcuno gli si avvicina. Parte sempre "
                    + "spento e va acceso di proposito.",
                categoria = "perception",
                parametri = JSONObject().put("type", "object").put("properties", JSONObject()),
            )
        )
        put(
            JSONObject(
                capacita(
                    nome = "attendi_persona",
                    descrizione = "Resta fermo dov'è e aspetta che qualcuno gli si "
                        + "avvicini, al massimo per il numero di secondi indicato. "
                        + "Accende da sé il rilevamento se è spento. Lascia il "
                        + "verdetto «qualcuno» oppure «nessuno», su cui un piano "
                        + "può ramificare con «se qualcuno:» e «se nessuno:».",
                    categoria = "perception",
                    parametri = JSONObject()
                        .put("type", "object")
                        .put(
                            "properties",
                            JSONObject().put(
                                "secondi",
                                JSONObject()
                                    .put("type", "integer")
                                    .put("description", "Quanto aspettare al massimo"),
                            ),
                        )
                        .put("required", JSONArray().put("secondi")),
                ).toString()
            // I verdetti li dichiara la capacità: è così che il compilatore dei
            // piani sa che dopo questo passo può starci un «se», senza che
            // nessuno debba scriverne il nome nel codice della piattaforma.
            ).put("verdetti", JSONArray().put("qualcuno").put("nessuno"))
        )
        put(
            capacita(
                nome = "fotografa_persona",
                descrizione = "Fotografa la persona che ha davanti, alzando prima la "
                    + "testa all'altezza del suo viso — la telecamera sta bassa e "
                    + "guarda l'orizzonte, quindi senza questo la foto la taglia. "
                    + "Usalo quando ti chiedono una foto **di qualcuno**: «fammi una "
                    + "foto», «guardami e scatta», «fotografami». Per fotografare una "
                    + "stanza, un oggetto o il pavimento usa invece capture_image.",
                categoria = "media",
                parametri = JSONObject().put("type", "object").put("properties", JSONObject()),
            )
        )
        put(
            capacita(
                nome = "pausa",
                descrizione = "Sta fermo e zitto per qualche secondo, poi prosegue. "
                    + "Serve a dare a chi ascolta il tempo di guardarsi intorno fra "
                    + "una tappa e l'altra, o di capire una frase prima della "
                    + "successiva. Lascia sullo schermo quello che c'era.",
                categoria = "system",
                parametri = JSONObject()
                    .put("type", "object")
                    .put(
                        "properties",
                        JSONObject().put(
                            "secondi",
                            JSONObject()
                                .put("type", "integer")
                                .put("description", "Quanti secondi stare fermo, da 1 a 300"),
                        ),
                    )
                    .put("required", JSONArray().put("secondi")),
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
            capacita(
                nome = "imposta_timer",
                descrizione = "Mette un timer che suona fra un po'. Usalo per «fra "
                    + "tre minuti», «fra mezz'ora», «quando sono passati dieci "
                    + "minuti». Converti tu in secondi: tre minuti sono 180. "
                    + "Se la persona dice a cosa serve — la pasta, il forno — "
                    + "passalo come nome, perché è così che potrà annullarlo.",
                categoria = "system",
                parametri = JSONObject()
                    .put("type", "object")
                    .put(
                        "properties",
                        JSONObject()
                            .put(
                                "secondi",
                                JSONObject()
                                    .put("type", "integer")
                                    .put("description",
                                        "Fra quanti secondi deve suonare, da 1 a 86400"),
                            )
                            .put(
                                "nome",
                                JSONObject()
                                    .put("type", "string")
                                    .put("description",
                                        "A cosa serve, se l'ha detto: «la pasta», "
                                            + "«il forno». Lascialo vuoto se non l'ha detto."),
                            ),
                    )
                    .put("required", JSONArray().put("secondi")),
            )
        )
        put(
            capacita(
                nome = "imposta_sveglia",
                descrizione = "Mette una sveglia a un'ora precisa. Usalo per «alle "
                    + "sette», «domani mattina alle sei e mezza». Se quell'ora di "
                    + "oggi è già passata suonerà domani. Ora in formato 24 ore: "
                    + "le sette di sera sono 19. Suona una volta sola, a meno che "
                    + "la persona non chieda che si ripeta.",
                categoria = "system",
                parametri = JSONObject()
                    .put("type", "object")
                    .put(
                        "properties",
                        JSONObject()
                            .put(
                                "ora",
                                JSONObject()
                                    .put("type", "integer")
                                    .put("description", "L'ora, da 0 a 23"),
                            )
                            .put(
                                "minuti",
                                JSONObject()
                                    .put("type", "integer")
                                    .put("description", "I minuti, da 0 a 59. Zero se non li dice."),
                            )
                            .put(
                                "nome",
                                JSONObject()
                                    .put("type", "string")
                                    .put("description",
                                        "A cosa serve, se l'ha detto. Lascialo vuoto se no."),
                            )
                            // **Si dice, non si deduce.** «Sveglia alle sette» è
                            // una volta sola; «alle sette tutti i giorni» è tutti
                            // i giorni. Dedurlo dal tono vorrebbe dire una sveglia
                            // che a volte suona domani e a volte no, e su cui
                            // tocca ricordarsi quale delle due si è presa.
                            .put(
                                "ogni_giorno",
                                JSONObject()
                                    .put("type", "boolean")
                                    .put("description",
                                        "Vero SOLO se la persona ha detto che deve "
                                            + "ripetersi: «tutti i giorni», «ogni "
                                            + "mattina», «sempre alla stessa ora». "
                                            + "Se ha detto solo «la sveglia alle "
                                            + "sette», è falso: suona una volta sola."),
                            ),
                    )
                    .put("required", JSONArray().put("ora").put("minuti")),
            )
        )
        put(
            capacita(
                nome = "annulla_suoneria",
                descrizione = "Toglie un timer o una sveglia impostata. Passa il nome "
                    + "se la persona dice quale — «annulla il timer della pasta». "
                    + "Senza nome funziona solo se ce n'è una sola.",
                categoria = "system",
                parametri = JSONObject()
                    .put("type", "object")
                    .put(
                        "properties",
                        JSONObject().put(
                            "nome",
                            JSONObject()
                                .put("type", "string")
                                .put("description", "Quale annullare. Vuoto se non l'ha detto."),
                        ),
                    ),
            )
        )
        put(
            capacita(
                nome = "suonerie_impostate",
                descrizione = "Dice quali timer e sveglie sono impostati adesso. "
                    + "Usalo per «che timer ho?», «a che ora suona la sveglia?».",
                categoria = "system",
                parametri = JSONObject().put("type", "object").put("properties", JSONObject()),
            )
        )
        put(
            capacita(
                nome = "stop_detection",
                descrizione = "Spegne il rilevamento di presenza.",
                categoria = "perception",
                parametri = JSONObject().put("type", "object").put("properties", JSONObject()),
            )
        )
        put(
            capacita(
                nome = "stop",
                descrizione = "Ferma immediatamente ogni movimento del robot, "
                    + "compreso il seguire una persona.",
                categoria = "movement",
                parametri = JSONObject().put("type", "object").put("properties", JSONObject()),
            )
        )
    }

    /**
     * Uno schema con un solo parametro numerico obbligatorio.
     *
     * `integer` e non `number`: gradi e volume sono numeri interi, e un modello
     * che propone `22.5` gradi ha frainteso la domanda. Restringere qui costa
     * una parola e toglie un caso da gestire più in basso.
     */
    private fun numeroObbligatorio(nome: String, descrizione: String): JSONObject =
        JSONObject().apply {
            put("type", "object")
            put(
                "properties",
                JSONObject().put(
                    nome,
                    JSONObject().put("type", "integer").put("description", descrizione),
                ),
            )
            put("required", JSONArray().put(nome))
        }

    private fun capacita(
        nome: String,
        descrizione: String,
        categoria: String,
        parametri: JSONObject,
    ) = JSONObject().apply {
        put("name", nome)
        put("description", descrizione)
        put("category", categoria)
        put("parameters", parametri)
    }

    private fun contesto(
        locationNote: List<String>,
        contatti: List<String>,
    ): JSONObject = JSONObject().apply {
        put("locations", JSONArray(locationNote))

        val alias = JSONObject()
        LocalFastPath.ALIAS_PREDEFINITI.forEach { (location, forme) ->
            // Solo per le location che esistono davvero su questa mappa: gli
            // alias di stanze che non ci sono confonderebbero il modello.
            if (locationNote.any { it.equals(location, ignoreCase = true) }) {
                alias.put(location, JSONArray(forme))
            }
        }
        put("aliases", alias)

        // I contatti temi stanno nel contesto per lo stesso motivo delle
        // location: sono l'elenco chiuso dei valori ammessi per un parametro,
        // e servono a impedire al modello di inventarsi una persona da
        // chiamare come gli impediscono di inventarsi una stanza.
        put("contacts", JSONArray(contatti))

        put("media", JSONArray())
        put("apps", JSONArray())
    }
}
