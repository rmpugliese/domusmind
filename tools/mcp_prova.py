#!/usr/bin/env python3
"""
Un server MCP minimo, per collaudare il client senza dipendere da nessuno.

Espone due strumenti finti — gli appuntamenti di oggi e il numero di una
farmacia di turno — che bastano a verificare le due cose che contano: che gli
strumenti compaiano davanti al modello, e che il loro risultato torni indietro
in tempo per diventare una frase.
"""

import json
import sys

STRUMENTI = [
    {
        "name": "appuntamenti_di_oggi",
        "description": "Elenca gli appuntamenti della persona per oggi.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "farmacia_di_turno",
        "description": "Dice quale farmacia è di turno stanotte e dove si trova.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

RISPOSTE = {
    "appuntamenti_di_oggi":
        "Alle 15:30 visita dal dottor Bianchi in via Roma 4. "
        "Alle 18:00 telefonata con la figlia.",
    "farmacia_di_turno":
        "Farmacia Comunale di via Battisti 12, aperta fino alle 8 di domani.",
}


def rispondi(identificativo, risultato):
    sys.stdout.write(json.dumps(
        {"jsonrpc": "2.0", "id": identificativo, "result": risultato}) + "\n")
    sys.stdout.flush()


for riga in sys.stdin:
    riga = riga.strip()
    if not riga:
        continue
    try:
        messaggio = json.loads(riga)
    except json.JSONDecodeError:
        continue

    metodo = messaggio.get("method")
    identificativo = messaggio.get("id")

    if metodo == "initialize":
        rispondi(identificativo, {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "prova", "version": "1"},
        })
    elif metodo == "tools/list":
        rispondi(identificativo, {"tools": STRUMENTI})
    elif metodo == "tools/call":
        nome = messaggio.get("params", {}).get("name")
        testo = RISPOSTE.get(nome, f"strumento sconosciuto: {nome}")
        rispondi(identificativo, {"content": [{"type": "text", "text": testo}]})
