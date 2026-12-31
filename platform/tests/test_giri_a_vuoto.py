"""
Un piano che si ripete deve poter smettere.

Il 28 agosto la prima visita guidata vera ha fatto **677 giri in pochi minuti**:
una navigazione annullata faceva fallire il giro, il piano ricominciava subito,
il nuovo `goto_location` annullava quello ancora in volo, che falliva. Ogni
fallimento produceva il successivo.

Lo spreco è la parte meno grave. La parte grave è che con un'azione ogni due
decimi di secondo il robot **non ha mai avuto un istante per ascoltare**: il
«fermati» detto a voce non è stato ignorato, è diventato irraggiungibile. Un
ciclo che si mangia il canale con cui gli si direbbe di smettere è la cosa da
non lasciare in casa di nessuno, e il rimedio non è un limite generoso: è un
limite basso.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import esecuzione  # noqa: E402
from app.main import GIRI_A_VUOTO_PRIMA_DI_ARRENDERSI as LIMITE  # noqa: E402

PIANO = [
    {"name": "_sempre", "arguments": {}},
    {"name": "goto_location", "arguments": {"location": "ingresso"}},
    {"name": "say", "arguments": {"text": "eccomi"}},
]


class Giostra:
    """
    La stessa contabilità di `/continue`, senza HTTP.

    Un giro per volta: si consegna un passo, il finto robot dice com'è andata,
    e si contano i giri a vuoto esattamente come li conta la piattaforma. Se
    questo e `main.continua` divergessero la prova non varrebbe niente — per
    questo il limite è importato da lì, non ricopiato.
    """

    def __init__(self, esiti: list[bool]) -> None:
        self.esiti = list(esiti)
        self.restanti: list[dict] = []
        self.a_vuoto = 0
        self.consegnati: list[str] = []
        self.fermato_perche: str | None = None

    def gira(self, quanti_al_massimo: int = 2000) -> None:
        self.restanti = list(PIANO)
        for _ in range(quanti_al_massimo):
            esecuzione.scorri_il_controllo(self.restanti, None)
            if not self.restanti:
                self.restanti = list(PIANO)
                continue

            passo = self.restanti.pop(0)
            self.consegnati.append(passo["name"])
            riuscito = self.esiti.pop(0) if self.esiti else True

            if riuscito:
                self.a_vuoto = 0
                continue

            self.a_vuoto += 1
            if self.a_vuoto >= LIMITE:
                self.fermato_perche = f"{self.a_vuoto} giri a vuoto"
                return
            self.restanti = []          # il giro finisce, il piano ricomincia


class UnCicloCheFallisceSiFerma(unittest.TestCase):

    def test_tre_fallimenti_di_fila_fermano_il_piano(self) -> None:
        giostra = Giostra([False] * 50)
        giostra.gira()
        self.assertIsNotNone(giostra.fermato_perche)
        self.assertEqual(giostra.a_vuoto, LIMITE)

    def test_non_arriva_a_seicento_giri(self) -> None:
        """
        La misura che conta: quante azioni finiscono sul robot prima che
        qualcuno intervenga. Erano 677.
        """
        giostra = Giostra([False] * 1000)
        giostra.gira()
        self.assertLessEqual(len(giostra.consegnati), LIMITE)


class UnCicloCheFunzionaNonSiFerma(unittest.TestCase):

    def test_un_piano_sano_gira_quanto_gli_pare(self) -> None:
        giostra = Giostra([])           # tutto riesce
        giostra.gira(quanti_al_massimo=500)
        self.assertIsNone(giostra.fermato_perche)
        # Non un numero esatto: il conto delle iterazioni comprende anche
        # quelle spese a ricaricare la coda. Quello che deve valere è che
        # il piano abbia girato **molte** volte senza fermarsi.
        self.assertGreater(giostra.consegnati.count("goto_location"), 100)
        self.assertEqual(giostra.a_vuoto, 0)

    def test_i_giri_a_vuoto_sono_di_fila_non_in_tutto(self) -> None:
        """
        Una visita che gira tutta la giornata non deve fermarsi perché ogni
        tanto qualcosa va storto. Due fallimenti, un successo, e il conto
        riparte da zero.
        """
        alterni = [False, False, True] * 40
        giostra = Giostra(alterni)
        giostra.gira(quanti_al_massimo=120)
        self.assertIsNone(giostra.fermato_perche)
        # Con LIMITE = 3 due fallimenti di fila non bastano mai, per quanti
        # ce ne siano in totale.
        self.assertGreater(len(giostra.consegnati), 50)
        self.assertLess(giostra.a_vuoto, LIMITE)


class IlLimiteEBasso(unittest.TestCase):

    def test_tre_e_non_di_piu(self) -> None:
        """
        Non è pignoleria sul numero: è che il danno cresce in un modo che dal
        registro non si vede. Ogni giro a vuoto è tempo in cui il robot non
        ascolta, e la soglia deve stare dove il canale della voce è ancora
        vivo.
        """
        self.assertLessEqual(LIMITE, 5)
        self.assertGreaterEqual(LIMITE, 2)


if __name__ == "__main__":
    unittest.main()
