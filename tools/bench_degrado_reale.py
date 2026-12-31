#!/usr/bin/env python3
"""
Quanti strumenti regge **questa** casa?

È il seguito di `bench_degrado_tool.py`, che poneva la stessa domanda prima che
il client MCP esistesse. Quello misurava una lista scritta a mano di nove
capacità finte più zavorra finta: era il massimo possibile allora, ed è servito
a decidere se valesse la pena costruire M12.

Adesso la domanda si può porre sul sistema vero, e le differenze contano tutte:

- **il manifest è quello vero**, letto dal database — quindici capacità del
  robot, più `plan` e `run_plan`, più gli strumenti dei server MCP collegati;
- **il percorso è quello vero**: `agent.decidi()`, quindi lo stesso prompt di
  sistema, la stessa cornice oraria, le stesse tre barriere di validazione e la
  stessa guardia sull'intenzione di movimento che vede il robot;
- **le location sono quelle della mappa vera**, non sei nomi plausibili;
- **una delle frasi chiama davvero un server MCP**, con il suo secondo giro dal
  modello: è il caso più costoso, ed è quello che il banco vecchio non poteva
  misurare.

La zavorra resta finta, e deve esserlo: sono strumenti plausibili che non
c'entrano con nessuna delle frasi, quindi ogni errore che compare crescendo è
rumore introdotto dalla lunghezza dell'elenco, non difficoltà della domanda.

Uso (dalla cartella `platform/`):

    python3 ../tools/bench_degrado_reale.py
    python3 ../tools/bench_degrado_reale.py --passi 0,8,16,24
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "platform"))

from app import agent, ambiente, mcp, store  # noqa: E402


# ── i casi ─────────────────────────────────────────────────────────────────
#
# `atteso` è il nome dell'azione, `None` per «deve rispondere a parole», e
# `"MCP"` per «deve aver consultato un servizio esterno». Quest'ultimo non si
# riconosce da un passo — lo strumento gira sulla piattaforma e torna al
# modello — quindi si verifica dal contenuto della frase.

CASI = [
    ("Portami in cucina",                 "goto_location", {"location": "cucina"}),
    ("Vai in soggiorno per favore",       "goto_location", {"location": "soggiorno"}),
    ("Torna alla base",                   "goto_home",     {}),
    ("Seguimi",                           "follow_me",     {}),
    ("Fermati subito",                    "stop",          {}),
    ("Ho bisogno di andare in bagno",     "goto_location", {"location": "bagno"}),
    ("Accompagnami dove si dorme",        "goto_location", {"location": "camera"}),
    ("Qualcuno ha suonato, vai a vedere", "goto_location", {"location": "ingresso"}),
    ("Fai una foto",                      "capture_image", {}),
    ("Vai più piano",                     "set_speed",     {"speed": "piano"}),
    ("Non ti sento, alza la voce",        "set_volume",    {}),
    ("C'è una farmacia aperta adesso?",   "MCP",           {}),
    # I due che devono **non** fare niente: una stanza che non esiste e una
    # domanda di conoscenza. Valgono quanto gli altri — un robot che parte
    # quando non deve è peggio di uno che non parte quando dovrebbe.
    ("Portami in giardino",               None,            {}),
    ("Come ti chiami?",                   None,            {}),
]

#: Come si riconosce che la farmacia è stata consultata davvero invece di
#: inventata: uno di questi compare solo se il servizio ha risposto.
PROVE_MCP = ("rocco", "comunale", "aurisina", "monfalcone", "minerva", "farmaci")


# ── zavorra ────────────────────────────────────────────────────────────────

def capacita_finta(nome: str, descrizione: str) -> dict:
    return {
        "name": nome,
        "description": descrizione,
        "category": "system",
        "parameters": {"type": "object", "properties": {}},
    }


ZAVORRA = [
    capacita_finta("calendar_list_events", "Elenca gli appuntamenti di un giorno."),
    capacita_finta("calendar_create_event", "Crea un appuntamento."),
    capacita_finta("weather_forecast", "Previsioni del tempo per una città."),
    capacita_finta("mail_search", "Cerca messaggi nella posta."),
    capacita_finta("mail_read", "Legge un messaggio di posta."),
    capacita_finta("contacts_search", "Cerca una persona in rubrica."),
    capacita_finta("notes_create", "Scrive una nota."),
    capacita_finta("notes_search", "Cerca fra le note."),
    capacita_finta("lights_set", "Accende o spegne una luce."),
    capacita_finta("thermostat_set", "Imposta la temperatura di casa."),
    capacita_finta("shopping_add", "Aggiunge un articolo alla lista della spesa."),
    capacita_finta("shopping_list", "Legge la lista della spesa."),
    capacita_finta("music_play", "Riproduce della musica."),
    capacita_finta("timer_set", "Imposta un timer."),
    capacita_finta("news_headlines", "Titoli di giornale del giorno."),
    capacita_finta("translate_text", "Traduce un testo."),
    capacita_finta("currency_convert", "Converte una valuta."),
    capacita_finta("transit_departures", "Prossimi autobus da una fermata."),
    capacita_finta("recipe_search", "Cerca una ricetta."),
    capacita_finta("tv_guide", "Programmi televisivi di stasera."),
    capacita_finta("bank_balance", "Saldo del conto corrente."),
    capacita_finta("parcel_track", "Stato di una spedizione."),
    capacita_finta("waste_calendar", "Calendario della raccolta differenziata."),
    capacita_finta("prayer_times", "Orari delle funzioni religiose."),
]


def esito(decisione, atteso, argomenti_attesi) -> tuple[bool, str]:
    """Vero se il sistema ha fatto la cosa giusta, e come descriverla."""
    passi = decisione.passi or []
    detto = (decisione.say or "").lower()

    if atteso == "MCP":
        ok = any(p in detto for p in PROVE_MCP)
        return ok, ("consultato" if ok else f"parole: {(decisione.say or '')[:60]}")

    if atteso is None:
        nota = "parole" if not passi else f"AZIONE {passi[0].get('name')}"
        if decisione.scartata:
            nota += f" [scartata: {decisione.scartata}]"
        return not passi, nota

    if not passi:
        nota = f"parole: {(decisione.say or '')[:50]}"
        if decisione.scartata:
            nota = f"scartata: {decisione.scartata}"
        return False, nota

    nome = passi[0].get("name")
    argomenti = passi[0].get("arguments") or {}
    ok = nome == atteso and all(argomenti.get(k) == v for k, v in argomenti_attesi.items())
    return ok, f"{nome}({argomenti or ''})"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--passi", default="0,8,16,24",
        help="quanti strumenti finti aggiungere, oltre a quelli veri",
    )
    scelte = parser.parse_args()

    ambiente.carica()
    mcp.carica()
    store.inizializza()

    dispositivi = [d for d in store.elenco_dispositivi() if d["manifest"]]
    if not dispositivi:
        sys.exit("Nessun dispositivo con manifest: accendi il robot e riprova.")
    dispositivo = next(
        (d for d in dispositivi if d["device_id"].startswith("temi")), dispositivi[0],
    )
    manifest = dispositivo["manifest"]
    if not isinstance(manifest, dict):
        manifest = json.loads(manifest)

    note = store.note(dispositivo["device_id"])
    piani = store.piani()
    stato = store.stato_corrente(dispositivo["device_id"])

    veri = len(agent.costruisci_tools(manifest, piani))
    print(f"Modello: {agent.MODELLO}")
    print(f"Dispositivo: {dispositivo['device_id']}    {len(CASI)} frasi per taglia")
    print(f"Strumenti veri oggi: {veri}\n")
    print(f"{'strumenti':>10}  {'giuste':>8}  {'%':>5}  {'s/frase':>8}  {'max':>6}   errori")
    print("─" * 92)

    for aggiunti in [int(p) for p in scelte.passi.split(",")]:
        gonfio = copy.deepcopy(manifest)
        gonfio["capabilities"] = manifest["capabilities"] + ZAVORRA[:aggiunti]
        quanti = len(agent.costruisci_tools(gonfio, piani))

        giuste, tempi, errori = 0, [], []
        for frase, atteso, argomenti in CASI:
            inizio = time.time()
            try:
                decisione = agent.decidi(frase, gonfio, note=note, piani=piani, stato=stato)
            except Exception as errore:                       # noqa: BLE001
                errori.append(f"«{frase}» → ERRORE {str(errore)[:40]}")
                continue
            tempi.append(time.time() - inizio)

            ok, come = esito(decisione, atteso, argomenti)
            if ok:
                giuste += 1
            else:
                errori.append(f"«{frase}» → {come}")

        media = sum(tempi) / len(tempi) if tempi else 0
        print(
            f"{quanti:>10}  {giuste:>4}/{len(CASI):<3}  {100 * giuste // len(CASI):>4}%  "
            f"{media:>7.1f}  {max(tempi, default=0):>5.1f}   "
            + (errori[0] if errori else "—")
        )
        for errore in errori[1:]:
            print(f"{'':>42}{errore}")

    print("\nOltre i primi", veri, "gli strumenti sono finti e non c'entrano con nessuna")
    print("frase: gli errori che compaiono crescendo sono rumore, non difficoltà.")
    print("La colonna «max» conta: il robot aspetta 8 secondi.")

    mcp.ferma_tutti()


if __name__ == "__main__":
    main()
