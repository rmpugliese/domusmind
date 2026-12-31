package it.agentifisici.temi.actions

/**
 * Dove il robot dichiara di trovarsi. **Tre valori, e nient'altro.**
 *
 * ### Perché così poco
 *
 * La versione precedente aveva **quattro fonti** — il ricordo dell'arrivo, la
 * misura sulla mappa, l'euristica della carica, il battito anticipato — più due
 * filtri. Ognuna aggiunta per chiudere un caso, e ognuna un nuovo modo di
 * contraddire le altre. Il risultato, misurato sul campo:
 *
 * ```
 * 09:02:06  corridoio → sconosciuta
 * 09:02:12  sconosciuta → corridoio     ← 6 secondi dopo, robot fermo
 * 09:02:31  corridoio → sconosciuta
 * ```
 *
 * La posizione oscillava a robot immobile, e la voce diceva una cosa mentre la
 * piattaforma ne registrava un'altra. Non era un difetto da correggere in un
 * punto: erano quattro verità che correvano, e vinceva quella che arrivava
 * ultima.
 *
 * ### La fonte è una sola: il goal di navigazione
 *
 * Il robot sa dov'è **solo perché ci è andato**. Niente odometria, niente
 * distanze dai punti della mappa, nessuna soglia da tarare: quelle erano
 * deduzioni, e una deduzione sbagliata suona identica a un fatto.
 *
 * L'unica eccezione è l'avvio, e non è una deduzione ma una prova: se il robot
 * **sta caricando** è agganciato alla base, perché su temi non si carica in
 * nessun altro modo.
 */
sealed interface Dove {

    /** Fermo in una stanza conosciuta, perché ci è arrivato. */
    data class In(val stanza: String) : Dove

    /**
     * Sta andando da qualche parte. **Non è «non lo so»**: è uno stato suo, e
     * distinguerlo conta — un robot in movimento non è da nessuna parte adesso,
     * ma lo sarà fra poco, e chi lo interroga merita di sentirselo dire.
     */
    data object InMovimento : Dove

    /**
     * Nessuno lo sa: acceso fuori dalla base, oppure un viaggio fallito a metà.
     * È una risposta, non l'assenza di una risposta.
     */
    data object Sconosciuta : Dove

    /** Come viaggia verso la piattaforma. `null` = sconosciuta. */
    fun comeTesto(): String? = when (this) {
        is In -> stanza
        InMovimento -> IN_MOVIMENTO
        Sconosciuta -> null
    }

    companion object {
        /**
         * Il valore convenzionale per «si sta spostando».
         *
         * Una stringa e non un campo a parte perché attraversa il confine
         * verso la piattaforma insieme al nome della stanza, e un nome di
         * stanza non può collidere: nessuno chiama una stanza così.
         */
        const val IN_MOVIMENTO = "in movimento"
    }
}
