"""
Prove sulla risposta che torna da una domanda.

`ask` è la prima azione il cui esito trasporta un dato, e il dato viaggia lungo
una strada nuova: dal robot all'esito, dall'esito al piano in corso, dal piano
al passo successivo. Ogni giunzione è un posto dove la risposta può sparire
senza che nessuno se ne accorga — e sparire in silenzio è precisamente il modo
in cui un avviso arriva senza dire la cosa per cui era stato chiesto.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import capacita, esecuzione, main, models, verdetto  # noqa: E402


class RicordaLaRisposta(unittest.TestCase):
    """La risposta si attacca al piano che ha fatto la domanda, e solo a quello."""

    def setUp(self) -> None:
        esecuzione.salva("s-uno", None)
        esecuzione.salva("s-due", None)

    tearDown = setUp

    def test_la_attacca_al_piano_in_corso(self) -> None:
        esecuzione.salva("s-uno", {
            "restanti": [], "in_corso": "a-0001", "descrizione": "prova",
        })

        esecuzione.ricorda_risposta("a-0001", "sì, ti seguo")

        piano = esecuzione.piano("s-uno")
        assert piano is not None
        self.assertEqual(piano["ultima_risposta"], "sì, ti seguo")

    def test_non_tocca_i_piani_di_altre_sessioni(self) -> None:
        esecuzione.salva("s-uno", {
            "restanti": [], "in_corso": "a-0001", "descrizione": "mia",
        })
        esecuzione.salva("s-due", {
            "restanti": [], "in_corso": "a-0002", "descrizione": "altrui",
        })

        esecuzione.ricorda_risposta("a-0001", "sì")

        altrui = esecuzione.piano("s-due")
        assert altrui is not None
        self.assertNotIn("ultima_risposta", altrui)

    def test_un_esito_in_ritardo_non_fa_danni(self) -> None:
        """
        Il piano è già andato avanti: la risposta arriva per un passo che non è
        più quello in corso. Ignorarla è l'unica cosa sicura — attaccarla
        comunque farebbe finire in un'email una frase detta per un'altra domanda.
        """
        esecuzione.salva("s-uno", {
            "restanti": [], "in_corso": "a-0009", "descrizione": "prova",
        })

        esecuzione.ricorda_risposta("a-0001", "vecchia")

        piano = esecuzione.piano("s-uno")
        assert piano is not None
        self.assertNotIn("ultima_risposta", piano)

    def test_senza_action_id_non_esplode(self) -> None:
        esecuzione.ricorda_risposta(None, "sì")   # non deve sollevare


class LAvvisoRiportaLaRisposta(unittest.TestCase):
    """
    Un `send_email` dopo un `ask` deve dire cosa ha risposto la persona.

    È simmetrico alla fotografia, che viaggia allegata senza che il piano lo
    chieda: quello che il piano ha prodotto va nell'avviso, altrimenti chi lo
    riceve deve indovinare com'è andata.
    """

    def setUp(self) -> None:
        self.inviati: list[str] = []
        self.eventi: list[tuple] = []
        self._invia = capacita.posta.invia
        self._registra = capacita.store.registra_evento
        capacita.posta.invia = lambda testo, immagine=None: (
            self.inviati.append(testo) or (True, "finto")
        )
        capacita.store.registra_evento = lambda *a, **k: self.eventi.append(a)

    def tearDown(self) -> None:
        capacita.posta.invia = self._invia
        capacita.store.registra_evento = self._registra

    def test_la_aggiunge_in_fondo(self) -> None:
        capacita._esegui_davvero(
            "send_email",
            {"text": "Sono passato a controllare."},
            {"device_id": "temi", "ultima_risposta": "sto bene, grazie"},
        )

        self.assertEqual(len(self.inviati), 1)
        self.assertIn("Sono passato a controllare.", self.inviati[0])
        self.assertIn("sto bene, grazie", self.inviati[0])

    def test_senza_domanda_il_testo_resta_intatto(self) -> None:
        capacita._esegui_davvero(
            "send_email",
            {"text": "Guarda qui."},
            {"device_id": "temi"},
        )

        self.assertEqual(self.inviati, ["Guarda qui."])

    def test_una_risposta_vuota_non_aggiunge_niente(self) -> None:
        """
        `""` significa che non ha risposto, non che ha risposto il vuoto: un
        avviso che riporta «ha risposto: «»» è peggio di uno che tace.
        """
        capacita._esegui_davvero(
            "send_email",
            {"text": "Guarda qui."},
            {"device_id": "temi", "ultima_risposta": ""},
        )

        self.assertEqual(self.inviati, ["Guarda qui."])


if __name__ == "__main__":
    unittest.main()


class IlSilenzioEUnaRisposta(unittest.TestCase):
    """
    Una domanda senza risposta **non è un passo fallito**.

    Il robot aspetta venti secondi, non sente niente e riferisce un fallimento.
    Finché quel fallimento è stato trattato come tale, il piano si interrompeva
    lì: niente verdetto, niente ramo `se non_capito:`, niente fotografia —
    esattamente nel caso per cui quel ramo era stato scritto. Misurato in aula
    il 28 ottobre 2026, due volte di fila: «interrotto: nessuna risposta in
    20s».

    Il cruscotto, intanto, era già pronto per il caso opposto: sa dire «il robot
    ha fatto la domanda tre volte e non ha sentito niente», con rilievo
    *attenzione*. Era una frase che la piattaforma non poteva produrre.
    """

    def _richiesta(self, status: str, detail: str = "") -> models.ContinueRequest:
        return models.ContinueRequest(
            device_id="temi-prova", action_id="a-1", status=status,
            detail=detail, session_id="s-uno",
        )

    def _piano(self, nome_passo: str) -> dict:
        return {"in_corso": "a-1", "passo_in_corso": {"name": nome_passo,
                                                      "arguments": {"text": "Va tutto bene?"}}}

    def test_una_domanda_fallita_diventa_una_risposta_vuota(self) -> None:
        r = self._richiesta("failed", "nessuna risposta in 20s")
        motivo = main._silenzio_e_una_risposta(self._piano("chiedi_si_o_no"), r)
        self.assertEqual(motivo, "nessuna risposta in 20s")
        self.assertEqual(r.status, "success")
        self.assertEqual(r.risposta, "")

    def test_un_passo_qualunque_che_fallisce_resta_fallito(self) -> None:
        """
        **Solo le domande.** Un `goto_location` che non arriva è un guasto, e
        trasformarlo in un verdetto farebbe proseguire un piano che annuncia la
        cena in una cucina dove il robot non è mai entrato.
        """
        r = self._richiesta("failed", "navigazione annullata")
        self.assertIsNone(
            main._silenzio_e_una_risposta(self._piano("goto_location"), r))
        self.assertEqual(r.status, "failed")

    def test_una_domanda_riuscita_non_viene_toccata(self) -> None:
        r = self._richiesta("success")
        r.risposta = "sì grazie"
        self.assertIsNone(
            main._silenzio_e_una_risposta(self._piano("chiedi_si_o_no"), r))
        self.assertEqual(r.risposta, "sì grazie")

    def test_il_silenzio_vale_non_capito_e_si_richiede(self) -> None:
        """Le prime due volte si insiste: una persona distratta è il caso normale."""
        passo = {"name": "chiedi_si_o_no", "arguments": {"text": "Va tutto bene?"}}
        for tentativo in range(main.TENTATIVI_PER_UNA_DOMANDA - 1):
            esito, ancora = main._dopo_il_passo(passo, "", tentativo, "temi-prova")
            self.assertEqual(esito, verdetto.NON_CAPITO)
            self.assertTrue(ancora, f"al tentativo {tentativo} deve riprovare")

    def test_dopo_l_ultimo_tentativo_il_piano_prende_la_terza_strada(self) -> None:
        """
        **E qui il piano non si ferma: ramifica.** `ancora` falso vuol dire che
        il verdetto `non_capito` viene consegnato al `se`, che è il modo in cui
        la fotografia viene scattata.
        """
        passo = {"name": "chiedi_si_o_no", "arguments": {"text": "Va tutto bene?"}}
        esito, ancora = main._dopo_il_passo(
            passo, "", main.TENTATIVI_PER_UNA_DOMANDA - 1, "temi-prova")
        self.assertEqual(esito, verdetto.NON_CAPITO)
        self.assertFalse(ancora)
