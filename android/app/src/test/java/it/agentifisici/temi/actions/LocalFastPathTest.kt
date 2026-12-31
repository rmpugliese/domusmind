package it.agentifisici.temi.actions

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * Le location sono quelle vere della mappa di casa, non inventate: se un
 * giorno cambiano, questo test deve fallire e costringere a guardare gli alias.
 */
class LocalFastPathTest {

    private val mappa = listOf(
        "home base", "camera", "guardaroba", "corridoio",
        "bagno", "cameretta", "cucina", "soggiorno", "ingresso",
    )

    private val fastPath = LocalFastPath()

    private fun interpreta(frase: String) = fastPath.interpreta(frase, mappa)

    // ── lo stop ha sempre la precedenza ─────────────────────────────────────

    @Test
    fun `le parole di arresto producono Stop`() {
        listOf("stop", "fermati", "fermati subito", "basta", "alt", "Ferma!").forEach {
            assertEquals("frase: $it", ComandoLocale.Stop, interpreta(it))
        }
    }

    @Test
    fun `lo stop vince anche se la frase nomina una stanza`() {
        assertEquals(ComandoLocale.Stop, interpreta("fermati, non andare in cucina"))
    }

    // ── navigazione ─────────────────────────────────────────────────────────

    @Test
    fun `verbo di movimento piu stanza esistente`() {
        assertEquals(ComandoLocale.VaiA("cucina"), interpreta("vai in cucina"))
        assertEquals(ComandoLocale.VaiA("bagno"), interpreta("portami in bagno"))
        assertEquals(ComandoLocale.VaiA("cameretta"), interpreta("accompagnami in cameretta"))
        assertEquals(ComandoLocale.VaiA("ingresso"), interpreta("vai all'ingresso"))
    }

    @Test
    fun `camera e cameretta non si confondono`() {
        assertEquals(ComandoLocale.VaiA("camera"), interpreta("portami in camera"))
        assertEquals(ComandoLocale.VaiA("cameretta"), interpreta("portami in cameretta"))
    }

    @Test
    fun `ritorna vale quanto torna`() {
        // Trovato sul campo: «ritorna alla base di ricarica» veniva rifiutata
        // perché il confronto è su parola intera e c'era solo «torna».
        assertEquals(ComandoLocale.VaiA("home base"), interpreta("ritorna alla base di ricarica"))
        assertEquals(ComandoLocale.VaiA("home base"), interpreta("rientra alla base"))
        assertEquals(ComandoLocale.VaiA("cucina"), interpreta("dirigiti in cucina"))
    }

    @Test
    fun `gli alias funzionano`() {
        assertEquals(ComandoLocale.VaiA("home base"), interpreta("torna alla base"))
        assertEquals(ComandoLocale.VaiA("soggiorno"), interpreta("vai in salotto"))
        assertEquals(ComandoLocale.VaiA("camera"), interpreta("portami in camera da letto"))
    }

    @Test
    fun `accenti e maiuscole non contano`() {
        assertEquals(ComandoLocale.VaiA("cucina"), interpreta("VAI IN CUCINA!"))
        assertEquals(ComandoLocale.VaiA("bagno"), interpreta("Portami al bagnò"))
    }

    // ── seguimi ─────────────────────────────────────────────────────────────

    @Test
    fun `le forme esplicite di seguimento vengono riconosciute`() {
        listOf("seguimi", "Seguimi per favore", "vieni con me", "stammi dietro").forEach {
            assertEquals("frase: $it", ComandoLocale.Seguimi, interpreta(it))
        }
    }

    @Test
    fun `il solo verbo seguire non basta`() {
        // "segui la ricetta" non è una richiesta di camminare dietro a qualcuno.
        assertEquals(ComandoLocale.Nessuno, interpreta("segui la ricetta"))
        assertEquals(ComandoLocale.Nessuno, interpreta("il cane mi segue sempre"))
    }

    @Test
    fun `lo stop vince anche sul seguimento`() {
        assertEquals(ComandoLocale.Stop, interpreta("fermati, non seguirmi"))
    }

    // ── ciò che NON deve far muovere il robot ───────────────────────────────

    @Test
    fun `nominare una stanza senza chiedere di andarci non muove niente`() {
        assertEquals(ComandoLocale.Nessuno, interpreta("in cucina non c'è più il latte"))
        assertEquals(ComandoLocale.Nessuno, interpreta("il bagno è piccolo"))
    }

    @Test
    fun `una stanza inesistente non produce comandi`() {
        assertEquals(ComandoLocale.Nessuno, interpreta("portami in giardino"))
        assertEquals(ComandoLocale.Nessuno, interpreta("vai in garage"))
    }

    @Test
    fun `le frasi di cortesia non muovono il robot`() {
        listOf("come ti chiami", "che ore sono", "come stai oggi", "grazie mille").forEach {
            assertEquals("frase: $it", ComandoLocale.Nessuno, interpreta(it))
        }
    }

    @Test
    fun `un comando composto passa alla piattaforma, non a metà`() {
        // Il fast-path sa fare una cosa sola: se la frase ne chiede due, la
        // seconda sparirebbe senza che nessuno la veda.
        assertEquals(
            ComandoLocale.Nessuno,
            interpreta("vai in cucina e di' che la cena è pronta"),
        )
        assertEquals(ComandoLocale.Nessuno, interpreta("vai in cucina e poi torna qui"))
        assertEquals(ComandoLocale.Nessuno, interpreta("seguimi e fai una foto"))
    }

    @Test
    fun `lo stop vale anche dentro una frase composta`() {
        // La rete può essere giù: fermarsi non deve dipendere da nessuno.
        assertEquals(ComandoLocale.Stop, interpreta("fermati e torna alla base"))
        assertEquals(ComandoLocale.Stop, interpreta("basta, poi ne riparliamo"))
    }

    @Test
    fun `un comando secco resta sul robot`() {
        assertEquals(ComandoLocale.VaiA("cucina"), interpreta("vai in cucina"))
        assertEquals(ComandoLocale.Seguimi, interpreta("seguimi"))
    }

    // ── riposo ──────────────────────────────────────────────────────────────

    @Test
    fun `le forme di riposo vengono riconosciute`() {
        listOf(
            "riposati", "ora puoi riposarti", "adesso riposati",
            "mettiti a riposo", "vai in standby",
        ).forEach {
            assertEquals("frase: $it", ComandoLocale.Riposa, interpreta(it))
        }
    }

    @Test
    fun `la buonanotte non manda il robot a riposo`() {
        // È un saluto, non un ordine: chi lo dice passando davanti al robot non
        // sta chiedendo niente.
        assertEquals(ComandoLocale.Nessuno, interpreta("buonanotte"))
        assertEquals(ComandoLocale.Nessuno, interpreta("buona notte"))
    }

    @Test
    fun `il riposo non ruba la base`() {
        assertEquals(ComandoLocale.VaiA("home base"), interpreta("torna alla base"))
        assertEquals(ComandoLocale.VaiA("home base"), interpreta("vai alla stazione di ricarica"))
    }

    // ── spegnimento ─────────────────────────────────────────────────────────

    @Test
    fun `le forme riflessive di spegnimento vengono riconosciute`() {
        listOf(
            "spegniti", "Spegniti!", "adesso spegniti",
            "puoi spegnerti", "devi spegnerti", "spegni il robot",
        ).forEach {
            assertEquals("frase: $it", ComandoLocale.Spegniti, interpreta(it))
        }
    }

    @Test
    fun `spegnere qualcos'altro non spegne il robot`() {
        // «spegni» da solo non nomina nessuno: è il motivo per cui le forme
        // ammesse sono riflessive.
        listOf(
            "spegni la luce", "spegni la televisione", "spegni il video",
            "hai spento la radio",
        ).forEach {
            assertEquals("frase: $it", ComandoLocale.Nessuno, interpreta(it))
        }
    }

    @Test
    fun `lo stop vince anche sullo spegnimento`() {
        assertEquals(ComandoLocale.Stop, interpreta("fermati, non spegnerti"))
    }

    @Test
    fun `uno spegnimento dentro una frase composta passa alla piattaforma`() {
        // Che non ha nessuna capacità di spegnimento: sbagliare verso il
        // restare acceso è l'unico verso ammesso.
        assertEquals(ComandoLocale.Nessuno, interpreta("spegniti e buonanotte"))
    }

    // ── il sì e il no delle conferme ────────────────────────────────────────

    @Test
    fun `un si viene letto come si`() {
        listOf(
            "sì", "si", "Sì!", "certo", "va bene", "ok", "sì grazie",
            "confermo", "certo che sì", "sì dai", "va bene, puoi spegnerti",
            "d'accordo",
        ).forEach {
            assertEquals("frase: $it", Verdetto.SI, leggiVerdetto(it))
        }
    }

    @Test
    fun `un no viene letto come no`() {
        listOf(
            "no", "no grazie", "lascia stare", "annulla", "non voglio",
            "magari dopo", "aspetta",
        ).forEach {
            assertEquals("frase: $it", Verdetto.NO, leggiVerdetto(it))
        }
    }

    @Test
    fun `il silenzio e l'incomprensibile non sono un si`() {
        listOf("", "   ", "boh", "che ore sono", "forse più tardi").forEach {
            assertEquals("frase: «$it»", Verdetto.NON_CAPITO, leggiVerdetto(it))
        }
    }

    @Test
    fun `un si dentro una frase che dice altro non e' un si`() {
        // Il difetto per cui il sì si legge parola per parola: «si» in italiano
        // è anche un pronome, e queste risposte non autorizzano niente.
        listOf(
            "si può rimandare?", "si fa più tardi", "come si spegne?",
            "si vedrà", "sì però prima finisci",
        ).forEach {
            assertEquals("frase: $it", Verdetto.NON_CAPITO, leggiVerdetto(it))
        }
    }

    @Test
    fun `davanti a un no non si cerca nemmeno il si`() {
        // «No, certo» è un no rinforzato, non un'ambiguità.
        assertEquals(Verdetto.NO, leggiVerdetto("no, certo che no"))
        assertEquals(Verdetto.NO, leggiVerdetto("sì ma no"))
    }
}
