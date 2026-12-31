"""
Le regole: cosa succede quando succede qualcosa.

È il terzo oggetto del sistema. C'erano il **piano** (cosa fare) e il **compito**
(quando farlo); mancava il *su cosa*. Una regola si legge come una frase sola:

    quando la telecamera segnala «person_detected», fra le 23 e le 6,
    esegui il piano «Vai a guardare» sul robot

Non c'è nessuna condizione dentro, e nessuna domanda: chi vuole comportamenti
articolati scrive più regole. Sono indipendenti per scelta, perché un sistema
che muove cose in casa di qualcuno deve poter essere letto una riga alla volta.

**Nessuna catena.** Ciò che nasce da una regola non fa scattare regole: la
fotografia scattata da un piano lanciato da una regola non è un innesco. Senza
questo divieto basterebbe «arriva un'immagine → scatta una foto» per riempire
una casa di fotografie a ciclo continuo. La pausa minima per regola è la seconda
rete, sotto la prima.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from . import store

log = logging.getLogger("domusmind.regole")


def _dentro_la_fascia(regola: dict[str, Any], adesso: datetime) -> bool:
    """
    Vero se adesso rientra nell'orario della regola.

    Gestisce le fasce che **scavalcano la mezzanotte**, che sono poi le uniche
    interessanti: «di notte» si scrive 23:00–06:00, e un confronto ingenuo la
    considererebbe sempre falsa.
    """
    da, a = regola.get("ora_da"), regola.get("ora_a")
    if not da or not a:
        return True

    ora = adesso.strftime("%H:%M")
    if da <= a:
        return da <= ora <= a
    return ora >= da or ora <= a


def _in_pausa(regola: dict[str, Any], adesso: datetime) -> bool:
    if not regola.get("ultimo_scatto"):
        return False
    try:
        ultimo = datetime.fromisoformat(regola["ultimo_scatto"]).astimezone()
    except ValueError:
        return False
    return adesso - ultimo < timedelta(minutes=regola.get("pausa_minuti") or 0)


def _applicabile(
    regola: dict[str, Any],
    tipo: str,
    device_id: str,
    evento: str | None,
    adesso: datetime,
) -> bool:
    if not regola["attiva"] or regola["tipo"] != tipo:
        return False
    if regola["da_device"] and regola["da_device"] != device_id:
        return False
    if tipo == "evento" and regola["evento"] != evento:
        return False
    if not _dentro_la_fascia(regola, adesso):
        return False
    if _in_pausa(regola, adesso):
        log.info("regola %s «%s» in pausa", regola["id"], regola["nome"])
        return False
    return True


def valuta(
    tipo: str,
    device_id: str,
    evento: str | None = None,
    da_una_regola: bool = False,
) -> list[int]:
    """
    Guarda se qualche regola scatta, e in caso mette il suo piano in coda.

    Non esegue niente di suo: accoda, e il dispositivo se lo prende al battito
    successivo. È lo stesso meccanismo del pulsante «Esegui ora», che era già
    lì — una regola non fa altro che premerlo da sola.
    """
    if da_una_regola:
        # Ciò che una regola ha prodotto non ne innesca un'altra. È il divieto
        # che rende impossibile qualunque anello, senza dover contare i passaggi.
        return []

    adesso = datetime.now().astimezone()
    scattate = []

    for regola in store.regole():
        if not _applicabile(regola, tipo, device_id, evento, adesso):
            continue

        store.accoda_subito(regola["su_device"], regola["plan_id"], regola["id"])
        store.segna_scatto(regola["id"], adesso.isoformat())
        store.registra_evento(device_id, "regola_scattata", {
            "regola": regola["nome"],
            "piano": regola["piano_nome"],
            "su": regola["su_device"],
        })
        log.info(
            "Regola %s «%s» scattata: «%s» su %s",
            regola["id"], regola["nome"], regola["piano_nome"], regola["su_device"],
        )
        scattate.append(regola["id"])

    return scattate
