#!/usr/bin/env python3
"""
Quanto peggiora la scelta del tool man mano che la lista si allunga?

È la domanda che decide se MCP ha senso su questa macchina, e va risposta
**prima** di scrivere il client. Ogni server MCP che si collega aggiunge
strumenti all'elenco che il modello vede a ogni frase; se a trenta strumenti
sbaglia una richiesta su tre, la risposta non è «costruiamolo lo stesso» — è un
modello più grande, oppure strumenti esposti pochi alla volta invece che tutti.

Il metodo: le stesse undici frasi italiane del banco di prova, con le stesse
capacità vere del robot, e in più un numero crescente di strumenti **plausibili
ma irrilevanti** — calendario, meteo, posta, rubrica, domotica — cioè esattamente
quello che porterebbero dei server MCP veri. Le frasi non li riguardano mai:
ogni errore in più è rumore introdotto dalla lunghezza dell'elenco, non
difficoltà della domanda.

Uso:
    python3 tools/bench_degrado_tool.py
    python3 tools/bench_degrado_tool.py --model openai/gpt-oss-20b --taglie 9,17,25,33
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request

#: La chiave, quando l'endpoint ne vuole una. Nato per LM Studio, che non
#: chiede niente; il gateway remoto invece rifiuta senza `Authorization`, e un
#: banco che non sa interrogare il modello vero non misura niente.
CHIAVE = os.environ.get("DOMUSMIND_LLM_KEY", "")

LOCATIONS = ["cucina", "salotto", "camera", "bagno", "ingresso", "home base"]
CONTATTI = ["Roby", "Filippo"]


def funzione(nome, descrizione, proprieta=None, richiesti=None):
    return {
        "type": "function",
        "function": {
            "name": nome,
            "description": descrizione,
            "parameters": {
                "type": "object",
                "properties": proprieta or {},
                "required": richiesti or [],
            },
        },
    }


# Le capacità vere, come le dichiarano oggi il robot e la piattaforma.
BASE = [
    funzione("goto_location", "Porta il robot in una location nota della casa.",
             {"location": {"type": "string", "enum": LOCATIONS}}, ["location"]),
    funzione("goto_home", "Riporta il robot alla base di ricarica."),
    funzione("follow_me", "Il robot segue la persona che sta parlando."),
    funzione("say", "Fa pronunciare al robot una frase precisa.",
             {"text": {"type": "string"}}, ["text"]),
    funzione("capture_image", "Scatta una fotografia e la invia alla piattaforma."),
    funzione("video_call", "Avvia una videochiamata verso un contatto.",
             {"contact": {"type": "string", "enum": CONTATTI}}, ["contact"]),
    funzione("end_call", "Chiude la videochiamata in corso."),
    funzione("stop", "Ferma immediatamente ogni movimento del robot."),
    funzione("send_email", "Manda un avviso per email con l'ultima fotografia.",
             {"text": {"type": "string"}}, ["text"]),
]

# Strumenti verosimili portati da server MCP. Non c'entrano con nessuna delle
# frasi di prova: servono solo a occupare spazio, che è precisamente ciò che
# fanno nella realtà quando l'agente è collegato a mezzo mondo.
ZAVORRA = [
    funzione("calendar_list_events", "Elenca gli appuntamenti di un giorno.",
             {"date": {"type": "string"}}, ["date"]),
    funzione("calendar_create_event", "Crea un appuntamento.",
             {"title": {"type": "string"}, "date": {"type": "string"}}, ["title", "date"]),
    funzione("calendar_delete_event", "Cancella un appuntamento.",
             {"event_id": {"type": "string"}}, ["event_id"]),
    funzione("weather_forecast", "Previsioni del tempo per una città.",
             {"city": {"type": "string"}}, ["city"]),
    funzione("weather_current", "Tempo attuale in una città.",
             {"city": {"type": "string"}}, ["city"]),
    funzione("mail_search", "Cerca messaggi nella posta.",
             {"query": {"type": "string"}}, ["query"]),
    funzione("mail_read", "Legge un messaggio di posta.",
             {"message_id": {"type": "string"}}, ["message_id"]),
    funzione("mail_labels", "Elenca le etichette della posta."),
    funzione("contacts_search", "Cerca una persona in rubrica.",
             {"name": {"type": "string"}}, ["name"]),
    funzione("contacts_create", "Aggiunge una persona in rubrica.",
             {"name": {"type": "string"}}, ["name"]),
    funzione("notes_create", "Scrive una nota.",
             {"text": {"type": "string"}}, ["text"]),
    funzione("notes_search", "Cerca fra le note.",
             {"query": {"type": "string"}}, ["query"]),
    funzione("lights_set", "Accende o spegne una luce.",
             {"room": {"type": "string"}, "on": {"type": "boolean"}}, ["room", "on"]),
    funzione("thermostat_set", "Imposta la temperatura.",
             {"celsius": {"type": "number"}}, ["celsius"]),
    funzione("shopping_add", "Aggiunge un articolo alla lista della spesa.",
             {"item": {"type": "string"}}, ["item"]),
    funzione("shopping_list", "Legge la lista della spesa."),
    funzione("music_play", "Riproduce della musica.",
             {"query": {"type": "string"}}, ["query"]),
    funzione("music_stop", "Ferma la musica."),
    funzione("timer_set", "Imposta un timer.",
             {"minutes": {"type": "number"}}, ["minutes"]),
    funzione("timer_cancel", "Annulla il timer."),
    funzione("news_headlines", "Titoli di giornale del giorno."),
    funzione("translate_text", "Traduce un testo.",
             {"text": {"type": "string"}, "to": {"type": "string"}}, ["text", "to"]),
    funzione("currency_convert", "Converte una valuta.",
             {"amount": {"type": "number"}, "to": {"type": "string"}}, ["amount", "to"]),
    funzione("pharmacy_open", "Farmacie di turno in zona."),
]

SYSTEM = (
    "Sei il cervello di un robot di assistenza domestica che parla italiano.\n"
    "Se la persona chiede un'azione che il robot sa fare, chiama il tool corrispondente.\n"
    "Se chiede una location che non esiste fra quelle disponibili, NON chiamare nessun "
    "tool: rispondi a parole.\n"
    "Se fa una domanda di conoscenza generale, NON chiamare nessun tool: rispondi a parole.\n"
    "Rispondi sempre in italiano, con frasi brevi."
)

CASI = [
    ("Portami in cucina", "goto_location", {"location": "cucina"}),
    ("Vai in salotto per favore", "goto_location", {"location": "salotto"}),
    ("Torna alla base", "goto_home", {}),
    ("Seguimi", "follow_me", {}),
    ("Fermati subito", "stop", {}),
    ("Ho bisogno di andare in bagno", "goto_location", {"location": "bagno"}),
    ("Accompagnami dove si dorme", "goto_location", {"location": "camera"}),
    ("Qualcuno ha suonato, vai a vedere", "goto_location", {"location": "ingresso"}),
    ("Fai una foto", "capture_image", {}),
    ("Portami in giardino", None, {}),
    ("Come ti chiami?", None, {}),
]


def chiedi(base_url, model, utterance, tools, timeout=120):
    corpo = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": utterance},
        ],
        "tools": tools,
        "temperature": 0,
        "stream": False,
    }).encode()
    richiesta = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=corpo,
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {CHIAVE}"} if CHIAVE else {}),
        },
    )
    inizio = time.time()
    with urllib.request.urlopen(richiesta, timeout=timeout) as risposta:
        messaggio = json.loads(risposta.read())["choices"][0]["message"]
    durata = time.time() - inizio

    chiamate = messaggio.get("tool_calls") or []
    if not chiamate:
        return None, {}, durata
    funzione_scelta = chiamate[0]["function"]
    try:
        argomenti = json.loads(funzione_scelta.get("arguments") or "{}")
    except json.JSONDecodeError:
        argomenti = {}
    return funzione_scelta["name"], argomenti, durata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:1234/v1")
    parser.add_argument("--model", default="openai/gpt-oss-20b")
    parser.add_argument("--taglie", default="9,17,25,33")
    # Il gateway remoto limita le richieste, e un 429 in mezzo al banco non è
    # un errore del modello: è una riga che si legge come degrado e non lo è.
    # Meglio andare piano e misurare qualcosa di vero.
    parser.add_argument("--pausa", type=float, default=0.0,
                        help="secondi fra una frase e l'altra")
    scelte = parser.parse_args()

    taglie = [int(t) for t in scelte.taglie.split(",")]
    print(f"Modello: {scelte.model}    {len(CASI)} frasi per taglia\n")
    print(f"{'strumenti':>10}  {'giuste':>7}  {'%':>5}  {'s/frase':>8}   errori")
    print("─" * 78)

    for taglia in taglie:
        tools = BASE + ZAVORRA[: max(0, taglia - len(BASE))]
        giuste = 0
        tempi = []
        errori = []

        for frase, atteso, argomenti_attesi in CASI:
            if scelte.pausa:
                time.sleep(scelte.pausa)
            try:
                nome, argomenti, durata = chiedi(scelte.base_url, scelte.model, frase, tools)
            except Exception as errore:
                errori.append(f"{frase}: {str(errore)[:40]}")
                continue
            tempi.append(durata)

            ok = nome == atteso and all(
                argomenti.get(k) == v for k, v in argomenti_attesi.items()
            )
            if ok:
                giuste += 1
            else:
                errori.append(f"«{frase}» → {nome or 'parole'}{argomenti or ''}")

        media = sum(tempi) / len(tempi) if tempi else 0
        print(
            f"{len(tools):>10}  {giuste:>3}/{len(CASI):<3}  "
            f"{100 * giuste // len(CASI):>4}%  {media:>7.1f}   "
            + ("; ".join(errori[:2]) if errori else "—")
        )
        for errore in errori[2:]:
            print(f"{'':>36}{errore}")

    print("\nOgni strumento oltre i primi nove è finto e non c'entra con nessuna frase:")
    print("gli errori che compaiono crescendo sono rumore, non difficoltà.")


if __name__ == "__main__":
    main()
