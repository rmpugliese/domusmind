"""
Prove sulla cornice di stato: cosa il modello sa del robot senza chiederlo.

«Dove sei?» non deve costare uno strumento — la risposta è già arrivata con
l'ultimo battito. Ma un dato che entra nel prompt è un dato che il modello
ripeterà a voce, quindi conta più **come** è scritto che se c'è: la posizione
ignota deve risultare ignota, non assente.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import agent  # noqa: E402


class LaCorniceDiStato(unittest.TestCase):

    def test_senza_stato_non_aggiunge_niente(self) -> None:
        """Un dispositivo che non ha ancora battuto non deve occupare prompt."""
        self.assertEqual(agent.cornice_di_stato({}), "")

    def test_dice_la_stanza(self) -> None:
        testo = agent.cornice_di_stato({"location": "cucina"})
        self.assertIn("cucina", testo)

    def test_da_la_frase_pronta_invece_del_dato_grezzo(self) -> None:
        """
        Con «Adesso il robot si trova in home base» il modello rispondeva «sono
        al centro della casa, nella zona di ingresso»: prendeva il nome della
        posizione per un'indicazione vaga e la riscriveva a modo suo.

        La frase esatta è lo stesso rimedio già provato sull'orologio, che
        inventava le date finché non gliela si è messa in bocca.
        """
        testo = agent.cornice_di_stato({"location": "home base"})
        self.assertIn("«Sono in home base»", testo)
        self.assertIn("non sostituirlo", testo)

    def test_in_movimento_e_uno_stato_suo(self) -> None:
        """
        «Si sta spostando» non è «non lo so»: il robot non è in nessuna stanza
        adesso, ma lo sarà fra poco, e chi lo interroga merita di sentirselo
        dire invece di ricevere un'ammissione d'ignoranza.
        """
        testo = agent.cornice_di_stato({"location": agent.IN_MOVIMENTO})
        self.assertIn("«Mi sto spostando»", testo)
        self.assertNotIn("non sa in quale stanza", testo)

    def test_anche_il_non_so_ha_la_sua_frase(self) -> None:
        testo = agent.cornice_di_stato({"location": None})
        self.assertIn("«Non so dire in che stanza mi trovo»", testo)

    def test_la_posizione_ignota_si_dichiara(self) -> None:
        """
        Il caso che conta. Tacere lascerebbe il modello libero di ricostruire la
        stanza dalla conversazione — cioè di inventarla.
        """
        testo = agent.cornice_di_stato({"location": None})
        self.assertNotEqual(testo, "")
        self.assertIn("non sa", testo)

    def test_la_batteria_entra_solo_se_c_e(self) -> None:
        self.assertNotIn("cento", agent.cornice_di_stato({"location": "cucina"}))
        self.assertIn("42", agent.cornice_di_stato({"location": "cucina", "batteria": 42}))

    def test_la_carica_si_dice_solo_quando_e_vera(self) -> None:
        in_carica = agent.cornice_di_stato({"batteria": 42, "in_carica": True})
        a_batteria = agent.cornice_di_stato({"batteria": 42, "in_carica": False})
        self.assertIn("in carica", in_carica)
        self.assertNotIn("in carica", a_batteria)

    def test_una_batteria_a_zero_non_sparisce(self) -> None:
        """
        `0` è falso in Python ed è il valore che più di ogni altro va detto.
        Un controllo scritto male lo perderebbe proprio quando serve.
        """
        self.assertIn("0 per cento", agent.cornice_di_stato({"batteria": 0}))

    def test_uno_stato_di_soli_campi_ignoti_non_produce_righe_vuote(self) -> None:
        self.assertEqual(agent.cornice_di_stato({"qualcosa_altro": 3}), "")


class LOrdineDeiMessaggi(unittest.TestCase):
    """
    Lo stato va **dopo lo storico**, non nel prompt di sistema.

    Ricostruisce l'errore vero: la navigazione si era interrotta e la posizione
    era sconosciuta, ma due minuti prima il robot aveva detto «sono in
    soggiorno» — e alla domanda «dove sei ora?» ha ripetuto quella frase,
    copiandola dalla conversazione invece di leggere lo stato.
    """

    STORICO = [
        {"role": "user", "content": "dove sei"},
        {"role": "assistant", "content": "Sono in soggiorno."},
    ]

    def test_lo_stato_viene_dopo_lo_storico(self) -> None:
        messaggi = agent.costruisci_messaggi(
            "dove sei ora?", storico=self.STORICO, stato={"location": None},
        )
        posizione_storico = max(
            i for i, m in enumerate(messaggi) if m["content"] == "Sono in soggiorno."
        )
        posizione_stato = max(
            i for i, m in enumerate(messaggi) if "in che stanza mi trovo" in m["content"]
        )
        self.assertGreater(
            posizione_stato, posizione_storico,
            "lo stato deve stare più vicino alla domanda della frase vecchia",
        )

    def test_l_ultima_parola_e_della_persona(self) -> None:
        # Lo stato si infila prima della domanda, non dopo: l'ultimo messaggio
        # resta quello dell'utente, altrimenti il modello risponderebbe a un
        # promemoria invece che a una persona.
        messaggi = agent.costruisci_messaggi("dove sei ora?", stato={"location": "cucina"})
        self.assertEqual(messaggi[-1], {"role": "user", "content": "dove sei ora?"})

    def test_senza_stato_non_si_aggiungono_messaggi(self) -> None:
        messaggi = agent.costruisci_messaggi("ciao", storico=self.STORICO)
        self.assertEqual(len(messaggi), 1 + len(self.STORICO) + 1)


if __name__ == "__main__":
    unittest.main()
