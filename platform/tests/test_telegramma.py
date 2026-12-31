"""
Prove sul secondo canale di avviso.

Il punto non è che Telegram funzioni — quello si vede dal telefono. Il punto è
che **l'avviso sia lo stesso**: la casa che vede qualcuno in giardino deve
raccontare la stessa cosa a chi legge la posta e a chi legge il telefono. Due
canali che compongono il messaggio ciascuno a modo suo sono due versioni dello
stesso fatto, e chi le confronta non sa più quale credere.

L'altra metà delle prove riguarda il non mandare: senza configurazione, oltre il
limite giornaliero, e quando un destinatario è irraggiungibile.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import capacita, telegramma  # noqa: E402


class IlCanaleSiSceglieDalNomeDelPasso(unittest.TestCase):
    """
    `send_email` e `manda_telegram` passano dallo stesso posto.

    È la proprietà che tiene insieme i due avvisi: se un giorno divergono, deve
    succedere qui, in un punto solo, e non per distrazione.
    """

    def setUp(self) -> None:
        self.andati: list[tuple[str, str]] = []
        self.eventi: list[tuple] = []
        self._posta = capacita.posta.invia
        self._telegram = capacita.telegramma.invia
        self._registra = capacita.store.registra_evento
        capacita.posta.invia = lambda testo, immagine=None: (
            self.andati.append(("posta", testo)) or (True, "finto")
        )
        capacita.telegramma.invia = lambda testo, immagine=None: (
            self.andati.append(("telegram", testo)) or (True, "finto")
        )
        capacita.store.registra_evento = lambda *a, **k: self.eventi.append(a)

    def tearDown(self) -> None:
        capacita.posta.invia = self._posta
        capacita.telegramma.invia = self._telegram
        capacita.store.registra_evento = self._registra

    def test_manda_telegram_va_su_telegram(self) -> None:
        capacita._esegui_davvero(
            "manda_telegram", {"text": "Guarda chi c'è."}, {"device_id": "ezviz"},
        )
        self.assertEqual(self.andati, [("telegram", "Guarda chi c'è.")])

    def test_send_email_continua_ad_andare_per_posta(self) -> None:
        capacita._esegui_davvero(
            "send_email", {"text": "Guarda chi c'è."}, {"device_id": "ezviz"},
        )
        self.assertEqual(self.andati, [("posta", "Guarda chi c'è.")])

    def test_i_due_canali_compongono_la_stessa_frase(self) -> None:
        """
        La risposta della persona finisce in fondo a tutti e due, identica.

        Era il rischio concreto dell'aggiunta: la composizione stava dentro il
        ramo di `send_email`, e il modo ovvio di aggiungere un canale era
        copiarla. Due copie si allineano il primo giorno e divergono il secondo.
        """
        contesto = {"device_id": "temi", "ultima_risposta": "sto bene, grazie"}
        capacita._esegui_davvero("send_email", {"text": "Tutto a posto?"}, contesto)
        capacita._esegui_davvero("manda_telegram", {"text": "Tutto a posto?"}, contesto)

        self.assertEqual(len(self.andati), 2)
        self.assertEqual(self.andati[0][1], self.andati[1][1])
        self.assertIn("sto bene, grazie", self.andati[0][1])

    def test_l_esito_finisce_fra_gli_eventi_col_nome_del_canale(self) -> None:
        capacita._esegui_davvero(
            "manda_telegram", {"text": "x"}, {"device_id": "ezviz"},
        )
        self.assertEqual(self.eventi[0][1], "telegram_inviato")

    def test_un_canale_che_fallisce_lo_dice(self) -> None:
        capacita.telegramma.invia = lambda testo, immagine=None: (False, "finto")
        capacita._esegui_davvero(
            "manda_telegram", {"text": "x"}, {"device_id": "ezviz"},
        )
        self.assertEqual(self.eventi[0][1], "telegram_non_inviato")


class NonSiMandaSenzaConfigurazione(unittest.TestCase):
    """
    Un token mancante deve dare un «non configurato», non un errore oscuro.

    È il caso che capita davvero: la piattaforma spostata su un'altra macchina
    con un `.env` incompleto. L'avviso non parte comunque — ma il registro dice
    quale riga manca, invece di una traccia di `urllib`.
    """

    def setUp(self) -> None:
        self.prima = {
            chiave: os.environ.get(chiave)
            for chiave in (telegramma.VARIABILE_TOKEN, telegramma.VARIABILE_AMMESSI)
        }

    def tearDown(self) -> None:
        for chiave, valore in self.prima.items():
            if valore is None:
                os.environ.pop(chiave, None)
            else:
                os.environ[chiave] = valore

    def test_senza_token(self) -> None:
        os.environ.pop(telegramma.VARIABILE_TOKEN, None)
        os.environ[telegramma.VARIABILE_AMMESSI] = "1"
        riuscito, motivo = telegramma.invia("ciao", None)
        self.assertFalse(riuscito)
        self.assertIn(telegramma.VARIABILE_TOKEN, motivo)

    def test_senza_destinatari(self) -> None:
        os.environ[telegramma.VARIABILE_TOKEN] = "finto:token"
        os.environ[telegramma.VARIABILE_AMMESSI] = "   "
        riuscito, motivo = telegramma.invia("ciao", None)
        self.assertFalse(riuscito)
        self.assertIn(telegramma.VARIABILE_AMMESSI, motivo)

    def test_i_destinatari_si_separano_con_la_virgola(self) -> None:
        os.environ[telegramma.VARIABILE_AMMESSI] = " 111 , 222,, 333 "
        self.assertEqual(telegramma.destinatari(), ["111", "222", "333"])


class LaFotoDiceDaDoveViene(unittest.TestCase):
    """
    Con la fotografia la didascalia nomina la telecamera.

    Nella posta lo fa il nome del file; Telegram disegna l'immagine e il nome lo
    butta via. Senza questa riga le due telecamere del giardino mandano lo stesso
    avviso identico e tocca indovinare da che parte guardare.
    """

    def setUp(self) -> None:
        self._chiama = telegramma._chiama
        self._conta = telegramma.store.eventi_oggi
        self._elenco = telegramma.store.elenco_dispositivi
        self._cartella = telegramma.store.CARTELLA_IMMAGINI
        telegramma.store.eventi_oggi = lambda tipo: 0
        telegramma.store.elenco_dispositivi = lambda: [
            {"device_id": "ezviz-prato", "name": "Giardino prato"},
        ]
        os.environ[telegramma.VARIABILE_TOKEN] = "finto:token"
        os.environ[telegramma.VARIABILE_AMMESSI] = "111"
        self.campi: dict = {}

    def tearDown(self) -> None:
        telegramma._chiama = self._chiama
        telegramma.store.eventi_oggi = self._conta
        telegramma.store.elenco_dispositivi = self._elenco
        telegramma.store.CARTELLA_IMMAGINI = self._cartella

    def test_la_didascalia_nomina_la_telecamera(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as cartella:
            telegramma.store.CARTELLA_IMMAGINI = Path(cartella)
            (Path(cartella) / "foto.jpg").write_bytes(b"non-e-un-jpeg-ma-basta")

            def finto(metodo, campi, foto=None):
                self.campi = dict(campi, _metodo=metodo, _foto=foto[0])

            telegramma._chiama = finto
            telegramma.invia("Guarda chi c'è.", {
                "file": "foto.jpg",
                "device_id": "ezviz-prato",
                "at": "2026-12-29T12:32:02+01:00",
            })

        self.assertEqual(self.campi["_metodo"], "sendPhoto")
        self.assertIn("Guarda chi c'è.", self.campi["caption"])
        self.assertIn("Giardino prato", self.campi["caption"])

    def test_senza_foto_resta_un_messaggio(self) -> None:
        def finto(metodo, campi, foto=None):
            self.campi = dict(campi, _metodo=metodo)

        telegramma._chiama = finto
        telegramma.invia("Guarda chi c'è.", None)
        self.assertEqual(self.campi["_metodo"], "sendMessage")
        self.assertEqual(self.campi["text"], "Guarda chi c'è.")

    def test_una_foto_sparita_dal_disco_non_ferma_l_avviso(self) -> None:
        """
        Resta un messaggio, non un errore.

        Le fotografie si cancellano — per età, per spazio, a mano. Un avviso che
        non parte perché manca l'allegato è il caso peggiore: tace proprio
        quando c'è qualcosa da dire.
        """
        import tempfile

        with tempfile.TemporaryDirectory() as cartella:
            telegramma.store.CARTELLA_IMMAGINI = Path(cartella)

            def finto(metodo, campi, foto=None):
                self.campi = dict(campi, _metodo=metodo)

            telegramma._chiama = finto
            riuscito, _ = telegramma.invia("Guarda chi c'è.", {
                "file": "sparita.jpg", "device_id": "ezviz-prato", "at": None,
            })

        self.assertTrue(riuscito)
        self.assertEqual(self.campi["_metodo"], "sendMessage")


class IlLimiteGiornaliero(unittest.TestCase):
    """
    Oltre il tetto non parte niente, e il motivo si legge.

    Un telefono che vibra trenta volte di fila non viene guardato la trentunesima
    volta: viene silenziato, e da quel momento non arriva più nemmeno l'avviso
    che contava.
    """

    def setUp(self) -> None:
        self._conta = telegramma.store.eventi_oggi
        os.environ[telegramma.VARIABILE_TOKEN] = "finto:token"
        os.environ[telegramma.VARIABILE_AMMESSI] = "111"

    def tearDown(self) -> None:
        telegramma.store.eventi_oggi = self._conta

    def test_sopra_il_tetto_non_manda(self) -> None:
        telegramma.store.eventi_oggi = lambda tipo: telegramma.MASSIMO_AL_GIORNO
        riuscito, motivo = telegramma.invia("ciao", None)
        self.assertFalse(riuscito)
        self.assertIn(str(telegramma.MASSIMO_AL_GIORNO), motivo)


class UnDestinatarioIrraggiungibileNonFermaGliAltri(unittest.TestCase):
    """
    Chi ha bloccato il bot fa fallire la sua chiamata e basta.

    Fermarsi al primo errore vorrebbe dire che la persona che per prima smette
    di usare Telegram zittisce gli avvisi di tutte le altre — e lo farebbe in
    silenzio, perché un avviso che non parte non si vede.
    """

    def setUp(self) -> None:
        self._chiama = telegramma._chiama
        self._conta = telegramma.store.eventi_oggi
        telegramma.store.eventi_oggi = lambda tipo: 0
        os.environ[telegramma.VARIABILE_TOKEN] = "finto:token"
        os.environ[telegramma.VARIABILE_AMMESSI] = "111,222,333"
        self.visti: list[str] = []

    def tearDown(self) -> None:
        telegramma._chiama = self._chiama
        telegramma.store.eventi_oggi = self._conta

    def test_gli_altri_due_ricevono(self) -> None:
        def finto(metodo, campi, foto=None):
            if campi["chat_id"] == "222":
                raise RuntimeError("bot bloccato")
            self.visti.append(campi["chat_id"])

        telegramma._chiama = finto
        riuscito, dettaglio = telegramma.invia("ciao", None)
        self.assertTrue(riuscito)
        self.assertEqual(self.visti, ["111", "333"])
        self.assertIn("2 di 3", dettaglio)

    def test_se_falliscono_tutti_l_esito_e_negativo(self) -> None:
        def finto(metodo, campi, foto=None):
            raise RuntimeError("bot bloccato")

        telegramma._chiama = finto
        riuscito, _ = telegramma.invia("ciao", None)
        self.assertFalse(riuscito)


if __name__ == "__main__":
    unittest.main()
