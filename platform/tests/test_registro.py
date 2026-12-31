"""
Prove sul registro degli eventi: filtrarlo e farlo scadere.

Il registro cresce e basta — 836 righe in due mesi e mezzo, l'83 % delle quali
`posizione`, `person_detected`, `person_lost`. Non pesa (380 KB), ma **non si
legge**: per trovare una caduta bisogna scorrere duecento righe di robot che si
sposta. E non c'era nessun modo di toglierne nemmeno una.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import store  # noqa: E402
from app.admin import TIPI_CADUTA, _tipi_della_vista  # noqa: E402

DISPOSITIVO = "prova-registro"


class ConUnDatabaseSuo(unittest.TestCase):
    """
    Ogni prova su un database vuoto e suo: queste scrivono eventi e
    impostazioni, e farlo sul database di sviluppo le rende dipendenti
    dall'ordine in cui girano.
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


def _con_data(device_id: str, tipo: str, quando: datetime) -> int:
    """Un evento con una data scelta: `registra_evento` usa sempre adesso."""
    id_evento = store.registra_evento(device_id, tipo, {"prova": True})
    with store.connessione() as conn:
        conn.execute("UPDATE events SET at = ? WHERE id = ?",
                     (quando.isoformat(), id_evento))
    return id_evento


class FiltrareIlRegistro(ConUnDatabaseSuo):

    def setUp(self) -> None:
        super().setUp()
        for tipo in ("posizione", "person_detected", "person_lost",
                     "person_on_floor", "person_recovered", "rilevamento_incerto"):
            store.registra_evento(DISPOSITIVO, tipo, {"prova": True})

    def tearDown(self) -> None:
        with store.connessione() as conn:
            conn.execute("DELETE FROM events WHERE device_id = ?", (DISPOSITIVO,))

    def test_senza_filtro_tornano_tutti(self) -> None:
        tipi = {e["tipo"] for e in store.eventi(50, device_id=DISPOSITIVO)}
        self.assertEqual(len(tipi), 6)

    def test_la_vista_cadute_tiene_solo_la_famiglia_della_caduta(self) -> None:
        righe = store.eventi(50, device_id=DISPOSITIVO, tipi=TIPI_CADUTA)
        self.assertEqual({e["tipo"] for e in righe}, set(TIPI_CADUTA))

    def test_fra_le_cadute_c_e_anche_il_rilevamento_incerto(self) -> None:
        """
        **Non è una caduta, ma è il momento in cui non si è potuto dire se ce ne
        fosse una.** Lasciarlo fuori farebbe leggere come notte tranquilla una
        notte in cui la telecamera vedeva a singhiozzo — successo il 29 ottobre
        2026, quattro volte in un'ora.
        """
        self.assertIn("rilevamento_incerto", TIPI_CADUTA)

    def test_la_posizione_del_robot_non_e_una_caduta(self) -> None:
        righe = store.eventi(50, device_id=DISPOSITIVO, tipi=TIPI_CADUTA)
        self.assertNotIn("posizione", {e["tipo"] for e in righe})

    def test_il_conteggio_segue_il_filtro(self) -> None:
        """
        Serve a scrivere «ne restano fuori N»: un conteggio che ignorasse il
        filtro direbbe sempre il totale, e la frase diventerebbe una bugia.
        """
        self.assertEqual(store.conta_eventi(DISPOSITIVO, TIPI_CADUTA), 3)
        self.assertEqual(store.conta_eventi(DISPOSITIVO), 6)

    def test_tutto_vuol_dire_nessun_filtro_non_nessun_tipo(self) -> None:
        """La distinzione che fa la differenza fra «mostra tutto» e «mostra niente»."""
        self.assertIsNone(_tipi_della_vista("tutto"))
        self.assertEqual(_tipi_della_vista("cadute"), TIPI_CADUTA)

    def test_una_vista_sconosciuta_non_svuota_la_pagina(self) -> None:
        """Un indirizzo storpiato a mano deve mostrare qualcosa, non il vuoto."""
        self.assertIsNotNone(_tipi_della_vista("conta"))


class FarScadereIlRegistro(ConUnDatabaseSuo):

    def setUp(self) -> None:
        super().setUp()
        self.prima = store.impostazione(store.CHIAVE_CONSERVAZIONE_EVENTI)
        adesso = datetime.now(timezone.utc)
        self.vecchio = _con_data(DISPOSITIVO, "posizione", adesso - timedelta(days=40))
        self.recente = _con_data(DISPOSITIVO, "posizione", adesso - timedelta(hours=2))

    def tearDown(self) -> None:
        with store.connessione() as conn:
            conn.execute("DELETE FROM events WHERE device_id = ?", (DISPOSITIVO,))
        store.scrivi_impostazione(store.CHIAVE_CONSERVAZIONE_EVENTI,
                                  self.prima if self.prima is not None else "0")

    def _ci_sono(self) -> set[int]:
        with store.connessione() as conn:
            return {r["id"] for r in conn.execute(
                "SELECT id FROM events WHERE device_id = ?", (DISPOSITIVO,))}

    def test_zero_vuol_dire_per_sempre(self) -> None:
        """
        **Il valore di partenza non cancella niente**, ed è di proposito:
        buttare via la memoria di cosa è successo in una struttura è una
        decisione che qualcuno deve prendere, non un comportamento che si
        accende da solo al primo avvio.
        """
        store.scrivi_impostazione(store.CHIAVE_CONSERVAZIONE_EVENTI, "0")
        self.assertEqual(store.pulisci_eventi(), 0)
        self.assertIn(self.vecchio, self._ci_sono())

    def test_a_trenta_giorni_cade_il_vecchio_e_resta_il_recente(self) -> None:
        store.scrivi_impostazione(store.CHIAVE_CONSERVAZIONE_EVENTI, "30")
        store.pulisci_eventi()
        rimasti = self._ci_sono()
        self.assertNotIn(self.vecchio, rimasti)
        self.assertIn(self.recente, rimasti)

    def test_dice_quanti_ne_ha_portati_via(self) -> None:
        """
        Una pulizia silenziosa che cancella troppo e una che non parte si
        assomigliano troppo: il numero è l'unica cosa che le distingue.
        """
        store.scrivi_impostazione(store.CHIAVE_CONSERVAZIONE_EVENTI, "30")
        self.assertEqual(store.pulisci_eventi(), 1)

    def test_si_conta_prima_di_cancellare(self) -> None:
        """Il numero che la pagina mostra accanto al pulsante, prima di premerlo."""
        self.assertEqual(store.conta_eventi_scaduti(30), 1)
        self.assertEqual(store.conta_eventi_scaduti(0), 0,
                         "«per sempre» non ha scaduti")


if __name__ == "__main__":
    unittest.main()


class NascondereUnTipo(ConUnDatabaseSuo):
    """
    **Nascondere non è cancellare**, e la differenza non è pedanteria.

    Con ottocento righe, un pulsante per riga è un lavoro che non finisce:
    domani sono novecento. Quello che dà fastidio non è *quell'evento*, è *quel
    tipo* — e nasconderlo vale anche per quelli che devono ancora arrivare.

    Ma un filtro che non dichiara cosa toglie è indistinguibile da un sistema
    che ha smesso di registrare: l'evento resta nel registro, e la pagina dice
    sempre cosa sta nascondendo.
    """

    def setUp(self) -> None:
        super().setUp()
        self.prima = store.impostazione(store.CHIAVE_EVENTI_NASCOSTI)
        store.scrivi_impostazione(store.CHIAVE_EVENTI_NASCOSTI, "")
        for tipo in ("posizione", "person_on_floor"):
            store.registra_evento(DISPOSITIVO, tipo, {"prova": True})

    def tearDown(self) -> None:
        with store.connessione() as conn:
            conn.execute("DELETE FROM events WHERE device_id = ?", (DISPOSITIVO,))
        store.scrivi_impostazione(store.CHIAVE_EVENTI_NASCOSTI,
                                  self.prima if self.prima is not None else "")

    def test_si_parte_senza_niente_di_nascosto(self) -> None:
        self.assertEqual(store.tipi_nascosti(), ())

    def test_nascosto_non_compare_piu_nell_elenco(self) -> None:
        store.nascondi_tipo("posizione")
        righe = store.eventi(50, device_id=DISPOSITIVO,
                             esclusi=store.tipi_nascosti())
        self.assertNotIn("posizione", {r["tipo"] for r in righe})
        self.assertIn("person_on_floor", {r["tipo"] for r in righe})

    def test_ma_resta_nel_registro(self) -> None:
        """La prova che distingue «nascondi» da «cancella»."""
        store.nascondi_tipo("posizione")
        tutti = store.eventi(50, device_id=DISPOSITIVO)
        self.assertIn("posizione", {r["tipo"] for r in tutti})

    def test_si_torna_indietro(self) -> None:
        store.nascondi_tipo("posizione")
        store.mostra_tipo("posizione")
        self.assertEqual(store.tipi_nascosti(), ())
        righe = store.eventi(50, device_id=DISPOSITIVO,
                             esclusi=store.tipi_nascosti())
        self.assertIn("posizione", {r["tipo"] for r in righe})

    def test_nascondere_due_volte_non_lo_duplica(self) -> None:
        store.nascondi_tipo("posizione")
        store.nascondi_tipo("posizione")
        self.assertEqual(store.tipi_nascosti(), ("posizione",))

    def test_il_conteggio_segue_l_esclusione(self) -> None:
        store.nascondi_tipo("posizione")
        self.assertEqual(
            store.conta_eventi(DISPOSITIVO, esclusi=store.tipi_nascosti()), 1)
        self.assertEqual(store.conta_eventi(DISPOSITIVO), 2,
                         "il totale vero non cambia: serve a dire quanti ne nasconde")
