#!/usr/bin/env python3
"""
Porta **piani e note** da un'installazione all'altra.

    python3 tools/porta_contenuti.py esporta  contenuti.json
    python3 tools/porta_contenuti.py importa  contenuti.json

Nasce da un fatto pratico: le stesse cose vanno provate a casa e rifatte in
aula, e riscriverle a mano due volte è il modo in cui le due installazioni
cominciano a divergere senza che nessuno se ne accorga — una virgola diversa in
una domanda, e il piano che hai provato non è quello che gira alla demo.

**Che cosa viaggia, e perché solo questo.**

Piani e note citano i **nomi** dei luoghi — «stanza paziente», «farmacia» — e
quei nomi sono gli stessi sui due robot. Regole e compiti invece contengono gli
**identificativi dei dispositivi**, e `temi-d2f15f2b` a casa non è
`temi-12c62fe0` in aula: copiarli produrrebbe righe che sembrano giuste e non
scattano mai. Si riscrivono a mano — sono una regola e un compito, cinque
minuti — e questo strumento stampa alla fine l'elenco di cosa rifare, così non
ci si dimentica.

**I piani si ricompilano, non si copiano.** All'importazione ogni piano torna
nel linguaggio a righe e viene ripassato da `leggi_passi`: se il robot di
destinazione non sa fare un passo, o se un luogo lì non esiste, si ferma e lo
dice. Copiare i passi già compilati sarebbe più semplice e silenzioso, che è
esattamente il difetto: un piano con `video_call: Medico` importato su un robot
senza quel contatto non deve arrivare fino alla demo per farsi scoprire.

**Non sovrascrive niente.** Un nome già presente si salta e lo si dice: chi
importa due volte non perde le modifiche fatte in mezzo.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE / "platform"))

from app import compiti, store  # noqa: E402


def esporta(percorso: Path) -> None:
    piani = []
    for p in store.piani():
        piani.append({
            "nome": p["nome"],
            "descrizione": p["descrizione"] or "",
            # Il **testo**, non i passi compilati: è la forma che una persona
            # sa leggere e che l'importazione sa rivalidare.
            "passi": compiti.scrivi_passi(json.loads(p["passi"])),
        })

    note, scartate = [], []
    for n in store.note():
        if n.get("device_id"):
            # Una nota legata a un dispositivo cita un identificativo che
            # dall'altra parte non esiste. Non si riscrive a caso: si segnala.
            scartate.append(f"{n['titolo']} (legata a {n['device_id']})")
            continue
        note.append({"dove": n.get("dove") or "", "titolo": n["titolo"],
                     "testo": n["testo"]})

    percorso.write_text(json.dumps(
        {"piani": piani, "note": note}, ensure_ascii=False, indent=2))

    print(f"Scritto {percorso}")
    print(f"  {len(piani)} piani, {len(note)} note")
    for s in scartate:
        print(f"  ⚠ nota NON esportata: {s}")

    regole = store.regole()
    compiti_programmati = store.compiti()
    if regole or compiti_programmati:
        print("\nDa rifare a mano dall'altra parte (citano i dispositivi):")
        for r in regole:
            fascia = f"{r['ora_da']}–{r['ora_a']}" if r["ora_da"] else "sempre"
            print(f"  regola «{r['nome']}»: {r['evento']} da {r['da_device']},"
                  f" fascia {fascia}, pausa {r['pausa_minuti']} min"
                  f" → «{r['piano_nome']}» su {r['su_device']}")
        for c in compiti_programmati:
            print(f"  compito: «{c.get('piano_nome')}» alle {c.get('ora')}"
                  f" nei giorni {c.get('giorni')} su {c.get('device_id')}")


def importa(percorso: Path) -> int:
    dati = json.loads(percorso.read_text())
    problemi = 0

    for p in dati.get("piani", []):
        if store.piano_per_nome(p["nome"]):
            print(f"  = «{p['nome']}» c'è già, non lo tocco")
            continue
        lista, motivo = compiti.leggi_passi(p["passi"])
        if motivo:
            print(f"  ✗ «{p['nome']}» non si compila qui: {motivo}")
            problemi += 1
            continue
        store.salva_piano(p["nome"], p.get("descrizione", ""), lista)
        print(f"  + «{p['nome']}» ({len(lista)} passi)")

    esistenti = {(n.get("dove") or "", n["titolo"]) for n in store.note()}
    for n in dati.get("note", []):
        chiave = (n.get("dove") or "", n["titolo"])
        if chiave in esistenti:
            print(f"  = nota «{n['titolo']}» c'è già")
            continue
        store.aggiungi_nota(n["titolo"], n["testo"], None, n.get("dove") or None)
        print(f"  + nota «{n['titolo']}» [{n.get('dove') or 'ovunque'}]")

    if problemi:
        print(f"\n⚠ {problemi} piani non importati: il robot di questa"
              " installazione non sa fare qualcosa che chiedono, oppure"
              " citano un luogo che qui non esiste.")
    print("\nRicorda: regole e compiti NON sono in questo file. Vanno rifatti"
          " a mano, perché citano gli identificativi dei dispositivi.")
    return problemi


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in ("esporta", "importa"):
        print(__doc__.strip().splitlines()[2].strip())
        print("    python3 tools/porta_contenuti.py esporta contenuti.json")
        print("    python3 tools/porta_contenuti.py importa contenuti.json")
        return 2
    azione, percorso = sys.argv[1], Path(sys.argv[2])
    if azione == "esporta":
        esporta(percorso)
        return 0
    if not percorso.exists():
        print(f"Non trovo {percorso}")
        return 1
    return 1 if importa(percorso) else 0


if __name__ == "__main__":
    raise SystemExit(main())
