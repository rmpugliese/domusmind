"""
Client MCP: gli strumenti di qualcun altro, dentro questo agente.

Un server MCP è un processo che dichiara degli strumenti e li sa eseguire —
calendario, posta, cartelle cliniche. La piattaforma lo avvia, gli chiede cosa
sa fare, e da quel momento quegli strumenti si affiancano alle capacità dei
dispositivi e alle proprie.

**Solo il lato client.** Esporre la piattaforma come server MCP era un'idea
scartata: interessa consumare strumenti esterni, non offrire i propri.

**Leggere sì, scrivere con prudenza.** È la distinzione che decide dove finisce
uno strumento. Per molto tempo i gradini sono stati due:

- gli strumenti di **lettura** entrano nell'elenco che il modello vede a ogni
  frase. Senza, «quali appuntamenti ho oggi?» non avrebbe risposta: un tool di
  lettura chiuso dentro un piano restituirebbe dei dati che non arrivano a
  nessuno;
- gli strumenti che **scrivono** restano fuori dalla portata del modello e
  disponibili solo ai piani, come `send_email`. Un modello locale che durante
  una chiacchierata decide di modificare qualcosa in un sistema di qualcun
  altro è un rischio che non vale la pena correre.

**Il terzo gradino.** La lista della spesa non sta in nessuno dei due. Scrive —
quindi non è lettura — ma «aggiungi il latte» è una frase detta in cucina, e
costringerla dentro un piano scritto a mano vorrebbe dire non averla. Il
gradino nuovo si chiama `casa` e si guadagna con tre condizioni, **tutte e
tre**:

1. l'effetto **resta dentro DomusMind**: niente che esce di casa, niente soldi,
   nessun sistema di qualcun altro;
2. si **disfa dicendo il contrario** — «togli il latte»;
3. il risultato è **leggibile**, quindi uno sbaglio si vede invece di restare
   zitto.

`send_email` cade sulla prima e sulla seconda: un messaggio partito non torna
indietro. `write_file` cade sulla terza: un file scritto male non protesta. La
lista della spesa le passa tutte e tre. Il punto di queste righe è che il
gradino non è un'eccezione ritagliata su una funzione — è un criterio che si
applica alla prossima, e che dice di no più spesso di quanto dica di sì.

La regola vecchia **non è stata allentata**: `fuori` è ancora fuori, e
l'annotazione del singolo strumento può ancora solo declassare. Quello che
cambia è che adesso esiste un posto dichiarato in cui mettere le scritture
innocue, invece di far finta che siano letture.

**`casa` vuole l'elenco esplicito.** È un umano che garantisce per un server,
guardandone gli strumenti uno per uno; se il server domani ne aggiunge, la
garanzia non li copre. Per questo un server `casa` senza `strumenti` nel file
di configurazione viene segnalato nel registro: non è vietato, ma è una
promessa fatta al buio.

Il trasporto è **stdio**: il server è un processo figlio e i messaggi sono JSON
su una riga. Nessuna libreria — il protocollo, per la parte che serve qui, sono
tre chiamate.
"""

from __future__ import annotations

import json
import logging
import subprocess
import threading
from pathlib import Path
from typing import Any

log = logging.getLogger("domusmind.mcp")

CONFIGURAZIONE = Path(__file__).resolve().parent.parent / "mcp.json"

# Un server che non risponde entro questo tempo viene lasciato perdere: la
# piattaforma deve partire comunque. Un calendario irraggiungibile non può
# impedire al robot di andare in cucina.
TIMEOUT_AVVIO_S = 15.0
TIMEOUT_CHIAMATA_S = 30.0

# ── i tre gradini ──────────────────────────────────────────────────────────
#
# I nomi stanno qui e non sparsi come stringhe: sono una decisione, e una
# decisione si deve poter trovare.
AMBITO_LEGGE = "legge"   # legge e basta: il modello lo vede, risponde a voce
AMBITO_CASA = "casa"     # scrive, ma solo dentro casa e si disfa: lo vede lo stesso
AMBITO_FUORI = "fuori"   # scrive fuori: solo dentro un piano scritto da una persona

AMBITI = (AMBITO_LEGGE, AMBITO_CASA, AMBITO_FUORI)

#: Quelli che finiscono nell'elenco del modello a ogni frase.
DAVANTI_AL_MODELLO = (AMBITO_LEGGE, AMBITO_CASA)

#: Come si dicono a una persona, nel registro e nella pagina delle impostazioni.
COME_SI_DICE = {
    AMBITO_LEGGE: "sola lettura",
    AMBITO_CASA: "scrive in casa",
    AMBITO_FUORI: "scrive fuori — solo nei piani",
}

# Prefisso dei nomi, per non collidere con le capacità dei dispositivi né fra
# server diversi: due calendari possono entrambi chiamarsi `list_events`.
def nome_completo(server: str, strumento: str) -> str:
    return f"{server}__{strumento}"


class Server:
    """Un server MCP avviato come processo figlio."""

    def __init__(
        self,
        nome: str,
        comando: list[str],
        ambito: str,
        ammessi: list[str] | None = None,
    ) -> None:
        self.nome = nome
        self.comando = comando
        self.ambito = ambito if ambito in AMBITI else AMBITO_FUORI
        # Se presente, **solo questi** strumenti vengono usati. È la difesa
        # contro i server misti, che sono la norma: quello del filesystem
        # espone `read_file` insieme a `write_file`, e un contrassegno per
        # server li tratterebbe allo stesso modo. Nominarli uno per uno è
        # noioso e per questo è giusto: si decide cosa un modello locale può
        # toccare guardandolo in faccia, non per categoria.
        self.ammessi = ammessi
        self.strumenti: list[dict[str, Any]] = []
        self._processo: subprocess.Popen | None = None
        self._contatore = 0
        self._blocco = threading.Lock()

    def avvia(self) -> bool:
        try:
            self._processo = subprocess.Popen(
                self.comando,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            self._richiesta("initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "DomusMind", "version": "1"},
            }, TIMEOUT_AVVIO_S)
            self._notifica("notifications/initialized")

            risposta = self._richiesta("tools/list", {}, TIMEOUT_AVVIO_S)
            offerti = risposta.get("tools", [])
            self.strumenti = [
                s for s in offerti
                if self.ammessi is None or s.get("name") in self.ammessi
            ]
            scartati = len(offerti) - len(self.strumenti)
            log.info(
                "MCP «%s»: %d strumenti%s (%s)",
                self.nome, len(self.strumenti),
                f", {scartati} non ammessi" if scartati else "",
                COME_SI_DICE[self.ambito],
            )
            # Una garanzia data a scatola chiusa. Vedi la nota in testa al
            # modulo: `casa` è un umano che ha guardato gli strumenti uno per
            # uno, e senza elenco quella garanzia copre anche quelli che il
            # server aggiungerà domani.
            if self.ambito == AMBITO_CASA and self.ammessi is None:
                log.warning(
                    "MCP «%s» è di ambito «casa» senza elenco «strumenti»: "
                    "garantisce anche per quelli che verranno aggiunti dopo",
                    self.nome,
                )
            return True
        except Exception as errore:
            log.error("MCP «%s» non avviato: %s", self.nome, errore)
            self.ferma()
            return False

    def ferma(self) -> None:
        if self._processo:
            self._processo.terminate()
            self._processo = None

    # ── JSON-RPC su stdio ───────────────────────────────────────────────────

    def _scrivi(self, messaggio: dict[str, Any]) -> None:
        assert self._processo and self._processo.stdin
        self._processo.stdin.write(json.dumps(messaggio) + "\n")
        self._processo.stdin.flush()

    def _notifica(self, metodo: str) -> None:
        self._scrivi({"jsonrpc": "2.0", "method": metodo})

    def _richiesta(self, metodo: str, parametri: dict, timeout: float) -> dict[str, Any]:
        """
        Una richiesta e la sua risposta.

        Le notifiche che arrivano nel mezzo si scartano: qui interessa solo la
        risposta con l'identificativo giusto, e un server può parlare da sé in
        qualunque momento.
        """
        with self._blocco:
            self._contatore += 1
            identificativo = self._contatore
            self._scrivi({
                "jsonrpc": "2.0", "id": identificativo,
                "method": metodo, "params": parametri,
            })

            assert self._processo and self._processo.stdout
            scaduta = threading.Event()
            timer = threading.Timer(timeout, scaduta.set)
            timer.start()
            try:
                while not scaduta.is_set():
                    riga = self._processo.stdout.readline()
                    if not riga:
                        raise IOError("il server MCP ha chiuso")
                    try:
                        messaggio = json.loads(riga)
                    except json.JSONDecodeError:
                        continue
                    if messaggio.get("id") != identificativo:
                        continue
                    if "error" in messaggio:
                        raise IOError(messaggio["error"].get("message", "errore MCP"))
                    return messaggio.get("result", {})
                raise TimeoutError(f"{metodo}: nessuna risposta in {timeout}s")
            finally:
                timer.cancel()

    def chiama(self, strumento: str, argomenti: dict[str, Any]) -> str:
        """
        Esegue uno strumento e restituisce il risultato **come testo**.

        MCP può restituire contenuti di vari tipi; qui interessa quello che il
        modello può leggere per formulare una risposta a voce. Il resto viene
        riassunto invece di essere passato di peso: un allegato binario in mezzo
        a un prompt non aiuta nessuno.
        """
        risposta = self._richiesta(
            "tools/call", {"name": strumento, "arguments": argomenti},
            TIMEOUT_CHIAMATA_S,
        )
        pezzi = []
        for contenuto in risposta.get("content", []):
            if contenuto.get("type") == "text":
                pezzi.append(contenuto.get("text", ""))
            else:
                pezzi.append(f"[{contenuto.get('type', 'contenuto')} non testuale]")
        return "\n".join(pezzi) or "(nessun risultato)"


# ── il registro dei server ─────────────────────────────────────────────────

_server: dict[str, Server] = {}


def carica() -> None:
    """
    Avvia i server elencati in `mcp.json`, se il file c'è.

    Il formato:

        {"server": [
          {"nome": "calendario",
           "comando": ["npx", "-y", "@qualcuno/mcp-calendario"],
           "ambito": "legge"}
        ]}

    `sola_lettura: true/false` è la forma vecchia e continua a funzionare —
    vale `legge` e `fuori`. Cambiare il nome di una chiave sotto i piedi di un
    impianto che gira è il modo di romperlo in silenzio, e qui ce n'è uno in
    funzione in una casa vera.

    Un server che non parte **non impedisce alla piattaforma di partire**: viene
    scritto nel registro e si va avanti. Il robot deve poter andare in cucina
    anche quando il calendario è irraggiungibile.
    """
    if not CONFIGURAZIONE.exists():
        return

    try:
        dati = json.loads(CONFIGURAZIONE.read_text())
    except json.JSONDecodeError as errore:
        log.error("mcp.json illeggibile: %s", errore)
        return

    for voce in dati.get("server", []):
        server = Server(
            nome=voce["nome"],
            comando=voce["comando"],
            ambito=_ambito_dichiarato(voce),
            ammessi=voce.get("strumenti"),
        )
        if server.avvia():
            _server[server.nome] = server


def _ambito_dichiarato(voce: dict[str, Any]) -> str:
    """
    L'ambito di una voce di configurazione, nella forma nuova o in quella
    vecchia.

    Un `ambito` scritto male **non diventa un permesso**: si scende a `fuori`,
    che è il gradino da cui non si fa danno, e lo si dice. L'alternativa —
    cadere su `legge` — vorrebbe dire che un refuso in un file di
    configurazione mette uno strumento davanti al modello.
    """
    dichiarato = voce.get("ambito")
    if dichiarato is None:
        return AMBITO_LEGGE if voce.get("sola_lettura", True) else AMBITO_FUORI
    if dichiarato not in AMBITI:
        log.error(
            "MCP «%s»: ambito «%s» sconosciuto, lo tratto come «%s». "
            "Quelli validi sono: %s",
            voce.get("nome", "?"), dichiarato, AMBITO_FUORI, ", ".join(AMBITI),
        )
        return AMBITO_FUORI
    return dichiarato


def ferma_tutti() -> None:
    for server in _server.values():
        server.ferma()
    _server.clear()


def _ambito_di(server: Server, strumento: dict[str, Any]) -> str:
    """
    In quale dei tre gradini finisce questo strumento.

    Il contrassegno del server è il punto di partenza, ma **l'annotazione dello
    strumento può declassare**: un server dichiarato di sola lettura che offre
    uno strumento marcato come non-sola-lettura ha ragione lui, non la nostra
    configurazione. Fidarsi della categoria invece del singolo caso è il modo in
    cui `write_file` finirebbe fra gli strumenti di un modello da venti miliardi
    di parametri.

    Declassare **non è mai promuovere**, e la direzione è l'unica cosa che conta
    qui: un server può solo perdere il beneficio che gli è stato dato, mai
    guadagnarne uno che nessuno gli ha dato. Uno strumento che si dichiarasse di
    sola lettura dentro un server `fuori` resta `fuori`.

    Un `legge` che confessa di scrivere scende a `fuori`, non a `casa`: «scrive»
    è tutto quello che ha detto, e non c'è niente in quella parola che prometta
    che la scrittura resti in casa o si disfi. Quelle tre promesse le fa una
    persona nel file di configurazione, guardando lo strumento in faccia.

    Un server `casa` invece non si tocca: era già una scrittura dichiarata, e
    l'annotazione non aggiunge niente che chi ha scritto `casa` non sapesse.
    """
    annotazioni = strumento.get("annotations") or {}
    if server.ambito == AMBITO_LEGGE and annotazioni.get("readOnlyHint") is False:
        return AMBITO_FUORI
    return server.ambito


def _descrizione(server: Server, strumento: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": nome_completo(server.nome, strumento["name"]),
        "description": strumento.get("description", ""),
        "category": "mcp",
        "parameters": strumento.get("inputSchema") or {"type": "object", "properties": {}},
        # Non fa parte del manifest: serve alla piattaforma per decidere se
        # questo strumento può finire davanti al modello.
        "ambito": _ambito_di(server, strumento),
    }


def strumenti(ambiti: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    """
    Gli strumenti disponibili, nella stessa forma di una capacità.

    Senza argomenti li restituisce tutti; con `ambiti` solo quelli dei gradini
    chiesti. I due usi veri hanno un nome loro qui sotto, e vanno preferiti:
    leggere `davanti_al_modello()` dice cosa si sta chiedendo, leggere
    `strumenti((AMBITO_LEGGE, AMBITO_CASA))` costringe a ricostruirlo.
    """
    tutti = [
        _descrizione(server, strumento)
        for server in _server.values()
        for strumento in server.strumenti
    ]
    if ambiti is None:
        return tutti
    return [s for s in tutti if s["ambito"] in ambiti]


def davanti_al_modello() -> list[dict[str, Any]]:
    """Quelli che il modello vede a ogni frase: legge e casa."""
    return strumenti(DAVANTI_AL_MODELLO)


def solo_per_i_piani() -> list[dict[str, Any]]:
    """Quelli che scrivono fuori, e si usano solo dentro un piano."""
    return strumenti((AMBITO_FUORI,))


def elenco_server() -> list[dict[str, Any]]:
    """Cosa è collegato, per la pagina delle impostazioni."""
    return [
        {
            "nome": server.nome,
            "comando": " ".join(server.comando),
            "ambito": server.ambito,
            "come_si_dice": COME_SI_DICE[server.ambito],
            "strumenti": [
                {"nome": s["name"], "descrizione": s.get("description", "")}
                for s in server.strumenti
            ],
        }
        for server in _server.values()
    ]


def esiste(nome: str) -> bool:
    return any(s["name"] == nome for s in strumenti())


def esegui(nome: str, argomenti: dict[str, Any]) -> tuple[bool, str]:
    """Esegue uno strumento MCP a partire dal suo nome completo."""
    server_nome, _, strumento = nome.partition("__")
    server = _server.get(server_nome)
    if server is None:
        return False, f"server MCP sconosciuto: {server_nome}"

    try:
        return True, server.chiama(strumento, argomenti)
    except Exception as errore:
        log.error("MCP %s fallito: %s", nome, errore)
        return False, f"lo strumento «{nome}» non ha risposto: {errore}"
