"""
La lista della spesa: la prima scrittura che il modello può fare da solo.

È una lista di stringhe, e sarebbe quasi imbarazzante dedicarle un modulo se
non fosse per il fatto che è il **caso di prova del terzo gradino** descritto in
testa a `mcp.py`. Le tre condizioni per cui uno strumento che scrive può stare
davanti al modello — resta in casa, si disfa dicendo il contrario, si vede — qui
non sono un commento: decidono quali funzioni esistono e quali no.

**Il criterio ha già detto di no una volta.** «Svuota la lista» è una frase
naturale e sarebbe stata comoda, e non c'è: cade sulla seconda condizione,
perché una lista svuotata non si ritrova dicendo il contrario. Togliere il latte
si disfa rimettendo il latte; buttare via quattordici voci non si disfa con
niente. Quindi svuotare si fa dalla pagina, con un bottone che chiede conferma,
dove c'è una persona che guarda la lista mentre decide. Se il gradino nuovo non
fosse capace di dire di no a qualcosa, non sarebbe un criterio: sarebbe un
permesso con una bella spiegazione davanti.

**Due processi, un file.** La piattaforma scrive quando qualcuno tocca la pagina
e il server MCP scrive quando qualcuno parla al robot, e sono processi diversi:
il secondo lo avvia la prima come figlio. Per questo ogni modifica è una
lettura-modifica-scrittura dentro un `flock`, e il salvataggio è un file
temporaneo rinominato sopra l'originale. Senza il lock si perde una voce ogni
tanto — quelle sovrascritte da chi ha letto un istante prima — e si perde in
silenzio, che è il modo peggiore di perdere qualcosa in una lista della spesa:
te ne accorgi davanti allo scaffale.

Il file, non il database: non c'è niente da interrogare, non c'è storia da
tenere, e un secondo scrittore su `domusmind.db` sarebbe un rischio comprato
senza niente in cambio.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
import unicodedata
from pathlib import Path
from typing import Any

RADICE = Path(__file__).resolve().parent.parent

#: Dove sta la lista. Accanto al database, che è dove una persona va a cercare
#: i dati di questa installazione.
PERCORSO = Path(os.environ.get("SPESA_FILE", "").strip() or RADICE / "spesa.json")

#: Oltre questo non si aggiunge: non è una lista della spesa, è un incidente.
#: Un modello che va in loop se ne accorge qui invece che dopo trecento voci.
MASSIMO = 200

#: Quanto può essere lunga una voce. «Latte» sono cinque caratteri; se ne
#: arrivano duecento è una frase intera finita nel posto sbagliato.
LUNGHEZZA_MASSIMA = 80


# ── confronto fra le parole della gente ────────────────────────────────────

#: Gli articoli che la gente mette davanti alla roba e che non fanno parte del
#: nome: «togli il latte» e «togli latte» sono la stessa frase.
ARTICOLI = (
    "il ", "lo ", "la ", "i ", "gli ", "le ", "l'",
    "un ", "uno ", "una ", "un'",
    "del ", "dello ", "della ", "dei ", "degli ", "delle ", "dell'",
)


def normalizza(testo: str) -> str:
    """
    La forma con cui due voci si confrontano: minuscolo, senza accenti, senza
    articolo davanti.

    Serve **solo per confrontare**, mai per mostrare: nella lista resta scritto
    quello che è stato detto. Una lista della spesa che risponde «ho tolto
    perricciata» a chi ha detto «peperonata» è una lista che non si fida di chi
    la usa.
    """
    pulito = unicodedata.normalize("NFD", testo.strip().lower())
    pulito = "".join(c for c in pulito if unicodedata.category(c) != "Mn")
    pulito = " ".join(pulito.split())
    for articolo in ARTICOLI:
        if pulito.startswith(articolo):
            return pulito[len(articolo):].strip()
    return pulito


# ── il file ────────────────────────────────────────────────────────────────

def _vuota() -> dict[str, Any]:
    return {"versione": 1, "voci": []}


def _leggi_da(percorso: Path) -> dict[str, Any]:
    try:
        dati = json.loads(percorso.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _vuota()
    if not isinstance(dati, dict) or not isinstance(dati.get("voci"), list):
        return _vuota()
    return dati


def _scrivi_su(percorso: Path, dati: dict[str, Any]) -> None:
    """
    Scrittura atomica: un temporaneo nella stessa cartella, poi `rename`.

    Nella stessa cartella perché `rename` è atomico solo dentro lo stesso
    filesystem; `/tmp` su un'altra partizione lo degraderebbe in copia, e una
    copia interrotta è esattamente il file mezzo scritto che si vuole evitare.
    """
    temporaneo = percorso.with_suffix(percorso.suffix + ".tmp")
    temporaneo.write_text(
        json.dumps(dati, ensure_ascii=False, indent=1), encoding="utf-8",
    )
    temporaneo.replace(percorso)


class _Esclusiva:
    """
    Il lock attorno a una lettura-modifica-scrittura.

    Sta su un file suo e non sulla lista, perché la lista viene **sostituita**
    da `rename` a ogni scrittura: un lock preso sul vecchio inode non direbbe
    niente a chi apre quello nuovo. Il guardiano non può essere la cosa
    guardata, se la cosa guardata viene cambiata sotto.
    """

    def __init__(self, percorso: Path) -> None:
        self.guardia = percorso.with_suffix(percorso.suffix + ".lock")

    def __enter__(self):
        self.guardia.parent.mkdir(parents=True, exist_ok=True)
        self._aperto = open(self.guardia, "a+")
        fcntl.flock(self._aperto, fcntl.LOCK_EX)
        return self

    def __exit__(self, *_) -> None:
        fcntl.flock(self._aperto, fcntl.LOCK_UN)
        self._aperto.close()


# ── quello che si può fare ─────────────────────────────────────────────────

def leggi(percorso: Path | None = None) -> list[dict[str, Any]]:
    """Le voci, nell'ordine in cui sono state aggiunte."""
    return _leggi_da(percorso or PERCORSO)["voci"]


def aggiungi(cose: list[str], percorso: Path | None = None) -> dict[str, list[str]]:
    """
    Aggiunge delle voci, saltando quelle che ci sono già.

    Restituisce cosa è stato aggiunto, cosa c'era già e cosa è stato rifiutato,
    perché chi parla ha diritto di sapere quale dei tre: «ho aggiunto il latte»
    e «il latte c'era già» sono due risposte diverse, e dirne una per l'altra è
    il modo in cui si finisce con due litri di latte.
    """
    percorso = percorso or PERCORSO
    aggiunte: list[str] = []
    gia_c_erano: list[str] = []
    rifiutate: list[str] = []

    with _Esclusiva(percorso):
        dati = _leggi_da(percorso)
        presenti = {normalizza(v["cosa"]) for v in dati["voci"]}

        for cosa in cose:
            pulita = " ".join(str(cosa).split())[:LUNGHEZZA_MASSIMA].strip()
            chiave = normalizza(pulita)
            if not chiave:
                continue
            if chiave in presenti:
                gia_c_erano.append(pulita)
                continue
            if len(dati["voci"]) >= MASSIMO:
                rifiutate.append(pulita)
                continue
            dati["voci"].append({"cosa": pulita, "quando": time.time()})
            presenti.add(chiave)
            aggiunte.append(pulita)

        if aggiunte:
            _scrivi_su(percorso, dati)

    return {"aggiunte": aggiunte, "gia_c_erano": gia_c_erano, "rifiutate": rifiutate}


def togli(cose: list[str], percorso: Path | None = None) -> dict[str, list[str]]:
    """
    Toglie delle voci per nome.

    Prima il confronto esatto, poi — e **solo se individua una voce sola** — il
    pezzo di parola: «togli il parmigiano» trova «parmigiano reggiano», ma
    «togli il latte» con in lista «latte» e «latte di mandorla» non toglie
    niente e lo dice. Indovinare fra due sarebbe comodo nove volte su dieci e
    sbagliato la decima, e la decima la scopri al supermercato.

    È la stessa disciplina di `annulla` fra le sveglie del robot, e il fatto che
    sia la stessa non è un caso: ogni volta che si cancella qualcosa chiamandolo
    per nome si incontra lo stesso bivio.
    """
    percorso = percorso or PERCORSO
    tolte: list[str] = []
    non_trovate: list[str] = []
    ambigue: list[str] = []

    with _Esclusiva(percorso):
        dati = _leggi_da(percorso)

        for cosa in cose:
            chiave = normalizza(str(cosa))
            if not chiave:
                continue

            esatte = [v for v in dati["voci"] if normalizza(v["cosa"]) == chiave]
            if esatte:
                scelta = esatte[0]
            else:
                parziali = [v for v in dati["voci"] if chiave in normalizza(v["cosa"])]
                if len(parziali) > 1:
                    ambigue.append(str(cosa))
                    continue
                if not parziali:
                    non_trovate.append(str(cosa))
                    continue
                scelta = parziali[0]

            dati["voci"].remove(scelta)
            tolte.append(scelta["cosa"])

        if tolte:
            _scrivi_su(percorso, dati)

    return {"tolte": tolte, "non_trovate": non_trovate, "ambigue": ambigue}


def svuota(percorso: Path | None = None) -> int:
    """
    Butta via tutto, e restituisce quante voci c'erano.

    **Non è esposta al modello**, di proposito: vedi la nota in testa al modulo.
    La chiama la pagina, dove c'è una persona che sta guardando la lista che sta
    per cancellare.
    """
    percorso = percorso or PERCORSO
    with _Esclusiva(percorso):
        dati = _leggi_da(percorso)
        quante = len(dati["voci"])
        if quante:
            _scrivi_su(percorso, _vuota())
    return quante


# ── come si dice a voce ────────────────────────────────────────────────────

def elenco_parlato(voci: list[dict[str, Any]] | None = None) -> str:
    """
    La lista come la direbbe una persona: «latte, pane e uova».

    La congiunzione sull'ultimo elemento non è vezzo: letta da un sintetizzatore
    vocale, una sequenza di virgole suona come un elenco che non finisce mai, e
    chi ascolta non sa quando smettere di aspettare.
    """
    voci = leggi() if voci is None else voci
    nomi = [v["cosa"] for v in voci]
    if not nomi:
        return ""
    if len(nomi) == 1:
        return nomi[0]
    return f"{', '.join(nomi[:-1])} e {nomi[-1]}"
