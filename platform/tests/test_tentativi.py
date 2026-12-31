"""
Prove sul limite ai tentativi di accoppiamento.

Il codice è di sei cifre e chi lo indovina ottiene una API key valida. La
scadenza a ventiquattro ore riduce la finestra; questo limite riduce **quante
combinazioni si possono provare dentro quella finestra**, ed è la difesa che
conta davvero.

Sono prove sul contatore, non sull'endpoint: qui interessa che conti bene e che
dimentichi al momento giusto.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import tentativi  # noqa: E402


class IlLimitePerChiamante(unittest.TestCase):

    def setUp(self) -> None:
        self.t = tentativi.Tentativi()

    def test_chi_non_ha_sbagliato_passa(self) -> None:
        self.assertIsNone(self.t.bloccato("192.168.1.99"))

    def test_qualche_errore_non_blocca(self) -> None:
        """Chi digita a mano ne sbaglia uno o due: non è un attacco."""
        for _ in range(tentativi.MASSIMO_PER_CHIAMANTE - 1):
            self.t.fallito("192.168.1.99")
        self.assertIsNone(self.t.bloccato("192.168.1.99"))

    def test_al_massimo_si_chiude(self) -> None:
        for _ in range(tentativi.MASSIMO_PER_CHIAMANTE):
            self.t.fallito("192.168.1.99")
        self.assertIsNotNone(self.t.bloccato("192.168.1.99"))

    def test_dice_quanti_ne_restano(self) -> None:
        rimasti = [self.t.fallito("192.168.1.99") for _ in range(3)]
        self.assertEqual(rimasti, [4, 3, 2])

    def test_il_blocco_non_tocca_gli_altri(self) -> None:
        """
        Il contatore stretto è per chiamante: un dispositivo nuovo che arriva da
        un altro indirizzo non paga per i tentativi di qualcun altro — finché non
        scatta la rete di sicurezza complessiva.
        """
        for _ in range(tentativi.MASSIMO_PER_CHIAMANTE):
            self.t.fallito("192.168.1.99")
        self.assertIsNone(self.t.bloccato("192.168.1.50"))

    def test_un_accoppiamento_riuscito_azzera_quel_chiamante(self) -> None:
        for _ in range(tentativi.MASSIMO_PER_CHIAMANTE):
            self.t.fallito("192.168.1.99")
        self.t.riuscito("192.168.1.99")
        self.assertIsNone(self.t.bloccato("192.168.1.99"))


class LaReteDiSicurezzaComplessiva(unittest.TestCase):
    """
    Contro chi cambia indirizzo a ogni tentativo — sulla propria LAN, banale.

    Senza questo contatore il limite per chiamante non difende da niente: basta
    un indirizzo nuovo ogni cinque tentativi.
    """

    def setUp(self) -> None:
        self.t = tentativi.Tentativi()

    def test_tanti_indirizzi_diversi_chiudono_tutto(self) -> None:
        for i in range(tentativi.MASSIMO_COMPLESSIVO):
            self.t.fallito(f"192.168.1.{i}")
        self.assertIsNotNone(self.t.bloccato("192.168.1.200"))

    def test_un_accoppiamento_riuscito_non_la_disarma(self) -> None:
        """
        Che un dispositivo vero sia entrato non rende meno preoccupanti venti
        tentativi a caso in corso: azzerare il contatore complessivo qui darebbe
        a chi attacca un modo per riaprirsi la porta.
        """
        for i in range(tentativi.MASSIMO_COMPLESSIVO):
            self.t.fallito(f"192.168.1.{i}")
        self.t.riuscito("192.168.1.0")
        self.assertIsNotNone(self.t.bloccato("192.168.1.200"))


class DimenticaAlMomentoGiusto(unittest.TestCase):

    def setUp(self) -> None:
        self.t = tentativi.Tentativi()
        self.finestra = tentativi.FINESTRA_S

    def tearDown(self) -> None:
        tentativi.FINESTRA_S = self.finestra

    def test_dopo_la_finestra_si_riparte_puliti(self) -> None:
        """
        Il blocco non è perpetuo: un quarto d'ora dopo l'ultimo errore chi ha
        diritto di entrare deve poterlo fare senza chiamare nessuno.
        """
        tentativi.FINESTRA_S = -1     # tutto è già "vecchio"
        for _ in range(tentativi.MASSIMO_PER_CHIAMANTE):
            self.t.fallito("192.168.1.99")
        self.assertIsNone(self.t.bloccato("192.168.1.99"))


if __name__ == "__main__":
    unittest.main()
