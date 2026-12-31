"""
L'invio degli avvisi su Telegram: il secondo canale con cui il sistema esce di casa.

Gemello di `posta.py`, e deliberatamente scritto con la stessa forma — stesse
funzioni, stessa firma di `invia`, stesso limite giornaliero. Chi ha capito uno
dei due ha capito l'altro.

**Perché qui e non nell'agente.** Telegram è un dispositivo, e come dispositivo
sa *ricevere* quello che gli si dice. Ma quando è la casa ad avvisare, in questo
sistema avvisa la piattaforma: `send_email`, `manda_riassunto`, `manda_foto`
stanno tutte in `capacita.py`, perché nessun dispositivo sa raggiungere una
persona che in quel momento non è lì. E c'è una ragione pratica che decide da
sola: **la fotografia sta sul disco della piattaforma**. Un passo consegnato
all'agente al battito porterebbe con sé una frase e niente altro, e un avviso
«c'è qualcuno in giardino» senza l'immagine è un avviso che obbliga ad alzarsi
e andare a guardare da un'altra parte.

Il prezzo è che esistono **due pezzi di codice che parlano con Telegram**: questo
e quello dentro `telegram/agente.py`. È duplicazione vera, accettata: l'agente
deve restare autonomo e di sola libreria standard, perché gira come servizio suo
e un giorno potrebbe girare su un'altra macchina. Il token invece è uno solo, già
nel `.env`, quindi non c'è un segreto in più da custodire.

**Il token non sta nel database**, per la stessa ragione della password della
posta: un file SQLite si copia, si mette in un backup, si manda a qualcuno per
farlo guardare.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import urllib.error
import urllib.request
import uuid
from typing import Any

from datetime import datetime

from . import posta, store

log = logging.getLogger("domusmind.telegramma")

VARIABILE_TOKEN = "TELEGRAM_TOKEN"

#: Gli stessi identificativi che l'agente accetta come interlocutori.
#:
#: **Una lista sola per le due direzioni**, e non è un risparmio: significa che
#: chi può comandare la casa è esattamente chi la casa avvisa. Due elenchi
#: separati vorrebbero dire poter dare le chiavi a qualcuno senza dirgli niente,
#: o raccontare a qualcuno cosa succede in giardino senza che possa farci nulla.
VARIABILE_AMMESSI = "TELEGRAM_AMMESSI"

API = "https://api.telegram.org/bot{token}/{metodo}"

TIMEOUT_S = 20

#: Come per la posta, e per la stessa ragione — con un'aggravante: un telefono
#: vibra. Alla quindicesima notifica uguale si silenzia il bot, e da quel momento
#: non arriva più nemmeno quella che contava.
MASSIMO_AL_GIORNO = 30

#: Limiti di Telegram: 4096 caratteri per un messaggio, 1024 per la didascalia
#: di una fotografia. Tagliare è meglio che veder fallire l'invio.
MASSIMO_TESTO = 4000
MASSIMO_DIDASCALIA = 1000


def destinatari() -> list[str]:
    return [
        pezzo.strip()
        for pezzo in os.environ.get(VARIABILE_AMMESSI, "").split(",")
        if pezzo.strip()
    ]


def configurata() -> tuple[bool, str]:
    """Se si può mandare su Telegram, e altrimenti perché no."""
    if not os.environ.get(VARIABILE_TOKEN):
        return False, f"manca {VARIABILE_TOKEN} nel file .env"
    if not destinatari():
        return False, f"manca {VARIABILE_AMMESSI} nel file .env"
    return True, "pronta"


def _chiama(metodo: str, campi: dict[str, Any],
            foto: tuple[str, bytes] | None = None) -> None:
    """
    Una chiamata all'API, in multipart quando c'è un allegato.

    L'indirizzo contiene il token, quindi **non finisce mai nel registro**: un
    log si guarda sullo schermo, si mette in un file, si manda dentro uno
    screenshot per chiedere aiuto. In caso di errore si registra il metodo e il
    motivo, mai l'URL.
    """
    url = API.format(token=os.environ[VARIABILE_TOKEN], metodo=metodo)

    if foto is None:
        corpo = json.dumps(campi).encode("utf-8")
        intestazioni = {"Content-Type": "application/json"}
    else:
        nome_file, byte = foto
        confine = f"----domusmind{uuid.uuid4().hex}"
        pezzi: list[bytes] = []
        for chiave, valore in campi.items():
            pezzi.append(
                f"--{confine}\r\n"
                f'Content-Disposition: form-data; name="{chiave}"\r\n\r\n'
                f"{valore}\r\n".encode("utf-8")
            )
        tipo = mimetypes.guess_type(nome_file)[0] or "application/octet-stream"
        pezzi.append(
            f"--{confine}\r\n"
            f'Content-Disposition: form-data; name="photo"; filename="{nome_file}"\r\n'
            f"Content-Type: {tipo}\r\n\r\n".encode("utf-8")
        )
        pezzi.append(byte)
        pezzi.append(f"\r\n--{confine}--\r\n".encode("utf-8"))
        corpo = b"".join(pezzi)
        intestazioni = {"Content-Type": f"multipart/form-data; boundary={confine}"}

    richiesta = urllib.request.Request(url, data=corpo, headers=intestazioni)
    with urllib.request.urlopen(richiesta, timeout=TIMEOUT_S) as risposta:
        esito = json.loads(risposta.read().decode("utf-8"))
    if not esito.get("ok"):
        raise RuntimeError(f"{metodo}: {esito.get('description', 'rifiutato')}")


def _prima_sul_disco(immagine) -> tuple[str, bytes, str] | None:
    """
    La prima fotografia che esiste davvero: nome, byte e **da chi viene**.

    Accetta una sola immagine o un elenco, come `posta._allega`, e per lo stesso
    motivo: «l'ultima foto scattata durante questo piano» è la forma storica.
    Qui però **se ne manda una sola** — un avviso sul telefono è una cosa che si
    guarda in due secondi, e sei fotografie in fila lo trasformano in una cosa da
    guardare dopo, cioè mai.

    La provenienza torna a parte perché qui **il nome del file non si vede**.
    Nella posta è lì che una mail di fretta dice quale telecamera ha guardato
    (`posta._nome_parlante`); Telegram disegna la fotografia e il nome lo butta
    via. Senza questa riga due telecamere mandano lo stesso avviso e tocca
    indovinare se guardare verso il prato o verso la terrazza.
    """
    if immagine is None:
        return None
    if isinstance(immagine, dict):
        immagine = [immagine]

    nomi = {d["device_id"]: d["name"] for d in store.elenco_dispositivi()}
    for una in immagine:
        percorso = store.CARTELLA_IMMAGINI / una["file"]
        if not percorso.exists():
            log.warning("Immagine %s non è più sul disco: non allegata",
                        una.get("file"))
            continue
        da = nomi.get(una.get("device_id", ""), una.get("device_id", "")) or "ignoto"
        quando = ""
        if una.get("at"):
            try:
                quando = (datetime.fromisoformat(una["at"]).astimezone()
                          .strftime(", %H:%M"))
            except ValueError:
                quando = ""
        return (
            posta._nome_parlante(una, nomi),
            percorso.read_bytes(),
            f"{da}{quando}",
        )
    return None


def invia(testo: str, immagine: dict[str, Any] | list[dict[str, Any]] | None
          ) -> tuple[bool, str]:
    """
    Manda un avviso su Telegram, con la fotografia se c'è.

    Vale parola per parola quello che vale per la posta: il testo dice **guarda
    questa foto**, mai cosa ci sarebbe dentro. Questo non è un rilevatore di
    cadute (§9), e chi legge deve guardare e decidere.

    **Un destinatario irraggiungibile non ferma gli altri.** Chi ha bloccato il
    bot, o ha cancellato la conversazione, fa fallire la sua chiamata e basta:
    fermarsi lì vorrebbe dire che la persona che per prima ha smesso di usare
    Telegram zittisce gli avvisi di tutti gli altri.
    """
    pronta, motivo = configurata()
    if not pronta:
        return False, f"Telegram non configurato: {motivo}"

    if store.eventi_oggi("telegram_inviato") >= MASSIMO_AL_GIORNO:
        log.warning("Limite giornaliero di avvisi Telegram raggiunto: non inviato")
        return False, f"limite di {MASSIMO_AL_GIORNO} avvisi al giorno raggiunto"

    trovata = _prima_sul_disco(immagine)
    foto = trovata[:2] if trovata else None
    didascalia = f"{testo}\n\n— {trovata[2]}"[:MASSIMO_DIDASCALIA] if trovata else ""

    chi = destinatari()
    arrivati, falliti = 0, []

    for chat in chi:
        try:
            if foto is None:
                _chiama("sendMessage",
                        {"chat_id": chat, "text": testo[:MASSIMO_TESTO]})
            else:
                _chiama("sendPhoto",
                        {"chat_id": chat, "caption": didascalia},
                        foto=foto)
            arrivati += 1
        except (urllib.error.URLError, OSError, ValueError, RuntimeError) as errore:
            log.error("Avviso Telegram non consegnato a una chat: %s", errore)
            falliti.append(str(errore))

    if not arrivati:
        return False, f"invio fallito: {falliti[0] if falliti else 'nessun destinatario'}"

    dettaglio = f"avviso Telegram a {arrivati} di {len(chi)} destinatari"
    dettaglio += " con la fotografia" if foto else " senza fotografia"
    log.info("Avviso Telegram consegnato a %d destinatari, %s foto",
             arrivati, "con" if foto else "senza")
    return True, dettaglio
