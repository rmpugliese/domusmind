"""
La conoscenza legata a un luogo, e le due maniere di trattarla.

Sono due impianti diversi che condividono lo stesso codice:

- una **casa**, dove una nota della cucina serve anche dal soggiorno — «dove
  sono le medicine?» è una domanda che non ha una stanza;
- un'**esposizione**, dove le schede delle altre postazioni sono il modo più
  diretto perché il robot, davanti a un'auto, risponda con i dati di un'altra.

Quello che queste prove tengono fermo non è il filtro: è **cosa viene detto di
quello che manca**. Un filtro silenzioso produce esattamente il guasto che
questo progetto insegue da mesi — qualcosa che non sa e risponde lo stesso — e
tre delle prove qui sotto esistono solo per verificare che l'assenza sia
dichiarata.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import agent, luogo, store  # noqa: E402


def nota(titolo: str, testo: str, dove: str | None = None) -> dict:
    return {"titolo": titolo, "testo": testo, "dove": dove, "device_id": None}


CUCINA = nota("Il forno", "si accende col pulsante di destra", "cucina")
CAMERA = nota("La finestra", "resta socchiusa di notte", "camera")
SEMPRE = nota("Medicine", "alle otto, nel pensile", None)

TONALE = nota("Tonale, motore", "1.5 ibrido, 130 cavalli", "Tonale")
PANDA = nota("Panda, motore", "1.0 tre cilindri, 70 cavalli", "Panda")


class ComeSiDivide(unittest.TestCase):
    """Il taglio in tre, che è lo stesso per le note e per i contenuti."""

    def test_qui_ovunque_altrove(self) -> None:
        qui, ovunque, altrove = luogo.dividi([CUCINA, SEMPRE, CAMERA], "cucina")
        self.assertEqual(qui, [CUCINA])
        self.assertEqual(ovunque, [SEMPRE])
        self.assertEqual(altrove, [CAMERA])

    def test_senza_posizione_niente_e_di_qui(self) -> None:
        qui, ovunque, altrove = luogo.dividi([CUCINA, SEMPRE], None)
        self.assertEqual(qui, [])
        self.assertEqual(ovunque, [SEMPRE])
        self.assertEqual(altrove, [CUCINA])

    def test_maiuscole_e_spazi_non_contano(self) -> None:
        """
        Una mappa rifatta con «Cucina» renderebbe muta ogni nota della cucina,
        in silenzio. Non vale la pena rischiarlo per un confronto stretto.
        """
        qui, _, _ = luogo.dividi([CUCINA], "  CUCINA ")
        self.assertEqual(qui, [CUCINA])


class InUnaCasa(unittest.TestCase):
    """Ambito globale: si mette davanti, non si nasconde."""

    def cornice(self, note, dove=None) -> str:
        return agent.cornice_di_conoscenza(note, dove, store.AMBITO_GLOBALE)

    def test_le_note_di_qui_vanno_in_cima_e_sono_dichiarate(self) -> None:
        testo = self.cornice([CAMERA, SEMPRE, CUCINA], "cucina")
        self.assertIn("adesso è in cucina", testo)
        self.assertLess(testo.index("Il forno"), testo.index("La finestra"))

    def test_le_altre_stanze_restano_raggiungibili(self) -> None:
        """
        È il motivo per cui in una casa non si filtra: «dove sono le medicine?»
        chiesto dal soggiorno deve continuare a funzionare, e con lui ogni
        domanda che non ha una stanza.
        """
        testo = self.cornice([CAMERA, SEMPRE, CUCINA], "cucina")
        self.assertIn("La finestra", testo)
        self.assertIn("[camera]", testo)      # e si sa di dove parla
        self.assertIn("Medicine", testo)

    def test_senza_posizione_c_e_tutto_lo_stesso(self) -> None:
        testo = self.cornice([CAMERA, SEMPRE, CUCINA], None)
        for pezzo in ("Il forno", "La finestra", "Medicine"):
            self.assertIn(pezzo, testo)

    def test_nessuna_nota_nessuna_cornice(self) -> None:
        self.assertEqual(self.cornice([], "cucina"), "")


class InUnEsposizione(unittest.TestCase):
    """Ambito locale: si nasconde, **e si dichiara di averlo fatto**."""

    def cornice(self, note, dove=None) -> str:
        return agent.cornice_di_conoscenza(note, dove, store.AMBITO_LOCALE)

    def test_solo_la_postazione_davanti_a_cui_si_e(self) -> None:
        testo = self.cornice([TONALE, PANDA, SEMPRE], "Tonale")
        self.assertIn("1.5 ibrido", testo)
        self.assertNotIn("tre cilindri", testo)
        self.assertNotIn("Panda", testo)

    def test_quello_che_manca_viene_dichiarato(self) -> None:
        """
        La prova più importante del file. Senza questa riga il modello si
        ritrova con una scheda sola e nessuna spiegazione, che è la condizione
        esatta in cui ricostruisce a memoria i dati dell'altra auto.
        """
        testo = self.cornice([TONALE, PANDA, SEMPRE], "Tonale")
        self.assertIn("non le hai", testo)
        self.assertIn("proponi di andare lì", testo)

    def test_le_note_senza_luogo_restano(self) -> None:
        testo = self.cornice([TONALE, PANDA, SEMPRE], "Tonale")
        self.assertIn("Medicine", testo)

    def test_senza_posizione_non_si_parla_di_niente(self) -> None:
        testo = self.cornice([TONALE, PANDA], None)
        self.assertNotIn("ibrido", testo)
        self.assertNotIn("cilindri", testo)
        self.assertIn("non sa davanti a cosa si trova", testo)

    def test_in_movimento_non_e_una_postazione(self) -> None:
        """«in movimento» è una posizione dichiarata, non un luogo."""
        testo = self.cornice([TONALE], agent.IN_MOVIMENTO)
        self.assertIn("non sa davanti a cosa si trova", testo)
        self.assertNotIn("ibrido", testo)

    def test_una_postazione_senza_schede_lo_dice(self) -> None:
        testo = self.cornice([PANDA, SEMPRE], "Tonale")
        self.assertIn("non hai nessuna scheda", testo)
        self.assertNotIn("cilindri", testo)


class GliStrumentiEsterni(unittest.TestCase):
    """
    In un'esposizione, senza sapere davanti a cosa si è, il modello **non deve
    poter cercare altrove**.

    Non è una precauzione teorica. Misurato il 23 agosto 2026: a «quanti
    cavalli ha», senza postazione, il modello ha chiamato `cerca_sul_web` e
    risposto *«secondo assicurazione.it la potenza si esprime in cavalli
    vapore»* — una cosa con la forma di una risposta, che parla d'altro. Nel
    prompt c'era già scritto di non farlo.

    Questa prova esiste per ricordare l'esito: **una regola che deve reggere si
    scrive nel codice, non si chiede al modello.**
    """

    MANIFEST = {
        "capabilities": [{"name": "say", "description": "",
                          "parameters": {"type": "object", "properties": {}}}],
    }

    def strumenti(self, senza_postazione: bool) -> list[str]:
        tools = agent.costruisci_tools(
            self.MANIFEST, piani=None, contenuti=None,
            senza_postazione=senza_postazione,
        )
        return [t["function"]["name"] for t in tools]

    def test_con_una_postazione_ci_sono_tutti(self) -> None:
        nomi = self.strumenti(senza_postazione=False)
        self.assertIn("say", nomi)

    def test_senza_postazione_restano_solo_quelli_del_dispositivo(self) -> None:
        nomi = self.strumenti(senza_postazione=True)
        self.assertIn("say", nomi)
        self.assertFalse([n for n in nomi if "__" in n],
                         "nessuno strumento MCP deve arrivare qui")


if __name__ == "__main__":
    unittest.main()
