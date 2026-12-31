"""
DomusMind — piattaforma agentica per agenti fisici.

Il nome di lavoro era "RoboBrain", ed è stato cambiato per due ragioni: il
marchio era già preso (BAAI, robominds), e soprattutto **prometteva robot**.
I dispositivi di questo sistema sono un robot mobile e delle telecamere; le
OAK-D non sono robot, e domani potrebbero esserci dei sensori. Un nome che
descrive metà di quello che c'è è un nome sbagliato.

L'`applicationId` dell'app Android resta `it.agentifisici.temi`: è costruito
sull'architettura e non sul nome, e cambiarlo significherebbe app nuova sul
robot, riaccoppiamento e configurazione persa.

Avvio:
    uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

`--host 0.0.0.0` è necessario: il robot deve raggiungere il Mac dalla LAN, e
l'ascolto sul solo localhost non basterebbe.
"""

from __future__ import annotations

import json
import logging
import secrets
import socket
import threading
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, FastAPI, Request, Response

from . import (agent, ambiente, capacita, esecuzione, luogo, mcp, pagine, spesa,
               store, verdetto)
from .admin import router as admin_router
from .devices import router as devices_router
from .vista import router as vista_router
from . import compiti as programmazione
from .models import (
    Action, BattitoRequest, ContinueRequest, InteractRequest, InteractResponse,
)
from .security import cliente_autenticato, dispositivo_autenticato

logging.basicConfig(
    level=logging.INFO,
    # L'orario nel log non è un vezzo: senza, un codice scaduto e un codice
    # sbagliato hanno lo stesso aspetto, e capire quale dei due è costato tempo.
    format="%(asctime)s  %(levelname)-7s %(name)s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("domusmind")

# Il `.env` **non si carica qui**: è troppo tardi. `agent` viene importato in
# cima a questo file e legge l'ambiente all'import, quindi un `carica()` a
# questa riga arriverebbe dopo che i suoi valori sono già stati decisi dai
# predefiniti. Succedeva, e non si vedeva perché il predefinito del modello è
# proprio l'indirizzo giusto sulla macchina di sviluppo.
#
# Adesso lo fa `app/__init__.py`, che per costruzione viene eseguito prima di
# qualsiasi sottomodulo.
mcp.carica()

app = FastAPI(
    title="DomusMind — piattaforma agentica per agenti fisici",
    version="0.26.0",
)
app.include_router(devices_router)
app.include_router(admin_router)
# La porta dei clienti, in sola lettura e con una credenziale sua (§8). Sta
# dietro il suo prefisso e non condivide nessuna rotta con le altre due: un
# dispositivo scrive, una persona amministra, un programma legge.
app.include_router(vista_router)


def _indirizzo_di_rete() -> str:
    """
    L'indirizzo con cui la piattaforma è raggiungibile dalla LAN.

    Stamparlo all'avvio evita la domanda "e adesso da dove ci entro": su
    localhost la pagina si apre solo dal Mac, e il robot — o chi la deve
    guardare da un telefono — sta da un'altra parte.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))   # nessun pacchetto inviato: serve solo la rotta
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


@app.on_event("startup")
def avvio() -> None:
    store.inizializza()

    # Un codice pronto all'avvio: senza interfaccia di amministrazione, questo
    # è il modo più diretto per accoppiare il primo dispositivo. Se ce n'è già
    # uno valido si riusa quello, invece di invalidare quello che l'utente si
    # è appuntato solo perché il server è stato riavviato.
    codice, scadenza = store.codice_pairing_valido()
    fino_a = datetime.fromisoformat(scadenza).astimezone().strftime("%d/%m/%Y %H:%M")
    log.warning("")
    log.warning("  ┌────────────────────────────────────────────────┐")
    log.warning("  │  CODICE DI ACCOPPIAMENTO:  %s              │", codice)
    log.warning("  │  valido fino al %s            │", fino_a)
    log.warning("  └────────────────────────────────────────────────┘")

    # Al primo avvio si crea l'amministratore con una password casuale, stampata
    # una volta sola.
    #
    # Nessuna password predefinita: una password distribuita con il software è
    # pubblica per definizione. Stessa ragione del PIN sul robot (§5.3).
    if not store.esiste_admin():
        password = secrets.token_urlsafe(12)
        store.crea_admin("admin", password)
        log.warning("  ┌────────────────────────────────────────────────┐")
        log.warning("  │  AMMINISTRATORE — primo avvio                  │")
        log.warning("  │  utente:   admin                               │")
        log.warning("  │  password: %-36s│", password)
        log.warning("  │  Annotala: non verrà più mostrata.             │")
        log.warning("  └────────────────────────────────────────────────┘")

    log.warning("  Amministrazione: http://%s:8000/", _indirizzo_di_rete())
    log.warning("")

    for d in store.elenco_dispositivi():
        log.info(
            "Dispositivo noto: %s  ultimo contatto %s da %s",
            d["device_id"], d["last_seen_at"], d["last_seen_ip"],
        )

    # In un thread a parte: caricare il modello richiede circa un minuto e non
    # c'è ragione di tenere fermo il server nel frattempo. Chi parla al robot
    # nei primi istanti riceve un onesto "riprova fra poco".
    def carica_modello() -> None:
        log.info("Carico il modello (%s)…", agent.MODELLO)
        # Il prompt che parte non è esattamente quello scritto nel sorgente: va
        # detto, o un domani qualcuno leggerà `SYSTEM` e non capirà da dove
        # esce quella riga in fondo.
        if agent.prompt_di_sistema("") != "":
            log.info("Famiglia che ragiona: aggiungo «/no_think» al prompt di sistema.")
        log.info("Modello pronto." if agent.scalda() else "Modello NON disponibile.")
        agent.mantieni_caldo()

    threading.Thread(target=carica_modello, daemon=True).start()

    def conserva() -> None:
        """
        La scadenza delle fotografie e del registro (O-19), una volta all'avvio
        e poi ogni sei ore.

        **Due durate separate, un giro solo.** Fotografie ed eventi si tengono
        per ragioni diverse e per tempi diversi — una fotografia pesa e riprende
        una persona, un evento no — ma la pulizia è la stessa passata, e
        spezzarla in due fili sarebbe due volte lo stesso codice per niente.

        **Sei ore e non un minuto**: una scadenza misurata in giorni non ha
        bisogno di precisione al secondo, e un filo che si sveglia di continuo
        su un Mac in salotto è rumore. Se la piattaforma resta spenta oltre la
        scadenza, al riavvio recupera: la pulizia guarda le date, non quanto
        tempo è passato dall'ultimo giro.
        """
        while True:
            try:
                store.pulisci_immagini()
                store.pulisci_eventi()
            except Exception:
                # Una pulizia che fallisce **non deve fermare la piattaforma**:
                # il robot deve continuare a rispondere anche se un file non
                # si lascia cancellare.
                log.exception("Conservazione immagini: giro fallito")
            time.sleep(6 * 3600)

    threading.Thread(target=conserva, daemon=True).start()


@app.get("/favicon.svg", include_in_schema=False)
def favicon() -> Response:
    """
    L'icona del sistema.

    **Fuori dall'autenticazione**, di proposito: la prima pagina che si vede è
    quella di accesso, ed è proprio lì che serve capire su quale sistema si sta
    per entrare. Non espone niente — è un disegno.
    """
    return Response(
        pagine.FAVICON,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "version": app.version,
        "time": datetime.now(timezone.utc).isoformat(),
    }


# Memoria delle conversazioni in corso. In memoria e basta: una casa, poche
# frasi, e un riavvio della piattaforma può ragionevolmente dimenticare di cosa
# si stava parlando. Diventerà persistente se e quando servirà.
_sessioni: dict[str, tuple[float, list[dict[str, Any]]]] = {}

# Dopo questo silenzio la conversazione è finita e si riparte da zero.
#
# Non è un dettaglio di igiene: la chiave di sessione è deterministica per
# dispositivo, quindi senza scadenza *tutte* le frasi mai dette al robot
# resterebbero nello stesso contesto. È già costato un errore reale — una
# richiesta di andare in cucina risolta in camera perché il turno precedente
# parlava della camera.
DURATA_SESSIONE_S = 180.0


def _storico(session_id: str) -> list[dict[str, Any]]:
    quando, righe = _sessioni.get(session_id, (0.0, []))
    if time.monotonic() - quando > DURATA_SESSIONE_S:
        return []
    return righe


def _salva_storico(session_id: str, righe: list[dict[str, Any]]) -> None:
    _sessioni[session_id] = (time.monotonic(), righe[-8:])  # solo gli ultimi scambi

# Contatore per gli identificativi di azione. Non deve essere globalmente unico:
# serve solo a correlare un'azione con il suo esito in `/continue`.
_contatore_azioni = 0


def posizione_dopo_il_battito(
    dichiarata: bool,
    valore: str | None,
    precedente: dict[str, Any],
) -> dict[str, Any]:
    """
    Cosa scrivere come posizione dopo un battito. **Tre casi, non due.**

    - il dispositivo **dichiara** una stanza → si prende quella;
    - dichiara `null` → è una dichiarazione di ignoranza, e va rispettata: il
      robot che ha interrotto un viaggio *sa* di non sapere dov'è, e conservare
      la stanza di prima lo farebbe mentire;
    - **non dichiara niente** → la OAK-D, che di posizioni non parla. Si tiene
      quello che c'era, altrimenti ogni suo battito cancellerebbe la posizione
      del robot.

    Distinguere il secondo dal terzo è tutto il punto di questa funzione, e non
    si può fare guardando il valore: `None` sono entrambi. Si guarda se il campo
    era **presente nel JSON** — `model_fields_set` di pydantic.
    """
    if dichiarata:
        return {"location": valore}
    if "location" in precedente:
        return {"location": precedente["location"]}
    return {}


def _consegna(
    session_id: str,
    passi: list[dict[str, Any]],
    contesto: dict[str, Any],
) -> Action | None:
    """
    Prepara il prossimo passo da dare al dispositivo, eseguendo per strada
    quelli che spettano alla piattaforma.

    Un passo della piattaforma non ha niente da chiedere a nessuno: parte e si
    va avanti. Se il piano finisce con dei passi suoi — «vai, fotografa,
    avvisa» — al dispositivo non resta niente da fare, e questa funzione
    restituisce `None` dopo averli avviati tutti.
    """
    global _contatore_azioni

    # **Una sola ricarica per consegna.** Un piano `sempre:` che non contenesse
    # nemmeno un passo da dare al dispositivo girerebbe qui dentro per sempre,
    # a giri infiniti e a porte chiuse. Concedendone una sola, un piano vero —
    # che ha sempre almeno un passo da far fare a qualcuno — ricomincia
    # regolarmente, e uno degenere finisce dopo un giro a vuoto invece di
    # inchiodare il processo.
    ricaricabile = esecuzione.si_ripete(contesto.get("tutti") or [])

    while True:
        esecuzione.scorri_il_controllo(passi, contesto.get("verdetto"))

        while passi and capacita.e_della_piattaforma(passi[0]["name"]):
            passo = passi.pop(0)
            log.info("[%s] passo della piattaforma: %s",
                     contesto.get("device_id"), passo["name"])
            capacita.esegui(passo["name"], passo.get("arguments", {}), contesto)
            # Un passo della piattaforma può averne scartati altri: si torna a
            # guardare la testa della coda prima di consegnare.
            esecuzione.scorri_il_controllo(passi, contesto.get("verdetto"))

        if passi or not ricaricabile:
            break
        log.info("[%s] il piano ricomincia", contesto.get("device_id"))
        passi.extend(contesto["tutti"])
        ricaricabile = False

    if not passi:
        return None

    _contatore_azioni += 1
    primo = passi.pop(0)
    # Chi salva lo stato del piano deve poterlo ritrovare: alla risposta serve
    # sapere **quale passo** l'ha prodotta, per interpretarla e, se non si è
    # capito, per rifarlo.
    contesto["consegnato"] = primo
    # Una capacità che la piattaforma orchestra ma che esegue il dispositivo:
    # `chiedi_si_o_no` è una `ask`, e al robot deve arrivare con il nome che ha
    # nel suo manifest, o la rifiuterebbe.
    arriva = capacita.come_arriva(primo, contesto.get("gia_chiesto", False))
    return Action(
        action_id=f"a-{_contatore_azioni:04d}",
        name=arriva["name"],
        arguments=arriva["arguments"],
    )


#: Quante volte in tutto si chiede la stessa cosa prima di arrendersi.
#:
#: Tre, e il limite sta **dentro il passo** invece che in un salto all'indietro
#: nel piano. Due ragioni: l'esecutore resta una coda, e soprattutto un ciclo
#: senza fondo davanti a una persona che non capisce la domanda è la cosa da non
#: lasciare in casa di nessuno. Alla terza il verdetto è `non_capito`, che è un
#: verdetto vero: il piano ha un ramo per quello.
TENTATIVI_PER_UNA_DOMANDA = 3

#: I verdetti che un passo riferisce da sé, senza che nessuno abbia parlato.
#:
#: Viaggiano sullo stesso campo delle risposte a voce perché è il canale con cui
#: un passo dice cosa ha ottenuto. Distinguerli serve al registro: «qualcuno ha
#: risposto» deve voler dire che una persona ha aperto bocca.
VERDETTI_NON_PARLATI = {"qualcuno", "nessuno"}

#: Quanti giri di fila senza **nessun** passo riuscito prima di fermare un piano
#: che si ripete.
#:
#: Tre. Non è una soglia di tolleranza generosa: un piano che fallisce tre volte
#: di seguito dall'inizio non sta avendo sfortuna, sta sbattendo contro
#: qualcosa che non cambierà al quarto tentativo — una stanza irraggiungibile,
#: una navigazione che qualcun altro annulla, un dispositivo scollegato.
#:
#: Il numero è basso di proposito, perché il danno cresce in fretta e in un modo
#: che non si vede dal registro: il 28 agosto seicentosettantasette giri hanno
#: tenuto il robot così occupato da **non lasciargli il tempo di ascoltare**, e
#: l'unico modo di fermarlo è diventato il pulsante sulla pagina web. Un ciclo
#: che si mangia il canale con cui gli si darebbe l'ordine di smettere va
#: interrotto molto prima che diventi lungo.
GIRI_A_VUOTO_PRIMA_DI_ARRENDERSI = 3


#: I passi per cui **un fallimento non è un guasto: è una risposta**.
#:
#: `chiedi_si_o_no` diventa una `ask` sul robot, e il robot che aspetta venti
#: secondi senza sentire niente riferisce un fallimento. Trattato come tale,
#: interrompeva il piano: niente verdetto, niente ramo `se non_capito:`, niente
#: fotografia — proprio nel caso che quel ramo esiste per coprire.
#:
#: E il cruscotto era già scritto per il caso opposto: «il robot ha fatto la
#: domanda tre volte e non ha sentito niente» è una frase che O.C.I.O. sa dire,
#: con rilievo *attenzione*, sotto il commento «il silenzio è il segnale, non
#: la mancanza di un segnale». Era una frase che non poteva arrivare.
#:
#: **Il motivo non si perde**: finisce nell'evento `verdetto`, così un `ask`
#: fallito per un guasto vero resta distinguibile da una persona zitta.
DOMANDE_DOVE_IL_SILENZIO_E_UNA_RISPOSTA = ("chiedi_si_o_no",)


def _silenzio_e_una_risposta(piano: dict[str, Any], richiesta: Any) -> str | None:
    """
    Trasforma una domanda fallita in una risposta vuota, e restituisce il
    motivo riferito dal dispositivo — `None` se non c'era niente da convertire.
    """
    if richiesta.status == "success":
        return None
    passo = piano.get("passo_in_corso") or {}
    if passo.get("name") not in DOMANDE_DOVE_IL_SILENZIO_E_UNA_RISPOSTA:
        return None

    motivo = (richiesta.detail or "").strip() or "nessun dettaglio"
    richiesta.status = "success"
    richiesta.risposta = ""
    return motivo


def _dopo_il_passo(
    passo: dict[str, Any],
    risposta: str | None,
    tentativi: int,
    device_id: str,
    motivo: str | None = None,
) -> tuple[str | None, bool]:
    """
    Il verdetto lasciato da un passo appena concluso, e se va rifatto.

    Un passo che non produce verdetti **azzera** quello di prima invece di
    lasciarlo lì: un `se` guarda il verdetto della domanda che lo precede, e un
    verdetto vecchio che sopravvive è il modo di far prendere a un piano la
    strada giusta la prima volta e quella sbagliata la seconda.
    """
    nome = passo.get("name", "")
    possibili = programmazione.verdetti_di(nome)
    if not possibili:
        return None, False

    if nome == "chiedi_si_o_no":
        esito = verdetto.leggi(risposta)
        ancora = (esito == verdetto.NON_CAPITO
                  and tentativi + 1 < TENTATIVI_PER_UNA_DOMANDA)
        log.info(
            "[%s] «%s» → %s%s",
            device_id, (risposta or "").strip() or "(silenzio)", esito,
            f"  (tentativo {tentativi + 1} di {TENTATIVI_PER_UNA_DOMANDA})"
            if ancora else "",
        )
        dati = {
            "domanda": passo.get("arguments", {}).get("text", "")[:120],
            "risposta": (risposta or "")[:120],
            "verdetto": esito,
            "tentativo": tentativi + 1,
        }
        # Perché non ha sentito niente: «nessuna risposta in 20s» è una persona
        # zitta, un errore del microfono è un'altra cosa, e dall'evento si deve
        # poter distinguere.
        if motivo:
            dati["motivo"] = motivo[:120]
        store.registra_evento(device_id, "verdetto", dati)
        return esito, ancora

    # Gli altri passi con verdetto lo dicono direttamente, e quello che non
    # riconosciamo non diventa un verdetto inventato.
    detto = (risposta or "").strip()
    return (detto if detto in possibili else None), False


def _contenuti_nominabili(stato: dict[str, Any]) -> list[dict[str, Any]]:
    """
    I contenuti che il modello può chiedere adesso, con il loro luogo.

    **Il luogo non entra nel nome.** La tentazione era offrire «Ricetta della
    torta (cucina)» nell'elenco dei valori ammessi: si legge bene e si rompe
    subito, perché quella stringa è poi quella che il robot manda a farsi
    risolvere, e in libreria un contenuto con le parentesi non c'è. Il luogo va
    nella descrizione del parametro, dove è prosa che il modello legge senza
    doverla ricopiare.
    """
    return luogo.visibili(store.contenuti(), stato.get("location"))


def _descrivi_piano(passi: list[dict[str, Any]]) -> str:
    """Il piano in una riga, per il log e per la pagina Attività."""
    return " → ".join(
        f"{p['name']}({', '.join(str(v) for v in p['arguments'].values())})" for p in passi
    )


# ── la lista della spesa, per i programmi ──────────────────────────────────
#
# Esiste prima del suo cliente, ed è una scelta. L'applicazione sul telefono
# non c'è ancora; se la pagina web fosse l'unico modo di arrivare alla lista,
# quell'applicazione dovrebbe un giorno leggere dell'HTML pensato per un occhio
# umano — e da quel momento cambiare l'impaginazione romperebbe il telefono.
#
# Qui invece la lista esce già nella forma in cui un programma la vuole, e la
# pagina è semplicemente il primo dei suoi clienti. Costa venti righe adesso e
# toglie un rifacimento dopo.
#
# **Non sta in `vista.py`** di proposito: quella porta ha una carta scritta —
# «questa porta quasi non scrive, ed è voluto», con le sue tre scritture
# contate una per una — ed è l'API del cruscotto di una struttura. La spesa di
# casa non c'entra niente con quel mestiere, e infilarcela dentro vorrebbe dire
# che fra un anno quella carta non descrive più il file che la contiene.
#
# La chiave è quella **cliente**, la stessa di O.C.I.O. e non quella di un
# dispositivo: un telefono che tiene la lista non è una cosa che vive in casa e
# manda battiti, è un programma che legge e scrive. Per questo non chiama
# `segna_visto`, e non fa risultare «visto» niente.

@app.get("/api/v1/spesa")
def leggi_spesa(
    cliente: dict[str, Any] = Depends(cliente_autenticato),
) -> dict[str, Any]:
    """La lista, con l'istante del server accanto — come ogni altra risposta."""
    return {
        "adesso": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "voci": spesa.leggi(),
    }


@app.post("/api/v1/spesa")
def scrivi_spesa(
    richiesta: dict[str, Any],
    cliente: dict[str, Any] = Depends(cliente_autenticato),
) -> dict[str, Any]:
    """
    Aggiunge e toglie in una chiamata sola: `{"aggiungi": [...], "togli": [...]}`.

    Le due cose insieme perché un telefono che è stato senza rete al
    supermercato torna con **tutte e due** da riconciliare — ha segnato due
    cose che mancavano e ne ha spuntate cinque — e farlo in due chiamate
    vorrebbe dire che fra la prima e la seconda la lista esiste in uno stato
    che non è mai stato vero da nessuna parte.

    `svuota` non c'è, qui come davanti al modello e per la stessa ragione: non
    si disfa. Si fa dalla pagina, dove c'è qualcuno che guarda.
    """
    esito: dict[str, Any] = {}
    togliere = richiesta.get("togli") or []
    aggiungere = richiesta.get("aggiungi") or []

    # Prima togliere, poi aggiungere: chi ha spuntato il pane e poi si è
    # accorto che ne serviva un altro tipo deve ritrovarselo in lista.
    # Nell'ordine opposto la nuova voce verrebbe tolta dalla spunta vecchia.
    if togliere:
        esito["tolte"] = spesa.togli([str(c) for c in togliere])
    if aggiungere:
        esito["aggiunte"] = spesa.aggiungi([str(c) for c in aggiungere])

    esito["voci"] = spesa.leggi()
    return esito


@app.post("/api/v1/interact", response_model=InteractResponse)
def interact(
    richiesta: InteractRequest,
    device: dict[str, Any] = Depends(dispositivo_autenticato),
) -> InteractResponse:
    """
    Un turno di conversazione (§6).

    Da **M5 l'azione restituita viene eseguita dal robot**, che ne riferisce
    l'esito su `/continue`.

    Fra questa decisione e il movimento restano tre barriere, e nessuna è
    ridondante: qui il nome del tool, i parametri e l'intenzione di movimento
    (§4); sul robot il nome dell'azione fra quelle implementate; e infine la
    location riverificata contro la mappa reale, che può essere cambiata
    dall'ultimo manifest.
    """
    global _contatore_azioni

    manifest = store.leggi_manifest(device["device_id"])
    session_id = richiesta.session_id or f"s-{device['device_id']}"

    # Una frase vuota non è una domanda. Il robot ora non la manda più, ma la
    # difesa sta anche qui: senza, il modello riceve un turno vuoto e risponde
    # con una cortesia — e il robot parla senza che nessuno gli abbia detto
    # niente. Il silenzio è la risposta giusta al silenzio.
    if not richiesta.utterance.strip():
        log.info("[%s] frase vuota, ignorata", device["device_id"])
        return InteractResponse(session_id=session_id, say=None, action=None, end_turn=True)

    decisione = agent.decidi(
        richiesta.utterance,
        manifest,
        _storico(session_id),
        note=store.note(richiesta.device_id),
        piani=store.piani(),
        stato=store.stato_corrente(richiesta.device_id),
        # Gli stessi contenuti che il robot può nominare **da qui**. In una
        # casa ci sono tutti, con la stanza accanto al nome; in un'esposizione
        # solo quelli della postazione — se non deve parlare delle altre auto,
        # non deve nemmeno poterne mostrare il video.
        contenuti=_contenuti_nominabili(store.stato_corrente(richiesta.device_id)),
    )
    _salva_storico(session_id, decisione.storico)

    if decisione.scartata:
        log.warning("[%s] azione scartata — %s", device["device_id"], decisione.scartata)

    da_dire = decisione.say
    azione = None

    # Il robot esegue **un passo alla volta**: riceve il primo, riferisce
    # l'esito su `/continue`, e solo allora gli viene dato il successivo. Il
    # resto della sequenza resta qui, dove può essere abbandonato se qualcosa
    # va storto — cosa che il robot, da solo, non saprebbe fare.
    if decisione.passi:
        descrizione = _descrivi_piano(decisione.passi)
        restanti = list(decisione.passi)
        contesto = {"device_id": device["device_id"], "tutti": decisione.passi}
        azione = _consegna(session_id, restanti, contesto)
        esecuzione.salva(session_id, {
            "restanti": restanti,
            "in_corso": azione.action_id if azione else None,
            "descrizione": descrizione,
            "tutti": decisione.passi,
            "passo_in_corso": contesto.get("consegnato"),
        } if azione else None)
        log.info(
            "[%s] «%s» → %s  [%s]",
            device["device_id"], richiesta.utterance,
            descrizione, azione.action_id if azione else "solo piattaforma",
        )
    else:
        esecuzione.salva(session_id, None)
        log.info("[%s] «%s» → parole: %s", device["device_id"], richiesta.utterance, da_dire)

    # Registrata perché qualcuno possa chiedersi "cosa ha fatto oggi" senza
    # leggere un log di sistema (§5.4).
    store.registra_interazione(
        device_id=device["device_id"],
        utterance=richiesta.utterance,
        say=da_dire,
        action=_descrivi_piano(decisione.passi) if decisione.passi else None,
        scartata=decisione.scartata,
    )

    return InteractResponse(
        session_id=session_id,
        say=da_dire,
        action=azione,
        end_turn=True,
    )


@app.post("/api/v1/battito", response_model=InteractResponse)
def battito(
    richiesta: BattitoRequest,
    request: Request,
    device: dict[str, Any] = Depends(dispositivo_autenticato),
) -> InteractResponse:
    """
    Il dispositivo si fa vivo, e chiede se c'è qualcosa per lui (§3.1).

    Sostituisce il canale persistente previsto in origine. Il dispositivo
    resta un client puro: nessuna porta in ascolto in casa di qualcuno, nessuna
    connessione lunga da tenere viva su un Android del 2020, e il recupero dopo
    un riavvio della piattaforma è automatico perché non c'è niente da
    ristabilire.

    **L'orologio sta qui.** Il robot non sa che ore sono e non deve saperlo:
    chiede se c'è qualcosa, e riceve un piano già pronto.
    """
    global _contatore_azioni

    # L'indirizzo va riletto dalla richiesta, non azzerato: passando `None` il
    # battito cancellava ogni venti secondi l'unica traccia di dove sta il
    # dispositivo — che è anche il modo con cui si ritrova il robot quando il
    # DHCP gli cambia l'indirizzo sotto i piedi (§5.1).
    store.segna_visto(
        device["device_id"], request.client.host if request.client else None
    )
    # Batteria, carica e posizione arrivano come campi propri del battito, non
    # dentro `state`. Finché non venivano ripiegati qui dentro, `stato_corrente`
    # restava **sempre vuoto**: la pagina del dispositivo non mostrava nulla e
    # il modello non sapeva niente del robot con cui stava parlando.
    stato = dict(richiesta.state or {})
    if richiesta.battery is not None:
        stato["batteria"] = richiesta.battery
    if richiesta.charging is not None:
        stato["in_carica"] = richiesta.charging
    # **La posizione qui è una ripetizione, non un ricalcolo**, ed è la
    # distinzione su cui si regge tutto il disegno.
    #
    # Il difetto originale era il battito che *ricalcolava* la posizione ogni
    # venti secondi: la faceva oscillare fra una stanza e «sconosciuta» a robot
    # immobile — misurato, quattro cambi in novanta secondi. Rimuoverla di qui
    # ha chiuso quel difetto e ne ha aperto un altro, più silenzioso: lo stato
    # vive in memoria, un riavvio della piattaforma lo azzera, e siccome il
    # robot dichiara la posizione in quattro momenti soli — avvio, partenza,
    # arrivo, fallimento — nessuno di quei quattro potrebbe ricapitare per ore.
    # Il robot sapeva dov'era, la piattaforma no, e alla domanda «dove sei» si
    # rispondeva «non lo so» a robot fermo alla base.
    #
    # Ripetere un valore già stabilito non lo fa oscillare: la macchina a stati
    # sul dispositivo resta l'unica a deciderlo, e il battito fa da ripetitore.
    #
    # Il campo **assente** — la OAK-D, che di posizioni non parla — conserva
    # quello che c'era; il campo a `null` è una dichiarazione di ignoranza, e
    # va rispettata.
    stato.update(posizione_dopo_il_battito(
        dichiarata="location" in richiesta.model_fields_set,
        valore=richiesta.location,
        precedente=store.stato_corrente(device["device_id"]),
    ))
    store.aggiorna_stato(device["device_id"], stato)
    session_id = f"s-{device['device_id']}"

    # Se sta già facendo qualcosa non gli si mette altro fra i piedi, e non si
    # tocca nemmeno lo stato del compito: resta dovuto, e lo prenderà fra venti
    # secondi. Lo stesso vale se una sequenza è ancora in corso.
    if richiesta.busy or esecuzione.piano(session_id) is not None:
        # **Trattenere in silenzio è la cosa da non fare.** Il 26 agosto un
        # piano è morto sul robot senza riferire l'esito dell'ultimo passo, e la
        # sua sessione è rimasta «in corso» per i dieci minuti della scadenza.
        # In quei dieci minuti chi premeva «esegui subito» vedeva la pagina
        # ricaricarsi e il robot non muoversi, e il registro non diceva niente:
        # nessun errore, nessun rifiuto, solo battiti vuoti. Non è un guasto
        # nuovo — l'attesa è giusta, il piano va aspettato — ma va detta, e va
        # detta solo quando c'è davvero qualcuno che aspetta.
        in_coda = store.qualcuno_aspetta(device["device_id"])
        if in_coda:
            log.info(
                "%s: %d esecuzione/i a mano in attesa — %s",
                device["device_id"], in_coda,
                "il dispositivo si dichiara occupato" if richiesta.busy
                else "una sequenza è ancora in corso, scade da sola",
            )
        return InteractResponse(session_id=session_id, say=None, action=None, end_turn=True)

    # Prima le esecuzioni chieste a mano: qualcuno le sta aspettando adesso,
    # mentre un compito programmato può prendersi il battito successivo.
    subito = store.preleva_subito(device["device_id"])
    compito = None
    regola_id = None
    comando_id = None
    if subito is not None:
        id_piano, regola_id, comando_id = subito
        piano_scelto = store.piano(id_piano)
        if piano_scelto is None:
            return InteractResponse(session_id=session_id, say=None, action=None, end_turn=True)
        passi = json.loads(piano_scelto["passi"])
        etichetta = (
            f"regola: {piano_scelto['nome']}" if regola_id
            else f"a mano: {piano_scelto['nome']}"
        )
    else:
        compito = programmazione.dovuto(device["device_id"])
        if compito is None:
            return InteractResponse(
                session_id=session_id, say=None, action=None, end_turn=True
            )
        passi = programmazione.passi_del(compito)
        etichetta = f"programmato: {compito['piano_nome']} delle {compito['ora']}"
    # **Prima la riscrittura, poi la validazione.** `torna_indietro` non sta
    # nel manifest del robot — non è una cosa che il robot sa fare, è una cosa
    # che la piattaforma sa tradurre — e validarlo prima di espanderlo lo
    # farebbe rifiutare come capacità inesistente.
    partenza = store.stato_corrente(device["device_id"]).get("location")
    passi, motivo = programmazione.espandi_riscritte(passi, partenza)
    if motivo:
        adesso = datetime.now().astimezone().isoformat()
        if compito:
            store.segna_compito_concluso(compito["id"], adesso, f"non eseguibile: {motivo}")
        log.warning("[%s] piano non eseguibile: %s", device["device_id"], motivo)
        return InteractResponse(session_id=session_id, say=None, action=None, end_turn=True)

    manifest = store.leggi_manifest(device["device_id"])
    validi, motivo = agent.valida_passi_salvati(passi, manifest)
    if motivo:
        # Un piano salvato può diventare invalido senza che nessuno lo tocchi:
        # basta rinominare una stanza sulla mappa. Meglio fermarlo qui che
        # mandare il robot a cercare un posto che non esiste più.
        adesso = datetime.now().astimezone().isoformat()
        if compito:
            store.segna_compito_concluso(compito["id"], adesso, f"non eseguibile: {motivo}")
        log.warning("[%s] piano non eseguibile: %s", device["device_id"], motivo)
        return InteractResponse(session_id=session_id, say=None, action=None, end_turn=True)

    descrizione = _descrivi_piano(validi)
    restanti = list(validi)
    contesto = {"device_id": device["device_id"], "tutti": validi}
    azione = _consegna(session_id, restanti, contesto)
    esecuzione.salva(session_id, {
        "restanti": restanti,
        "in_corso": azione.action_id,
        "descrizione": descrizione,
        # La lista intera resta a disposizione: è da qui che un piano `sempre:`
        # si ricarica quando la coda si svuota.
        "tutti": validi,
        "passo_in_corso": contesto.get("consegnato"),
        "compito": compito["id"] if compito else None,
        # Lo stesso filo dei compiti, per gli ordini chiesti da un cliente:
        # senza, «ho mandato il robot in farmacia» resta un'affermazione che
        # nessuno può verificare.
        "comando": comando_id,
        # Chi ha ordinato questo piano: serve al divieto di catena, perché
        # quello che produrrà non dovrà far scattare altre regole.
        "regola": regola_id,
    } if azione else None)
    if compito:
        if azione is None:
            # Un piano fatto di soli passi della piattaforma non ha nessun esito
            # da aspettare: è già finito quando lo si consegna.
            store.segna_compito_concluso(
                compito["id"], datetime.now().astimezone().isoformat(), "eseguito"
            )
        else:
            store.segna_compito_preso(
                compito["id"], datetime.now().astimezone().isoformat()
            )
    if comando_id is not None:
        # **Consegnato non è concluso**, e i due istanti restano distinti: fra
        # la consegna e la fine c'è tutto il viaggio del robot, ed è lì che chi
        # ha dato l'ordine si chiede se deve alzarsi e andare a vedere.
        store.segna_comando_consegnato(comando_id)
        if azione is None:
            store.segna_comando_concluso(comando_id, "eseguito")
    log.info(
        "[%s] %s → %s  [%s]",
        device["device_id"], etichetta, descrizione,
        azione.action_id if azione else "solo piattaforma",
    )
    store.registra_interazione(
        device_id=device["device_id"],
        utterance=f"({etichetta})",
        say=None,
        action=descrizione,
        scartata=None,
    )

    return InteractResponse(
        session_id=session_id, say=None, action=azione, end_turn=False
    )


@app.post("/api/v1/continue", response_model=InteractResponse)
def continua(
    richiesta: ContinueRequest,
    device: dict[str, Any] = Depends(dispositivo_autenticato),
) -> InteractResponse:
    """
    Il robot riferisce com'è finita un'azione — ed è qui che avanza una
    sequenza (§6).

    **La piattaforma non aggiunge parole di suo.** Il robot ha già annunciato
    l'arrivo o il fallimento, e lo sa fare anche a rete staccata: rispondere
    con un'altra frase vorrebbe dire farlo parlare due volte.

    Quello che la piattaforma fa, e che il robot non saprebbe fare, è **decidere
    se il piano continua**. Al primo fallimento i passi che restano vengono
    abbandonati: un robot che non è riuscito ad arrivare in cucina e annuncia
    lo stesso che la cena è pronta direbbe una cosa falsa in casa di qualcuno.
    """
    global _contatore_azioni

    session_id = richiesta.session_id or f"s-{device['device_id']}"
    livello = log.info if richiesta.status == "success" else log.warning
    livello(
        "[%s] esito %s: %s — %s",
        device["device_id"], richiesta.action_id, richiesta.status, richiesta.detail,
    )

    # La risposta a un `ask` va ricordata **prima** di far avanzare il piano:
    # il passo successivo viene consegnato qui sotto, e se il contesto non la
    # contenesse già arriverebbe un giro troppo tardi.
    if richiesta.risposta:
        esecuzione.ricorda_risposta(richiesta.action_id, richiesta.risposta)
        # **Solo se a rispondere è stata una persona.**
        #
        # Il campo `risposta` è il canale con cui un passo riferisce quello che
        # ha ottenuto, e non tutti ottengono parole: `attendi_persona` ci mette
        # il proprio verdetto, `qualcuno` o `nessuno`. Registrarlo comunque
        # produceva nel registro la riga «qualcuno ha risposto — "qualcuno"»,
        # che è un fatto interno travestito da persona che parla — e nel
        # riassunto della notte si leggeva come tale.
        if richiesta.risposta not in VERDETTI_NON_PARLATI:
            store.registra_evento(
                device["device_id"], "risposta_ricevuta",
                {"action_id": richiesta.action_id, "testo": richiesta.risposta[:200]},
            )

    piano = esecuzione.piano(session_id)
    prossima = None

    # **Prima di decidere se il piano è fallito**: una domanda rimasta senza
    # risposta non è un passo andato male, è un «non capito». Si converte qui,
    # una volta sola, e tutto il resto della funzione la vede come una risposta
    # vuota — compresi i tre tentativi e il ramo `se non_capito:`.
    motivo_del_silenzio = None
    if piano is not None and piano["in_corso"] == richiesta.action_id:
        motivo_del_silenzio = _silenzio_e_una_risposta(piano, richiesta)
        if motivo_del_silenzio:
            log.info("[%s] domanda senza risposta (%s): vale come «non capito»",
                     device["device_id"], motivo_del_silenzio)

    if piano is None:
        pass
    elif piano["in_corso"] != richiesta.action_id:
        # Un esito che non riguarda il passo in corso: arrivato in ritardo, o
        # di un piano precedente. Ignorarlo è l'unica cosa sicura — farlo
        # avanzare salterebbe un passo senza che nessuno se ne accorga.
        log.warning(
            "[%s] esito di %s ignorato: il piano è fermo su %s",
            device["device_id"], richiesta.action_id, piano["in_corso"],
        )
    elif richiesta.status != "success" and not esecuzione.si_ripete(piano.get("tutti") or []):
        log.warning(
            "[%s] piano interrotto: %d passi abbandonati dopo %s",
            device["device_id"], len(piano["restanti"]), richiesta.action_id,
        )
        _chiudi_compito(piano, f"interrotto: {richiesta.detail}")
        _chiudi_comando(piano, f"interrotto: {richiesta.detail}")
        esecuzione.salva(session_id, None)
    else:
        restanti = list(piano["restanti"])
        passo = piano.get("passo_in_corso") or {}
        gia_chiesto = False
        tentativi = piano.get("tentativi", 0)
        verdetto_corrente = piano.get("verdetto")

        if richiesta.status == "success" and passo.get("name") == "informazioni_qui":
            # **La risposta del modello diventa un passo del piano**, non una
            # frase che la piattaforma dice per conto suo.
            #
            # Così passa dalla stessa strada di tutte le altre: il robot la
            # pronuncia con la sua voce, il volto si muove, l'esito torna, e se
            # qualcuno ferma il piano nel frattempo la frase non parte. Una
            # scorciatoia qui avrebbe fatto parlare il robot fuori dal piano che
            # lo governa.
            dove = store.stato_corrente(device["device_id"]).get("location")
            frase = agent.rispondi_sul_posto(richiesta.risposta or "", dove)
            if frase:
                restanti.insert(0, {"name": "say", "arguments": {"text": frase}})
            else:
                restanti.insert(0, {"name": "say", "arguments": {
                    "text": "Su questo non ho informazioni."}})

        a_vuoto = piano.get("giri_a_vuoto", 0)

        if richiesta.status != "success":
            # **Un piano che si ripete non muore per un passo andato male: gli
            # finisce il giro.** La regola di sempre — al primo fallimento si
            # abbandona il resto — nasce per non far annunciare la cena a un
            # robot che in cucina non è arrivato, e quella parte resta: il resto
            # di *questo* giro si butta. Ma buttare anche il piano vorrebbe dire
            # che una visita guidata smette di esistere perché una volta il
            # robot non è passato dalla porta, e nessuno se ne accorge fino a
            # quando qualcuno non va a guardare.
            #
            # ⚠️ **E fin qui, senza un limite, era una trappola.** Il 28 agosto
            # una navigazione annullata ha fatto fallire il giro, il piano è
            # ricominciato subito, il nuovo `goto_location` ha annullato quello
            # ancora in volo, che è fallito, e così via: **677 giri**, un'azione
            # ogni due decimi di secondo. Il peggio non è lo spreco — è che in
            # mezzo a quella raffica il robot non ha mai avuto un istante per
            # ascoltare, e «fermati» detto a voce è diventato irraggiungibile.
            # L'unica cosa che l'ha fermato è stato il pulsante.
            #
            # Un ciclo che si autoalimenta va spezzato dove nasce, e nasce qui:
            # se nessun passo riesce per [GIRI_A_VUOTO_PRIMA_DI_ARRENDERSI] giri
            # di fila, il piano non sta riprovando — sta sbattendo contro un
            # muro, e va fermato dicendolo.
            a_vuoto += 1
            if a_vuoto >= GIRI_A_VUOTO_PRIMA_DI_ARRENDERSI:
                log.error(
                    "[%s] piano fermato: %d giri di fila senza un passo riuscito "
                    "(ultimo: %s — %s)",
                    device["device_id"], a_vuoto, richiesta.action_id, richiesta.detail,
                )
                store.registra_evento(device["device_id"], "piano_fermato", {
                    "motivo": "giri a vuoto",
                    "giri": a_vuoto,
                    "ultimo_errore": (richiesta.detail or "")[:120],
                })
                _chiudi_compito(piano, f"fermato: {a_vuoto} giri a vuoto")
                _chiudi_comando(piano, f"fermato: {a_vuoto} giri a vuoto")
                esecuzione.salva(session_id, None)
                return InteractResponse(session_id=session_id, say=None,
                                        action=None, end_turn=True)
            log.warning(
                "[%s] giro interrotto dopo %s: %s — il piano ricomincia "
                "(%d di %d a vuoto)",
                device["device_id"], richiesta.action_id, richiesta.detail,
                a_vuoto, GIRI_A_VUOTO_PRIMA_DI_ARRENDERSI,
            )
            restanti = []
        else:
            # Un passo riuscito vuol dire che il piano sta facendo qualcosa:
            # il conto dei giri a vuoto riparte da zero. Sono giri **di fila**,
            # non giri in tutto — una visita guidata che gira tutto il giorno
            # non deve fermarsi perché tre volte in otto ore qualcosa è andato
            # storto.
            a_vuoto = 0
            verdetto_corrente, riprova = _dopo_il_passo(
                passo, richiesta.risposta, tentativi, device["device_id"],
                motivo_del_silenzio)
            if riprova:
                # Non si è capito e si può ancora chiedere: **il piano non
                # avanza**. Lo stesso passo torna in testa alla coda con la
                # domanda premessa dalla ragione per cui si ripete.
                restanti.insert(0, passo)
                gia_chiesto = True
                tentativi += 1
            elif programmazione.verdetti_di(passo.get("name", "")):
                tentativi = 0

        contesto = {
            "device_id": device["device_id"],
            # Il contesto porta con sé quello che il piano ha già prodotto: è
            # così che un `send_email` sa quale fotografia allegare e cosa ha
            # risposto la persona a cui il robot ha chiesto qualcosa.
            "ultima_immagine": piano.get("ultima_immagine"),
            "ultima_risposta": piano.get("ultima_risposta"),
            "tutti": piano.get("tutti"),
            "verdetto": verdetto_corrente,
            "gia_chiesto": gia_chiesto,
        }
        prossima = _consegna(session_id, restanti, contesto)
        if prossima is None:
            _chiudi_compito(piano, "eseguito")
            _chiudi_comando(piano, "eseguito")
            esecuzione.salva(session_id, None)
        else:
            esecuzione.salva(session_id, {
                "restanti": restanti,
                "in_corso": prossima.action_id,
                "descrizione": piano["descrizione"],
                "ultima_immagine": piano.get("ultima_immagine"),
                "ultima_risposta": piano.get("ultima_risposta"),
                "regola": piano.get("regola"),
                "tutti": piano.get("tutti"),
                "passo_in_corso": contesto.get("consegnato"),
                "verdetto": verdetto_corrente,
                "tentativi": tentativi,
                "giri_a_vuoto": a_vuoto,
                # Da portarsi dietro a ogni passo: è l'unico filo che lega il
                # piano in esecuzione al compito programmato che lo ha creato.
                "compito": piano.get("compito"),
                "comando": piano.get("comando"),
            })
            log.info(
                "[%s] passo successivo: %s(%s)  [%s]",
                device["device_id"], prossima.name, prossima.arguments,
                prossima.action_id,
            )

    return InteractResponse(
        session_id=session_id,
        say=None,
        action=prossima,
        end_turn=prossima is None,
    )


def _chiudi_comando(piano: dict[str, Any], esito: str) -> None:
    """
    Come `_chiudi_compito`, per gli ordini chiesti da un cliente.

    Sono due funzioni e non una perché le due cose finiscono per ragioni
    diverse e vanno in registri diversi: un compito programmato che fallisce va
    riarmato, un comando che fallisce va **riferito a chi l'ha chiesto**, che
    sta aspettando adesso.
    """
    id_comando = piano.get("comando")
    if id_comando is None:
        return
    store.segna_comando_concluso(id_comando, esito)
    log.info("comando %s concluso: %s", id_comando, esito)


def _chiudi_compito(piano: dict[str, Any], esito: str) -> None:
    """
    Un piano nato da un compito programmato deve dire com'è andata.

    Senza, il compito resterebbe "consegnato" fino alla scadenza del riarmo e
    verrebbe rifatto — un promemoria che si ripete da solo è esattamente il
    genere di cosa che fa spegnere un assistente.
    """
    id_compito = piano.get("compito")
    if id_compito is None:
        return
    store.segna_compito_concluso(id_compito, datetime.now().astimezone().isoformat(), esito)
    log.info("compito %s concluso: %s", id_compito, esito)
