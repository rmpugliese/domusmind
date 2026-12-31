"""
Prove sulla sospensione di un compito programmato.

**La colonna esisteva, il gesto no.** `compiti.py` salta da sempre i compiti con
`attivo = 0`, ma nessuna funzione e nessuna pagina potevano scriverlo: l'unico
modo di far tacere una sveglia era cancellarla, e con lei orario, giorni e
piano. Le regole invece si sospendono da sempre — era un'asimmetria, non una
scelta.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import compiti, store  # noqa: E402


class ConUnDatabaseSuo(unittest.TestCase):
    """
    Ogni prova su un database vuoto e suo.

    **Non è pignoleria.** Scritte contro il database di sviluppo, queste prove
    gli lasciavano dentro i piani di prova: il nome di un piano è unico, e dal
    secondo giro in poi fallivano tutte per una collisione che non c'entrava
    niente con quello che provano. È lo stesso difetto che la preparazione di
    `test_vista` descrive — «la prova falliva nella suite e passava da sola, il
    sintomo che non è il codice a essere instabile, è l'isolamento a mancare».
    """

    def setUp(self) -> None:
        self._cartella = tempfile.mkdtemp()
        self._vecchio = store.DB_PATH
        store.DB_PATH = Path(self._cartella) / "prova.db"
        store._da_eseguire.clear()
        store.inizializza()

    def tearDown(self) -> None:
        store.DB_PATH = self._vecchio
        shutil.rmtree(self._cartella, ignore_errors=True)


class SospendereUnCompito(ConUnDatabaseSuo):

    def setUp(self) -> None:
        super().setUp()
        self.piano = store.salva_piano(
            "Prova sospensione", "", [{"name": "say", "arguments": {"text": "ciao"}}])
        self.compito = store.salva_compito(self.piano, "temi-prova", "08:00", "1234567")

    def _mio(self) -> dict:
        return next(c for c in store.compiti() if c["id"] == self.compito)

    def test_nasce_attivo(self) -> None:
        """Chi programma qualcosa si aspetta che parta, non che vada acceso dopo."""
        self.assertTrue(self._mio()["attivo"])

    def test_si_spegne_e_si_riaccende(self) -> None:
        store.commuta_compito(self.compito)
        self.assertFalse(self._mio()["attivo"])
        store.commuta_compito(self.compito)
        self.assertTrue(self._mio()["attivo"])

    def test_sospendere_non_perde_orario_giorni_e_piano(self) -> None:
        """
        **È tutta la differenza con «elimina».** Un compito spento conserva
        quello che serve per riaccenderlo; uno cancellato va riscritto a
        memoria, ed è lì che un orario diventa 8:30 invece di 8:00.
        """
        store.commuta_compito(self.compito)
        c = self._mio()
        self.assertEqual(c["ora"], "08:00")
        self.assertEqual(c["giorni"], "1234567")
        self.assertEqual(c["plan_id"], self.piano)

    def test_acceso_viene_scelto_quando_e_ora(self) -> None:
        """
        Prima di provare che spento **non** parte, si prova che acceso parte:
        altrimenti la prova sotto passerebbe anche con uno scheduler rotto.
        """
        quando = datetime(2026, 10, 29, 8, 0).astimezone()
        scelto = compiti.dovuto("temi-prova", adesso=quando)
        self.assertIsNotNone(scelto, "alle 08:00 questo compito è dovuto")
        self.assertEqual(scelto["id"], self.compito)

    def test_sospeso_non_viene_scelto(self) -> None:
        """
        Il contratto fra la colonna e chi la legge. Spegnere nel database senza
        che lo scheduler lo rispetti sarebbe **un interruttore scollegato**, che
        è peggio di nessun interruttore: si crede di aver zittito la sveglia e
        alle otto il robot parte lo stesso.
        """
        store.commuta_compito(self.compito)
        quando = datetime(2026, 10, 29, 8, 0).astimezone()
        self.assertIsNone(compiti.dovuto("temi-prova", adesso=quando))


class FermareChiudeLeRighe(ConUnDatabaseSuo):
    """
    **Fermare un piano lasciava i suoi ordini aperti.**

    Il pulsante toglieva il piano dalla memoria e registrava l'evento, ma
    nessuno scriveva l'esito del comando che quel piano stava eseguendo: nel
    cruscotto restava «in corso» per sempre, a robot fermo. Misurato il 30
    ottobre 2026 su «Tour Fotografico», fermato da O.C.I.O. e rimasto appeso.

    Vale per tutt'e tre i modi di fermare — dal cruscotto, dall'amministrazione
    e a voce — perché la riga appesa è la stessa.
    """

    def setUp(self) -> None:
        super().setUp()
        self.piano = store.salva_piano(
            "Prova arresto", "", [{"name": "say", "arguments": {"text": "ciao"}}])
        self.comando = store.crea_comando(
            "temi-prova", self.piano, "Prova arresto", "prova")

    def _esito(self) -> str | None:
        with store.connessione() as conn:
            riga = conn.execute("SELECT esito FROM comandi WHERE id = ?",
                                (self.comando,)).fetchone()
        return riga["esito"] if riga else None

    def test_prima_di_fermare_il_comando_e_aperto(self) -> None:
        self.assertIsNone(self._esito())

    def test_fermare_scrive_l_esito_e_dice_chi(self) -> None:
        store.segna_interrotto({"comando": self.comando}, "fermato da O.C.I.O.")
        self.assertEqual(self._esito(), "fermato da O.C.I.O.")

    def test_senza_piano_non_fa_niente(self) -> None:
        """`ferma` su un robot che non stava facendo niente non deve esplodere."""
        store.segna_interrotto(None, "fermato da qualcuno")
        self.assertIsNone(self._esito())

    def test_un_piano_senza_comando_non_rompe(self) -> None:
        """Un piano partito da una regola non ha un comando dietro."""
        store.segna_interrotto({"comando": None, "compito": None}, "fermato")
        self.assertIsNone(self._esito())


if __name__ == "__main__":
    unittest.main()
