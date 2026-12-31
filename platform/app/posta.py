"""
L'invio della posta: il primo canale con cui questo sistema esce di casa.

Fino a qui tutto restava sulla rete locale — modello, immagini, conoscenza. Un
avviso via email rompe quella proprietà di proposito e per una buona ragione:
serve a raggiungere una persona che in quel momento non è lì. Ma va detto,
non subito: le specifiche (§9) sono state riscritte, non aggirate.

**La password non sta nel database.** Un file SQLite si copia, si mette in un
backup, si manda a qualcuno per farlo guardare. La password della posta si legge
da una variabile d'ambiente all'avvio e non viene scritta da nessuna parte.
"""

from __future__ import annotations

import logging
import re
import os
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from . import store

log = logging.getLogger("domusmind.posta")

# Le credenziali stanno nell'ambiente, cioè nel `.env` fuori dal codice. Il
# database conserva solo **a chi** mandare: quello si cambia spesso e non è un
# segreto, mentre una password in un file SQLite è una password che viaggia.
VARIABILE_UTENTE = "GMAIL_ADDRESS"
VARIABILE_PASSWORD = "GMAIL_APP_PASSWORD"

# Gmail su SMTP diretto, con una password per app. Restano sovrascrivibili
# dalle impostazioni per il giorno che si cambierà fornitore.
SERVER_PREDEFINITO = "smtp.gmail.com"
PORTA_PREDEFINITA = "587"

# Un avviso che si ripete è peggio di un avviso che manca: alla terza email
# uguale nessuno guarda più la quarta. Il limite vale per l'intero sistema, non
# per singola regola: chi riceve non sa da quale regola sia partito, sa solo
# quante ne trova nella casella.
MASSIMO_AL_GIORNO = 20


def utente() -> str:
    return os.environ.get(VARIABILE_UTENTE, "")


def configurata() -> tuple[bool, str]:
    """Se si può mandare posta, e altrimenti perché no."""
    if not utente():
        return False, f"manca {VARIABILE_UTENTE} nel file .env"
    if not os.environ.get(VARIABILE_PASSWORD):
        return False, f"manca {VARIABILE_PASSWORD} nel file .env"
    if not store.impostazione("smtp_destinatari"):
        return False, "manca il destinatario nelle impostazioni"
    return True, "pronta"


def _nome_parlante(immagine: dict[str, Any], nomi: dict[str, str]) -> str:
    """
    Il nome del file dice **da chi** e **quando**.

    Non è una rifinitura: è il posto in cui chi apre una mail di fretta legge la
    provenienza. Una fotografia allegata a un messaggio sulla notte appena
    passata si guarda dando per scontato che sia di stanotte, e se è di tre
    giorni fa nessuna didascalia sotto lo impedirà — il nome del file lo si vede
    prima di aprirla.
    """
    da = nomi.get(immagine.get("device_id", ""), immagine.get("device_id", "ignoto"))
    quando = ""
    if immagine.get("at"):
        try:
            quando = (datetime.fromisoformat(immagine["at"]).astimezone()
                      .strftime("_%d-%m_%H-%M"))
        except ValueError:
            quando = ""
    pulito = re.sub(r"[^a-zA-Z0-9]+", "-", da).strip("-").lower() or "dispositivo"
    return f"{pulito}{quando}.jpg"


def _allega(messaggio: EmailMessage, immagini) -> int:
    """
    Attacca le immagini che esistono davvero sul disco. Quante ne ha attaccate.

    Accetta una sola immagine o un elenco: la prima forma è quella storica —
    «l'ultima foto scattata durante questo piano» — la seconda serve a un
    messaggio che raccoglie quello che hanno visto più dispositivi.
    """
    if immagini is None:
        return 0
    if isinstance(immagini, dict):
        immagini = [immagini]

    nomi = {d["device_id"]: d["name"] for d in store.elenco_dispositivi()}
    quante = 0
    for immagine in immagini:
        percorso = store.CARTELLA_IMMAGINI / immagine["file"]
        if not percorso.exists():
            log.warning("Immagine %s non è più sul disco: non allegata",
                        immagine.get("file"))
            continue
        messaggio.add_attachment(
            percorso.read_bytes(),
            maintype="image",
            subtype="jpeg",
            filename=_nome_parlante(immagine, nomi),
        )
        quante += 1
    return quante


def invia(testo: str, immagine: dict[str, Any] | list[dict[str, Any]] | None) -> tuple[bool, str]:
    """
    Manda un avviso, con la fotografia allegata se c'è.

    Il testo dice **guarda questa foto**, mai cosa ci sarebbe dentro. Le
    specifiche dichiarano che questo non è un rilevatore di cadute (§9), e la
    parola scelta qui è il posto in cui quella promessa si mantiene o si
    tradisce: chi legge deve guardare e decidere, non ricevere una diagnosi da
    un sistema che non è in grado di farla.
    """
    pronta, motivo = configurata()
    if not pronta:
        return False, f"posta non configurata: {motivo}"

    if store.email_inviate_oggi() >= MASSIMO_AL_GIORNO:
        log.warning("Limite giornaliero di email raggiunto: avviso non inviato")
        return False, f"limite di {MASSIMO_AL_GIORNO} email al giorno raggiunto"

    server = store.impostazione("smtp_server") or SERVER_PREDEFINITO
    porta = int(store.impostazione("smtp_porta") or PORTA_PREDEFINITA)
    mittente = utente()
    destinatari = [
        d.strip() for d in (store.impostazione("smtp_destinatari") or "").split(",")
        if d.strip()
    ]

    messaggio = EmailMessage()
    messaggio["From"] = mittente
    messaggio["To"] = ", ".join(destinatari)
    messaggio["Subject"] = "DomusMind — c'è qualcosa da guardare"
    messaggio.set_content(testo)

    allegata = _allega(messaggio, immagine)

    try:
        with smtplib.SMTP(server, porta, timeout=20) as connessione:
            connessione.starttls(context=ssl.create_default_context())
            connessione.login(mittente, os.environ[VARIABILE_PASSWORD])
            connessione.send_message(messaggio)
    except Exception as errore:
        log.error("Invio email fallito: %s", errore)
        return False, f"invio fallito: {errore}"

    store.registra_email(destinatari, bool(allegata))
    log.info("Email inviata a %s con %d foto", destinatari, allegata)
    return True, f"email inviata a {len(destinatari)} destinatari" + (
        f" con {allegata} fotografie" if allegata > 1 else
        " con la fotografia" if allegata else " senza fotografia"
    )
