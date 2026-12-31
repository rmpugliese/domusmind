"""
Il limite ai tentativi di accoppiamento.

Il codice di accoppiamento è di **sei cifre**: un milione di combinazioni. Chi
lo indovina non entra in una stanza — ottiene una API key valida, cioè diventa
un dispositivo legittimo della piattaforma, con tutto quello che un dispositivo
può fare in casa di qualcuno.

Un milione di combinazioni provate a raffica si esauriscono in **minuti**.
Accorciare la validità del codice da trenta giorni a ventiquattro ore riduce
l'esposizione di trenta volte; impedire di provarle in fretta la riduce di
qualche ordine di grandezza. È questa la difesa che conta, non la scadenza.

**Due contatori, per due minacce diverse.**

- **Per chiamante**, stretto: cinque errori e quell'indirizzo aspetta un quarto
  d'ora. Copre il caso normale, che è anche il più probabile — qualcuno che
  prova a indovinare da un portatile sulla rete di casa.
- **Complessivo**, come rete di sicurezza: venti errori da chiunque nella stessa
  finestra e l'accoppiamento si chiude per tutti. Serve contro chi cambia
  indirizzo a ogni tentativo, cosa che sulla propria LAN è banale.

Il secondo contatore **può bloccare un accoppiamento legittimo**, ed è una
scelta: in una casa si accoppia un dispositivo ogni molti mesi, mentre un
attacco in corso è la situazione in cui si vuole che il sistema si chiuda invece
di restare gentile. Chi ha diritto di entrare aspetta un quarto d'ora, oppure
riavvia la piattaforma.

**In memoria e basta.** Un riavvio azzera i contatori — e va bene: chi riavvia
la piattaforma ha già accesso alla macchina, quindi non è da lui che questi
contatori difendono.
"""

from __future__ import annotations

import threading
import time

# Cinque errori dallo stesso indirizzo. Chi digita a mano ne sbaglia uno o due,
# non cinque.
MASSIMO_PER_CHIAMANTE = 5

# Venti in tutto: più di quanti ne produrrebbe un pomeriggio storto di
# configurazione, molti meno di quanti ne serve a chi cerca a caso.
MASSIMO_COMPLESSIVO = 20

# Quanto dura il blocco, e quanto è lunga la finestra in cui si contano gli
# errori. Sono la stessa cosa di proposito: un quarto d'ora dopo l'ultimo
# tentativo sbagliato si riparte puliti.
FINESTRA_S = 15 * 60


class Tentativi:
    """I fallimenti recenti, per chiamante e in totale."""

    def __init__(self) -> None:
        self._per_chiamante: dict[str, list[float]] = {}
        # Tenuto **a parte** e non ricavato dalla somma dell'altro: sommare
        # significherebbe che un accoppiamento riuscito, azzerando il suo
        # chiamante, scala anche il totale — e chi ha sbagliato diciannove volte
        # prima di indovinare si porterebbe via diciannove tentativi dal conto
        # comune. Una rete di sicurezza che si allenta quando qualcuno passa non
        # è una rete di sicurezza.
        self._complessivi: list[float] = []
        self._blocco = threading.Lock()

    def bloccato(self, chiamante: str) -> str | None:
        """
        Da quanto tempo questo chiamante deve stare fermo, se deve.

        Restituisce una descrizione leggibile — «12 minuti» — perché finisce in
        un messaggio d'errore letto da una persona, non da un programma.
        """
        with self._blocco:
            self._dimentica_i_vecchi()

            recenti = self._per_chiamante.get(chiamante, [])
            if len(recenti) >= MASSIMO_PER_CHIAMANTE:
                return _quanto_manca(recenti[-1])
            if len(self._complessivi) >= MASSIMO_COMPLESSIVO:
                return _quanto_manca(self._complessivi[-1])
            return None

    def fallito(self, chiamante: str) -> int:
        """Registra un errore e dice quanti tentativi restano a questo chiamante."""
        with self._blocco:
            self._dimentica_i_vecchi()
            adesso = time.monotonic()
            self._per_chiamante.setdefault(chiamante, []).append(adesso)
            self._complessivi.append(adesso)
            return max(0, MASSIMO_PER_CHIAMANTE - len(self._per_chiamante[chiamante]))

    def riuscito(self, chiamante: str) -> None:
        """
        Un accoppiamento riuscito azzera **solo** il contatore di chi è entrato.

        Non quello complessivo: se venti tentativi a caso stanno arrivando da
        qualche parte, il fatto che nel frattempo un dispositivo vero si sia
        accoppiato non rende la cosa meno preoccupante.
        """
        with self._blocco:
            self._per_chiamante.pop(chiamante, None)

    def azzera(self) -> None:
        """Solo per le prove."""
        with self._blocco:
            self._per_chiamante.clear()
            self._complessivi.clear()

    def _dimentica_i_vecchi(self) -> None:
        """Chi chiama deve già avere il lucchetto."""
        limite = time.monotonic() - FINESTRA_S
        for chiamante in list(self._per_chiamante):
            recenti = [t for t in self._per_chiamante[chiamante] if t > limite]
            if recenti:
                self._per_chiamante[chiamante] = recenti
            else:
                del self._per_chiamante[chiamante]
        self._complessivi = [t for t in self._complessivi if t > limite]


def _quanto_manca(ultimo_tentativo: float) -> str:
    minuti = max(1, round((FINESTRA_S - (time.monotonic() - ultimo_tentativo)) / 60))
    return "un minuto" if minuti == 1 else f"{minuti} minuti"
