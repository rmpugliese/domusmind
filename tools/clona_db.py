#!/usr/bin/env python3
"""
Clona il database della piattaforma su un'altra installazione, potendo
togliere per strada i dispositivi che là non servono.

Serve a una cosa sola e vale la pena dirla: **portare altrove la conoscenza,
i piani e le regole senza portarsi dietro tutto il resto**. Una seconda
macchina — a casa o in istituto — parte così con la casa già descritta e i
piani già scritti, invece che da un database vuoto in cui riscrivere tutto.

Tre scelte che questo strumento fa al posto tuo, perché sbagliarle in silenzio
sarebbe peggio che imporle:

**Non copia il file, lo rigenera.** Un `cp` di un database SQLite mentre la
piattaforma ci scrive può prendere una pagina a metà, e il risultato è un file
che si apre, funziona per settimane e poi non torna. Si usa l'API di backup di
SQLite, che è sicura anche con un lettore e uno scrittore attivi.

**Non tocca mai l'originale.** Ogni cancellazione avviene sulla copia. Il peggio
che può succedere è una copia da buttare.

**Senza `--elimina` non cancella niente**: elenca e basta. Un attrezzo che
cancella per impostazione predefinita è un attrezzo che prima o poi cancella
quando non volevi.

    python3 tools/clona_db.py destinazione.db
    python3 tools/clona_db.py destinazione.db --elimina temi-12c62fe0 oakd-91bae7d8
    python3 tools/clona_db.py destinazione.db --elimina-tutti-i-dispositivi
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

#: Le tabelle legate a un dispositivo, e in che ordine svuotarle.
#:
#: L'ordine conta poco qui — SQLite non ha vincoli di chiave esterna attivi su
#: questo schema — ma `devices` resta per ultima di proposito: se qualcosa si
#: rompe a metà, il dispositivo è ancora elencato e si vede cosa è successo,
#: invece di avere righe orfane che non si sa più a chi appartenessero.
TABELLE_DEL_DISPOSITIVO = (
    "events",
    "images",
    "interactions",
    "knowledge",
    "tasks",
    "devices",
)

#: I codici di accoppiamento non si clonano.
#:
#: Valgono una volta sola e scadono: portarli su un'altra installazione
#: significa offrirle dei codici già usati o già morti. La macchina nuova ne
#: genera di suoi al primo accoppiamento.
TABELLE_DA_SVUOTARE = ("pairing_codes",)


def clona(sorgente: Path, destinazione: Path) -> None:
    """Copia sicura, anche con la piattaforma accesa."""
    if destinazione.exists():
        raise SystemExit(
            f"«{destinazione}» esiste già. Non lo sovrascrivo: "
            "scegli un altro nome o cancellalo tu, se sei sicuro."
        )
    with sqlite3.connect(f"file:{sorgente}?mode=ro", uri=True) as da:
        with sqlite3.connect(destinazione) as a:
            da.backup(a)


def elenca(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    conn.row_factory = sqlite3.Row
    return conn.execute(
        "SELECT device_id, name, kind FROM devices ORDER BY device_id"
    ).fetchall()


def quanto_pesa(conn: sqlite3.Connection, device_id: str) -> dict[str, int]:
    """Quante righe porta via la cancellazione di questo dispositivo."""
    conteggi = {}
    for tabella in TABELLE_DEL_DISPOSITIVO:
        n = conn.execute(
            f"SELECT COUNT(*) FROM {tabella} WHERE device_id = ?", (device_id,)
        ).fetchone()[0]
        if n:
            conteggi[tabella] = n
    return conteggi


def immagini_di(conn: sqlite3.Connection, device_id: str) -> list[str]:
    """
    I file che resterebbero sul disco senza nessuna riga che li nomina.

    Lo strumento **non li cancella**: stanno fuori dal database e cancellare
    file è un'altra responsabilità. Li elenca, così chi copia la cartella sa
    cosa può lasciare indietro.
    """
    return [
        r[0]
        for r in conn.execute(
            "SELECT file FROM images WHERE device_id = ?", (device_id,)
        )
        if r[0]
    ]


def elimina(conn: sqlite3.Connection, device_id: str) -> dict[str, int]:
    tolti = {}
    for tabella in TABELLE_DEL_DISPOSITIVO:
        cur = conn.execute(
            f"DELETE FROM {tabella} WHERE device_id = ?", (device_id,)
        )
        if cur.rowcount:
            tolti[tabella] = cur.rowcount
    return tolti


def main() -> int:
    p = argparse.ArgumentParser(
        description="Clona il database della piattaforma, togliendo i dispositivi che non servono.",
    )
    p.add_argument("destinazione", type=Path, help="Il file da creare")
    p.add_argument(
        "--sorgente",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "platform" / "domusmind.db",
        help="Il database da clonare",
    )
    p.add_argument(
        "--elimina", nargs="*", metavar="DEVICE_ID", default=[],
        help="I dispositivi da togliere dalla copia",
    )
    p.add_argument(
        "--elimina-tutti-i-dispositivi", action="store_true",
        help="Toglie ogni dispositivo: resta conoscenza, piani, regole e contenuti",
    )
    scelte = p.parse_args()

    if not scelte.sorgente.exists():
        raise SystemExit(f"Non trovo «{scelte.sorgente}».")

    clona(scelte.sorgente, scelte.destinazione)
    print(f"Clonato  {scelte.sorgente}\n      →  {scelte.destinazione}\n")

    conn = sqlite3.connect(scelte.destinazione)
    conn.row_factory = sqlite3.Row

    dispositivi = elenca(conn)
    da_togliere = (
        [d["device_id"] for d in dispositivi]
        if scelte.elimina_tutti_i_dispositivi
        else list(scelte.elimina)
    )

    noti = {d["device_id"] for d in dispositivi}
    for sconosciuto in set(da_togliere) - noti:
        print(f"  ⚠️  «{sconosciuto}» non è nel database: lo ignoro")
    da_togliere = [d for d in da_togliere if d in noti]

    print("Dispositivi nella copia:")
    orfani: list[str] = []
    for d in dispositivi:
        segno = "✗" if d["device_id"] in da_togliere else " "
        peso = quanto_pesa(conn, d["device_id"])
        dettaglio = ", ".join(f"{n} {t}" for t, n in peso.items() if t != "devices")
        print(f"  {segno} {d['device_id']:<20} {d['name'] or '-':<18} {dettaglio}")
        if d["device_id"] in da_togliere:
            orfani += immagini_di(conn, d["device_id"])

    if not da_togliere:
        print("\nNessuna cancellazione chiesta: la copia è identica all'originale,")
        print("meno i codici di accoppiamento, che non si clonano.")
    else:
        print()
        for device_id in da_togliere:
            tolti = elimina(conn, device_id)
            print(f"  eliminato {device_id}: " + ", ".join(
                f"{n} da {t}" for t, n in tolti.items()) )

    for tabella in TABELLE_DA_SVUOTARE:
        n = conn.execute(f"DELETE FROM {tabella}").rowcount
        if n:
            print(f"  svuotata {tabella}: {n} righe")

    conn.commit()
    conn.execute("VACUUM")
    conn.close()

    if orfani:
        print(f"\n{len(orfani)} immagini non sono più nominate da nessuna riga.")
        print("Stanno in platform/immagini/ e **non le ho cancellate**: se copi")
        print("quella cartella sulla macchina nuova, queste puoi lasciarle qui.")
        for f in orfani[:10]:
            print(f"  {f}")
        if len(orfani) > 10:
            print(f"  … e altre {len(orfani) - 10}")

    print(f"\nFatto. Sulla macchina nuova il file va messo in platform/domusmind.db")
    return 0


if __name__ == "__main__":
    sys.exit(main())
