#!/usr/bin/env python3
"""
Quello che ogni server MCP di questo progetto ha in comune.

Il protocollo JSON-RPC, la cache su disco e la lettura del `.env` sono una
quarantina di righe identiche. Con due server erano tollerabili; **al terzo
sono duplicazione vera** — la prima volta lo scrivi, la seconda lo copi
storcendo il naso, la terza lo estrai.

Resta un modulo di libreria standard, senza dipendenze: la stessa proprietà
che ha la piattaforma, e che vale la pena difendere per cose che si scrivono
in un pomeriggio.

Un server diventa così solo l'elenco di **cosa sa fare**:

    from mcp_comune import Server, cache, scarica

    server = Server("locale")

    @server.strumento("meteo", "Che tempo fa.", {...})
    def meteo(quando="oggi"):
        return "una frase da dire"

    server.avvia()
"""

from __future__ import annotations

import inspect
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

RADICE = Path(__file__).resolve().parent.parent


# ── configurazione ─────────────────────────────────────────────────────────

def carica_env() -> None:
    """
    Il `.env` del progetto, letto **qui** e non ereditato dalla piattaforma.

    Anche se la piattaforma lo carica già e i figli ne erediterebbero
    l'ambiente: un server MCP deve poter partire da un terminale per una prova
    senza che nessun altro l'abbia preparato. È la ragione per cui si collauda
    da solo.
    """
    for percorso in (RADICE / ".env", RADICE / "platform" / ".env"):
        if not percorso.exists():
            continue
        for riga in percorso.read_text().splitlines():
            riga = riga.strip()
            if not riga or riga.startswith("#") or "=" not in riga:
                continue
            chiave, _, valore = riga.partition("=")
            chiave = chiave.strip()
            # L'ambiente vero vince sul file, come nella piattaforma.
            if chiave and chiave not in os.environ:
                os.environ[chiave] = valore.strip().strip("'\"")


def testo(nome: str, predefinito: str = "") -> str:
    return os.environ.get(nome, "").strip() or predefinito


def numero(nome: str, predefinito: float) -> float:
    """Un valore mal scritto nel `.env` non deve impedire al server di partire."""
    try:
        return float(os.environ.get(nome, "").strip() or predefinito)
    except ValueError:
        return predefinito


# ── rete ───────────────────────────────────────────────────────────────────

#: Un'intestazione che dice chi siamo. Non c'è ragione di fingersi un browser:
#: chi guarda i propri log ha diritto di sapere chi lo sta interrogando, e una
#: richiesta ogni tanto non disturba nessuno.
AGENTE = "DomusMind/1.0 (assistente domestico, uso personale)"

#: Oltre questo, meglio ammettere di non saperlo che far aspettare qualcuno
#: davanti a un robot muto. Il robot ha un budget di otto secondi.
TIMEOUT_S = 6.0


def scarica(url: str, dati: dict[str, Any] | None = None, timeout: float | None = None) -> str:
    """Una GET, o una POST se ci sono dati da mandare come modulo."""
    corpo = urllib.parse.urlencode(dati).encode() if dati else None
    richiesta = urllib.request.Request(url, data=corpo, headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(richiesta, timeout=timeout or TIMEOUT_S) as risposta:
        grezzo = risposta.read()
    try:
        return grezzo.decode("utf-8")
    except UnicodeDecodeError:
        # I siti italiani più anziani parlano ancora latin-1, e un errore di
        # codifica qui somiglierebbe a un guasto di rete.
        return grezzo.decode("latin-1")


def scarica_json(url: str, timeout: float | None = None) -> Any:
    return json.loads(scarica(url, timeout=timeout))


# ── cache ──────────────────────────────────────────────────────────────────

class Cache:
    """
    Una cache su disco, non in memoria: il server MCP viene avviato e fermato
    dalla piattaforma, e una cache che muore col processo non risparmia niente
    a chi fa la stessa domanda due volte in un pomeriggio.
    """

    #: Solo le ultime voci: il file non deve crescere per sempre.
    QUANTE = 30

    def __init__(self, nome: str, durata_s: float) -> None:
        self.percorso = Path(__file__).resolve().parent / f".cache_{nome}.json"
        self.durata_s = durata_s

    def _leggi_tutto(self) -> dict[str, Any]:
        try:
            return json.loads(self.percorso.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def leggi(self, chiave: str) -> str | None:
        voce = self._leggi_tutto().get(chiave)
        if not voce or time.time() - voce.get("quando", 0) > self.durata_s:
            return None
        return voce.get("testo")

    def scrivi(self, chiave: str, valore: str) -> None:
        dati = self._leggi_tutto()
        dati[chiave] = {"quando": time.time(), "testo": valore}
        if len(dati) > self.QUANTE:
            dati = dict(sorted(dati.items(), key=lambda v: -v[1]["quando"])[: self.QUANTE])
        try:
            self.percorso.write_text(json.dumps(dati), encoding="utf-8")
        except OSError:
            pass   # una cache che non si scrive è un peccato, non un guasto


# ── il tempo che fa ────────────────────────────────────────────────────────
#
# Sta qui e non in `mcp_locale.py`, dove è nato, da quando ha un **secondo**
# cliente: l'oroscopo, che della giornata vuole sapere se piove. Due server MCP
# sono due processi e non si parlano fra loro, quindi l'alternativa era
# ricopiare la tabella dei codici WMO in tutti e due — cioè esattamente la cosa
# che questo modulo esiste per non fare («la prima volta lo scrivi, la seconda
# lo copi storcendo il naso, la terza lo estrai»).
#
# Quello che resta a `mcp_locale.py` è la **frase**: come si dice una
# previsione a voce è una decisione di quel server, non di questo. Qui ci sono
# solo il posto e i numeri.

GEOCODING = "https://geocoding-api.open-meteo.com/v1/search"
PREVISIONI = "https://api.open-meteo.com/v1/forecast"

#: I codici WMO detti in italiano. È la parte che rende la risposta dicibile:
#: «codice 61» non lo capisce nessuno, «pioggia debole» sì.
CIELO = {
    0: "sereno", 1: "poco nuvoloso", 2: "parzialmente nuvoloso", 3: "nuvoloso",
    45: "nebbia", 48: "nebbia con brina",
    51: "pioviggine debole", 53: "pioviggine", 55: "pioviggine intensa",
    56: "pioviggine gelata", 57: "pioviggine gelata intensa",
    61: "pioggia debole", 63: "pioggia", 65: "pioggia forte",
    66: "pioggia gelata", 67: "pioggia gelata forte",
    71: "neve debole", 73: "neve", 75: "neve abbondante", 77: "nevischio",
    80: "rovesci deboli", 81: "rovesci", 82: "rovesci forti",
    85: "rovesci di neve", 86: "rovesci di neve abbondanti",
    95: "temporale", 96: "temporale con grandine", 99: "temporale con forte grandine",
}

#: Un comune non si sposta: la sua posizione si cerca una volta sola.
cache_luoghi = Cache("luoghi", 365 * 24 * 3600)


def dove(comune: str) -> tuple[float, float, str] | None:
    """Le coordinate di un comune, dalla cache o da open-meteo."""
    chiave = comune.lower()
    if (salvato := cache_luoghi.leggi(chiave)) is not None:
        lat, lon, nome = salvato.split("|", 2)
        return float(lat), float(lon), nome

    parametri = urllib.parse.urlencode(
        {"name": comune, "count": 1, "language": "it", "format": "json"}
    )
    dati = scarica_json(f"{GEOCODING}?{parametri}")
    risultati = dati.get("results") or []
    if not risultati:
        return None

    primo = risultati[0]
    trovato = (primo["latitude"], primo["longitude"], primo["name"])
    cache_luoghi.scrivi(chiave, f"{trovato[0]}|{trovato[1]}|{trovato[2]}")
    return trovato


def previsioni(latitudine: float, longitudine: float) -> dict[str, Any]:
    """Oggi e domani per quel punto, nella forma grezza di open-meteo."""
    parametri = {
        "latitude": latitudine, "longitude": longitudine,
        "timezone": "Europe/Rome",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                 "precipitation_probability_max",
        "current": "temperature_2m,weather_code",
        "forecast_days": 2,
    }
    return scarica_json(f"{PREVISIONI}?{urllib.parse.urlencode(parametri)}")


# ── il server ──────────────────────────────────────────────────────────────

def avvisa(messaggio: str) -> None:
    """Un avviso **su stderr**, mai su stdout.

    Non è una preferenza di stile: stdout *è* il canale JSON-RPC su cui la
    piattaforma parla con questo processo. Una riga di testo stampata lì
    finisce in mezzo ai messaggi del protocollo, il client la legge come JSON
    rotto, e il server sembra guasto mentre funziona. La piattaforma raccoglie
    lo stderr dei figli, quindi questi avvisi si rileggono nei suoi log.
    """
    print(f"[mcp] {messaggio}", file=sys.stderr, flush=True)


def _ripuliti(funzione: Callable[..., str], argomenti: Any) -> dict[str, Any]:
    """Gli argomenti del modello, ridotti a quelli che la funzione accetta.

    Serve a un guasto misurato sul campo, non immaginato. Chiesto a voce
    «leggi la lista della spesa», il modello ha chiamato `spesa_leggi` — che
    non prende parametri — passandogli ``{"": ""}``, e Python ha risposto
    ``leggi() got an unexpected keyword argument ''``. Il robot ha letto quella
    frase ad alta voce in salotto.

    La chiave vuota non è un capriccio di un giorno: la stessa forma era già
    comparsa nel banco di prova come ``follow_me{'': ''}``, e l'avevo
    archiviata come instabilità del modello. Non lo era. È **un modo normale in
    cui un modello piccolo compila uno strumento senza parametri**: lo schema
    dice «un oggetto», lui produce un oggetto, e un oggetto vuoto gli sembra
    povero. Chi lo riceve deve reggerlo.

    Si tiene solo quello che la firma dichiara, e il resto si butta **dicendolo
    nei log**: buttare in silenzio sarebbe comodo oggi e insopportabile il
    giorno in cui un parametro vero sparisce per un errore di battitura nello
    schema. Una funzione con `**kwargs` riceve tutto: se l'ha chiesto, sa cosa
    farne.
    """
    if not isinstance(argomenti, dict) or not argomenti:
        return {}
    try:
        firma = inspect.signature(funzione)
    except (TypeError, ValueError):                              # pragma: no cover
        return argomenti
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in firma.parameters.values()):
        return argomenti
    buoni = {c: v for c, v in argomenti.items() if c in firma.parameters}
    if (scartati := sorted(set(argomenti) - set(buoni))):
        avvisa(
            f"{getattr(funzione, '__name__', '?')}: ignorati "
            + ", ".join(repr(c) for c in scartati)
        )
    return buoni


class Server:
    """
    Un server MCP che parla su standard input e output.

    Gli strumenti si dichiarano con il decoratore [strumento]; la funzione
    riceve gli argomenti per nome e restituisce **il testo che il modello
    leggerà**. Tutto qui: nessun oggetto da costruire, nessuno schema da
    scrivere due volte.
    """

    def __init__(self, nome: str) -> None:
        self.nome = nome
        self._strumenti: list[dict[str, Any]] = []
        self._funzioni: dict[str, Callable[..., str]] = {}

    def strumento(
        self,
        nome: str,
        descrizione: str,
        proprieta: dict[str, Any] | None = None,
        richiesti: list[str] | None = None,
    ):
        def decoratore(funzione: Callable[..., str]) -> Callable[..., str]:
            self._strumenti.append({
                "name": nome,
                "description": descrizione,
                "inputSchema": {
                    "type": "object",
                    "properties": proprieta or {},
                    "required": richiesti or [],
                },
            })
            self._funzioni[nome] = funzione
            return funzione
        return decoratore

    def _rispondi(self, identificativo: Any, risultato: Any) -> None:
        sys.stdout.write(json.dumps(
            {"jsonrpc": "2.0", "id": identificativo, "result": risultato}) + "\n")
        sys.stdout.flush()

    def avvia(self) -> None:
        for riga in sys.stdin:
            riga = riga.strip()
            if not riga:
                continue
            try:
                messaggio = json.loads(riga)
            except json.JSONDecodeError:
                continue

            metodo = messaggio.get("method")
            identificativo = messaggio.get("id")

            if metodo == "initialize":
                self._rispondi(identificativo, {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": self.nome, "version": "1"},
                })
            elif metodo == "tools/list":
                self._rispondi(identificativo, {"tools": self._strumenti})
            elif metodo == "tools/call":
                parametri = messaggio.get("params", {})
                funzione = self._funzioni.get(parametri.get("name"))
                if funzione is None:
                    risposta = f"strumento sconosciuto: {parametri.get('name')}"
                else:
                    try:
                        risposta = funzione(**_ripuliti(funzione, parametri.get("arguments")))
                    except TypeError as errore:
                        # Resta come rete: `_ripuliti` toglie quello che si sa
                        # riconoscere, ma un modello può sempre inventarsi una
                        # forma nuova, e un server MCP non deve morirci.
                        #
                        # Il messaggio però è **parlato**: finisce dritto in
                        # bocca al robot. La prima versione diceva «argomenti
                        # non validi: leggi() got an unexpected keyword
                        # argument ''», ed è esattamente quello che il robot ha
                        # letto ad alta voce in salotto. Il dettaglio tecnico
                        # serve, ma va dove lo leggono i tecnici.
                        avvisa(f"{parametri.get('name')}: argomenti rifiutati ({errore})")
                        risposta = (
                            "Non ho capito bene la richiesta. "
                            "Fattela ripetere in altre parole."
                        )
                    except Exception as errore:                     # noqa: BLE001
                        risposta = (
                            f"Non sono riuscito a completare la richiesta ({errore}). "
                            f"Dillo a chi te lo ha chiesto: l'informazione non è "
                            f"disponibile in questo momento."
                        )
                self._rispondi(identificativo, {
                    "content": [{"type": "text", "text": risposta}],
                })
