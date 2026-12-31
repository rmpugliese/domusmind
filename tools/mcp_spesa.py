#!/usr/bin/env python3
"""
Server MCP `spesa`: la lista della spesa, detta a voce.

Tre strumenti, e sono il primo caso del progetto in cui il modello **scrive**
senza passare da un piano scritto da una persona. Il perché sta in testa a
`platform/app/mcp.py`, sotto «il terzo gradino»; qui basta la conseguenza
pratica: in `platform/mcp.json` questo server va dichiarato

    {"nome": "spesa",
     "comando": ["python3", "../tools/mcp_spesa.py"],
     "ambito": "casa",
     "strumenti": ["spesa_aggiungi", "spesa_togli", "spesa_leggi"]}

e l'elenco `strumenti` non è decorativo: `casa` è una persona che garantisce
per questi tre, e senza elenco garantirebbe anche per il quarto che qualcuno
aggiungerà fra sei mesi, quando non si ricorderà più perché contava.

**I dati non sono qui.** Stanno in `platform/app/spesa.py`, che è anche quello
che usa la pagina web: un solo posto che sa com'è fatta la lista, due processi
che lo chiamano, un lock in mezzo. Il modo sbagliato sarebbe stato tenere la
lista dentro questo processo — il server MCP lo avvia e lo ferma la
piattaforma, e la spesa sarebbe sparita a ogni riavvio.

Avvio (lo fa la piattaforma; da terminale funziona lo stesso, per provarlo):

    python3 tools/mcp_spesa.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(RADICE / "platform"))

from mcp_comune import Server, carica_env  # noqa: E402

carica_env()

from app import spesa  # noqa: E402

server = Server("spesa")


#: Come si separa una frase in più voci, quando il modello manda una stringa
#: invece di un elenco. La virgola e la «e» sono i due modi in cui la gente
#: elenca parlando.
SEPARATORI = re.compile(r"\s*(?:,|;|\be\b|\bed\b)\s*", re.IGNORECASE)


def _come_elenco(cose) -> list[str]:
    """
    Gli argomenti del modello, ridotti a una lista di stringhe.

    Lo schema dichiara un elenco, ed è la forma giusta: la dichiara così perché
    è quello che è. Ma un modello da venti miliardi di parametri manda
    `"latte, pane"` invece di `["latte", "pane"]` abbastanza spesso da non
    poterci contare, e lo strumento che rispondesse «argomenti non validi» a
    una frase perfettamente comprensibile avrebbe ragione e sarebbe inutile.

    Quindi si accettano tutte e due e non si litiga. Non è indulgenza verso il
    modello: è che la forma dell'argomento non è il punto della funzione.
    """
    if cose is None:
        return []
    if isinstance(cose, str):
        return [p.strip() for p in SEPARATORI.split(cose) if p.strip()]
    if isinstance(cose, (list, tuple)):
        fuori: list[str] = []
        for pezzo in cose:
            fuori.extend(_come_elenco(pezzo))
        return fuori
    return [str(cose).strip()]


def _e_sono(nomi: list[str]) -> str:
    """«latte», «latte e pane», «latte, pane e uova»."""
    if len(nomi) == 1:
        return nomi[0]
    return f"{', '.join(nomi[:-1])} e {nomi[-1]}"


# ── aggiungere ─────────────────────────────────────────────────────────────

@server.strumento(
    "spesa_aggiungi",
    "Aggiunge una o più cose alla lista della spesa di casa. Usalo quando "
    "qualcuno dice che manca qualcosa, che bisogna comprare qualcosa, o chiede "
    "esplicitamente di metterlo nella lista. Mettici solo il nome della cosa, "
    "non la frase intera: da «segnati che è finito il latte» si aggiunge «latte».",
    {"cose": {
        "type": "array",
        "items": {"type": "string"},
        "description": "Le cose da aggiungere, una per elemento",
    }},
    ["cose"],
)
def aggiungi(cose=None) -> str:
    elenco = _come_elenco(cose)
    if not elenco:
        return "Non ho capito cosa aggiungere alla lista."

    esito = spesa.aggiungi(elenco)
    pezzi = []
    if esito["aggiunte"]:
        pezzi.append(f"Ho aggiunto {_e_sono(esito['aggiunte'])}.")
    # Dirlo è il punto: chi parla deve poter distinguere «fatto» da «c'era
    # già», altrimenti la prossima volta che è incerto ricompra.
    if esito["gia_c_erano"]:
        pezzi.append(f"{_e_sono(esito['gia_c_erano']).capitalize()} c'era già.")
    if esito["rifiutate"]:
        pezzi.append(
            f"Non ci sta più niente: la lista ha già {spesa.MASSIMO} voci, "
            f"e {_e_sono(esito['rifiutate'])} è rimasto fuori."
        )
    return " ".join(pezzi)


# ── togliere ───────────────────────────────────────────────────────────────

@server.strumento(
    "spesa_togli",
    "Toglie una o più cose dalla lista della spesa, per nome. Usalo quando "
    "qualcuno dice che una cosa è stata comprata, che non serve più, o chiede "
    "di toglierla dalla lista.",
    {"cose": {
        "type": "array",
        "items": {"type": "string"},
        "description": "Le cose da togliere, una per elemento",
    }},
    ["cose"],
)
def togli(cose=None) -> str:
    elenco = _come_elenco(cose)
    if not elenco:
        return "Non ho capito cosa togliere dalla lista."

    esito = spesa.togli(elenco)
    pezzi = []
    if esito["tolte"]:
        pezzi.append(f"Ho tolto {_e_sono(esito['tolte'])}.")
    if esito["non_trovate"]:
        pezzi.append(f"{_e_sono(esito['non_trovate']).capitalize()} non c'era.")
    # L'ambiguità si dichiara invece di risolverla a caso: togliere «latte»
    # quando in lista ci sono «latte» e «latte di mandorla» andrebbe bene quasi
    # sempre, e quando va male lo scopri davanti allo scaffale.
    if esito["ambigue"]:
        rimasti = spesa.elenco_parlato()
        pezzi.append(
            f"Su {_e_sono(esito['ambigue'])} non so quale: in lista c'è {rimasti}. "
            f"Dimmelo più preciso e lo tolgo."
        )
    return " ".join(pezzi)


# ── leggere ────────────────────────────────────────────────────────────────

@server.strumento(
    "spesa_leggi",
    "Legge la lista della spesa di casa. Usalo quando qualcuno chiede cosa "
    "c'è in lista, cosa manca, cosa bisogna comprare, o se una certa cosa è "
    "già segnata.",
)
def leggi() -> str:
    voci = spesa.leggi()
    if not voci:
        return "La lista della spesa è vuota."
    return (
        f"In lista ci sono {len(voci)} cose: {spesa.elenco_parlato(voci)}."
        if len(voci) > 1 else
        f"In lista c'è solo {voci[0]['cosa']}."
    )


if __name__ == "__main__":
    server.avvia()
