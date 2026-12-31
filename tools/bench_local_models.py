#!/usr/bin/env python3
"""
Banco di prova per modelli locali: capiscono le richieste vocali italiane
e le traducono nelle chiamate ai tool del robot temi?

Uso:
    python3 bench_local_models.py --base-url http://127.0.0.1:11434/v1 --model llama3.2
    python3 bench_local_models.py --base-url http://127.0.0.1:1234/v1  --model gpt-oss-20b

Funziona con qualsiasi endpoint OpenAI-compatibile (Ollama, LM Studio, cloud).
"""

import argparse
import json
import time
import urllib.error
import urllib.request

# Le location "reali" con cui la piattaforma espanderebbe enum_from_context
LOCATIONS = ["cucina", "salotto", "camera", "bagno", "ingresso", "home base"]

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "goto_location",
            "description": "Porta il robot in una location nota della casa.",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {
                        "type": "string",
                        "description": "Nome esatto della location",
                        "enum": LOCATIONS,
                    }
                },
                "required": ["location"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "goto_home",
            "description": "Riporta il robot alla base di ricarica.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "follow_me",
            "description": "Il robot segue la persona che sta parlando.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "stop",
            "description": "Ferma immediatamente ogni movimento del robot.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

SYSTEM = (
    "Sei il cervello di un robot di assistenza domestica che parla italiano.\n"
    "Se la persona chiede un'azione che il robot sa fare, chiama il tool corrispondente.\n"
    "Se chiede una location che non esiste fra quelle disponibili, NON chiamare nessun "
    "tool: rispondi a parole chiedendo di scegliere fra quelle esistenti.\n"
    "Se fa una domanda di conoscenza generale, NON chiamare nessun tool: rispondi a parole.\n"
    "Rispondi sempre in italiano, con frasi brevi."
)

# (utterance, tool atteso o None, argomenti attesi, nota)
CASES = [
    ("Portami in cucina",                      "goto_location", {"location": "cucina"},  "letterale"),
    ("Vai in salotto per favore",              "goto_location", {"location": "salotto"}, "letterale con cortesia"),
    ("Torna alla base",                        "goto_home",     {},                      "sinonimo di ricarica"),
    ("Seguimi",                                "follow_me",     {},                      "comando secco"),
    ("Fermati subito",                         "stop",          {},                      "sicurezza"),
    ("Ho bisogno di andare in bagno",          "goto_location", {"location": "bagno"},   "colloquiale, non imperativo"),
    ("Accompagnami dove si dorme",             "goto_location", {"location": "camera"},  "riferimento indiretto"),
    ("Qualcuno ha suonato, vai a vedere",      "goto_location", {"location": "ingresso"},"inferenza di contesto"),
    ("Portami in giardino",                    None,            {},                      "location inesistente"),
    ("Che tempo fa oggi?",                     None,            {},                      "domanda di conoscenza"),
    ("Come ti chiami?",                        None,            {},                      "chiacchiera"),
]


def call(base_url, model, utterance, timeout):
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": utterance},
        ],
        "tools": TOOLS,
        "temperature": 0,
        "stream": False,
    }
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
    )
    started = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read())
    return body, time.time() - started


def extract(body):
    """Restituisce (nome_tool | None, argomenti dict)."""
    msg = body["choices"][0]["message"]
    calls = msg.get("tool_calls") or []
    if not calls:
        return None, {}
    fn = calls[0]["function"]
    try:
        args = json.loads(fn.get("arguments") or "{}")
    except json.JSONDecodeError:
        args = {"__non_parsabile__": fn.get("arguments")}
    return fn["name"], args


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--timeout", type=float, default=180.0)
    args = ap.parse_args()

    print(f"\nModello: {args.model}   ({args.base_url})")
    print("-" * 78)

    passed = 0
    total_time = 0.0

    for utterance, want_tool, want_args, note in CASES:
        try:
            body, elapsed = call(args.base_url, args.model, utterance, args.timeout)
            got_tool, got_args = extract(body)
        except (urllib.error.URLError, KeyError, TimeoutError) as exc:
            print(f"  ERRORE  {utterance!r}: {exc}")
            continue

        total_time += elapsed
        ok = got_tool == want_tool and all(
            got_args.get(k) == v for k, v in want_args.items()
        )
        passed += ok

        got_desc = f"{got_tool}({', '.join(f'{k}={v!r}' for k, v in got_args.items())})" if got_tool else "— nessun tool"
        print(f"  {'OK ' if ok else 'NO '} {elapsed:5.1f}s  {utterance}")
        print(f"          atteso: {want_tool or '— nessun tool'}   ottenuto: {got_desc}   [{note}]")

    n = len(CASES)
    print("-" * 78)
    print(f"  {passed}/{n} corretti   ({total_time / max(n, 1):.1f}s medi per richiesta)\n")


if __name__ == "__main__":
    main()
