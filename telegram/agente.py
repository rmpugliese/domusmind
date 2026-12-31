#!/usr/bin/env python3
"""
DomusMind — agente Telegram: un orecchio e una bocca in più per la casa.

**Questo non è un telecomando.** La tentazione, scrivendolo, è fare un bot con
un menù di comandi — `/accendi`, `/spegni`, `/spesa` — che chiama le API della
piattaforma. Funziona, e costruisce **un secondo cervello**: un vocabolario da
mantenere accanto a quello che il robot già capisce, e due posti dove aggiungere
ogni cosa nuova.

Quello che fa invece è più semplice e più potente: quello che scrivi finisce su
`/api/v1/interact` come `utterance`, **identico a una frase sentita dal robot**.
Alla porta del cervello non importa se quelle parole vengono da un microfono o
da una tastiera. Rispondono gli stessi strumenti, le stesse bande, gli stessi
piani. Il giorno che aggiungi uno strumento MCP funziona anche di qui, senza
toccare questo file.

**Due cappelli, un processo.** Verso Telegram questo programma è un client che
fa polling; verso DomusMind è un **dispositivo** che si accoppia, dichiara un
manifest e batte. È la stessa forma di `ezviz/agente.py`, che è client del
cloud EZVIZ e dispositivo verso la piattaforma.

**Nessuna porta aperta.** Si usa il *long polling* (`getUpdates`), mai i
webhook: è il NUC che chiama Telegram e chiede «novità?». Un webhook
richiederebbe un indirizzo pubblico, un certificato e una porta in ascolto
dentro casa — cioè esattamente le tre cose che questo progetto non ha mai
voluto. Così il bot è **più chiuso di una pagina web**, non meno.

**La lista bianca è l'unica cosa che deve essere giusta al primo colpo.** Per
parlare al robot bisogna essere fisicamente in casa; per scrivere al bot basta
essere su Telegram. Chi non è nella lista viene ignorato **in silenzio**: anche
un «non sei autorizzato» è un'informazione, e dice a uno sconosciuto che ha
trovato qualcosa di vivo.

Avvio:
    python3 telegram/agente.py --endpoint http://192.168.1.33:8000 \
                               --codice-accoppiamento 123456
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

RADICE = Path(__file__).resolve().parent.parent
CARTELLA = Path(__file__).resolve().parent

log = logging.getLogger("domusmind.telegram")


# ── i segreti ──────────────────────────────────────────────────────────────

def carica_env() -> None:
    """
    Il `.env` del progetto, letto qui e non ereditato da nessuno.

    Stessa scelta di `tools/mcp_comune.py`: un servizio che dipende
    dall'ambiente di chi l'ha lanciato funziona a mano e fallisce sotto
    systemd, che parte con un ambiente quasi vuoto.
    """
    for percorso in (RADICE / ".env", RADICE / "platform" / ".env"):
        if not percorso.exists():
            continue
        for riga in percorso.read_text(encoding="utf-8").splitlines():
            riga = riga.strip()
            if not riga or riga.startswith("#") or "=" not in riga:
                continue
            chiave, valore = riga.split("=", 1)
            chiave = chiave.strip()
            if chiave and chiave not in os.environ:
                os.environ[chiave] = valore.strip().strip("'\"")


def testo(nome: str, predefinito: str = "") -> str:
    return os.environ.get(nome, predefinito).strip()


# ── tempi ──────────────────────────────────────────────────────────────────

#: Quanto Telegram tiene aperta la richiesta se non c'è niente da dire.
#: Venticinque secondi: lungo abbastanza da non fare un giro al secondo a
#: vuoto, corto abbastanza da stare sotto qualunque timeout di mezzo.
ATTESA_LUNGA_S = 25

#: Il timeout della richiesta HTTP deve essere **più lungo** dell'attesa che
#: abbiamo chiesto noi, se no interrompiamo sempre la nostra stessa attesa.
TIMEOUT_TELEGRAM_S = ATTESA_LUNGA_S + 10

#: Verso la piattaforma. Il modello può metterci qualche secondo, e una
#: risposta tagliata a metà è peggio di una lenta.
TIMEOUT_PIATTAFORMA_S = 60

#: Come il robot: venti secondi. È anche il ritardo massimo con cui arriva una
#: notifica spinta da una regola, ed è un compromesso accettabile per un
#: messaggio che dice «ho visto qualcuno in giardino».
BATTITO_S = 20


# ── verso DomusMind: qui siamo un dispositivo ──────────────────────────────

def chiama(endpoint: str, percorso: str, corpo: dict[str, Any] | None = None,
           chiave: str | None = None, metodo: str = "POST",
           timeout: float = TIMEOUT_PIATTAFORMA_S) -> dict[str, Any]:
    richiesta = urllib.request.Request(
        f"{endpoint.rstrip('/')}{percorso}",
        data=json.dumps(corpo).encode() if corpo is not None else None,
        headers={"Content-Type": "application/json"},
        method=metodo,
    )
    if chiave:
        richiesta.add_header("Authorization", f"Bearer {chiave}")
    with urllib.request.urlopen(richiesta, timeout=timeout) as risposta:
        grezzo = risposta.read()
    return json.loads(grezzo) if grezzo else {}


def manifest() -> dict[str, Any]:
    """
    Cosa questo dispositivo dichiara di saper fare.

    **Una capacità sola, e non è quella che sembra.** Rispondere a un messaggio
    non ha bisogno di `say`: la risposta a `/interact` contiene già il campo
    `say`, e l'agente lo rimanda in chat. `say` sta qui per **l'altra
    direzione**: perché una regola — «quando la telecamera del prato vede
    qualcuno» — possa consegnare un messaggio a questo dispositivo attraverso
    il battito, e farlo arrivare sul telefono di chi non è in casa.

    Niente `location`: una chat non sta in nessuna stanza. Dichiararne una
    inventata metterebbe nel contesto del modello un posto dove nessuno può
    andare.
    """
    return {
        "capabilities": [
            {
                "name": "say",
                "description": "Manda un messaggio di testo alla chat Telegram di "
                               "casa. Serve per avvisare chi non è in casa: arriva "
                               "sul telefono anche quando nessuno è davanti al robot.",
                "category": "voice",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Il messaggio da mandare"},
                    },
                    "required": ["text"],
                },
            },
        ],
        "context": {"locations": [], "aliases": {}, "media": [], "apps": []},
        "state": [
            {
                "name": "in_ascolto",
                "description": "Se il bot sta ricevendo messaggi da Telegram.",
            },
        ],
        "events": [],
    }


def accoppia(endpoint: str, device_id: str, nome: str, codice: str) -> str:
    risposta = chiama(endpoint, "/api/v1/devices/pair", {
        "device_id": device_id,
        "kind": "chat.telegram",
        "name": nome,
        "pairing_code": codice,
    })
    return risposta["api_key"]


def chiave_salvata() -> str | None:
    """
    La chiave del dispositivo, conservata accanto all'agente.

    **Un file e non il `.env`**: il `.env` lo scrive una persona, questo lo
    scrive il programma, e mescolare le due cose finisce con qualcuno che
    sovrascrive a mano una riga che non aveva scritto lui.
    """
    percorso = CARTELLA / "chiave.json"
    if not percorso.exists():
        return None
    try:
        return json.loads(percorso.read_text()).get("api_key") or None
    except (json.JSONDecodeError, OSError):
        return None


def salva_chiave(chiave: str) -> None:
    percorso = CARTELLA / "chiave.json"
    percorso.write_text(json.dumps({"api_key": chiave}, indent=1))
    # Una credenziale non si lascia leggibile a tutta la macchina.
    os.chmod(percorso, 0o600)


# ── verso Telegram: qui siamo un client ────────────────────────────────────

class Telegram:
    """Il minimo indispensabile dell'API di Telegram, senza librerie."""

    def __init__(self, token: str) -> None:
        self._base = f"https://api.telegram.org/bot{token}"
        # L'identificativo del primo aggiornamento non ancora visto. **Senza
        # questo si rilegge in eterno lo stesso messaggio**: Telegram
        # considera consegnato solo ciò che hai confermato chiedendo quello
        # dopo. È l'errore classico del primo bot che si scrive.
        self._prossimo: int | None = None

    def _chiama(self, metodo: str, parametri: dict[str, Any],
                timeout: float) -> dict[str, Any]:
        richiesta = urllib.request.Request(
            f"{self._base}/{metodo}",
            data=json.dumps(parametri).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(richiesta, timeout=timeout) as risposta:
            return json.loads(risposta.read())

    def aggiornamenti(self) -> list[dict[str, Any]]:
        """I messaggi non ancora visti, aspettando fino a che ne arriva uno."""
        parametri: dict[str, Any] = {
            "timeout": ATTESA_LUNGA_S,
            # Solo i messaggi: non ci interessano modifiche, reazioni, canali.
            # Chiedere meno vuol dire anche ricevere meno sorprese.
            "allowed_updates": ["message"],
        }
        if self._prossimo is not None:
            parametri["offset"] = self._prossimo
        risposta = self._chiama("getUpdates", parametri, TIMEOUT_TELEGRAM_S)
        novita = risposta.get("result", [])
        if novita:
            self._prossimo = max(u["update_id"] for u in novita) + 1
        return novita

    def manda(self, chat_id: int, testo_messaggio: str) -> None:
        # Telegram taglia a 4096 caratteri: tagliare noi con un segno visibile
        # è meglio di un messaggio che finisce a metà parola senza dirlo.
        if len(testo_messaggio) > 4000:
            testo_messaggio = testo_messaggio[:3990] + "\n[…]"
        self._chiama("sendMessage", {"chat_id": chat_id, "text": testo_messaggio},
                     TIMEOUT_PIATTAFORMA_S)

    def manda_foto(self, chat_id: int, jpeg: bytes, didascalia: str = "") -> None:
        """Una fotografia, caricata a mano in multipart."""
        confine = f"----domusmind{uuid.uuid4().hex}"
        pezzi: list[bytes] = []

        def campo(nome: str, valore: str) -> None:
            pezzi.append(
                f"--{confine}\r\nContent-Disposition: form-data; name=\"{nome}\"\r\n\r\n"
                f"{valore}\r\n".encode()
            )

        campo("chat_id", str(chat_id))
        if didascalia:
            campo("caption", didascalia[:1000])
        pezzi.append(
            f"--{confine}\r\nContent-Disposition: form-data; name=\"photo\"; "
            f"filename=\"foto.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n".encode()
        )
        pezzi.append(jpeg)
        pezzi.append(f"\r\n--{confine}--\r\n".encode())

        corpo = b"".join(pezzi)
        richiesta = urllib.request.Request(
            f"{self._base}/sendPhoto", data=corpo,
            headers={"Content-Type": f"multipart/form-data; boundary={confine}"},
        )
        with urllib.request.urlopen(richiesta, timeout=TIMEOUT_PIATTAFORMA_S):
            pass


# ── la via breve ───────────────────────────────────────────────────────────

AIUTO = """Sono DomusMind. Scrivimi come parleresti al robot:

  «accendi il rilevamento in giardino»
  «aggiungi il latte alla lista»
  «cosa manca in lista?»
  «com'è la mia giornata?»

Capisco le stesse cose che capisce lui, perché è lo stesso cervello.

Qualche scorciatoia che non passa dal modello, per quando hai fretta:
  /spesa   la lista della spesa
  /foto    l'ultima fotografia delle telecamere
  /stato   chi è vivo e da quanto
  /aiuto   questo messaggio"""


class ViaBreve:
    """
    Le poche cose a cui si risponde sul posto, senza disturbare il modello.

    **È la stessa idea di `LocalFastPath.kt` sul robot**, dove «stop», «vai a»
    e «seguimi» non passano dalla piattaforma. Qui il criterio è diverso ma la
    forma è quella: domande frequenti, risposta sempre uguale, nessuna
    ambiguità da sciogliere. Far costare cinque secondi e una chiamata al
    modello la domanda «cosa manca in lista» sarebbe spreco, non eleganza.

    **Tutto il resto va al cervello**, ed è la parte importante: questa classe
    non è un vocabolario che cresce. Se un giorno ha più di una manciata di
    voci, vuol dire che sta diventando il secondo cervello che non volevamo.
    """

    def __init__(self, endpoint: str, chiave_cliente: str) -> None:
        self._endpoint = endpoint
        self._cliente = chiave_cliente

    def _vista(self, percorso: str) -> dict[str, Any]:
        return chiama(self._endpoint, f"/api/v1/vista{percorso}",
                      chiave=self._cliente, metodo="GET", timeout=15)

    def risponde_a(self, frase: str) -> bool:
        return frase.split()[0].lower() in ("/aiuto", "/start", "/help",
                                            "/spesa", "/foto", "/stato") if frase else False

    def rispondi(self, frase: str, chat_id: int, tg: Telegram) -> None:
        comando = frase.split()[0].lower()
        if comando in ("/aiuto", "/start", "/help"):
            tg.manda(chat_id, AIUTO)
        elif comando == "/spesa":
            tg.manda(chat_id, self._spesa())
        elif comando == "/stato":
            tg.manda(chat_id, self._stato())
        elif comando == "/foto":
            self._foto(chat_id, tg)

    def _spesa(self) -> str:
        dati = chiama(self._endpoint, "/api/v1/spesa", chiave=self._cliente,
                      metodo="GET", timeout=15)
        voci = dati.get("voci") or []
        if not voci:
            return "La lista della spesa è vuota."
        # **Il campo si chiama `cosa`.** Ci ero arrivato sbagliato perché avevo
        # controllato la forma della risposta a lista vuota: mi aveva mostrato
        # l'involucro e non una voce. Una collezione vuota non dimostra niente
        # su cosa c'è dentro agli elementi, e averlo dimenticato è costato il
        # primo messaggio di errore letto da chi usa la cosa.
        nomi = []
        for voce in voci:
            if isinstance(voce, dict):
                nomi.append(voce.get("cosa") or voce.get("nome") or "?")
            else:
                nomi.append(str(voce))
        quante = "una cosa" if len(nomi) == 1 else f"{len(nomi)} cose"
        return f"In lista {quante}:\n" + "\n".join(f"  • {n}" for n in nomi)

    def _stato(self) -> str:
        dati = self._vista("/dispositivi")
        righe = []
        for d in dati.get("dispositivi", []):
            eta = (d.get("contatto") or {}).get("eta_s")
            # **L'età, non l'istante.** Un cruscotto che dice «tutto a posto»
            # senza dire di quando non distingue una casa tranquilla da una
            # rete caduta, e la seconda è un'emergenza.
            quando = "mai visto" if eta is None else (
                f"{int(eta)} s fa" if eta < 120 else f"{int(eta / 60)} min fa"
            )
            segno = "✓" if eta is not None and eta < 120 else "✗"
            righe.append(f"{segno} {d.get('nome', d['device_id'])} — {quando}")
        return "\n".join(righe) if righe else "Nessun dispositivo."

    def _foto(self, chat_id: int, tg: Telegram) -> None:
        dati = self._vista("/immagini?quante=1")
        immagini = dati.get("immagini", [])
        if not immagini:
            tg.manda(chat_id, "Non c'è nessuna fotografia conservata.")
            return
        ultima = immagini[0]
        richiesta = urllib.request.Request(
            f"{self._endpoint.rstrip('/')}{ultima['file']}",
            headers={"Authorization": f"Bearer {self._cliente}"},
        )
        with urllib.request.urlopen(richiesta, timeout=30) as risposta:
            jpeg = risposta.read()
        eta = int((ultima.get("quando") or {}).get("eta_s", 0))
        quando = f"{eta} s fa" if eta < 120 else f"{eta // 60} min fa"
        tg.manda_foto(chat_id, jpeg, f"{ultima['device_id']} — {quando}")


# ── il programma ───────────────────────────────────────────────────────────

class Agente:

    def __init__(self, endpoint: str, device_id: str, chiave: str,
                 tg: Telegram, ammessi: set[int], breve: ViaBreve) -> None:
        self._endpoint = endpoint
        self._device_id = device_id
        self._chiave = chiave
        self._tg = tg
        self._ammessi = ammessi
        self._breve = breve
        self._sessione: str | None = None
        # L'ultima chat che ha scritto: è lì che va consegnato un messaggio
        # spinto da una regola. Finché nessuno ha mai scritto, le notifiche
        # vanno al primo della lista bianca — che è l'unica scelta sensata,
        # perché una notifica senza destinatario è una notifica persa.
        self._ultima_chat: int | None = next(iter(sorted(ammessi)), None)

    # ── il battito, su un thread suo ──────────────────────────────────────

    def batti_per_sempre(self) -> None:
        """
        Si fa vivo e chiede se c'è qualcosa per lui.

        **Su un thread separato di proposito**: il polling di Telegram sta
        fermo fino a venticinque secondi aspettando un messaggio, e un battito
        che aspettasse quello arriverebbe a intervalli imprevedibili. Il
        battito è anche il canale con cui una regola consegna una notifica:
        renderlo irregolare vorrebbe dire notifiche in ritardo proprio quando
        la casa ha qualcosa da dire.
        """
        while True:
            try:
                # Niente `session_id` qui: `BattitoRequest` non ce l'ha, ed
                # è giusto così — la sessione la decide la piattaforma e la
                # dice nella risposta.
                risposta = chiama(self._endpoint, "/api/v1/battito", {
                    "device_id": self._device_id,
                    "busy": False,
                    "state": {"in_ascolto": True},
                }, chiave=self._chiave)
                self._sessione = risposta.get("session_id") or self._sessione
                self._consegna(risposta)
            except (urllib.error.URLError, urllib.error.HTTPError, OSError) as errore:
                log.warning("battito non riuscito: %s", errore)
            except Exception:
                log.exception("battito: errore inatteso")
            time.sleep(BATTITO_S)

    def _consegna(self, risposta: dict[str, Any]) -> None:
        """Quello che la casa ha da dire, spinto da una regola o da un piano."""
        destinatario = self._ultima_chat
        if destinatario is None:
            return
        frase = risposta.get("say")
        if frase:
            self._tg.manda(destinatario, frase)
        azione = risposta.get("action")
        if azione and azione.get("name") == "say":
            detto = (azione.get("arguments") or {}).get("text", "")
            if detto:
                self._tg.manda(destinatario, detto)
            self._riferisci(azione.get("action_id"), "SUCCESS", "messaggio consegnato")
        elif azione:
            # **Dirlo invece di ignorarlo.** Un'azione che nessuno esegue e
            # nessuno rifiuta lascia un piano appeso fino alla scadenza, e il
            # registro non dice niente: nessun errore, solo silenzio.
            self._riferisci(azione.get("action_id"), "FAILED",
                            f"una chat non sa fare {azione.get('name')}")

    def _riferisci(self, azione_id: str | None, esito: str, dettaglio: str) -> None:
        if not azione_id:
            return
        try:
            chiama(self._endpoint, "/api/v1/continue", {
                "device_id": self._device_id,
                "session_id": self._sessione,
                "action_id": azione_id,
                "status": esito,
                "detail": dettaglio,
            }, chiave=self._chiave)
        except (urllib.error.URLError, urllib.error.HTTPError, OSError) as errore:
            log.warning("esito non riferito: %s", errore)

    # ── l'ascolto ─────────────────────────────────────────────────────────

    def ascolta_per_sempre(self) -> None:
        while True:
            try:
                for aggiornamento in self._tg.aggiornamenti():
                    self._tratta(aggiornamento)
            except (urllib.error.URLError, urllib.error.HTTPError, OSError) as errore:
                # La rete che balla non deve far morire il servizio: si
                # riprova piano, senza martellare Telegram.
                log.warning("Telegram non raggiungibile: %s", errore)
                time.sleep(5)
            except Exception:
                log.exception("ascolto: errore inatteso")
                time.sleep(5)

    def _tratta(self, aggiornamento: dict[str, Any]) -> None:
        messaggio = aggiornamento.get("message") or {}
        chat_id = (messaggio.get("chat") or {}).get("id")
        frase = (messaggio.get("text") or "").strip()
        if chat_id is None or not frase:
            return

        # **La lista bianca, e il silenzio.** Chi non è ammesso non riceve
        # niente: nemmeno un rifiuto, che direbbe a uno sconosciuto di aver
        # trovato qualcosa di vivo. Si scrive solo nel registro, dove serve.
        if chat_id not in self._ammessi:
            log.warning("ignorato un messaggio da chat %s", chat_id)
            return

        self._ultima_chat = chat_id
        log.info("← %s", frase)
        try:
            if self._breve.risponde_a(frase):
                self._breve.rispondi(frase, chat_id, self._tg)
            else:
                self._al_cervello(frase, chat_id)
        except (urllib.error.URLError, urllib.error.HTTPError, OSError) as errore:
            log.warning("non sono riuscito a rispondere: %s", errore)
            self._tg.manda(chat_id, "Non riesco a parlare con casa in questo momento.")
        except Exception:
            log.exception("errore trattando «%s»", frase)
            self._tg.manda(chat_id, "Qualcosa è andato storto. L'ho scritto nel registro.")

    def _al_cervello(self, frase: str, chat_id: int) -> None:
        """
        La parte che conta: le parole vanno dove vanno quelle del robot.

        **Niente traduzione, niente vocabolario, niente parsing.** `utterance`
        è una stringa, e alla piattaforma non importa da dove viene.
        """
        risposta = chiama(self._endpoint, "/api/v1/interact", {
            "device_id": self._device_id,
            "utterance": frase,
            "session_id": self._sessione,
        }, chiave=self._chiave)
        self._sessione = risposta.get("session_id") or self._sessione

        frase_detta = risposta.get("say")
        if frase_detta:
            log.info("→ %s", frase_detta)
            self._tg.manda(chat_id, frase_detta)

        azione = risposta.get("action")
        if azione:
            # L'azione la esegue il dispositivo a cui è destinata — il robot,
            # una telecamera. Qui si dice soltanto che è partita: un messaggio
            # che tace mentre la casa si muove è peggio di uno che parla.
            if not frase_detta:
                self._tg.manda(chat_id, f"Sto facendo: {azione.get('name')}")


def main() -> int:
    carica_env()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    parser = argparse.ArgumentParser(description="Agente Telegram di DomusMind")
    parser.add_argument("--endpoint", default=testo("DOMUSMIND_ENDPOINT",
                                                    "http://127.0.0.1:8000"))
    parser.add_argument("--codice-accoppiamento", dest="codice", default="")
    parser.add_argument("--device-id", default=testo("TELEGRAM_DEVICE_ID",
                                                     "telegram-casa"))
    parser.add_argument("--nome", default="Telegram")
    argomenti = parser.parse_args()

    token = testo("TELEGRAM_TOKEN")
    if not token:
        log.error("manca TELEGRAM_TOKEN nel .env")
        return 1

    ammessi = {int(p) for p in testo("TELEGRAM_AMMESSI").replace(";", ",").split(",")
               if p.strip().lstrip("-").isdigit()}
    if not ammessi:
        # **Si rifiuta di partire, e non parte aperto a tutti.** Un bot senza
        # lista bianca è un bot che obbedisce a chiunque trovi il suo nome.
        log.error("manca TELEGRAM_AMMESSI nel .env: senza lista bianca non parto")
        return 1

    chiave = chiave_salvata()
    if not chiave:
        if not argomenti.codice:
            log.error("primo avvio: serve --codice-accoppiamento "
                      "(lo trovi nella pagina Dispositivi della piattaforma)")
            return 1
        chiave = accoppia(argomenti.endpoint, argomenti.device_id,
                          argomenti.nome, argomenti.codice)
        salva_chiave(chiave)
        log.info("accoppiato come %s", argomenti.device_id)

    chiama(argomenti.endpoint, f"/api/v1/devices/{argomenti.device_id}/manifest",
           manifest(), chiave=chiave)
    log.info("manifest inviato")

    cliente = testo("DOMUSMIND_CHIAVE_CLIENTE")
    if not cliente:
        log.warning("manca DOMUSMIND_CHIAVE_CLIENTE: /foto e /stato non funzioneranno")

    tg = Telegram(token)
    agente = Agente(argomenti.endpoint, argomenti.device_id, chiave, tg, ammessi,
                    ViaBreve(argomenti.endpoint, cliente))

    threading.Thread(target=agente.batti_per_sempre, daemon=True).start()
    log.info("in ascolto — %d chat ammesse", len(ammessi))
    agente.ascolta_per_sempre()
    return 0


if __name__ == "__main__":
    sys.exit(main())
