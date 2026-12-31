"""
Sì, no, e la terza risposta.

Queste prove sono l'elenco di come si risponde davvero a una domanda fatta da un
robot in mezzo a una stanza. Non sono casi inventati per far passare il codice:
sono le forme che una persona usa quando non sta compilando un modulo.

La proprietà che conta più di tutte è l'ultima classe: **una risposta ambigua
deve restare ambigua.** Un verdetto inventato manda la visita guidata sulla
strada sbagliata senza che nessuno possa accorgersene, mentre `non_capito` fa
ripetere la domanda — che è quello che farebbe una persona.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.verdetto import NO, NON_CAPITO, SI, leggi  # noqa: E402


class Si(unittest.TestCase):

    def test_le_forme_corte(self) -> None:
        for frase in ("sì", "si", "Sì!", "certo", "volentieri", "ok", "va bene",
                      "d'accordo", "certamente", "come no", "ci sto", "dai"):
            self.assertEqual(leggi(frase), SI, frase)

    def test_dentro_una_frase_lunga(self) -> None:
        for frase in ("sì, molto volentieri grazie",
                      "certo che mi interessa",
                      "ma sì perché no"):
            self.assertEqual(leggi(frase), SI, frase)

    def test_gli_idiomi_in_cui_un_no_vuol_dire_si(self) -> None:
        """«perché no» è un sì, e porta dentro un no che non conta."""
        self.assertEqual(leggi("perché no"), SI)
        self.assertEqual(leggi("ma sì, perché no"), SI)
        self.assertEqual(leggi("eh, come no"), SI)


class No(unittest.TestCase):

    def test_le_forme_corte(self) -> None:
        for frase in ("no", "No.", "no grazie", "magari dopo", "più tardi",
                      "lascia stare", "adesso no", "devo andare", "basta"):
            self.assertEqual(leggi(frase), NO, frase)

    def test_le_negazioni_senza_la_parola_no(self) -> None:
        """
        «non mi va» non contiene né sì né no. Senza la regola sulla negazione
        finirebbe in `non_capito`, e il robot ripeterebbe la domanda a qualcuno
        che aveva risposto benissimo.
        """
        for frase in ("non mi va", "non direi", "non ho voglia",
                      "non mi interessa", "neanche per sogno"):
            self.assertEqual(leggi(frase), NO, frase)


class MagariNonEMagariDopo(unittest.TestCase):
    """
    Due risposte con la stessa parola dentro e due significati opposti. È il
    motivo per cui il confronto guarda **la frase intera** prima delle parole.
    """

    def test_magari_da_solo_e_un_si(self) -> None:
        self.assertEqual(leggi("magari"), SI)

    def test_magari_dopo_e_un_no(self) -> None:
        self.assertEqual(leggi("magari dopo"), NO)


class QuandoNonSiSaSiRidomanda(unittest.TestCase):

    def test_il_silenzio(self) -> None:
        self.assertEqual(leggi(None), NON_CAPITO)
        self.assertEqual(leggi(""), NON_CAPITO)
        self.assertEqual(leggi("   "), NON_CAPITO)

    def test_una_risposta_che_non_risponde(self) -> None:
        for frase in ("boh", "e chi lo sa", "che ore sono",
                      "mia nipote arriva alle sei"):
            self.assertEqual(leggi(frase), NON_CAPITO, frase)

    def test_si_e_no_nella_stessa_frase(self) -> None:
        """
        «sì no aspetta» è indecisione detta ad alta voce. Sceglierne uno a caso
        sarebbe la cosa peggiore: chiedere di nuovo costa dieci secondi,
        sbagliare costa una visita guidata fatta a chi non la voleva.
        """
        self.assertEqual(leggi("sì no aspetta"), NON_CAPITO)

    def test_una_trascrizione_sporca(self) -> None:
        """Il riconoscimento vocale restituisce anche spazzatura."""
        self.assertEqual(leggi("mmm"), NON_CAPITO)
        self.assertEqual(leggi("..."), NON_CAPITO)

    def test_un_si_nascosto_dietro_una_virgola_si_fa_ridomandare(self) -> None:
        """
        **Un limite dichiarato, non una dimenticanza.**

        «no, certo che vengo» è un sì per chiunque lo senta, ma quello che lo
        rende un sì è la virgola — e riconoscerla vorrebbe dire cominciare ad
        analizzare la frase, cioè avere un verdetto che nessuno può prevedere.
        Qui vince la regola generale: due segnali opposti, si ridomanda.
        """
        self.assertEqual(leggi("no, certo che vengo"), NON_CAPITO)


class ProprietaGenerali(unittest.TestCase):

    def test_gli_accenti_e_la_punteggiatura_non_contano(self) -> None:
        self.assertEqual(leggi("SÌ!!!"), leggi("si"))
        self.assertEqual(leggi("  No,  "), leggi("no"))

    def test_il_verdetto_e_sempre_uno_dei_tre(self) -> None:
        for frase in ("", "qualunque cosa", "sì", "no", "boh", "42",
                      "!!!", "non lo so proprio"):
            self.assertIn(leggi(frase), (SI, NO, NON_CAPITO), frase)


if __name__ == "__main__":
    unittest.main()
