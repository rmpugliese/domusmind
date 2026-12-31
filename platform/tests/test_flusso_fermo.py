"""
Distinguere «guardo e non c'è nessuno» da «non sto guardando più».

Il 23 agosto 2026 una telecamera del giardino è rimasta muta per mezz'ora. Il
registro non aveva una riga, la pagina diceva «acceso — la telecamera sta
guardando», e servivano tre misure da fuori per scoprire che il flusso stava
benissimo: era il sole in campo che azzerava il contrasto.

Ma la stessa pagina avrebbe detto **esattamente la stessa cosa** con il flusso
morto. È quello il difetto: non la telecamera cieca, la frase che non sa di
non sapere. Il conteggio dei fotogrammi arriva col battito proprio per
separare i due casi, e queste prove tengono ferma la separazione.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import pagine  # noqa: E402


def in_chiaro(stato: dict) -> str:
    """La riga come la legge una persona, senza i tag."""
    return re.sub("<[^>]+>", "", pagine._stato_adesso(stato))


class LaRigaDelRilevamento(unittest.TestCase):

    def test_spento_e_spento(self) -> None:
        testo = in_chiaro({"detection_active": False})
        self.assertIn("spento", testo)
        self.assertNotIn("fotogrammi", testo)

    def test_acceso_e_con_fotogrammi_sta_guardando(self) -> None:
        testo = in_chiaro({"detection_active": True, "fotogrammi": 19})
        self.assertIn("sta guardando", testo)
        self.assertIn("19 fotogrammi", testo)

    def test_acceso_e_senza_fotogrammi_non_sta_guardando(self) -> None:
        """La frase che prima mentiva, e adesso no."""
        testo = in_chiaro({"detection_active": True, "fotogrammi": 0,
                           "flusso_fermo_da_s": 61})
        self.assertNotIn("sta guardando", testo)
        self.assertIn("non arriva nessun fotogramma", testo)
        self.assertIn("61 secondi", testo)

    def test_zero_fotogrammi_basta_anche_senza_il_cronometro(self) -> None:
        testo = in_chiaro({"detection_active": True, "fotogrammi": 0})
        self.assertNotIn("sta guardando", testo)
        self.assertIn("non arriva nessun fotogramma", testo)

    def test_un_dispositivo_che_non_conta_i_fotogrammi_resta_com_era(self) -> None:
        """
        La OAK-D il contatore non ce l'ha: il suo modello gira a bordo e i
        fotogrammi non attraversano niente. Assente non vuol dire zero — se lo
        confondessimo, l'unico rilevatore che non può avere questo guasto
        risulterebbe guasto sempre.
        """
        testo = in_chiaro({"detection_active": True})
        self.assertIn("sta guardando", testo)
        self.assertNotIn("fotogrammi", testo)

    def test_i_due_campi_non_fanno_una_riga_per_conto_loro(self) -> None:
        """Sono la prova di `detection_active`, non dati da elencare accanto."""
        html = pagine._stato_adesso({"detection_active": True, "fotogrammi": 19,
                                     "batteria": 80})
        self.assertNotIn(">fotogrammi<", html)
        self.assertIn("batteria", html)


if __name__ == "__main__":
    unittest.main()
