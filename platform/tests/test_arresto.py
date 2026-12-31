"""
Fermare un piano, e **sapere di averlo fermato**.

Il 30 ottobre 2026, in aula, «Accoglienza in reception» girava in tondo e il
pulsante «Ferma il robot» di O.C.I.O. ha risposto **500**. Il piano si era
fermato davvero — la riga che lo toglie dalla memoria sta prima di quella che
è esplosa — ma chi aveva premuto non poteva saperlo, e il comando restava
aperto nel cruscotto, «in corso» a robot fermo.

La causa: `esecuzione.ferma` restituiva la coppia `(quando, piano)` che sta nel
registro, invece del piano. `store.segna_interrotto` ci chiamava sopra `.get` e
cadeva. **Tutte e tre le strade d'arresto** passano di lì — il pulsante dei
clienti, la pagina d'amministrazione e il «ferma» detto a voce — quindi erano
rotte tutte e tre insieme.

Perché nessuna prova l'aveva presa: `/api/v1/vista/comandi/ferma` era nominata
nelle prove come rotta da vietare ai soli lettori, e mai chiamata con un piano
davvero in corso. Una rotta che esiste non è una rotta che funziona.

Queste prove tengono fermi i due fatti separatamente: cosa esce da `ferma`, e
cosa resta scritto dopo.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import esecuzione  # noqa: E402

SESSIONE = "s-temi-di-prova"


class QuelloCheEsceDaFerma(unittest.TestCase):
    """`ferma` restituisce il piano, non la coppia del registro."""

    def setUp(self) -> None:
        esecuzione.ferma(SESSIONE)

    tearDown = setUp

    def test_restituisce_il_piano_e_non_la_coppia(self) -> None:
        piano = {"comando": 7, "compito": None, "passi": []}
        esecuzione.salva(SESSIONE, piano)

        tolto = esecuzione.ferma(SESSIONE)

        self.assertEqual(tolto, piano)
        self.assertNotIsInstance(tolto, tuple)

    def test_quello_che_esce_sa_rispondere_a_get(self) -> None:
        """
        La prova che sarebbe bastata.

        `segna_interrotto` chiede `piano.get("comando")`: se da qui esce una
        tupla, l'arresto risponde 500 — ed è successo in aula.
        """
        esecuzione.salva(SESSIONE, {"comando": 42, "compito": None})

        tolto = esecuzione.ferma(SESSIONE)

        self.assertEqual(tolto.get("comando"), 42)
        self.assertIsNone(tolto.get("compito"))

    def test_senza_niente_da_fermare_resta_none(self) -> None:
        self.assertIsNone(esecuzione.ferma(SESSIONE))

    def test_niente_da_fermare_non_e_un_piano_vuoto(self) -> None:
        """
        `None` e `{}` sono due affermazioni diverse, e chi ferma le usa come
        vero/falso: un piano vuoto che risultasse vero farebbe scrivere
        «interrotto» su un comando che nessuno stava servendo.
        """
        self.assertFalse(bool(esecuzione.ferma(SESSIONE)))

    def test_fermare_due_volte_non_ripesca_niente(self) -> None:
        esecuzione.salva(SESSIONE, {"comando": 1})

        self.assertIsNotNone(esecuzione.ferma(SESSIONE))
        self.assertIsNone(esecuzione.ferma(SESSIONE))

    def test_dopo_l_arresto_il_piano_non_c_e_piu(self) -> None:
        esecuzione.salva(SESSIONE, {"comando": 1})
        esecuzione.ferma(SESSIONE)

        self.assertIsNone(esecuzione.piano(SESSIONE))

    def test_ferma_una_sessione_sola(self) -> None:
        """Due robot nella stessa casa: fermarne uno non ferma l'altro."""
        altra = "s-temi-altro"
        esecuzione.salva(SESSIONE, {"comando": 1})
        esecuzione.salva(altra, {"comando": 2})
        try:
            esecuzione.ferma(SESSIONE)

            rimasto = esecuzione.piano(altra)
            self.assertIsNotNone(rimasto)
            self.assertEqual(rimasto.get("comando"), 2)
        finally:
            esecuzione.ferma(altra)


if __name__ == "__main__":
    unittest.main()
