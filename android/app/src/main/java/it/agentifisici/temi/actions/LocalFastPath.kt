package it.agentifisici.temi.actions

import java.text.Normalizer

/** Esito dell'interpretazione locale di una frase. */
sealed class ComandoLocale {
    /** Fermare tutto. Ha sempre la precedenza su qualunque altra cosa. */
    data object Stop : ComandoLocale()

    /** Andare in una location che esiste davvero sulla mappa. */
    data class VaiA(val location: String) : ComandoLocale()

    /** Seguire la persona che ha parlato. Si ferma con lo stop, come tutto. */
    data object Seguimi : ComandoLocale()

    /**
     * Mettersi a riposo. **Si sveglia da solo**: è il senso di «riposati».
     */
    data object Riposa : ComandoLocale()

    /**
     * Spegnersi davvero. **Da qui non si torna via software**: chiede conferma
     * a chi l'ha detto, e nessun modello linguistico può arrivarci.
     */
    data object Spegniti : ComandoLocale()

    /** Nessuna corrispondenza: in futuro andrà alla piattaforma. */
    data object Nessuno : ComandoLocale()
}

/**
 * Sì, no, oppure niente di comprensibile.
 *
 * Serve alle conferme che il robot si gestisce da solo, senza piattaforma —
 * oggi una sola, lo spegnimento. La piattaforma ha il suo `verdetto.py` per i
 * piani; questo vive quaggiù perché **una conferma non deve dipendere dalla
 * rete**: chiedere «vuoi che mi spenga?» e non saper leggere la risposta
 * perché il Mac è addormentato sarebbe il modo peggiore di finire la frase.
 */
enum class Verdetto { SI, NO, NON_CAPITO }

/**
 * Legge la risposta a una domanda sì/no fatta dal robot.
 *
 * **Il no si cerca per primo e basta una parola.** Il sì invece deve essere
 * *tutta* la risposta: si guarda parola per parola, e se ne avanza una che non
 * appartiene al vocabolario di un assenso, il verdetto è «non ho capito».
 *
 * L'asimmetria è voluta, e nasce da un difetto che si vede solo scrivendo gli
 * esempi. La prima versione cercava un «sì» dentro la frase come cerca uno
 * «stop»: ma `si` in italiano è anche un pronome, e a «vuoi che mi spenga?» la
 * risposta «si può rimandare?» contiene un `si` e significa esattamente il
 * contrario. Un sì riconosciuto per sbaglio spegne il robot; un sì non
 * riconosciuto costa di ripetere la parola. Le due cose non si pagano allo
 * stesso prezzo, e la regola lo rispecchia.
 *
 * Le parole di contorno servono a non essere pedanti con chi è gentile: «sì
 * grazie», «va bene dai», «sì puoi spegnerti» restano dei sì. «Certo che sì»
 * pure. Quello che non passa è una risposta che contiene *altro*.
 */
fun leggiVerdetto(frase: String): Verdetto {
    val testo = normalizza(frase)
    if (testo.isEmpty()) return Verdetto.NON_CAPITO

    if (PAROLE_DI_NO.any { testo.contieneParola(it) }) return Verdetto.NO

    val parole = testo.split(" ")
    val tutteAmmesse = parole.all { it in NUCLEI_DEL_SI || it in CONTORNO_DEL_SI }
    val almenoUnSi = parole.any { it in NUCLEI_DEL_SI }
    return if (tutteAmmesse && almenoUnSi) Verdetto.SI else Verdetto.NON_CAPITO
}

/** Le parole che **sono** un assenso. Senza almeno una di queste non c'è sì. */
private val NUCLEI_DEL_SI = setOf(
    "si", "certo", "certamente", "ok", "okay", "vabbe", "esatto", "giusto",
    "bene", "confermo", "conferma", "procedi", "accordo", "spegniti", "spegnerti",
)

/**
 * Le parole che possono accompagnare un sì senza cambiarlo.
 *
 * Tenerle poche: ogni parola aggiunta qui allarga di un pezzo ciò che il robot
 * accetta come consenso a spegnersi.
 */
private val CONTORNO_DEL_SI = setOf(
    "va", "d", "dai", "pure", "grazie", "prego", "che", "puoi",
    "adesso", "ora", "mi", "raccomando", "per", "favore", "e",
)

private val PAROLE_DI_NO = listOf(
    "no", "niente", "annulla", "lascia stare", "aspetta", "dopo", "magari",
    "non voglio", "fermo", "negativo",
)

/** Minuscole, senza accenti, senza punteggiatura, spazi singoli. */
internal fun normalizza(testo: String): String =
    Normalizer.normalize(testo.lowercase(), Normalizer.Form.NFD)
        .replace(Regex("\\p{Mn}+"), "")
        .replace(Regex("[^a-z0-9 ]"), " ")
        .replace(Regex("\\s+"), " ")
        .trim()

/** Confronto su parola intera: "base" non deve corrispondere a "basement". */
internal fun String.contieneParola(parola: String): Boolean =
    Regex("(^| )${Regex.escape(parola)}( |$)").containsMatchIn(this)

/**
 * Interpreta la frase **sul robot**, senza rete e senza LLM.
 *
 * Copre solo i casi in cui sbagliare sarebbe pericoloso o irritante — il
 * criterio di §7.1 delle specifiche. Tutto il resto passa alla piattaforma.
 *
 * Due regole che non vanno allentate:
 *
 * 1. **Lo stop viene valutato per primo, sempre.** Se la frase contiene una
 *    parola di arresto, non si guarda altro. Deve funzionare anche con la rete
 *    staccata e mentre il robot è già in movimento.
 *
 * 2. **Senza un verbo di movimento non si muove niente.** Il solo nome di una
 *    stanza non basta: "in cucina non c'è più il latte" nomina la cucina ma non
 *    chiede di andarci. È lo stesso motivo per cui un modello linguistico non
 *    deve poter far partire il robot su una frase di cortesia.
 */
class LocalFastPath(
    private val alias: Map<String, List<String>> = ALIAS_PREDEFINITI,
) {

    fun interpreta(frase: String, locationNote: List<String>): ComandoLocale {
        val testo = normalizza(frase)

        if (PAROLE_DI_ARRESTO.any { testo.contieneParola(it) }) return ComandoLocale.Stop

        // "Seguimi" è inequivocabile e non ha parametri: sta nel fast-path
        // per lo stesso motivo dello stop, cioè che una richiesta di movimento
        // rivolta al robot che ti sta davanti non deve dipendere da un server.
        //
        // Le forme sono esplicite di proposito. Il solo verbo "segui" no: in
        // "segui la ricetta" nessuno sta chiedendo al robot di camminare.
        // Da qui in poi si tratta di frasi che possono contenere **più di una
        // richiesta**, e il fast-path sa eseguirne una sola. Meglio passare la
        // mano che eseguirne metà (vedi `haAltreRichieste`).
        if (haAltreRichieste(testo)) return ComandoLocale.Nessuno

        // **Spegnersi e riposare stanno qui e non sulla piattaforma**, e non
        // per velocità: un modello linguistico non deve poter decidere di
        // spegnere il robot di casa. Il criterio è lo stesso di `apri_cassetto`
        // e di `send_email` — capacità che esistono per chi scrive un piano o
        // per chi parla al robot, mai per chi genera il testo in mezzo.
        //
        // Restano **dopo** `haAltreRichieste`, di proposito: «spegniti e
        // buonanotte» passa alla piattaforma, che non ha nessuna capacità di
        // spegnimento e quindi risponderà e basta. Sbagliare verso il restare
        // acceso è l'unico verso in cui si può sbagliare.
        if (FORME_DI_SPEGNIMENTO.any { testo.contieneParola(it) }) return ComandoLocale.Spegniti

        if (FORME_DI_RIPOSO.any { testo.contieneParola(it) }) return ComandoLocale.Riposa

        if (FORME_DI_SEGUIMENTO.any { testo.contains(it) }) return ComandoLocale.Seguimi

        if (VERBI_DI_MOVIMENTO.none { testo.contieneParola(it) }) return ComandoLocale.Nessuno

        val location = cercaLocation(testo, locationNote) ?: return ComandoLocale.Nessuno
        return ComandoLocale.VaiA(location)
    }

    /**
     * Vero se la frase sembra chiedere più di una cosa.
     *
     * Difetto vero, trovato al primo tentativo di comando composto: a «vai in
     * cucina e di' che la cena è pronta» il fast-path ha riconosciuto la prima
     * metà, è partito, e **la seconda metà è sparita** — non è arrivata né alla
     * piattaforma né all'LLM. Il robot non ha ignorato una richiesta: non l'ha
     * mai vista.
     *
     * Un fast-path che sa fare una cosa sola non deve toccare le frasi che ne
     * chiedono due. Costa il giro sulla piattaforma, e in cambio la frase
     * arriva intera a chi la sa scomporre.
     *
     * Lo **stop resta fuori da questa regola**, valutato prima: fermarsi non
     * deve mai dipendere dalla rete, qualunque cosa segua nella frase.
     */
    private fun haAltreRichieste(testoNormalizzato: String): Boolean =
        CONGIUNZIONI.any { testoNormalizzato.contieneParola(it) }

    /**
     * Cerca la location nominata nella frase. A parità di corrispondenza vince
     * quella col nome più lungo: se un giorno la mappa avesse sia "camera" sia
     * "camera degli ospiti", "portami in camera degli ospiti" non deve
     * finire in camera.
     *
     * Il confronto è **su parola intera**. La prima versione cercava
     * sottostringhe e in prova ha funzionato per caso: "vai alla homebase" è
     * andato a buon fine perché "base" è contenuta in "homebase". Con una
     * location chiamata "sala", "insalata" l'avrebbe fatta partire.
     */
    private fun cercaLocation(testoNormalizzato: String, locationNote: List<String>): String? =
        locationNote
            .flatMap { location ->
                val forme = listOf(location) + (alias[normalizza(location)] ?: emptyList())
                forme.map { forma -> location to normalizza(forma) }
            }
            .filter { (_, forma) -> forma.isNotEmpty() && testoNormalizzato.contieneParola(forma) }
            .maxByOrNull { (_, forma) -> forma.length }
            ?.first

    companion object {
        /**
         * Le parole con cui in italiano si attacca una seconda richiesta.
         *
         * `e` ci finisce anche quando arriva da «è» — la normalizzazione toglie
         * gli accenti — e va bene così: «vai in bagno, è tardi» passerà dalla
         * piattaforma invece che dal fast-path. Si perde qualche decimo di
         * secondo su una frase che non era comunque un comando secco; sbagliare
         * dall'altra parte vuol dire perdere pezzi di quello che è stato detto.
         */
        private val CONGIUNZIONI = listOf("e", "poi", "dopo", "quando", "appena", "intanto")

        private val PAROLE_DI_ARRESTO = listOf(
            "stop", "fermati", "ferma", "fermo", "alt", "basta", "annulla",
        )

        private val FORME_DI_SEGUIMENTO = listOf(
            "seguimi", "vieni con me", "stammi dietro", "vienimi dietro",
        )

        /**
         * Come si chiede a un robot di spegnersi.
         *
         * **Tutte riflessive**, e non è pignoleria: «spegni» da solo compare in
         * «spegni la luce», «spegni la televisione», «spegni il video». Le
         * forme in `-ti` nominano il robot e nient'altro, e coprono da sole
         * «puoi spegnerti», «devi spegnerti», «adesso spegniti».
         *
         * `spegni il robot` è l'unica non riflessiva ammessa perché dice chi:
         * essendo confrontata come frase intera, «spegni il televisore» non la
         * tocca.
         */
        private val FORME_DI_SPEGNIMENTO = listOf(
            "spegniti", "spegnerti", "spegni il robot", "spegni te stesso",
        )

        /**
         * Come si manda un robot a riposo.
         *
         * **Non c'è «buonanotte».** Sarebbe la parola più naturale ed è
         * esattamente per questo che non va presa: è un saluto, e chi lo dice
         * passando davanti al robot non sta dando un ordine. Il riposo si
         * annulla dicendo «ehi temi», quindi il danno sarebbe piccolo — ma un
         * assistente che si spegne quando gli si dà la buonanotte è un
         * assistente che ha frainteso una cortesia, e quello si nota.
         *
         * Manca anche «vai a riposare»: `vai` è un verbo di movimento, e
         * «vai alla base» deve continuare a voler dire andare alla base.
         */
        private val FORME_DI_RIPOSO = listOf(
            "riposati", "riposarti", "riposo", "standby", "stand by",
        )

        /**
         * ⚠️ **Va tenuta d'accordo con `VERBI_DI_MOVIMENTO` della piattaforma**,
         * in `agent.py`: là la stessa lista fa da guardia alle azioni che
         * spostano il robot, e due liste che divergono vogliono dire una frase
         * accettata da una parte e rifiutata dall'altra.
         *
         * Si scopre usandola. Il 16 ottobre «ritorna alla base di ricarica» non
         * è stata riconosciuta da nessuna delle due: c'era `torna`, non
         * `ritorna`, e il confronto è su parola intera.
         */
        private val VERBI_DI_MOVIMENTO = listOf(
            "vai", "va", "andiamo", "andare", "portami", "porta", "portaci",
            "accompagnami", "accompagna", "spostati", "muoviti", "vieni",
            "torna", "ritorna", "rientra", "raggiungi", "recati", "dirigiti",
            "avvicinati", "allontanati",
        )

        /**
         * Come una persona chiama le stanze, quando non usa il nome scritto
         * sulla mappa. La chiave è il nome della location normalizzato.
         *
         * **È il primo posto da modificare quando cambia la casa.** Tenere
         * gli alias prudenti: meglio non capire una frase che mandare il robot
         * nella stanza sbagliata. Per questo non ci sono voci come "porta" per
         * l'ingresso o "letto" per la camera — comparirebbero in troppe frasi
         * che non chiedono di spostarsi.
         */
        val ALIAS_PREDEFINITI: Map<String, List<String>> = mapOf(
            // "homebase" tutto attaccato è come l'ASR trascrive spesso il parlato:
            // va elencato, perché il confronto è su parola intera.
            "home base" to listOf("homebase", "base", "ricarica", "stazione di ricarica"),
            "soggiorno" to listOf("salotto", "sala"),
            "camera" to listOf("camera da letto"),
            "bagno" to listOf("toilette", "servizi"),
            "ingresso" to listOf("entrata"),
        )
    }
}
