"""
Prove sulla posizione che viaggia nel battito.

Il battito ha già rovinato la posizione una volta: la **ricalcolava** ogni venti
secondi e la faceva oscillare fra una stanza e «sconosciuta» a robot immobile.
La cura fu toglierla di lì, e aprì un difetto più silenzioso — lo stato vive in
memoria, un riavvio della piattaforma lo azzera, e siccome il robot dichiara la
posizione in quattro momenti soli, nessuno di quei quattro poteva ricapitare per
ore. Il robot sapeva dov'era, la piattaforma no.

Adesso il battito la **ripete** senza ricalcolarla. Queste prove tengono ferma
la distinzione da cui dipende tutto: campo assente, campo a `null` e campo con
un valore sono **tre cose diverse**.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import posizione_dopo_il_battito  # noqa: E402
from app.models import BattitoRequest  # noqa: E402


class LaPosizioneNelBattito(unittest.TestCase):

    def test_una_stanza_dichiarata_vince(self) -> None:
        self.assertEqual(
            posizione_dopo_il_battito(True, "cucina", {"location": "soggiorno"}),
            {"location": "cucina"},
        )

    def test_il_non_so_e_una_dichiarazione_e_va_rispettata(self) -> None:
        """
        Il caso che conta di più. Dopo un viaggio interrotto il robot **sa** di
        non sapere dov'è: conservare la stanza di prima lo farebbe mentire, ed è
        esattamente la bugia («sono in home base», ovunque si trovasse) che è
        costata due giorni.
        """
        self.assertEqual(
            posizione_dopo_il_battito(True, None, {"location": "cucina"}),
            {"location": None},
        )

    def test_chi_non_parla_di_posizioni_non_cancella_quella_del_robot(self) -> None:
        """
        La OAK-D batte come tutti e non ha nessuna posizione da dichiarare. Se
        il suo silenzio venisse letto come «non lo so», ogni suo battito
        cancellerebbe la stanza del robot — e le due telecamere battono più
        spesso di quanto il robot si sposti.
        """
        self.assertEqual(
            posizione_dopo_il_battito(False, None, {"location": "cucina"}),
            {"location": "cucina"},
        )

    def test_senza_niente_da_dire_non_si_inventa_una_chiave(self) -> None:
        self.assertEqual(posizione_dopo_il_battito(False, None, {}), {})

    def test_ripetere_lo_stesso_valore_non_lo_cambia(self) -> None:
        """
        La ragione per cui questa ripetizione è sicura mentre il ricalcolo non
        lo era: duecento battiti di fila con lo stesso valore lasciano lo stato
        dov'era. L'oscillazione nasceva dal *ricalcolare*, non dal *ripetere*.
        """
        stato = {"location": "cucina"}
        for _ in range(200):
            stato = posizione_dopo_il_battito(True, "cucina", stato)
        self.assertEqual(stato, {"location": "cucina"})


class IlCampoAssenteSiDistingueDalNull(unittest.TestCase):
    """
    `None` e «non c'era» arrivano allo stesso modo in Python, e la differenza
    si legge solo da `model_fields_set`. Se pydantic cambiasse comportamento,
    la OAK-D comincerebbe a cancellare la posizione del robot a ogni battito —
    un difetto che non somiglia per niente alla sua causa.
    """

    def test_null_esplicito_risulta_dichiarato(self) -> None:
        richiesta = BattitoRequest.model_validate(
            {"device_id": "temi-x", "location": None},
        )
        self.assertIn("location", richiesta.model_fields_set)

    def test_campo_assente_non_risulta_dichiarato(self) -> None:
        richiesta = BattitoRequest.model_validate({"device_id": "oakd-x"})
        self.assertNotIn("location", richiesta.model_fields_set)

    def test_una_stanza_risulta_dichiarata(self) -> None:
        richiesta = BattitoRequest.model_validate(
            {"device_id": "temi-x", "location": "cucina"},
        )
        self.assertIn("location", richiesta.model_fields_set)
        self.assertEqual(richiesta.location, "cucina")


if __name__ == "__main__":
    unittest.main()
