"""
La visita guidata, eseguita per intero senza robot.

Le prove del compilatore dicono che la lista piatta è giusta. Queste dicono che
**percorrendola si arriva dove si deve**, che è una cosa diversa: un `salta`
sbagliato di uno produce una lista perfettamente valida e un robot che saluta
due volte.

Qui non c'è FastAPI, non c'è HTTP e non c'è il modello. C'è la coda, i passi di
controllo che la accorciano, e un finto robot che risponde quello che gli si
dice di rispondere. È il livello a cui i difetti di percorso si vedono.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import capacita, compiti, esecuzione  # noqa: E402
from app.verdetto import NON_CAPITO  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_piani_ramificati import CATALOGO, VISITA  # noqa: E402

TENTATIVI = 3


class Percorso:
    """
    Un esecutore minimo: la stessa coda della piattaforma, senza il resto.

    Riproduce le tre cose che contano — scorrere il controllo, consegnare un
    passo alla volta, ricaricare la coda quando si svuota — e registra cosa è
    arrivato al dispositivo. Se questo e la piattaforma divergessero, la prova
    non varrebbe niente: per questo lo scorrimento è **la funzione vera**,
    `esecuzione.scorri_il_controllo`, e non una sua copia.
    """

    def __init__(self, tutti, risposte, giri=1):
        self.tutti = tutti
        self.restanti = list(tutti)
        self.risposte = list(risposte)
        self.giri_ammessi = giri
        self.fatti: list[tuple[str, str]] = []
        self.verdetto = None
        self.tentativi = 0

    def esegui(self):
        ricariche = 0
        while True:
            esecuzione.scorri_il_controllo(self.restanti, self.verdetto)
            if not self.restanti:
                ricariche += 1
                if not esecuzione.si_ripete(self.tutti) or ricariche >= self.giri_ammessi:
                    return self.fatti
                self.restanti = list(self.tutti)
                continue

            passo = self.restanti.pop(0)
            arriva = capacita.come_arriva(passo, self.tentativi > 0)
            valori = list(arriva["arguments"].values())
            self.fatti.append((passo["name"], str(valori[0]) if valori else ""))

            possibili = compiti.verdetti_di(passo["name"])
            if not possibili:
                self.verdetto = None
                continue

            detto = self.risposte.pop(0) if self.risposte else NON_CAPITO
            if detto == NON_CAPITO and self.tentativi + 1 < TENTATIVI:
                # Non si è capito e si può ancora chiedere: il piano non avanza.
                self.restanti.insert(0, passo)
                self.tentativi += 1
                self.verdetto = None
                continue
            self.tentativi = 0
            self.verdetto = detto


class ConCatalogoFinto(unittest.TestCase):

    def setUp(self) -> None:
        self._vero = compiti.catalogo
        compiti.catalogo = lambda: CATALOGO

    def tearDown(self) -> None:
        compiti.catalogo = self._vero

    def visita(self, risposte, giri=1):
        passi, motivo = compiti.leggi_passi(VISITA)
        self.assertIsNone(motivo, motivo)
        return Percorso(passi, risposte, giri).esegui()

    def detto(self, fatti) -> list[str]:
        return [testo for nome, testo in fatti if nome == "say"]


class LeTreStradeDellaPrimaDomanda(ConCatalogoFinto):

    def test_chi_dice_no_viene_salutato_e_basta(self) -> None:
        fatti = self.visita(["qualcuno", "no"])
        self.assertEqual(self.detto(fatti), ["Va bene, buona giornata"])
        self.assertNotIn("play_media", [n for n, _ in fatti])

    def test_chi_non_si_fa_capire_tre_volte_prende_il_suo_ramo(self) -> None:
        fatti = self.visita(["qualcuno", NON_CAPITO, NON_CAPITO, NON_CAPITO])
        self.assertEqual(self.detto(fatti), ["Ci riproviamo più tardi"])
        # La domanda è stata fatta tre volte in tutto, non una di più.
        domande = [t for n, t in fatti if n == "chiedi_si_o_no"]
        self.assertEqual(len(domande), TENTATIVI)

    def test_chi_ci_ripensa_alla_seconda_prosegue(self) -> None:
        """
        La riprova non è un fallimento: è il motivo per cui esiste il terzo
        verdetto. Chi al primo tentativo borbotta e al secondo dice sì deve
        fare la visita, non essere mandato via.
        """
        fatti = self.visita(["qualcuno", NON_CAPITO, "si", "no", "no"])
        self.assertIn("Benissimo, cominciamo", self.detto(fatti))


class IlPercorsoCompleto(ConCatalogoFinto):

    def test_il_giro_intero_con_due_domande_di_approfondimento(self) -> None:
        fatti = self.visita(["qualcuno", "si", "si", "si"])
        self.assertEqual([n for n, _ in fatti], [
            "goto_location", "attendi_persona", "chiedi_si_o_no",
            "say", "goto_location", "play_media",
            "chiedi_si_o_no", "informazioni_qui",
            "goto_location", "say",
            "chiedi_si_o_no", "informazioni_qui",
            "say",
        ])

    def test_chi_non_vuole_approfondire_salta_solo_quello(self) -> None:
        fatti = self.visita(["qualcuno", "si", "no", "no"])
        self.assertNotIn("informazioni_qui", [n for n, _ in fatti])
        # …ma la visita la fa tutta.
        self.assertEqual(self.detto(fatti), [
            "Benissimo, cominciamo",
            "Qui trovate le opere del Novecento",
            "Grazie della visita, arrivederci",
        ])


class IlDifettoCheQuestaSemanticaChiude(ConCatalogoFinto):
    """
    Il difetto vero, quello trovato stampando la lista compilata.
    """

    def test_un_no_alla_domanda_annidata_non_riapre_il_ramo_esterno(self) -> None:
        """
        Visitatore che dice **sì** alla visita e **no** all'ultima domanda.

        Senza la chiusura del ramo preso, il `se no` della *prima* domanda —
        che nella lista piatta viene dopo — leggerebbe quel `no` e farebbe dire
        «va bene, buona giornata» subito dopo «grazie della visita,
        arrivederci». Due congedi di fila, a una persona sola.
        """
        fatti = self.visita(["qualcuno", "si", "no", "no"])
        detto = self.detto(fatti)
        self.assertEqual(detto[-1], "Grazie della visita, arrivederci")
        self.assertNotIn("Va bene, buona giornata", detto)
        self.assertNotIn("Ci riproviamo più tardi", detto)

    def test_nessuna_strada_dice_due_congedi(self) -> None:
        congedi = {"Va bene, buona giornata",
                   "Ci riproviamo più tardi",
                   "Grazie della visita, arrivederci"}
        for risposte in (
            ["qualcuno", "no"],
            ["qualcuno", "si", "si", "si"],
            ["qualcuno", "si", "si", "no"],
            ["qualcuno", "si", "no", "si"],
            ["qualcuno", "si", "no", "no"],
            ["qualcuno", NON_CAPITO, NON_CAPITO, NON_CAPITO],
            ["qualcuno", NON_CAPITO, "si", "no", "no"],
        ):
            detto = self.detto(self.visita(list(risposte)))
            quanti = [d for d in detto if d in congedi]
            self.assertEqual(len(quanti), 1, f"{risposte} → {detto}")


class IlPianoRicomincia(ConCatalogoFinto):

    def test_finito_un_giro_ne_comincia_un_altro(self) -> None:
        fatti = self.visita(["qualcuno", "no", "qualcuno", "no"], giri=2)
        # Due volte all'ingresso, due volte la domanda d'apertura.
        ingressi = [t for n, t in fatti if n == "goto_location" and t == "ingresso"]
        self.assertEqual(len(ingressi), 2)
        self.assertEqual(self.detto(fatti),
                         ["Va bene, buona giornata", "Va bene, buona giornata"])

    def test_il_verdetto_non_sopravvive_al_giro(self) -> None:
        """
        Un verdetto rimasto dal giro precedente farebbe partire la visita a chi
        non ha ancora risposto niente. Ogni giro riparte da `attendi_persona`,
        che il verdetto lo riscrive.
        """
        fatti = self.visita(["qualcuno", "si", "no", "no", "qualcuno", "no"], giri=2)
        congedi = [t for n, t in fatti if n == "say" and t.startswith(("Va bene", "Grazie"))]
        self.assertEqual(congedi,
                         ["Grazie della visita, arrivederci", "Va bene, buona giornata"])


class LaFormaConCuiIPassiArrivanoAlRobot(ConCatalogoFinto):

    def test_chiedi_si_o_no_diventa_una_ask(self) -> None:
        arriva = capacita.come_arriva(
            {"name": "chiedi_si_o_no", "arguments": {"text": "Vieni?"}})
        self.assertEqual(arriva, {"name": "ask", "arguments": {"text": "Vieni?"}})

    def test_alla_seconda_volta_si_dice_perche_si_ripete(self) -> None:
        arriva = capacita.come_arriva(
            {"name": "chiedi_si_o_no", "arguments": {"text": "Vieni?"}},
            gia_chiesto=True)
        self.assertIn("non ho capito", arriva["arguments"]["text"])
        self.assertTrue(arriva["arguments"]["text"].endswith("Vieni?"))

    def test_informazioni_qui_chiede_cosa_si_vuole_sapere(self) -> None:
        arriva = capacita.come_arriva({"name": "informazioni_qui", "arguments": {}})
        self.assertEqual(arriva["name"], "ask")
        self.assertEqual(arriva["arguments"]["text"], capacita.DOMANDA_APERTA)

    def test_un_passo_normale_non_viene_toccato(self) -> None:
        passo = {"name": "say", "arguments": {"text": "ciao"}}
        self.assertEqual(capacita.come_arriva(passo), passo)


class ChiPuoEseguireUnPianoCheFaDomande(unittest.TestCase):
    """
    `chiedi_si_o_no` non sta in nessun manifest: si valida come la `ask` che
    diventa. Senza, nessun dispositivo potrebbe mai eseguire un piano che fa
    domande — e con una validazione ingenua li potrebbero eseguire tutti,
    telecamere comprese.
    """

    def test_la_riscrittura_e_quella_che_arriva_al_dispositivo(self) -> None:
        piano = [
            {"name": "_sempre", "arguments": {}},
            {"name": "chiedi_si_o_no", "arguments": {"text": "Vieni?"}},
            {"name": "_ramo", "arguments": {"verdetto": "si", "salta": 1}},
            {"name": "say", "arguments": {"text": "bene"}},
        ]
        self.assertEqual(compiti.capacita_richieste(piano), {"ask", "say"})


if __name__ == "__main__":
    unittest.main()
