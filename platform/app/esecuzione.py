"""
I piani in corso: quali passi restano, chi li sta eseguendo, cosa hanno prodotto.

Stava dentro `main.py` finché lo toccava solo chi rispondeva al robot. Con i
passi della piattaforma non è più così: quando arriva una fotografia, il piano
deve poterla ricordare, perché un `send_email` più avanti sappia quale allegare.
Due moduli che hanno bisogno della stessa cosa vogliono dire che quella cosa ha
un posto suo.

**In memoria e basta.** Un piano a metà è una faccenda di questi minuti: se la
piattaforma si riavvia, i dispositivi si rifanno vivi al battito successivo e si
riparte pulito. Riprendere a metà un piano dopo un riavvio vorrebbe dire far
muovere un robot per una decisione presa prima che la corrente saltasse.
"""

from __future__ import annotations

import threading
import time
from typing import Any

# Un piano di tre tappe può metterci più di tre minuti solo a camminare, quindi
# non può scadere insieme alla conversazione (che dura 180 s). Dieci minuti
# coprono qualunque piano ragionevole e liberano comunque le sessioni appese.
DURATA_PIANO_S = 600.0

_piani: dict[str, tuple[float, dict[str, Any]]] = {}
_blocco = threading.Lock()


def piano(session_id: str) -> dict[str, Any] | None:
    with _blocco:
        quando, corrente = _piani.get(session_id, (0.0, None))
        if corrente is None or time.monotonic() - quando > DURATA_PIANO_S:
            return None
        return corrente


def salva(session_id: str, corrente: dict[str, Any] | None) -> None:
    """
    Il piano si dimentica **solo quando glielo si dice**, non quando finiscono i
    passi da consegnare.

    Buttarlo via appena consegnato l'ultimo passo sembrava naturale e invece
    perdeva la cosa più importante: l'esito dell'ultimo passo arrivava e non
    trovava più nessuno ad aspettarlo. Un compito programmato restava così per
    sempre "consegnato" e, alla scadenza del riarmo, ripartiva — un promemoria
    che si ripete da solo.
    """
    with _blocco:
        if corrente is None:
            _piani.pop(session_id, None)
        else:
            _piani[session_id] = (time.monotonic(), corrente)


def scorri_il_controllo(
    passi: list[dict[str, Any]],
    verdetto: str | None,
) -> None:
    """
    Consuma i passi di controllo in testa alla coda, lasciandoci sopra il primo
    passo vero — o svuotandola.

    **Tre operazioni, e tutte tolgono roba dalla testa.** È la proprietà che
    rende sicuro tutto il disegno: la ramificazione non è mai un salto, è
    sempre uno scarto in avanti, quindi l'esecutore resta la coda che era prima
    che i piani imparassero a decidere.

    * `_sempre` non fa niente qui: è un contrassegno, e chi ricarica la coda lo
      guarda altrove.
    * `_ramo` scarta il proprio corpo se il verdetto non è il suo.
    * `_salta` scarta sempre, ed è la chiusura di un ramo preso: i fratelli che
      seguono non si guardano più.
    * `_ricomincia` scarta quel che resta del giro.
    """
    while passi:
        nome = passi[0]["name"]
        argomenti = passi[0].get("arguments", {})

        if nome == "_sempre":
            passi.pop(0)
        elif nome == "_ramo":
            passi.pop(0)
            if verdetto != argomenti.get("verdetto"):
                del passi[:argomenti.get("salta", 0)]
        elif nome == "_salta":
            passi.pop(0)
            del passi[:argomenti.get("quanti", 0)]
        elif nome == "_ricomincia":
            passi.clear()
        else:
            return


def si_ripete(tutti: list[dict[str, Any]]) -> bool:
    """Se questo piano, finito, ricomincia. Lo dice il primo passo."""
    return bool(tutti) and tutti[0]["name"] == "_sempre"


def in_corso() -> list[dict[str, Any]]:
    """
    I piani che stanno girando adesso, con la sessione che li tiene.

    Serve all'amministrazione: **un piano che si ripete deve essere visibile
    mentre gira**, o si finisce con un robot che fa il suo giro e una pagina che
    non lo dice. Le sessioni scadute non compaiono.
    """
    adesso = time.monotonic()
    with _blocco:
        return [
            {"session_id": chiave, **corrente,
             "da_secondi": round(adesso - quando),
             "si_ripete": si_ripete(corrente.get("tutti") or [])}
            for chiave, (quando, corrente) in _piani.items()
            if corrente is not None and adesso - quando <= DURATA_PIANO_S
        ]


def ferma(session_id: str) -> dict[str, Any] | None:
    """
    Ferma un piano in corso, e **restituisce quello che ha tolto** — `None` se
    non c'era niente da fermare. Il valore resta vero/falso per chi lo usa come
    tale, ma chi deve chiudere le righe che quel piano stava servendo (il
    comando chiesto da un cliente, il compito programmato) ha bisogno di sapere
    quali erano: senza, restavano aperte per sempre e nel cruscotto quel piano
    risultava «in corso» anche a robot fermo.

    **È l'interruttore senza il quale `sempre:` non si può usare.** Un piano che
    si ricarica da sé gira finché qualcuno non lo ferma, e «qualcuno» deve poter
    essere una persona in casa, non solo un riavvio della piattaforma.

    Fermarlo qui basta: l'esecutore non spinge niente: consegna il passo
    successivo **quando arriva l'esito** del precedente, e a quel punto non
    trova più nessun piano ad aspettarlo. Il passo già in mano al robot finisce
    — non lo si interrompe a metà, che per un robot che sta camminando sarebbe
    peggio — e dopo quello non ne arrivano altri.

    **Quello che esce di qui è il piano, non la coppia che sta nel registro.**
    `_piani` tiene `(quando, piano)` perché la scadenza serve a chi fa pulizia,
    ma a chi ferma non serve e non deve arrivare. Il 30 ottobre 2026 questa
    riga restituiva la coppia intera: `segna_interrotto` ci chiamava sopra
    `.get`, e tutte e tre le strade d'arresto — il pulsante di O.C.I.O., la
    pagina d'amministrazione e il «ferma» a voce — rispondevano 500. Il piano
    si fermava lo stesso, perché la riga sopra l'aveva già tolto, ma il comando
    restava aperto e chi aveva premuto vedeva un errore: fermare un robot e non
    sapere se si è fermato è, dal lato di chi guarda, come non averlo fermato.
    """
    with _blocco:
        tolto = _piani.pop(session_id, None)
    return tolto[1] if tolto is not None else None


def nato_da_una_regola(action_id: str | None) -> bool:
    """
    Se l'azione appartiene a un piano lanciato da una regola.

    Serve al divieto di catena: una fotografia scattata perché una regola l'ha
    ordinata non deve poter far scattare un'altra regola.
    """
    if not action_id:
        return False
    with _blocco:
        return any(
            corrente.get("in_corso") == action_id and corrente.get("regola") is not None
            for _, corrente in _piani.values()
        )


def ricorda_risposta(action_id: str | None, risposta: str) -> None:
    """
    Lega a un piano la risposta che una persona ha appena dato.

    Stessa forma di `ricorda_immagine` e stessa deliberata pochezza:
    **l'ultima risposta, e basta**. Serve perché un passo successivo — oggi un
    `send_email`, domani una tappa di visita — possa sapere cosa è stato detto.

    Il caso generale sono i piani con delle variabili, dove ogni passo può
    riferirsi al risultato di uno qualunque dei precedenti. È un'altra cosa, e
    arriverà quando ci sarà un piano vero che la chiede.
    """
    if not action_id:
        return
    with _blocco:
        for chiave, (quando, corrente) in _piani.items():
            if corrente.get("in_corso") == action_id:
                corrente["ultima_risposta"] = risposta
                _piani[chiave] = (quando, corrente)
                return


def ricorda_immagine(device_id: str, action_id: str | None, id_immagine: int) -> None:
    """
    Lega una fotografia appena arrivata al piano che l'ha fatta scattare.

    È il minimo indispensabile perché un passo possa usare il risultato di un
    altro, e resta volutamente minimo: **l'ultima immagine, e basta**. Il caso
    generale sono i piani con delle variabili, che è un'altra cosa e arriverà
    quando servirà davvero.
    """
    if not action_id:
        return
    with _blocco:
        for chiave, (quando, corrente) in _piani.items():
            if corrente.get("in_corso") == action_id:
                corrente["ultima_immagine"] = id_immagine
                _piani[chiave] = (quando, corrente)
                return
