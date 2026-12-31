"""
Che cosa è successo stanotte, raccontato senza inventare.

Un riassunto è una compressione, e una compressione è il posto ideale in cui
inventare. Queste prove tengono ferme le tre cose che lo rendono affidabile:

* **gli istanti si confrontano in UTC.** Il registro salva `+00:00`, gli
  intervalli nascono in ora locale, e due stringhe ISO con offset diversi si
  ordinano per come sono scritte anziché per l'istante che rappresentano. La
  prima versione sbagliava di due ore restituendo righe perfettamente
  plausibili — il tipo di errore che nessuno nota;
* **quello che si toglie si dichiara.** Un riassunto che tace di aver escluso
  duecento righe lascia credere che quelle righe non ci fossero;
* **il vuoto si dice vuoto.** «Nessun evento da segnalare» è un fatto; qualunque
  frase più rassicurante di così sarebbe inventata.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import cronaca, store  # noqa: E402

MATTINA = datetime.fromisoformat("2026-08-29T08:00:00+02:00")
NOTTE_FONDA = datetime.fromisoformat("2026-08-29T03:00:00+02:00")


class ConUnRegistro(unittest.TestCase):

    def setUp(self) -> None:
        self._cartella = tempfile.TemporaryDirectory()
        self._db = store.DB_PATH
        store.DB_PATH = Path(self._cartella.name) / "prova.db"
        store.inizializza()
        store.registra_dispositivo("cam-1", "camera", "Cameretta")
        store.registra_dispositivo("temi-1", "robot", "Temi")

    def tearDown(self) -> None:
        store.DB_PATH = self._db
        self._cartella.cleanup()

    def accaduto(self, quando: datetime, device_id: str, tipo: str, dati=None) -> None:
        """Scrive un evento a un istante preciso, come lo scriverebbe il vero."""
        import json
        with store.connessione() as conn:
            conn.execute(
                "INSERT INTO events (at, device_id, tipo, dati) VALUES (?, ?, ?, ?)",
                (quando.astimezone(timezone.utc).isoformat(), device_id, tipo,
                 json.dumps(dati) if dati else None),
            )


class GliIntervalli(unittest.TestCase):

    def test_stanotte_al_mattino_e_la_notte_appena_finita(self) -> None:
        da, a = cronaca.intervallo("stanotte", MATTINA)
        self.assertEqual((da.day, da.hour), (28, 23))
        self.assertEqual((a.day, a.hour), (29, 7))

    def test_stanotte_alle_tre_finisce_adesso(self) -> None:
        """
        Chi lo chiede alle tre di notte intende «da quando è buio a adesso».
        Un intervallo che finisse alle sette di *ieri* risponderebbe a un'altra
        domanda.
        """
        da, a = cronaca.intervallo("stanotte", NOTTE_FONDA)
        self.assertEqual((da.day, da.hour), (28, 23))
        self.assertEqual(a, NOTTE_FONDA)

    def test_ieri_va_da_mezzanotte_a_mezzanotte(self) -> None:
        da, a = cronaca.intervallo("ieri", MATTINA)
        self.assertEqual((da.day, da.hour), (28, 0))
        self.assertEqual((a.day, a.hour), (29, 0))

    def test_ogni_periodo_dichiarato_si_sa_calcolare(self) -> None:
        for periodo in cronaca.PERIODI:
            da, a = cronaca.intervallo(periodo, MATTINA)
            self.assertLess(da, a, periodo)

    def test_i_periodi_del_modello_sono_quelli_veri(self) -> None:
        """
        `agent` ricopia questa lista invece di importarla, per non creare un
        anello fra moduli. Ricopiare va bene finché qualcuno controlla che le
        due copie non divergano: un periodo offerto al modello e non
        riconosciuto qui verrebbe silenziosamente sostituito con «stanotte».
        """
        from app import agent
        self.assertEqual(tuple(agent.PERIODI_CRONACA), tuple(cronaca.PERIODI))


class IlConfrontoDegliIstanti(ConUnRegistro):
    """
    Il difetto che questa classe esiste per non far tornare.
    """

    def test_un_evento_dentro_la_notte_ci_finisce(self) -> None:
        self.accaduto(datetime.fromisoformat("2026-08-29T03:40:00+02:00"),
                      "cam-1", "person_on_floor", {"quota": 0.93, "campioni": 130})
        c = cronaca.raccogli("stanotte", adesso=MATTINA)
        self.assertEqual(len(c.voci), 1)
        self.assertEqual(c.voci[0].dispositivo, "Cameretta")

    def test_un_evento_appena_fuori_resta_fuori(self) -> None:
        """
        Le 22:30 sono prima delle 23: fuori. Con il confronto sbagliato di due
        ore ci finiva dentro, e nessuno se ne sarebbe accorto.
        """
        self.accaduto(datetime.fromisoformat("2026-08-28T22:30:00+02:00"),
                      "cam-1", "person_on_floor")
        self.assertTrue(cronaca.raccogli("stanotte", adesso=MATTINA).vuota)

    def test_le_ore_mostrate_sono_quelle_locali(self) -> None:
        self.accaduto(datetime.fromisoformat("2026-08-29T03:40:00+02:00"),
                      "cam-1", "person_on_floor")
        testo = cronaca.in_parole(cronaca.raccogli("stanotte", adesso=MATTINA))
        self.assertIn("03:40", testo)


class QuelloCheSiToglieSiDichiara(ConUnRegistro):

    def test_i_tipi_fuori_elenco_si_contano(self) -> None:
        for _ in range(5):
            self.accaduto(datetime.fromisoformat("2026-08-29T02:00:00+02:00"),
                          "temi-1", "posizione", {"stanza": "cucina"})
        c = cronaca.raccogli("stanotte", adesso=MATTINA)
        self.assertTrue(c.vuota)
        self.assertEqual(c.esclusi, 5)
        self.assertIn("5 eventi di servizio non elencati",
                      cronaca.in_parole(c))

    def test_una_notte_davvero_vuota_lo_dice_e_basta(self) -> None:
        testo = cronaca.in_parole(cronaca.raccogli("stanotte", adesso=MATTINA))
        self.assertIn("Nessun evento da segnalare", testo)
        self.assertNotIn("non elencati", testo)


class QuandoNonCEnienteParlanoIFatti(ConUnRegistro):
    """
    Il modello serve a trasformare un elenco in una frase. Senza elenco non ha
    materiale, e quello che fa è **comprimere via la parte che rende vera la
    frase**: interrogato su una notte vuota ha risposto «non è stato registrato
    alcun evento», mentre di eventi ce n'erano sette — nessuno di quelli che
    contano, che è un'altra cosa.
    """

    def test_dice_che_non_c_e_niente_da_segnalare(self) -> None:
        c = cronaca.raccogli("stanotte", adesso=MATTINA)
        self.assertEqual(cronaca.niente_da_dire(c),
                         "Stanotte non è successo niente da segnalare.")

    def test_gli_eventi_di_servizio_si_contano_lo_stesso(self) -> None:
        """
        È la differenza fra «non è successo niente» e «non è successo niente
        **che ti riguardi**»: la seconda è quella vera, e dice anche che il
        sistema stava guardando.
        """
        for _ in range(7):
            self.accaduto(datetime.fromisoformat("2026-08-29T02:00:00+02:00"),
                          "temi-1", "posizione")
        frase = cronaca.niente_da_dire(cronaca.raccogli("stanotte", adesso=MATTINA))
        self.assertIn("7 eventi di servizio", frase)
        self.assertNotIn("alcun evento", frase)

    def test_ogni_periodo_ha_una_frase_che_sta_in_piedi(self) -> None:
        """«Ultima ora non è successo niente» non è italiano."""
        for periodo in cronaca.PERIODI:
            c = cronaca.raccogli(periodo, adesso=MATTINA)
            frase = cronaca.niente_da_dire(c)
            self.assertTrue(frase[0].isupper(), frase)
            self.assertIn("niente da segnalare", frase)


class LaScelaDeiTipi(ConUnRegistro):

    def test_senza_scelta_valgono_i_predefiniti(self) -> None:
        self.assertEqual(cronaca.tipi_scelti(), cronaca.TIPI_PREDEFINITI)

    def test_una_scelta_vuota_vuol_dire_nessuno(self) -> None:
        """
        Diverso da «non ho ancora scelto», che torna ai predefiniti. Sono due
        stati distinti e devono restare tali, o non si potrebbe mai spegnere
        tutto.
        """
        cronaca.scrivi_tipi_scelti([])
        self.assertEqual(cronaca.tipi_scelti(), ())
        self.accaduto(datetime.fromisoformat("2026-08-29T03:00:00+02:00"),
                      "cam-1", "person_on_floor")
        c = cronaca.raccogli("stanotte", adesso=MATTINA)
        self.assertTrue(c.vuota)
        self.assertEqual(c.esclusi, 1)

    def test_i_tipi_noti_comprendono_quelli_mai_accaduti(self) -> None:
        """
        Chi configura deve poter chiedere di essere avvisato di una caduta
        **prima** che ne succeda una.
        """
        store.salva_manifest("cam-1", {
            "capabilities": [],
            "events": [{"name": "person_on_floor"}, {"name": "tarata"}],
        })
        noti = cronaca.tipi_noti()
        self.assertIn("person_on_floor", noti)
        self.assertIn("tarata", noti)


class LaPresenzaCheTremola(ConUnRegistro):
    """
    Misurato il 28 agosto: una persona ferma a un metro e trenta dal robot
    veniva rilevata e persa una dozzina di volte in due minuti. Ogni riga vera,
    l'insieme illeggibile — e le venti righe seppellivano l'unica che contava.
    """

    def presenze_intermittenti(self, quante: int, ogni: int = 10) -> None:
        inizio = datetime.fromisoformat("2026-08-29T02:00:00+02:00")
        for i in range(quante):
            self.accaduto(inizio + timedelta(seconds=i * ogni), "temi-1",
                          "person_detected" if i % 2 == 0 else "person_lost")

    def test_diventano_una_riga_sola(self) -> None:
        self.presenze_intermittenti(16)
        c = cronaca.raccogli("stanotte", adesso=MATTINA)
        self.assertEqual(len(c.voci), 1)
        self.assertEqual(c.voci[0].tipo, "presenza")
        self.assertEqual(c.voci[0].dati["rilevazioni"], 16)

    def test_si_dice_quante_erano(self) -> None:
        """Unire non è nascondere: il conteggio resta a vista."""
        self.presenze_intermittenti(16)
        self.assertIn("16 rilevazioni",
                      cronaca.in_parole(cronaca.raccogli("stanotte", adesso=MATTINA)))

    def test_due_presenze_lontane_restano_due(self) -> None:
        inizio = datetime.fromisoformat("2026-08-29T01:00:00+02:00")
        self.accaduto(inizio, "temi-1", "person_detected")
        self.accaduto(inizio + timedelta(hours=1), "temi-1", "person_detected")
        c = cronaca.raccogli("stanotte", adesso=MATTINA)
        self.assertEqual(len(c.voci), 2)

    def test_dispositivi_diversi_non_si_mescolano(self) -> None:
        istante = datetime.fromisoformat("2026-08-29T02:00:00+02:00")
        self.accaduto(istante, "temi-1", "person_detected")
        self.accaduto(istante + timedelta(seconds=5), "cam-1", "person_detected")
        c = cronaca.raccogli("stanotte", adesso=MATTINA)
        self.assertEqual([v.dispositivo for v in c.voci], ["Temi", "Cameretta"])

    def test_una_caduta_in_mezzo_non_viene_inghiottita(self) -> None:
        """
        La riga che conta deve sopravvivere all'unione di quelle che non
        contano. È il motivo per cui l'unione riguarda **solo** la presenza.
        """
        self.presenze_intermittenti(6)
        self.accaduto(datetime.fromisoformat("2026-08-29T02:00:35+02:00"),
                      "temi-1", "person_on_floor", {"quota": 0.9})
        tipi = [v.tipo for v in cronaca.raccogli("stanotte", adesso=MATTINA).voci]
        self.assertIn("person_on_floor", tipi)


class SiLeggeSenzaSapereIlGergo(ConUnRegistro):

    def test_i_nomi_tecnici_diventano_italiano(self) -> None:
        self.accaduto(datetime.fromisoformat("2026-08-29T03:40:00+02:00"),
                      "cam-1", "person_on_floor", {"quota": 0.93, "campioni": 130})
        testo = cronaca.in_parole(cronaca.raccogli("stanotte", adesso=MATTINA))
        self.assertIn("persona a terra", testo)
        self.assertNotIn("person_on_floor", testo)

    def test_un_tipo_sconosciuto_tiene_il_suo_nome(self) -> None:
        """Meglio una parola brutta di una parola inventata."""
        cronaca.scrivi_tipi_scelti(["cosa_mai_vista"])
        self.accaduto(datetime.fromisoformat("2026-08-29T03:00:00+02:00"),
                      "cam-1", "cosa_mai_vista")
        self.assertIn("cosa_mai_vista",
                      cronaca.in_parole(cronaca.raccogli("stanotte", adesso=MATTINA)))

    def test_un_intervallo_a_cavallo_di_due_giorni_dice_i_giorni(self) -> None:
        testo = cronaca.in_parole(cronaca.raccogli("ieri", adesso=MATTINA))
        self.assertIn("28/08", testo)
        self.assertIn("29/08", testo)


if __name__ == "__main__":
    unittest.main()
