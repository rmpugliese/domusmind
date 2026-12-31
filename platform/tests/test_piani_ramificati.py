"""
Il linguaggio dei piani che decidono e si ripetono.

Un piano era una lista di passi consegnati in fila. La visita guidata chiede
due cose che una fila non sa fare: **decidere** in base a una risposta, e
**ricominciare** quando è finita.

La scelta di fondo, che queste prove tengono ferma, è che nessuna delle due
arrivi fino all'esecutore. `se si:` si compila in un passo `_ramo` che dice
quanti dei successivi scartare, e `sempre:` in un `_sempre` in testa. Fuori dal
compilatore il piano resta la stessa lista piatta di prima, e l'esecutore
continua a togliere dalla testa di una coda — non impara a saltare all'indietro,
impara solo a ricaricarla.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import compiti  # noqa: E402

CATALOGO = {
    "say": {"name": "say",
            "parameters": {"type": "object",
                           "properties": {"text": {"type": "string"}},
                           "required": ["text"]}},
    "goto_location": {"name": "goto_location",
                      "parameters": {"type": "object",
                                     "properties": {"location": {"type": "string"}},
                                     "required": ["location"]}},
    "play_media": {"name": "play_media",
                   "parameters": {"type": "object",
                                  "properties": {"nome": {"type": "string"}},
                                  "required": ["nome"]}},
    "capture_image": {"name": "capture_image", "parameters": {}},
    "chiedi_si_o_no": {"name": "chiedi_si_o_no",
                       "parameters": {"type": "object",
                                      "properties": {"text": {"type": "string"}},
                                      "required": ["text"]},
                       "verdetti": ("si", "no", "non_capito")},
    "informazioni_qui": {"name": "informazioni_qui", "parameters": {}},
    "attendi_persona": {"name": "attendi_persona",
                        "parameters": {"type": "object",
                                       "properties": {"secondi": {"type": "integer"}},
                                       "required": ["secondi"]},
                        "verdetti": ("qualcuno", "nessuno")},
}

# Il piano vero della visita guidata, che è il motivo per cui tutto questo
# esiste. Sta qui intero perché una prova su un frammento inventato non
# direbbe se il linguaggio regge la cosa per cui è stato fatto.
VISITA = """\
sempre:
  goto_location: ingresso
  attendi_persona: 300
  chiedi_si_o_no: Vuoi fare la visita guidata?
  se si:
    say: Benissimo, cominciamo
    goto_location: sala uno
    play_media: presentazione della collezione
    chiedi_si_o_no: Vuoi qualche informazione su questa sala?
    se si:
      informazioni_qui
    goto_location: sala due
    say: Qui trovate le opere del Novecento
    chiedi_si_o_no: Vuoi sapere altro?
    se si:
      informazioni_qui
    say: Grazie della visita, arrivederci
  se no:
    say: Va bene, buona giornata
  se non_capito:
    say: Ci riproviamo più tardi
"""


class ConCatalogoFinto(unittest.TestCase):

    def setUp(self) -> None:
        self._vero = compiti.catalogo
        compiti.catalogo = lambda: CATALOGO

    def tearDown(self) -> None:
        compiti.catalogo = self._vero

    def leggi(self, testo: str):
        return compiti.leggi_passi(testo)

    def nomi(self, passi) -> list[str]:
        return [p["name"] for p in passi]


class UnPianoSenzaRamiNonCambia(ConCatalogoFinto):
    """
    La prima cosa da non rompere: i piani che esistono già.
    """

    def test_le_righe_piatte_restano_piatte(self) -> None:
        passi, motivo = self.leggi("goto_location: cucina\nsay: eccomi")
        self.assertIsNone(motivo)
        self.assertEqual(passi, [
            {"name": "goto_location", "arguments": {"location": "cucina"}},
            {"name": "say", "arguments": {"text": "eccomi"}},
        ])

    def test_nessun_passo_di_controllo_se_non_serve(self) -> None:
        passi, _ = self.leggi("capture_image")
        self.assertEqual(passi, [{"name": "capture_image", "arguments": {}}])


class IlRamoDiventaUnNumeroDiPassiDaSaltare(ConCatalogoFinto):

    def test_un_ramo_solo(self) -> None:
        passi, motivo = self.leggi(
            "chiedi_si_o_no: Vieni?\n"
            "se si:\n"
            "  say: bene\n"
            "  goto_location: cucina\n"
        )
        self.assertIsNone(motivo)
        self.assertEqual(passi[1], {"name": "_ramo",
                                    "arguments": {"verdetto": "si", "salta": 2}})
        self.assertEqual(self.nomi(passi),
                         ["chiedi_si_o_no", "_ramo", "say", "goto_location"])

    def test_tre_rami_sulla_stessa_domanda(self) -> None:
        passi, motivo = self.leggi(
            "chiedi_si_o_no: Vieni?\n"
            "se si:\n"
            "  say: bene\n"
            "se no:\n"
            "  say: va bene\n"
            "se non_capito:\n"
            "  say: non ho capito\n"
        )
        self.assertIsNone(motivo)
        rami = [p for p in passi if p["name"] == "_ramo"]
        self.assertEqual([r["arguments"]["verdetto"] for r in rami],
                         ["si", "no", "non_capito"])
        # I primi due saltano corpo **più chiusura**, l'ultimo non ha chiusura.
        self.assertEqual([r["arguments"]["salta"] for r in rami], [2, 2, 1])
        self.assertEqual(self.nomi(passi), [
            "chiedi_si_o_no",
            "_ramo", "say", "_salta",
            "_ramo", "say", "_salta",
            "_ramo", "say",
        ])

    def test_preso_un_ramo_i_fratelli_non_si_guardano_piu(self) -> None:
        """
        **Il difetto che questa semantica esiste per chiudere.**

        Senza la chiusura, una domanda annidata dentro il ramo «sì»
        sovrascriverebbe il verdetto, e il «se no» della domanda **esterna** —
        incontrato più avanti nella lista piatta — scatterebbe sulla risposta
        sbagliata. Nella visita guidata voleva dire «va bene, buona giornata»
        subito dopo «grazie della visita, arrivederci».

        La prova non simula l'esecuzione: verifica la proprietà che la rende
        impossibile, cioè che dalla fine del corpo di ogni ramo non-ultimo si
        scavalchino esattamente tutti i fratelli rimasti.
        """
        passi, _ = self.leggi(
            "chiedi_si_o_no: Vuoi la visita?\n"
            "se si:\n"
            "  chiedi_si_o_no: Vuoi informazioni?\n"
            "  se si:\n"
            "    informazioni_qui\n"
            "  say: arrivederci\n"
            "se no:\n"
            "  say: buona giornata\n"
        )
        chiusura = next(i for i, p in enumerate(passi) if p["name"] == "_salta")
        atterra = chiusura + 1 + passi[chiusura]["arguments"]["quanti"]
        self.assertEqual(atterra, len(passi),
                         "la chiusura del ramo «si» deve portare oltre il «no»")

    def test_un_ramo_dentro_un_ramo_conta_anche_il_ramo_interno(self) -> None:
        """
        Il `salta` del ramo esterno deve comprendere il `_ramo` interno e il suo
        corpo, o saltando si finirebbe **dentro** un blocco che non riguarda.
        """
        passi, motivo = self.leggi(
            "chiedi_si_o_no: Vieni?\n"
            "se si:\n"
            "  say: bene\n"
            "  chiedi_si_o_no: Anche domani?\n"
            "  se si:\n"
            "    say: benissimo\n"
            "say: comunque ciao\n"
        )
        self.assertIsNone(motivo)
        esterno = passi[1]
        self.assertEqual(esterno["arguments"]["verdetto"], "si")
        # say, chiedi, _ramo, say = 4. Ramo unico del suo gruppo: nessuna
        # chiusura da scavalcare.
        self.assertEqual(esterno["arguments"]["salta"], 4)
        # Saltandoli si arriva esattamente sull'ultimo say.
        dopo = passi[2 + esterno["arguments"]["salta"]]
        self.assertEqual(dopo, {"name": "say", "arguments": {"text": "comunque ciao"}})

    def test_il_si_con_l_accento_e_lo_stesso_verdetto(self) -> None:
        passi, motivo = self.leggi(
            "chiedi_si_o_no: Vieni?\nse sì:\n  say: bene\n")
        self.assertIsNone(motivo)
        self.assertEqual(passi[1]["arguments"]["verdetto"], "si")


class SempreMarcaIlPianoENonSaltaAllIndietro(ConCatalogoFinto):

    def test_sempre_mette_un_passo_in_testa_e_il_resto_dentro(self) -> None:
        passi, motivo = self.leggi("sempre:\n  say: ciao\n  capture_image\n")
        self.assertIsNone(motivo)
        self.assertEqual(self.nomi(passi), ["_sempre", "say", "capture_image"])

    def test_sempre_deve_stare_in_cima(self) -> None:
        _, motivo = self.leggi("say: ciao\nsempre:\n  capture_image\n")
        self.assertIsNotNone(motivo)
        self.assertIn("in cima", motivo)

    def test_dopo_il_blocco_di_sempre_non_ci_puo_essere_altro(self) -> None:
        _, motivo = self.leggi("sempre:\n  say: ciao\nsay: fuori\n")
        self.assertIsNotNone(motivo)
        self.assertIn("non ci può essere altro", motivo)


class RicominciaChiudeIlGiro(ConCatalogoFinto):
    """
    Il passo che serve alla persona che se ne va a metà visita.

    Non è una capacità di nessuno: è struttura, come `se`. Un robot che si
    accorge di essere rimasto solo deve poter chiudere il giro invece di
    finirlo parlando a una stanza vuota.
    """

    def test_diventa_un_passo_di_controllo(self) -> None:
        passi, motivo = self.leggi(
            "sempre:\n"
            "  attendi_persona: 3\n"
            "  se nessuno:\n"
            "    ricomincia\n"
            "  say: eccoci\n"
        )
        self.assertIsNone(motivo)
        self.assertEqual(self.nomi(passi),
                         ["_sempre", "attendi_persona", "_ramo", "_ricomincia", "say"])

    def test_senza_sempre_viene_rifiutato(self) -> None:
        """
        La parola promette che ci sarà un'altra volta. In un piano che non si
        ripete finirebbe e basta, cioè farebbe il contrario di come si legge.
        """
        _, motivo = self.leggi("say: ciao\nricomincia")
        self.assertIsNotNone(motivo)
        self.assertIn("si ripete", motivo)

    def test_non_vuole_argomenti(self) -> None:
        _, motivo = self.leggi("sempre:\n  ricomincia: 5\n")
        self.assertIsNotNone(motivo)
        self.assertIn("non vuole argomenti", motivo)

    def test_si_rimostra_come_era_scritto(self) -> None:
        testo = ("sempre:\n"
                 "  attendi_persona: 3\n"
                 "  se nessuno:\n"
                 "    say: alla prossima\n"
                 "    ricomincia\n"
                 "  say: eccoci")
        passi, _ = self.leggi(testo)
        self.assertEqual(compiti.scrivi_passi(passi), testo)


class GliErroriSiVedonoMentreSiScrive(ConCatalogoFinto):
    """
    La stessa disciplina del resto dell'editor: un piano sbagliato non deve
    potersi salvare e fallire quando parte, che per un piano che gira da solo
    vorrebbe dire fallire senza nessuno davanti.
    """

    def test_un_se_senza_domanda_prima(self) -> None:
        _, motivo = self.leggi("say: ciao\nse si:\n  say: bene\n")
        self.assertIsNotNone(motivo)
        self.assertIn("non ha un verdetto", motivo)

    def test_un_se_lontano_dalla_sua_domanda(self) -> None:
        """
        Fra la domanda e il `se` c'è un passo: il verdetto è già stato
        consumato. Ramificarci sopra prenderebbe la strada giusta la prima
        volta e quella sbagliata la seconda — il tipo di difetto che si scopre
        in mezzo a una visita.
        """
        _, motivo = self.leggi(
            "chiedi_si_o_no: Vieni?\nsay: intanto\nse si:\n  say: bene\n")
        self.assertIsNotNone(motivo)
        self.assertIn("non ha un verdetto", motivo)

    def test_un_verdetto_inventato(self) -> None:
        _, motivo = self.leggi("chiedi_si_o_no: Vieni?\nse forse:\n  say: bo\n")
        self.assertIsNotNone(motivo)
        self.assertIn("forse", motivo)

    def test_lo_stesso_verdetto_due_volte(self) -> None:
        _, motivo = self.leggi(
            "chiedi_si_o_no: Vieni?\nse si:\n  say: a\nse si:\n  say: b\n")
        self.assertIsNotNone(motivo)
        self.assertIn("due volte", motivo)

    def test_un_blocco_vuoto(self) -> None:
        _, motivo = self.leggi("chiedi_si_o_no: Vieni?\nse si:\n")
        self.assertIsNotNone(motivo)
        self.assertIn("non ha niente", motivo)

    def test_un_rientro_che_non_sta_sotto_niente(self) -> None:
        _, motivo = self.leggi("say: ciao\n  say: e questo?\n")
        self.assertIsNotNone(motivo)
        self.assertIn("rientro", motivo)

    def test_se_con_un_argomento_invece_di_un_blocco(self) -> None:
        _, motivo = self.leggi("chiedi_si_o_no: Vieni?\nse si: say ciao\n")
        self.assertIsNotNone(motivo)
        self.assertIn("apre un blocco", motivo)

    def test_un_passo_che_non_esiste_dentro_un_ramo(self) -> None:
        _, motivo = self.leggi("chiedi_si_o_no: Vieni?\nse si:\n  vola: in alto\n")
        self.assertIsNotNone(motivo)
        self.assertIn("vola", motivo)


class IlPianoSiRimostraComeEraStatoScritto(ConCatalogoFinto):
    """
    Riaprire un piano per cambiargli una parola non deve riscriverlo diverso.
    """

    def test_andata_e_ritorno_sulla_visita_guidata(self) -> None:
        passi, motivo = self.leggi(VISITA)
        self.assertIsNone(motivo)
        self.assertEqual(compiti.scrivi_passi(passi), VISITA.rstrip("\n"))

    def test_andata_e_ritorno_su_un_piano_piatto(self) -> None:
        testo = "goto_location: cucina\nsay: eccomi"
        passi, _ = self.leggi(testo)
        self.assertEqual(compiti.scrivi_passi(passi), testo)


class LaVisitaGuidataInteraCompila(ConCatalogoFinto):
    """
    La prova che conta: il piano per cui il linguaggio è stato allargato.
    """

    def test_compila_senza_errori(self) -> None:
        passi, motivo = self.leggi(VISITA)
        self.assertIsNone(motivo, motivo)
        self.assertEqual(passi[0]["name"], "_sempre")

    def test_saltare_ogni_ramo_atterra_su_un_passo_vero(self) -> None:
        """
        Il controllo che rende sicuro l'esecutore: da qualunque `_ramo`, saltare
        il suo `salta` deve portare **su un passo o alla fine**, mai dentro il
        corpo di un altro ramo.
        """
        passi, _ = self.leggi(VISITA)
        inizi_di_corpo = set()
        for indice, passo in enumerate(passi):
            if passo["name"] == "_ramo":
                inizi_di_corpo.add(indice + 1)

        for indice, passo in enumerate(passi):
            if passo["name"] != "_ramo":
                continue
            atterra = indice + 1 + passo["arguments"]["salta"]
            self.assertLessEqual(atterra, len(passi))
            # Atterrare sull'inizio del corpo di un altro ramo sarebbe entrare
            # in un blocco senza averne guardato il verdetto.
            self.assertNotIn(atterra, inizi_di_corpo)

    def test_i_tre_rami_della_prima_domanda_coprono_tutto(self) -> None:
        passi, _ = self.leggi(VISITA)
        primi = [p for p in passi if p["name"] == "_ramo"][:1]
        self.assertEqual(primi[0]["arguments"]["verdetto"], "si")
        verdetti = [p["arguments"]["verdetto"]
                    for p in passi if p["name"] == "_ramo"]
        # Due domande annidate («vuoi informazioni?») più i tre della prima.
        self.assertEqual(verdetti.count("no"), 1)
        self.assertEqual(verdetti.count("non_capito"), 1)
        self.assertEqual(verdetti.count("si"), 3)


if __name__ == "__main__":
    unittest.main()
