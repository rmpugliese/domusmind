"""
Legge il file `.env`, se c'è.

Dodici righe invece di una dipendenza. La piattaforma gira con fastapi, uvicorn
e pydantic e basta, ed è una proprietà che vale la pena difendere per una cosa
che si scrive in un pomeriggio.

Il file sta **fuori dal codice e fuori dal database**: le credenziali non devono
finire in un file che si copia, si mette in un backup o si manda a qualcuno per
farlo guardare. Se il progetto finisce in un repository, `.env` non ci va.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger("domusmind.ambiente")

# La radice del progetto, un livello sopra `platform/`, dove il file è stato
# messo. Si guarda anche accanto alla piattaforma, per chi la sposta altrove.
CANDIDATI = [
    Path(__file__).resolve().parents[2] / ".env",
    Path(__file__).resolve().parents[1] / ".env",
]


def carica() -> None:
    """
    Mette nell'ambiente ciò che non c'è già.

    Le variabili vere del sistema **vincono** su quelle del file: chi avvia la
    piattaforma passando una variabile a mano si aspetta che serva a qualcosa.
    """
    for percorso in CANDIDATI:
        if not percorso.exists():
            continue

        trovate = 0
        for riga in percorso.read_text().splitlines():
            riga = riga.strip()
            if not riga or riga.startswith("#") or "=" not in riga:
                continue
            chiave, _, valore = riga.partition("=")
            chiave = chiave.strip()
            valore = valore.strip().strip("'\"")
            if chiave and chiave not in os.environ:
                os.environ[chiave] = valore
                trovate += 1

        # Si registrano i **nomi**, mai i valori: un log finisce sullo schermo,
        # in un file, dentro uno screenshot mandato per chiedere aiuto.
        log.info("Lette %d variabili da %s", trovate, percorso)
        return
