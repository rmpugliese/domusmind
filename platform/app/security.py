"""
Autenticazione dei dispositivi.

Una API key nell'header `Authorization: Bearer`. Il dispositivo la riceve
all'accoppiamento e la usa per tutto il resto. Ogni chiamata autenticata
aggiorna anche `last_seen_ip`: la rubrica di §5.1 si mantiene da sola.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, Header, HTTPException, Request, status

from . import store


def dispositivo_autenticato(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Manca l'header Authorization: Bearer <api_key>",
        )

    api_key = authorization.split(" ", 1)[1].strip()
    device = store.dispositivo_per_api_key(api_key)

    if device is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key non valida: il dispositivo deve riaccoppiarsi",
        )

    store.segna_visto(device["device_id"], request.client.host if request.client else None)
    return device


DispositivoAutenticato = Depends(dispositivo_autenticato)


def cliente_autenticato(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """
    Chi legge dall'esterno: un'applicazione cliente, non un dispositivo.

    **Tre credenziali diverse per tre cose diverse.** La chiave di un
    dispositivo serve a scrivere ciò che quel dispositivo ha visto; il cookie
    dell'amministrazione serve a una persona seduta davanti a uno schermo
    tecnico; questa serve a un programma che legge. Tenerle separate costa una
    funzione e permette di revocare O.C.I.O. senza far riaccoppiare un robot —
    che è il motivo per cui esiste.

    Non chiama `segna_visto`: quella aggiorna `last_seen_ip` di un
    **dispositivo**, e un cliente che legge non è un dispositivo che vive. Far
    risultare visto un robot perché qualcuno guarda il cruscotto sarebbe la
    bugia più facile da introdurre qui.
    """
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Manca l'header Authorization: Bearer <chiave cliente>",
        )

    cliente = store.cliente_per_api_key(authorization.split(" ", 1)[1].strip())
    if cliente is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Chiave cliente non valida o revocata",
        )
    return cliente


ClienteAutenticato = Depends(cliente_autenticato)
