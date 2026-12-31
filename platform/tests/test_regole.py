"""
Le fasce orarie, e in particolare quella che scavalca la mezzanotte.

È l'unica parte dello scenario notturno che non si può collaudare aspettando:
se «23:00–06:00» fosse letta male, il sistema resterebbe muto tutta la notte e
nessuno se ne accorgerebbe fino alla mattina dopo.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import regole


def alle(ora: str) -> datetime:
    return datetime.fromisoformat(f"2026-08-15T{ora}:00").astimezone()


NOTTE = {"ora_da": "23:00", "ora_a": "06:00"}
GIORNO = {"ora_da": "09:00", "ora_a": "18:00"}
SEMPRE = {"ora_da": None, "ora_a": None}


def test_una_fascia_che_scavalca_la_mezzanotte():
    """Prima e dopo le ventiquattro sono la stessa notte."""
    assert regole._dentro_la_fascia(NOTTE, alle("23:30"))
    assert regole._dentro_la_fascia(NOTTE, alle("03:00"))
    assert regole._dentro_la_fascia(NOTTE, alle("05:59"))
    assert regole._dentro_la_fascia(NOTTE, alle("23:00"))   # estremo incluso
    assert regole._dentro_la_fascia(NOTTE, alle("06:00"))   # estremo incluso


def test_fuori_dalla_fascia_notturna():
    for ora in ("06:01", "12:00", "18:00", "22:59"):
        assert not regole._dentro_la_fascia(NOTTE, alle(ora)), ora


def test_una_fascia_normale_resta_normale():
    assert regole._dentro_la_fascia(GIORNO, alle("12:00"))
    assert not regole._dentro_la_fascia(GIORNO, alle("03:00"))
    assert not regole._dentro_la_fascia(GIORNO, alle("20:00"))


def test_senza_fascia_vale_sempre():
    for ora in ("00:00", "12:00", "23:59"):
        assert regole._dentro_la_fascia(SEMPRE, alle(ora))
    # Un solo estremo non basta a definire una fascia: vale sempre.
    assert regole._dentro_la_fascia({"ora_da": "23:00", "ora_a": None}, alle("12:00"))


def test_la_pausa_impedisce_le_raffiche():
    """
    Chi resta davanti alla telecamera non deve far fare la spola al robot.
    """
    adesso = alle("23:30")
    appena_scattata = {"pausa_minuti": 15, "ultimo_scatto": alle("23:20").isoformat()}
    vecchia = {"pausa_minuti": 15, "ultimo_scatto": alle("23:00").isoformat()}
    mai = {"pausa_minuti": 15, "ultimo_scatto": None}

    assert regole._in_pausa(appena_scattata, adesso)
    assert not regole._in_pausa(vecchia, adesso)
    assert not regole._in_pausa(mai, adesso)


def test_niente_catene():
    """
    Ciò che nasce da una regola non ne fa scattare un'altra.

    Senza questo divieto «arriva un'immagine → scatta una foto» riempirebbe una
    casa di fotografie a ciclo continuo.
    """
    assert regole.valuta("immagine", "un-dispositivo", da_una_regola=True) == []
