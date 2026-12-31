"""
Correggere un piano senza perdere quello che gli sta attaccato.

Un piano non è mai solo se stesso: sopra ci sono i compiti delle otto e le
regole della notte, e tutti lo puntano per numero. Finché l'unico modo di
correggere una parola era cancellare e riscrivere, correggere una parola
costava la sveglia. Queste prove tengono ferme le tre cose da cui dipende che
la correzione sia davvero una correzione:

  1. il numero del piano non cambia, quindi compiti e regole reggono;
  2. il testo salvato si rilegge **com'era stato battuto**, altrimenti il
     modulo di modifica riscriverebbe il piano appena lo si apre;
  3. una bozza rifiutata torna indietro intera, invece di essere buttata.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import compiti, pagine, store  # noqa: E402

CATALOGO = {
    "goto_location": {"name": "goto_location",
                      "parameters": {"required": ["location"]}},
    "say": {"name": "say", "parameters": {"required": ["text"]}},
    "capture_image": {"name": "capture_image", "parameters": {}},
    "send_email": {"name": "send_email", "parameters": {"required": ["body"]}},
}


class IlTestoDelPiano(unittest.TestCase):
    """Il giro completo: si scrive, si salva, si rilegge, si risalva uguale."""

    def setUp(self) -> None:
        self._vero = compiti.catalogo
        compiti.catalogo = lambda: CATALOGO

    def tearDown(self) -> None:
        compiti.catalogo = self._vero

    def test_andata_e_ritorno(self) -> None:
        scritto = ("goto_location: cucina\n"
                   "say: È ora di prendere le medicine\n"
                   "capture_image\n"
                   "send_email: guarda questa foto")
        passi, motivo = compiti.leggi_passi(scritto)
        self.assertIsNone(motivo)
        self.assertEqual(compiti.scrivi_passi(passi), scritto)

    def test_riletto_e_risalvato_da_gli_stessi_passi(self) -> None:
        """
        Il punto vero: aprire il modulo e premere salva senza toccare niente
        **non deve cambiare il piano**. Se il ritorno perdesse un argomento, la
        modifica più innocua che esiste sarebbe anche la più distruttiva.
        """
        primi, _ = compiti.leggi_passi("goto_location: salotto\nsay: buongiorno")
        secondi, motivo = compiti.leggi_passi(compiti.scrivi_passi(primi))
        self.assertIsNone(motivo)
        self.assertEqual(primi, secondi)

    def test_un_piano_illeggibile_non_si_inventa(self) -> None:
        """Meglio un modulo vuoto, che si vede, di passi finti che lo sovrascrivono."""
        self.assertEqual(pagine._passi_in_testo("{non è json"), "")
        self.assertEqual(pagine._passi_in_testo('[{"manca": "il nome"}]'), "")

    def test_dal_json_salvato_al_testo(self) -> None:
        salvato = json.dumps([
            {"name": "goto_location", "arguments": {"location": "cucina"}},
            {"name": "capture_image", "arguments": {}},
        ])
        self.assertEqual(pagine._passi_in_testo(salvato),
                         "goto_location: cucina\ncapture_image")


class IlPianoRiscritto(unittest.TestCase):
    """Su un database vero, perché la cosa da proteggere è un vincolo del database."""

    def setUp(self) -> None:
        self._cartella = tempfile.TemporaryDirectory()
        self._db = store.DB_PATH
        store.DB_PATH = Path(self._cartella.name) / "prova.db"
        store.inizializza()

    def tearDown(self) -> None:
        store.DB_PATH = self._db
        self._cartella.cleanup()

    def test_tiene_il_numero_e_i_compiti_attaccati(self) -> None:
        id_piano = store.salva_piano(
            "Medicine", "le otto",
            [{"name": "say", "arguments": {"text": "medicine"}}],
        )
        store.salva_compito(id_piano, "temi-1", "08:00", "12345")

        store.aggiorna_piano(
            id_piano, "Medicine del mattino", "le otto e mezza",
            [{"name": "say", "arguments": {"text": "le medicine"}}],
        )

        riscritto = store.piano(id_piano)
        self.assertEqual(riscritto["nome"], "Medicine del mattino")
        self.assertEqual(json.loads(riscritto["passi"])[0]["arguments"]["text"],
                         "le medicine")
        # Il compito è ancora lì, e punta ancora al piano giusto.
        rimasti = store.compiti("temi-1")
        self.assertEqual(len(rimasti), 1)
        self.assertEqual(rimasti[0]["plan_id"], id_piano)
        self.assertEqual(rimasti[0]["piano_nome"], "Medicine del mattino")

    def test_un_piano_che_non_esiste_non_ne_crea_uno(self) -> None:
        self.assertFalse(store.aggiorna_piano(999, "Fantasma", "", []))
        self.assertEqual(store.piani(), [])


class IlModuloDiModifica(unittest.TestCase):
    """Quello che l'utente si ritrova davanti dopo un errore."""

    PIANO = {
        "id": 3,
        "nome": "Medicine",
        "descrizione": "alle otto",
        "passi": json.dumps([{"name": "say", "arguments": {"text": "medicine"}}]),
    }

    def test_chiuso_e_precompilato_col_piano_salvato(self) -> None:
        html = pagine._elenco_piani([self.PIANO], [])
        self.assertIn('action="/programmazione/piani/3/modifica"', html)
        self.assertIn("say: medicine", html)
        self.assertNotIn("<details open>", html)

    def test_dopo_un_rifiuto_si_riapre_con_dentro_la_bozza(self) -> None:
        bozza = {"id": 3, "nome": "Medicine", "descrizione": "alle otto",
                 "passi": "vola: in cucina",
                 "errore": "riga 1: nessuno sa fare «vola»"}
        html = pagine._elenco_piani([self.PIANO], [], bozza)
        self.assertIn("<details open>", html)
        self.assertIn("vola: in cucina", html)          # il testo non si perde
        self.assertIn("nessuno sa fare", html)          # e il perché è lì accanto
        self.assertNotIn("say: medicine", html)         # non il testo vecchio

    def test_la_bozza_di_un_piano_non_finisce_in_un_altro(self) -> None:
        altro = dict(self.PIANO, id=4, nome="Sera")
        bozza = {"id": 3, "nome": "Medicine", "descrizione": "", "passi": "vola: qui",
                 "errore": "riga 1: nessuno sa fare «vola»"}
        html = pagine._elenco_piani([self.PIANO, altro], [], bozza)
        self.assertEqual(html.count("<details open>"), 1)
        self.assertEqual(html.count("vola: qui"), 1)


class LaRottaDiModifica(unittest.TestCase):
    """
    Il giro intero, dal modulo al database, passando dalla rotta vera.

    Le prove qui sopra guardano i pezzi; questa guarda il collegamento — che è
    dove le cose si rompono davvero: un salvataggio rifiutato che intanto ha
    già scritto, o una modifica che passa senza sessione.
    """

    def setUp(self) -> None:
        from fastapi.testclient import TestClient

        from app import admin
        from app.main import app

        self._cartella = tempfile.TemporaryDirectory()
        self._db = store.DB_PATH
        store.DB_PATH = Path(self._cartella.name) / "prova.db"
        store.inizializza()

        store.registra_dispositivo("temi-1", "robot", "Temi")
        store.salva_manifest("temi-1", {"capabilities": [
            {"name": "say", "parameters": {"required": ["text"]}},
            {"name": "capture_image", "parameters": {}},
        ]})
        self.id_piano = store.salva_piano(
            "Medicine", "le otto", [{"name": "say", "arguments": {"text": "medicine"}}]
        )
        store.salva_compito(self.id_piano, "temi-1", "08:00", "12345")

        self.app = app
        self.cliente = TestClient(app)
        self.cliente.cookies.set("domusmind_admin", admin._apri_sessione())

    def tearDown(self) -> None:
        store.DB_PATH = self._db
        self._cartella.cleanup()

    def _modifica(self, cliente=None, **campi):
        dati = {"nome": "Medicine", "descrizione": "", "passi": "say: medicine"}
        dati.update(campi)
        return (cliente or self.cliente).post(
            f"/programmazione/piani/{self.id_piano}/modifica",
            data=dati, follow_redirects=False,
        )

    def test_una_correzione_passa_e_il_compito_la_segue(self) -> None:
        risposta = self._modifica(nome="Medicine del mattino",
                                  passi="say: le medicine\ncapture_image")
        self.assertEqual(risposta.status_code, 303)
        salvato = store.piano(self.id_piano)
        self.assertEqual(salvato["nome"], "Medicine del mattino")
        self.assertEqual(len(json.loads(salvato["passi"])), 2)
        compito = store.compiti("temi-1")[0]
        self.assertEqual(compito["plan_id"], self.id_piano)
        self.assertEqual(compito["piano_nome"], "Medicine del mattino")

    def test_un_passo_inventato_torna_indietro_senza_scrivere(self) -> None:
        risposta = self._modifica(passi="vola: in cucina")
        self.assertEqual(risposta.status_code, 422)
        self.assertIn("vola: in cucina", risposta.text)     # la bozza torna
        self.assertIn("nessuno sa fare", risposta.text)     # con il perché
        self.assertEqual(
            json.loads(store.piano(self.id_piano)["passi"]),
            [{"name": "say", "arguments": {"text": "medicine"}}],
        )

    def test_un_nome_gia_preso_non_sovrascrive_niente(self) -> None:
        store.salva_piano("Sera", "", [{"name": "say", "arguments": {"text": "notte"}}])
        risposta = self._modifica(nome="Sera", passi="say: le medicine")
        self.assertEqual(risposta.status_code, 422)
        self.assertIn("esiste già un altro piano", risposta.text)
        # Né il nome né i passi: il rifiuto arriva prima di qualunque scrittura.
        salvato = store.piano(self.id_piano)
        self.assertEqual(salvato["nome"], "Medicine")
        self.assertEqual(json.loads(salvato["passi"]),
                         [{"name": "say", "arguments": {"text": "medicine"}}])

    def test_un_piano_che_non_esiste_e_un_404(self) -> None:
        risposta = self.cliente.post("/programmazione/piani/999/modifica",
                                     data={"nome": "x", "passi": "say: x"})
        self.assertEqual(risposta.status_code, 404)

    def test_senza_sessione_non_si_modifica(self) -> None:
        from fastapi.testclient import TestClient

        risposta = self._modifica(cliente=TestClient(self.app), nome="Rubato")
        self.assertEqual(risposta.status_code, 303)
        self.assertEqual(risposta.headers["location"], "/login")
        self.assertEqual(store.piano(self.id_piano)["nome"], "Medicine")

    def test_una_bozza_nuova_non_apre_le_schede_dei_piani_salvati(self) -> None:
        risposta = self.cliente.post(
            "/programmazione/piani",
            data={"nome": "Nuovo", "descrizione": "", "passi": "vola: via"},
        )
        self.assertEqual(risposta.status_code, 422)
        self.assertIn("vola: via", risposta.text)
        self.assertNotIn("<details open>", risposta.text)


if __name__ == "__main__":
    unittest.main()
