"""
Scrive su file l'HTML delle pagine che finiscono nella presentazione.

**Perché non si passa dal browser autenticato.** `cattura.js` fa il login vero
e fotografa il sito in esecuzione: funziona, ma richiede la password
dell'amministratore, che è conservata come hash salato e stampata una volta
sola al primo avvio — quindi in pratica va ritrovata su un foglietto, e nel
frattempo le schermate del documento invecchiano.

Qui le pagine si chiedono al modulo che le genera, con i dati veri del
database. Sono le **stesse funzioni** che serve la piattaforma: stesso HTML,
stesso foglio di stile, stessa tabella. Cambia solo che nessuno deve
autenticarsi per fotografare una pagina che descrive il proprio impianto.

    python3 tools/presentazione/rendi_pagine.py

Le pagine escono in una cartella temporanea; `cattura_locale.js` le apre e le
fotografa.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RADICE / "platform"))

from app import agent, esecuzione, pagine, store  # noqa: E402


def scrivi(cartella: Path, nome: str, html: str) -> Path:
    percorso = cartella / f"{nome}.html"
    percorso.write_text(html, encoding="utf-8")
    print(f"  {percorso}")
    return percorso


def main() -> int:
    store.inizializza()
    cartella = Path(tempfile.mkdtemp(prefix="domusmind-pagine-"))
    print("Pagine in", cartella)

    scrivi(cartella, "panoramica", pagine.panoramica(
        dispositivi=store.elenco_dispositivi(),
        interazioni=store.ultime_interazioni(8),
        totale_interazioni=store.conta_interazioni(),
        # Lo stato del modello si chiede davvero: una schermata che dice
        # «non disponibile» perché l'abbiamo inventato sarebbe una schermata
        # falsa in un documento che si manda a qualcuno.
        modello=agent.stato_modello(),
    ))

    scrivi(cartella, "regole", pagine.regole(
        store.regole(), store.piani(), store.elenco_dispositivi(), None,
    ))

    scrivi(cartella, "programmazione", pagine.programmazione(
        store.piani(), store.compiti(), store.elenco_dispositivi(), None,
    ))

    scrivi(cartella, "conoscenza", pagine.conoscenza(
        store.note(), store.elenco_dispositivi(), store.luoghi(),
    ))

    print(cartella)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
