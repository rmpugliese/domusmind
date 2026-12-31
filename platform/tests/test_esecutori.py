"""
Chi può eseguire un piano, e quando lo si scopre.

Il controllo esisteva già ed era giusto: alla partenza la piattaforma rivalida
i passi contro il manifest e rifiuta quelli che il dispositivo non sa fare. Ma
un piano con `goto_location` programmato su una telecamera veniva rifiutato
**alle tre di notte**, scrivendo «non eseguibile» in una colonna che a
quell'ora non guarda nessuno.

Queste prove tengono fermo lo stesso controllo portato dove qualcuno può ancora
rimediare: nel momento in cui si sceglie.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import compiti, store  # noqa: E402

ROBOT = [
    {"name": "goto_location", "parameters": {"required": ["location"]}},
    {"name": "say", "parameters": {"required": ["text"]}},
    {"name": "capture_image", "parameters": {}},
    {"name": "start_detection", "parameters": {}},
]
TELECAMERA = [
    {"name": "capture_image", "parameters": {}},
    {"name": "start_detection", "parameters": {}},
]

RONDA = [
    {"name": "goto_location", "arguments": {"location": "ingresso"}},
    {"name": "capture_image", "arguments": {}},
    {"name": "send_email", "arguments": {"text": "guarda"}},
]
SOLO_FOTO = [{"name": "capture_image", "arguments": {}}]
SOLO_PIATTAFORMA = [{"name": "send_email", "arguments": {"text": "ciao"}}]


class ChiPuoEseguire(unittest.TestCase):

    def setUp(self) -> None:
        self._cartella = tempfile.TemporaryDirectory()
        self._db = store.DB_PATH
        store.DB_PATH = Path(self._cartella.name) / "prova.db"
        store.inizializza()
        store.registra_dispositivo("temi-1", "robot", "Temi")
        store.salva_manifest("temi-1", {"capabilities": ROBOT})
        store.registra_dispositivo("cam-1", "camera", "Giardino")
        store.salva_manifest("cam-1", {"capabilities": TELECAMERA})

    def tearDown(self) -> None:
        store.DB_PATH = self._db
        self._cartella.cleanup()

    def nomi(self, passi) -> list[str]:
        return [d["name"] for d in compiti.esecutori(passi)]

    def test_i_passi_della_piattaforma_non_contano(self) -> None:
        """
        `send_email` lo sa fare chi sta in mezzo, non il robot: un piano che ne
        è fatto solo può essere associato a chiunque.
        """
        self.assertEqual(compiti.capacita_richieste(RONDA),
                         {"goto_location", "capture_image"})
        self.assertEqual(compiti.capacita_richieste(SOLO_PIATTAFORMA), set())
        self.assertEqual(sorted(self.nomi(SOLO_PIATTAFORMA)), ["Giardino", "Temi"])

    def test_un_piano_che_cammina_lo_esegue_solo_il_robot(self) -> None:
        self.assertEqual(self.nomi(RONDA), ["Temi"])

    def test_un_piano_che_fotografa_lo_esegue_chiunque_fotografi(self) -> None:
        self.assertEqual(sorted(self.nomi(SOLO_FOTO)), ["Giardino", "Temi"])

    def test_puo_eseguire_e_coerente_con_esecutori(self) -> None:
        for passi in (RONDA, SOLO_FOTO, SOLO_PIATTAFORMA):
            for device_id, nome in (("temi-1", "Temi"), ("cam-1", "Giardino")):
                self.assertEqual(
                    compiti.puo_eseguire(device_id, passi),
                    nome in self.nomi(passi),
                    f"{nome} / {passi}",
                )

    def test_un_dispositivo_senza_manifest_non_puo_niente(self) -> None:
        """
        Accoppiato ma muto: finché non manda il manifest non si sa cosa sa
        fare, e «non si sa» non deve valere come «sa tutto».

        **Nemmeno per i piani di sola piattaforma.** Prima erano concessi, ed
        era un'incoerenza: alla consegna la rivalidazione li rifiuta comunque
        con «manifest non ancora ricevuto». Meglio dire subito la stessa cosa
        che dirà chi esegue.
        """
        store.registra_dispositivo("nuovo-1", "robot", "Appena arrivato")
        self.assertFalse(compiti.puo_eseguire("nuovo-1", SOLO_FOTO))
        self.assertFalse(compiti.puo_eseguire("nuovo-1", SOLO_PIATTAFORMA))

    def test_due_robot_con_mappe_diverse(self) -> None:
        """
        Il buco che con un robot solo non si vedeva.

        Due temi dichiarano tutti e due `goto_location`, ma ciascuno ha **la
        sua mappa**. Un piano che dice «vai in cucina» è eseguibile da chi ha
        la cucina, e controllare i soli nomi delle capacità lo offrirebbe a
        entrambi — con il secondo che fallisce quando parte.
        """
        con_cucina = [{
            "name": "goto_location",
            "parameters": {
                "type": "object",
                "properties": {"location": {"enum_from_context": "locations"}},
                "required": ["location"],
            },
        }]
        store.registra_dispositivo("temi-cucina", "robot", "Piano terra")
        store.salva_manifest("temi-cucina", {
            "capabilities": con_cucina,
            "context": {"locations": ["cucina", "soggiorno"]},
        })
        store.registra_dispositivo("temi-sopra", "robot", "Piano sopra")
        store.salva_manifest("temi-sopra", {
            "capabilities": con_cucina,
            "context": {"locations": ["camera", "bagno"]},
        })

        in_cucina = [{"name": "goto_location", "arguments": {"location": "cucina"}}]
        self.assertTrue(compiti.puo_eseguire("temi-cucina", in_cucina))
        self.assertFalse(compiti.puo_eseguire("temi-sopra", in_cucina))

        # E al contrario, per non scambiare «filtra» con «rifiuta sempre».
        in_camera = [{"name": "goto_location", "arguments": {"location": "camera"}}]
        self.assertFalse(compiti.puo_eseguire("temi-cucina", in_camera))
        self.assertTrue(compiti.puo_eseguire("temi-sopra", in_camera))


class IValoriAmmessiSiControllanoSubito(unittest.TestCase):
    """
    `imposta_ambito: pippo` deve fallire mentre lo si scrive, non quando parte.

    Per un passo che cambia il comportamento dell'intero impianto, scoprirlo
    all'esecuzione vuol dire scoprirlo quando il robot è già in mezzo a un giro.
    """

    def setUp(self) -> None:
        self._vero = compiti.catalogo
        compiti.catalogo = lambda: {
            "imposta_ambito": {
                "name": "imposta_ambito",
                "parameters": {
                    "type": "object",
                    "properties": {"valore": {"enum": ["globale", "locale"]}},
                    "required": ["valore"],
                },
            },
            "say": {"name": "say", "parameters": {"required": ["text"]}},
        }

    def tearDown(self) -> None:
        compiti.catalogo = self._vero

    def test_un_valore_ammesso_passa(self) -> None:
        passi, motivo = compiti.leggi_passi("imposta_ambito: locale")
        self.assertIsNone(motivo)
        self.assertEqual(passi, [{"name": "imposta_ambito",
                                  "arguments": {"valore": "locale"}}])

    def test_un_valore_inventato_viene_rifiutato_con_l_elenco(self) -> None:
        _, motivo = compiti.leggi_passi("imposta_ambito: pippo")
        self.assertIsNotNone(motivo)
        self.assertIn("globale o locale", motivo)
        self.assertIn("pippo", motivo)

    def test_chi_non_dichiara_valori_non_viene_toccato(self) -> None:
        passi, motivo = compiti.leggi_passi("say: qualunque cosa")
        self.assertIsNone(motivo)
        self.assertEqual(passi[0]["arguments"], {"text": "qualunque cosa"})


if __name__ == "__main__":
    unittest.main()
