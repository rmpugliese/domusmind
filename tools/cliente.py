#!/usr/bin/env python3
"""
Crea, elenca e revoca le chiavi dei clienti applicativi.

Un cliente è un programma che legge dalla piattaforma: O.C.I.O. è il primo.
Non è un dispositivo — non scrive niente e non va accoppiato — e non è un
tecnico, che entra con utente e password su pagine fatte per essere guardate.

**Da riga di comando e non dall'amministrazione**, almeno per ora: una chiave si
emette sulla macchina che tiene il database, e chi ha accesso a quella macchina
non ha bisogno di passare da un modulo web. Quando i clienti saranno più di uno
e a gestirli sarà qualcun altro, allora servirà la pagina.

    python3 tools/cliente.py crea "O.C.I.O. — RSA demo"
    python3 tools/cliente.py elenca
    python3 tools/cliente.py revoca 1

La chiave si vede **una volta sola**, al momento in cui si crea. Non perché sia
cifrata — sta in chiaro nel database, come quelle dei dispositivi, e fingere il
contrario darebbe una sicurezza che non c'è — ma perché una chiave che si
ristampa a comando finisce incollata in tre posti e revocata in nessuno.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "platform"))

from app import store  # noqa: E402


def crea(nome: str) -> int:
    chiave = store.crea_cliente(nome)
    print(f"Cliente «{nome}» creato.\n")
    print("Chiave (si vede solo adesso):")
    print(f"\n    {chiave}\n")
    print("Si usa così:")
    print(f'    curl -H "Authorization: Bearer {chiave}" \\')
    print("         http://<piattaforma>:8000/api/v1/vista/dispositivi")
    return 0


def elenca() -> int:
    righe = store.elenco_clienti()
    if not righe:
        print("Nessun cliente. Creane uno con:  cliente.py crea \"nome\"")
        return 0
    print(f"{'id':>3}  {'nome':<32} {'creato':<22} {'ultimo uso':<22} stato")
    for r in righe:
        stato = "REVOCATO" if r["revocato"] else "attivo"
        # «Mai usata» è un'informazione: una chiave emessa e mai usata è quasi
        # sempre una chiave finita nel posto sbagliato.
        uso = r["visto_la"] or "mai usata"
        print(f"{r['id']:>3}  {r['nome']:<32} {r['creato_il'][:19]:<22} {uso[:19]:<22} {stato}")
    return 0


def revoca(id_cliente: int) -> int:
    if store.revoca_cliente(id_cliente):
        print(f"Cliente {id_cliente} revocato. Nessun dispositivo è stato toccato.")
        return 0
    print(f"Nessun cliente con id {id_cliente}.", file=sys.stderr)
    return 1


def main() -> int:
    genitore = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    sotto = genitore.add_subparsers(dest="comando", required=True)

    p = sotto.add_parser("crea", help="emette una chiave nuova")
    p.add_argument("nome", help="a chi è destinata, per ritrovarla dopo")
    sotto.add_parser("elenca", help="chi ha una chiave, e quando l'ha usata")
    p = sotto.add_parser("revoca", help="disattiva una chiave")
    p.add_argument("id", type=int)

    args = genitore.parse_args()
    store.inizializza()

    if args.comando == "crea":
        return crea(args.nome)
    if args.comando == "elenca":
        return elenca()
    return revoca(args.id)


if __name__ == "__main__":
    raise SystemExit(main())
